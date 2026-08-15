"""
Unit tests for I/O-free plan building from already-fetched schemas.

Traceability: docs/technical/08-follow-up-work.md (FU-005),
docs/requirements/01-functional.md (Plan and DDL order, Data operations:
NOT NULL backfill).
"""

from dbconform.compare import DatabaseSchema
from dbconform.internal.objects import ColumnDef, PrimaryKeyDef, QualifiedName, TableDef
from dbconform.options import ConformOptions
from dbconform.plan.from_schemas import build_plan_from_schemas, tables_to_probe
from dbconform.plan.steps import CreateTableStep
from dbconform.sql_dialect.sqlite import SQLiteDialect


def _qn(name: str) -> QualifiedName:
    """Unqualified table name (SQLite)."""
    return QualifiedName(None, name)


def _table(name: str, *columns: ColumnDef) -> TableDef:
    """Minimal TableDef keyed by an unqualified name."""
    return TableDef(
        name=_qn(name),
        columns=columns,
        primary_key=PrimaryKeyDef(column_names=("id",)),
    )


def _schema(*tables: TableDef) -> DatabaseSchema:
    """Build a DatabaseSchema from table defs without reflecting a live DB."""
    return DatabaseSchema.from_definitions(tables={t.name: t for t in tables})


def test_build_plan_from_schemas_emits_create_for_missing_table() -> None:
    """Expected table absent from actual → CreateTableStep. No connection used."""
    expected = _schema(_table("foo", ColumnDef("id", "INTEGER", nullable=False)))
    actual = _schema()
    plan = build_plan_from_schemas(
        expected, actual, SQLiteDialect(), options=ConformOptions()
    )
    assert len(plan.steps) == 1
    assert isinstance(plan.steps[0], CreateTableStep)
    assert "CREATE TABLE" in (plan.steps[0].sql or "")
    assert "foo" in (plan.steps[0].sql or "")


def test_tables_to_probe_names_modified_table_adding_not_null() -> None:
    """A NOT NULL column add on an existing table is the only probe target."""
    expected = _schema(
        _table(
            "foo",
            ColumnDef("id", "INTEGER", nullable=False),
            ColumnDef("name", "VARCHAR(10)", nullable=False),
        )
    )
    actual = _schema(_table("foo", ColumnDef("id", "INTEGER", nullable=False)))
    assert tables_to_probe(expected, actual) == [_qn("foo")]


def test_tables_to_probe_empty_when_no_not_null_adds() -> None:
    """Create-only diffs do not need a row probe."""
    expected = _schema(_table("foo", ColumnDef("id", "INTEGER", nullable=False)))
    actual = _schema()
    assert tables_to_probe(expected, actual) == []


def test_build_plan_from_schemas_reports_extra_tables() -> None:
    """DB-only tables appear in extra_tables when report_extra_tables is set."""
    expected = _schema()
    actual = _schema(_table("orphan", ColumnDef("id", "INTEGER", nullable=False)))
    plan = build_plan_from_schemas(
        expected,
        actual,
        SQLiteDialect(),
        options=ConformOptions(report_extra_tables=True),
    )
    assert plan.steps == []
    assert [t.name for t in plan.extra_tables] == ["orphan"]


def test_build_plan_from_schemas_uses_row_probe_results() -> None:
    """A NOT NULL add on a table the probe found non-empty is skipped by default."""
    expected = _schema(
        _table(
            "foo",
            ColumnDef("id", "INTEGER", nullable=False),
            ColumnDef("name", "TEXT", nullable=False),
        )
    )
    actual = _schema(_table("foo", ColumnDef("id", "INTEGER", nullable=False)))
    plan = build_plan_from_schemas(
        expected,
        actual,
        SQLiteDialect(),
        options=ConformOptions(),
        tables_with_rows=frozenset({_qn("foo")}),
    )
    assert plan.steps == []
    assert plan.has_blocking_skipped_steps()
