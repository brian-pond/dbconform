"""
Unit tests for the shared apply pipeline (src/dbconform/plan/apply.py).

Covers step filtering, per-step statement dispatch, error target mapping,
structured logging, row probing, and transaction behavior.

Traceability: docs/requirements/01-functional.md (Conform flow, Transaction
behavior, Error handling), 02-non-functional.md (Observability), BR-SQL-004
(function bodies executed whole), docs/technical/design-decisions.md (DD-003).
"""

import json
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from dbconform.errors import ConformError
from dbconform.internal.objects import ColumnDef, FunctionDef, QualifiedName, TableDef
from dbconform.plan.apply import (
    apply_plan,
    emit_apply_log,
    executable_steps,
    probe_tables_with_rows,
    raise_or_return,
    step_statements,
    step_target_for_error,
)
from dbconform.plan.steps import (
    AlterTableStep,
    ConformPlan,
    ConformStep,
    CreateFunctionStep,
    CreateIndexStep,
    CreateTableStep,
    DropTableStep,
    RebuildTableStep,
)
from dbconform.sql_dialect import PostgreSQLDialect, SQLiteDialect


def _sqlite_connection():
    """Return a connection to a throwaway in-memory SQLite database."""
    return create_engine("sqlite://").connect()


def test_executable_steps_drops_report_only_steps() -> None:
    """Steps without SQL are report-only and must not be executed."""
    plan = ConformPlan(
        steps=[
            ConformStep(description="report only", sql=None),
            ConformStep(description="blank sql", sql="   "),
            ConformStep(description="real", sql="SELECT 1"),
        ]
    )
    assert [s.description for s in executable_steps(plan)] == ["real"]


def test_executable_steps_keeps_rebuild_step_without_sql() -> None:
    """RebuildTableStep has sql=None but is executed via the dialect rebuild path."""
    plan = ConformPlan(
        steps=[RebuildTableStep(description="rebuild t", sql=None, table_name=QualifiedName(None, "t"))]
    )
    assert len(executable_steps(plan)) == 1


def test_step_statements_splits_multi_statement_sql() -> None:
    """Ordinary steps may carry several ';'-separated statements."""
    step = AlterTableStep(
        description="alter",
        sql="ALTER TABLE t ADD COLUMN a INTEGER; UPDATE t SET a = 1",
        table_name=QualifiedName(None, "t"),
    )
    assert step_statements(step, SQLiteDialect()) == [
        "ALTER TABLE t ADD COLUMN a INTEGER",
        "UPDATE t SET a = 1",
    ]


def test_step_statements_keeps_function_body_whole() -> None:
    """CREATE FUNCTION bodies contain semicolons and must not be split (BR-SQL-004, DD-003)."""
    body = "CREATE FUNCTION f() RETURNS int AS $$ BEGIN RETURN 1; END; $$ LANGUAGE plpgsql"
    step = CreateFunctionStep(
        description="create f",
        sql=body,
        function=FunctionDef(name=QualifiedName("public", "f"), definition=body),
    )
    assert step_statements(step, PostgreSQLDialect()) == [body]


def test_step_statements_rebuild_uses_dialect_rebuild_sequence() -> None:
    """RebuildTableStep expands to the SQLite create/copy/drop/rename sequence."""
    table = TableDef(
        name=QualifiedName(None, "t"),
        columns=(ColumnDef(name="id", data_type_name="INTEGER", nullable=False),),
    )
    step = RebuildTableStep(
        description="rebuild t",
        sql=None,
        table_name=QualifiedName(None, "t"),
        target_table=table,
        old_table=table,
    )
    statements = step_statements(step, SQLiteDialect())
    assert any(s.upper().startswith("CREATE TABLE") for s in statements)
    assert any("DROP TABLE" in s.upper() for s in statements)


@pytest.mark.parametrize(
    ("step", "expected"),
    [
        (
            DropTableStep(description="d", sql="DROP TABLE t", table_name=QualifiedName(None, "t")),
            ("table", "t"),
        ),
        (
            AlterTableStep(description="a", sql="ALTER TABLE s.t ...", table_name=QualifiedName("s", "t")),
            ("table", "s.t"),
        ),
        (
            CreateIndexStep(description="i", sql="CREATE INDEX ...", table_name=QualifiedName(None, "t")),
            ("table", "t"),
        ),
    ],
)
def test_step_target_for_error_reports_table(step: ConformStep, expected: tuple[str, str]) -> None:
    """Table-scoped steps map to ("table", qualified name) for ConformError."""
    assert step_target_for_error(step, 0) == expected


