"""
SQL-based conform: compare raw PostgreSQL DDL files to a target database.

Provides compare_from_sql() and converge_from_sql() for projects that define
their schema in raw SQL rather than SQLAlchemy/SQLModel.

See docs/requirements/03-raw-sql-expected.md (BR-SQL-001 through BR-SQL-011).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine

from dbconform.compare import DatabaseSchema, SchemaDiffer
from dbconform.errors import ConformError
from dbconform.internal.objects import QualifiedName
from dbconform.plan import ConformPlan, ConformPlanBuilder
from dbconform.plan.skipped_policy import finalize_plan_drift
from dbconform.plan.not_null_backfill import tables_needing_row_probe
from dbconform.plan.steps import ConformStep, RebuildTableStep
from dbconform.sql_dialect import Dialect, PostgreSQLDialect
from dbconform.sql_dialect.sqlite_rebuild import build_rebuild_statements
from dbconform.sql_source import load_sql_files, load_sql_dir, ScratchSchemaManager
from dbconform.sql_source.loader import SqlFileNotFoundError
from dbconform.sql_source.scratch_schema import SqlExecutionError, ScratchSchemaError


def _remap_schema_in_database_schema(
    db_schema: "DatabaseSchema",
    from_schema: str,
    to_schema: str,
) -> "DatabaseSchema":
    """
    Remap all schema references from one schema name to another.

    Used to translate introspected scratch schema objects to appear as if
    they were in the target schema, so the diff and DDL generation work correctly.

    Traceability: BR-SQL-002 (scratch schema approach).
    """
    from dbconform.internal.objects import ForeignKeyDef, TableDef

    new_schema = DatabaseSchema()
    for old_name, table_def in db_schema.tables.items():
        new_table_name = old_name.with_schema(to_schema) if old_name.schema == from_schema else old_name

        new_fks: list[ForeignKeyDef] = []
        for fk in table_def.foreign_keys:
            new_ref_table = (
                fk.ref_table.with_schema(to_schema)
                if fk.ref_table.schema == from_schema
                else fk.ref_table
            )
            new_fks.append(ForeignKeyDef(
                name=fk.name,
                column_names=fk.column_names,
                ref_table=new_ref_table,
                ref_column_names=fk.ref_column_names,
            ))

        new_table = TableDef(
            name=new_table_name,
            columns=table_def.columns,
            primary_key=table_def.primary_key,
            unique_constraints=table_def.unique_constraints,
            foreign_keys=tuple(new_fks),
            check_constraints=table_def.check_constraints,
            indexes=table_def.indexes,
            comment=table_def.comment,
        )
        new_schema._tables[new_table_name] = new_table

    return new_schema


class SqlSourceError(Exception):
    """
    Raised when SQL source processing fails.

    Wraps file loading, scratch schema, and SQL execution errors with context.
    Traceability: BR-SQL-006.
    """

    pass


class UnsupportedDialectError(Exception):
    """
    Raised when attempting to use SQL source with a non-PostgreSQL target.

    Traceability: BR-SQL-009 (PostgreSQL only).
    """

    def __init__(self, dialect_name: str) -> None:
        self.dialect_name = dialect_name
        super().__init__(
            f"Raw SQL source is only supported for PostgreSQL targets, not '{dialect_name}'. "
            "See docs/requirements/03-raw-sql-expected.md (BR-SQL-009)."
        )


def _validate_postgresql(engine: Engine) -> None:
    """Raise UnsupportedDialectError if engine is not PostgreSQL (BR-SQL-009)."""
    if engine.dialect.name != "postgresql":
        raise UnsupportedDialectError(engine.dialect.name)


def _probe_tables_with_rows(
    connection: Connection,
    dialect: Dialect,
    table_names: list[QualifiedName],
) -> frozenset[QualifiedName]:
    """Return tables that contain at least one row (for NOT NULL backfill planning)."""
    if not table_names:
        return frozenset()
    found: set[QualifiedName] = set()
    for name in table_names:
        tbl = dialect.qualified_table(name)
        result = connection.execute(text(f"SELECT EXISTS (SELECT 1 FROM {tbl} LIMIT 1)"))
        if result.scalar():
            found.add(name)
    return frozenset(found)


def _emit_apply_log(
    step_index: int,
    description: str,
    *,
    emit_log: bool = True,
    log_file: str | None = None,
) -> None:
    """Emit structured log for an applied step (02-non-functional: Observability)."""
    record = {"event": "apply_step", "step_index": step_index, "description": description}
    line = json.dumps(record) + "\n"
    if emit_log:
        sys.stdout.write(line)
        sys.stdout.flush()
    if log_file:
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(line)


def _step_target_for_error(step: ConformStep, index: int) -> tuple[str, str]:
    """Return (object_type, identifier) for a step."""
    from dbconform.plan.steps import (
        AlterTableStep,
        CreateIndexStep,
        CreateTableStep,
        DropTableStep,
    )

    match step:
        case DropTableStep() | RebuildTableStep():
            return ("table", str(step.table_name))
        case CreateTableStep() | AlterTableStep() | CreateIndexStep():
            if hasattr(step, "table_name") and step.table_name:
                return ("table", str(step.table_name))
            if getattr(step, "table", None):
                return ("table", str(step.table.name))
    return ("step", f"step_{index}")


def _apply_plan(
    connection: Connection,
    plan: ConformPlan,
    dialect: Dialect,
    *,
    commit_per_step: bool = False,
    emit_log: bool = True,
    log_file: str | None = None,
) -> ConformError | None:
    """Execute DDL steps in the plan against the target."""
    executable_steps = [
        s for s in plan.steps
        if isinstance(s, RebuildTableStep) or (s.sql and s.sql.strip())
    ]
    if not executable_steps:
        return None

    def run_step(i: int, step: ConformStep) -> ConformError | None:
        try:
            if isinstance(step, RebuildTableStep):
                stmts = build_rebuild_statements(
                    dialect, step.table_name, step.target_table, step.old_table
                )
                for stmt in stmts:
                    connection.execute(text(stmt))
            else:
                assert step.sql
                for part in (p.strip() for p in step.sql.split(";") if p.strip()):
                    connection.execute(text(part))
            _emit_apply_log(i, step.description, emit_log=emit_log, log_file=log_file)
            if commit_per_step:
                connection.commit()
            return None
        except Exception as e:
            e.add_note(f"Step {i}: {step.description}")
            target = _step_target_for_error(step, i)
            return ConformError(target_objects=[target], messages=[str(e)])

    if commit_per_step:
        for i, step in enumerate(executable_steps):
            err = run_step(i, step)
            if err is not None:
                return err
        return None

    def run_all() -> ConformError | None:
        for i, step in enumerate(executable_steps):
            err = run_step(i, step)
            if err is not None:
                return err
        return None

    if connection.in_transaction():
        trans = connection.begin_nested()
        try:
            err = run_all()
            if err is not None:
                trans.rollback()
                return err
            trans.commit()
        except Exception:
            trans.rollback()
            raise
    else:
        with connection.begin():
            err = run_all()
            if err is not None:
                return err
    return None


def compare_from_sql(
    *,
    sql_files: list[Path] | None = None,
    sql_dir: Path | None = None,
    target_url: str,
    target_schema: str = "public",
    allow_drop_extra_tables: bool = False,
    allow_drop_extra_columns: bool = False,
    allow_drop_extra_constraints: bool = True,
    allow_shrink_column: bool = False,
    report_extra_tables: bool = True,
    allow_not_null_backfill: bool = False,
    backfill_sentinel_timestamps: bool = False,
) -> ConformPlan | ConformError:
    """
    Compare raw SQL DDL files to a PostgreSQL target database.

    Uses a scratch schema approach: creates a temporary schema, executes SQL files,
    introspects the result, compares to target, then drops the scratch schema.

    Args:
        sql_files: List of paths to .sql files in explicit order (mutually exclusive with sql_dir).
        sql_dir: Path to directory containing .sql files, sorted alphanumerically.
        target_url: PostgreSQL connection URL (e.g., "postgresql://user:pass@host/db").
        target_schema: Schema to compare against (default "public").
        allow_drop_extra_tables: Include DROP TABLE steps for tables in DB but not in SQL files.
        allow_drop_extra_columns: Include DROP COLUMN steps for extra columns.
        allow_drop_extra_constraints: Include DROP CONSTRAINT/INDEX steps (default True).
        allow_shrink_column: Allow ALTER COLUMN steps that shrink columns.
        report_extra_tables: Report extra tables in the plan.
        allow_not_null_backfill: Use multi-step backfill for NOT NULL columns.
        backfill_sentinel_timestamps: Use sentinel dates for temporal backfill.

    Returns:
        ConformPlan with steps to bring target into parity with SQL files, or ConformError.

    Raises:
        SqlSourceError: If SQL files cannot be loaded or executed.
        UnsupportedDialectError: If target is not PostgreSQL.

    Traceability: BR-SQL-002, BR-SQL-003, BR-SQL-009, BR-SQL-011.
    """
    if (sql_files is None) == (sql_dir is None):
        raise ValueError("Provide exactly one of sql_files or sql_dir, not both or neither.")

    engine = create_engine(target_url)
    _validate_postgresql(engine)
    dialect = PostgreSQLDialect()

    try:
        loaded_files = load_sql_dir(sql_dir) if sql_dir else load_sql_files(sql_files)  # type: ignore[arg-type]
    except SqlFileNotFoundError as e:
        raise SqlSourceError(str(e)) from e

    connection = engine.connect()
    try:
        with ScratchSchemaManager(connection) as scratch:
            try:
                scratch.execute_sql_files(loaded_files)
            except SqlExecutionError as e:
                raise SqlSourceError(str(e)) from e

            scratch_db_schema = DatabaseSchema.from_connection(connection, scratch.schema_name)
            scratch_schema_name = scratch.schema_name
            scratch.reset_search_path()

        expected_schema = _remap_schema_in_database_schema(
            scratch_db_schema, scratch_schema_name, target_schema
        )
        target_db_schema = DatabaseSchema.from_connection(connection, target_schema)

        differ = SchemaDiffer()
        diff = differ.diff(expected_schema, target_db_schema)

        probe_names = tables_needing_row_probe(diff)
        tables_with_rows = _probe_tables_with_rows(connection, dialect, probe_names)

        builder = ConformPlanBuilder(
            dialect,
            allow_drop_extra_tables=allow_drop_extra_tables,
            allow_drop_extra_columns=allow_drop_extra_columns,
            allow_drop_extra_constraints=allow_drop_extra_constraints,
            allow_shrink_column=allow_shrink_column,
            allow_sqlite_table_rebuild=False,
            report_extra_tables=report_extra_tables,
            allow_not_null_backfill=allow_not_null_backfill,
            backfill_sentinel_timestamps=backfill_sentinel_timestamps,
            tables_with_rows=tables_with_rows,
        )
        plan = builder.build(diff)

        drift_err = finalize_plan_drift(plan, emit_log=False)
        return drift_err or plan

    except ScratchSchemaError as e:
        raise SqlSourceError(str(e)) from e
    finally:
        connection.close()
        engine.dispose()


def converge_from_sql(
    *,
    sql_files: list[Path] | None = None,
    sql_dir: Path | None = None,
    target_url: str,
    target_schema: str = "public",
    allow_drop_extra_tables: bool = False,
    allow_drop_extra_columns: bool = False,
    allow_drop_extra_constraints: bool = True,
    allow_shrink_column: bool = False,
    report_extra_tables: bool = True,
    allow_not_null_backfill: bool = False,
    backfill_sentinel_timestamps: bool = False,
    commit_per_step: bool = False,
    emit_log: bool = True,
    log_file: str | None = None,
    raise_on_error: bool = True,
) -> ConformPlan | ConformError:
    """
    Compare raw SQL DDL files to a PostgreSQL target and apply the diff.

    Same as compare_from_sql() but also applies the resulting plan to bring
    the target database into parity with the SQL files.

    Args:
        sql_files: List of paths to .sql files in explicit order.
        sql_dir: Path to directory containing .sql files, sorted alphanumerically.
        target_url: PostgreSQL connection URL.
        target_schema: Schema to compare against (default "public").
        allow_drop_extra_tables: Include DROP TABLE steps.
        allow_drop_extra_columns: Include DROP COLUMN steps.
        allow_drop_extra_constraints: Include DROP CONSTRAINT/INDEX steps (default True).
        allow_shrink_column: Allow ALTER COLUMN steps that shrink columns.
        report_extra_tables: Report extra tables in the plan.
        allow_not_null_backfill: Use multi-step backfill for NOT NULL columns.
        backfill_sentinel_timestamps: Use sentinel dates for temporal backfill.
        commit_per_step: Commit after each DDL step (default: single transaction).
        emit_log: Emit JSON log lines to stdout (default True).
        log_file: Optional file path to append logs.
        raise_on_error: Raise ConformError on failure (default True).

    Returns:
        ConformPlan that was applied, or ConformError on failure.

    Raises:
        SqlSourceError: If SQL files cannot be loaded or executed.
        UnsupportedDialectError: If target is not PostgreSQL.
        ConformError: If raise_on_error=True and there are blocking errors.

    Traceability: BR-SQL-002, BR-SQL-003, BR-SQL-009, BR-SQL-010, BR-SQL-011.
    """
    if (sql_files is None) == (sql_dir is None):
        raise ValueError("Provide exactly one of sql_files or sql_dir, not both or neither.")

    engine = create_engine(target_url)
    _validate_postgresql(engine)
    dialect = PostgreSQLDialect()

    try:
        loaded_files = load_sql_dir(sql_dir) if sql_dir else load_sql_files(sql_files)  # type: ignore[arg-type]
    except SqlFileNotFoundError as e:
        raise SqlSourceError(str(e)) from e

    connection = engine.connect()
    try:
        with ScratchSchemaManager(connection) as scratch:
            try:
                scratch.execute_sql_files(loaded_files)
            except SqlExecutionError as e:
                raise SqlSourceError(str(e)) from e

            scratch_db_schema = DatabaseSchema.from_connection(connection, scratch.schema_name)
            scratch_schema_name = scratch.schema_name
            scratch.reset_search_path()

        expected_schema = _remap_schema_in_database_schema(
            scratch_db_schema, scratch_schema_name, target_schema
        )
        target_db_schema = DatabaseSchema.from_connection(connection, target_schema)

        differ = SchemaDiffer()
        diff = differ.diff(expected_schema, target_db_schema)

        probe_names = tables_needing_row_probe(diff)
        tables_with_rows = _probe_tables_with_rows(connection, dialect, probe_names)

        builder = ConformPlanBuilder(
            dialect,
            allow_drop_extra_tables=allow_drop_extra_tables,
            allow_drop_extra_columns=allow_drop_extra_columns,
            allow_drop_extra_constraints=allow_drop_extra_constraints,
            allow_shrink_column=allow_shrink_column,
            allow_sqlite_table_rebuild=False,
            report_extra_tables=report_extra_tables,
            allow_not_null_backfill=allow_not_null_backfill,
            backfill_sentinel_timestamps=backfill_sentinel_timestamps,
            tables_with_rows=tables_with_rows,
        )
        plan = builder.build(diff)

        drift_err = finalize_plan_drift(
            plan,
            emit_log=emit_log,
            log_file=log_file,
        )
        if drift_err is not None:
            if raise_on_error:
                raise drift_err
            return drift_err

        if not commit_per_step and not connection.in_transaction():
            connection.commit()

        apply_err = _apply_plan(
            connection,
            plan,
            dialect,
            commit_per_step=commit_per_step,
            emit_log=emit_log,
            log_file=log_file,
        )
        if apply_err is not None:
            apply_err.plan = plan
            if raise_on_error:
                raise apply_err
            return apply_err

        connection.commit()
        return plan

    except ScratchSchemaError as e:
        raise SqlSourceError(str(e)) from e
    finally:
        connection.close()
        engine.dispose()