def test_step_target_for_error_falls_back_to_step_index() -> None:
    """Steps with no identifiable object fall back to a positional identifier."""
    step = ConformStep(description="generic", sql="SELECT 1")
    assert step_target_for_error(step, 3) == ("step", "step_3")


def test_step_target_for_error_uses_create_table_payload() -> None:
    """CreateTableStep carries the TableDef rather than a table_name attribute."""
    step = CreateTableStep(
        description="create t",
        sql="CREATE TABLE t (id INTEGER)",
        table=TableDef(name=QualifiedName("public", "t")),
    )
    assert step_target_for_error(step, 0) == ("table", "public.t")


def test_emit_apply_log_writes_json_to_stdout_and_file(
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """Apply logs are one JSON object per line, with no connection data."""
    log_file = tmp_path / "apply.log"
    emit_apply_log(2, "Create table t", emit_log=True, log_file=str(log_file))
    record = json.loads(capsys.readouterr().out.strip())
    assert record == {"event": "apply_step", "step_index": 2, "description": "Create table t"}
    assert json.loads(log_file.read_text().strip()) == record


def test_emit_apply_log_suppressed_when_emit_log_false(capsys: pytest.CaptureFixture[str]) -> None:
    """emit_log=False keeps stdout clean for library callers."""
    emit_apply_log(0, "Create table t", emit_log=False)
    assert capsys.readouterr().out == ""


def test_probe_tables_with_rows_distinguishes_empty_and_populated() -> None:
    """Only tables holding at least one row are returned (NOT NULL backfill planning)."""
    empty = QualifiedName(None, "empty_table")
    populated = QualifiedName(None, "populated_table")
    with _sqlite_connection() as conn:
        conn.execute(text("CREATE TABLE empty_table (id INTEGER)"))
        conn.execute(text("CREATE TABLE populated_table (id INTEGER)"))
        conn.execute(text("INSERT INTO populated_table (id) VALUES (1)"))
        found = probe_tables_with_rows(conn, SQLiteDialect(), [empty, populated])
    assert found == frozenset({populated})


def test_probe_tables_with_rows_short_circuits_on_empty_input() -> None:
    """No table names means no queries are issued."""
    with _sqlite_connection() as conn:
        assert probe_tables_with_rows(conn, SQLiteDialect(), []) == frozenset()


def test_apply_plan_executes_steps_and_returns_none() -> None:
    """A successful apply returns None and leaves the changes in place."""
    plan = ConformPlan(
        steps=[
            CreateTableStep(
                description="Create table t",
                sql="CREATE TABLE t (id INTEGER)",
                table=TableDef(name=QualifiedName(None, "t")),
            ),
            AlterTableStep(
                description="Add column name to t",
                sql="ALTER TABLE t ADD COLUMN name VARCHAR(10)",
                table_name=QualifiedName(None, "t"),
            ),
        ]
    )
    with _sqlite_connection() as conn:
        assert apply_plan(conn, plan, SQLiteDialect(), emit_log=False) is None
        assert conn.execute(text("SELECT name FROM t")).fetchall() == []


def test_apply_plan_with_no_executable_steps_is_a_noop() -> None:
    """A report-only plan needs no transaction and returns None."""
    plan = ConformPlan(steps=[ConformStep(description="report only", sql=None)])
    with _sqlite_connection() as conn:
        assert apply_plan(conn, plan, SQLiteDialect(), emit_log=False) is None


def test_apply_plan_returns_conform_error_naming_failed_step() -> None:
    """
    A failing step yields ConformError whose target identifies that step's table.

    The plan being applied is attached, so apply-time failures are inspectable on
    every entry path (01-functional: Error handling; docs/technical/08-follow-up-work.md
    FU-004).
    """
    plan = ConformPlan(
        steps=[
            AlterTableStep(
                description="Add column to missing table",
                sql="ALTER TABLE missing ADD COLUMN a INTEGER",
                table_name=QualifiedName(None, "missing"),
            )
        ]
    )
    with _sqlite_connection() as conn:
        err = apply_plan(conn, plan, SQLiteDialect(), emit_log=False)
    assert isinstance(err, ConformError)
    assert err.target_objects == [("table", "missing")]
    assert err.plan is plan


def test_raise_or_return_raises_when_requested() -> None:
    """apply entry points raise by default (01-functional: Error handling)."""
    err = ConformError(messages=["blocked"])
    with pytest.raises(ConformError) as excinfo:
        raise_or_return(err, raise_on_error=True)
    assert excinfo.value is err


def test_raise_or_return_returns_for_inspection() -> None:
    """raise_on_error=False hands the same error back instead of raising."""
    err = ConformError(messages=["blocked"])
    assert raise_or_return(err, raise_on_error=False) is err


def test_apply_plan_rolls_back_earlier_steps_on_failure() -> None:
    """
    Single-transaction apply is all-or-nothing (01-functional: Transaction behavior).

    Uses a data operation rather than DDL because SQLite's pysqlite driver
    autocommits DDL regardless of the surrounding transaction; the rollback path
    itself is dialect-independent.
    """
    plan = ConformPlan(
        steps=[
            AlterTableStep(
                description="Backfill t.name",
                sql="UPDATE t SET name = 'backfilled'",
                table_name=QualifiedName(None, "t"),
            ),
            AlterTableStep(
                description="Add column to missing table",
                sql="ALTER TABLE missing ADD COLUMN a INTEGER",
                table_name=QualifiedName(None, "missing"),
            ),
        ]
    )
    with _sqlite_connection() as conn:
        conn.execute(text("CREATE TABLE t (id INTEGER, name VARCHAR(20))"))
        conn.execute(text("INSERT INTO t (id, name) VALUES (1, 'original')"))
        conn.commit()

        err = apply_plan(conn, plan, SQLiteDialect(), emit_log=False)
        assert isinstance(err, ConformError)
        names = conn.execute(text("SELECT name FROM t")).scalars().all()
    assert names == ["original"]


def test_apply_plan_commit_per_step_keeps_successful_steps() -> None:
    """commit_per_step=True retains steps applied before the failure."""
    plan = ConformPlan(
        steps=[
            AlterTableStep(
                description="Backfill t.name",
                sql="UPDATE t SET name = 'backfilled'",
                table_name=QualifiedName(None, "t"),
            ),
            AlterTableStep(
                description="Add column to missing table",
                sql="ALTER TABLE missing ADD COLUMN a INTEGER",
                table_name=QualifiedName(None, "missing"),
            ),
        ]
    )
    with _sqlite_connection() as conn:
        conn.execute(text("CREATE TABLE t (id INTEGER, name VARCHAR(20))"))
        conn.execute(text("INSERT INTO t (id, name) VALUES (1, 'original')"))
        conn.commit()

        err = apply_plan(conn, plan, SQLiteDialect(), commit_per_step=True, emit_log=False)
        assert isinstance(err, ConformError)
        names = conn.execute(text("SELECT name FROM t")).scalars().all()
    assert names == ["backfilled"]


def test_apply_plan_uses_savepoint_inside_existing_transaction() -> None:
    """When the caller owns the transaction, failures roll back only the plan's savepoint."""
    plan = ConformPlan(
        steps=[
            AlterTableStep(
                description="Backfill t.name",
                sql="UPDATE t SET name = 'from_plan'",
                table_name=QualifiedName(None, "t"),
            ),
            AlterTableStep(
                description="Add column to missing table",
                sql="ALTER TABLE missing ADD COLUMN a INTEGER",
                table_name=QualifiedName(None, "missing"),
            ),
        ]
    )
    with _sqlite_connection() as conn:
        conn.execute(text("CREATE TABLE t (id INTEGER, name VARCHAR(20))"))
        conn.commit()
        conn.execute(text("INSERT INTO t (id, name) VALUES (1, 'from_caller')"))
        assert conn.in_transaction()

        err = apply_plan(conn, plan, SQLiteDialect(), emit_log=False)
        assert isinstance(err, ConformError)
        # The caller's INSERT predates the savepoint, so it survives the rollback.
        assert conn.in_transaction()
        names = conn.execute(text("SELECT name FROM t")).scalars().all()
    assert names == ["from_caller"]


def test_apply_plan_logs_one_line_per_applied_step(capsys: pytest.CaptureFixture[str]) -> None:
    """Every applied step emits a structured log line in order."""
    plan = ConformPlan(
        steps=[
            CreateTableStep(
                description="Create table a",
                sql="CREATE TABLE a (id INTEGER)",
                table=TableDef(name=QualifiedName(None, "a")),
            ),
            CreateTableStep(
                description="Create table b",
                sql="CREATE TABLE b (id INTEGER)",
                table=TableDef(name=QualifiedName(None, "b")),
            ),
        ]
    )
    with _sqlite_connection() as conn:
        apply_plan(conn, plan, SQLiteDialect(), emit_log=True)
    records = [json.loads(line) for line in capsys.readouterr().out.strip().splitlines()]
    assert [(r["step_index"], r["description"]) for r in records] == [
        (0, "Create table a"),
        (1, "Create table b"),
    ]
