"""
SQL-based conform: compare raw PostgreSQL DDL files to a target database.

Provides compare_from_sql() and converge_from_sql() for projects that define
their schema in raw SQL rather than SQLAlchemy/SQLModel.

See docs/requirements/03-raw-sql-expected.md (BR-SQL-001 through BR-SQL-011).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from dbconform.compare import DatabaseSchema, SchemaDiffer
from dbconform.errors import ConformError
from dbconform.internal.objects import EnumDef, FunctionDef, QualifiedName, TableDef
from dbconform.plan import ConformPlan, ConformPlanBuilder
from dbconform.plan.apply import apply_plan, probe_tables_with_rows
from dbconform.plan.not_null_backfill import tables_needing_row_probe
from dbconform.plan.skipped_policy import finalize_plan_drift
from dbconform.plan.steps import ConformStep, CreateEnumStep, CreateFunctionStep
from dbconform.sql_dialect import PostgreSQLDialect
from dbconform.sql_source import ScratchSchemaManager, load_sql_dir, load_sql_files
from dbconform.sql_source.loader import SqlFileNotFoundError
from dbconform.sql_source.scratch_schema import ScratchSchemaError, SqlExecutionError


def _remap_schema_in_database_schema(
    db_schema: DatabaseSchema,
    from_schema: str,
    to_schema: str,
) -> DatabaseSchema:
    """
    Remap all schema references from one schema name to another.

    Used to translate introspected scratch schema objects to appear as if
    they were in the target schema, so the diff and DDL generation work correctly.

    Traceability: BR-SQL-002 (scratch schema approach).
    """
    def remapped(name: QualifiedName) -> QualifiedName:
        return name.with_schema(to_schema) if name.schema == from_schema else name

    enums: dict[QualifiedName, EnumDef] = {}
    for old_name, enum_def in db_schema.enums.items():
        new_name = remapped(old_name)
        enums[new_name] = replace(enum_def, name=new_name)

    functions: dict[QualifiedName, FunctionDef] = {}
    for old_name, func_def in db_schema.functions.items():
        new_name = remapped(old_name)
        definition = (
            func_def.definition
            .replace(f'"{from_schema}"', f'"{to_schema}"')
            .replace(f"{from_schema}.", f"{to_schema}.")
        )
        functions[new_name] = replace(func_def, name=new_name, definition=definition)

    tables: dict[QualifiedName, TableDef] = {}
    for old_name, table_def in db_schema.tables.items():
        new_name = remapped(old_name)
        foreign_keys = tuple(
            replace(fk, ref_table=remapped(fk.ref_table)) for fk in table_def.foreign_keys
        )
        tables[new_name] = replace(table_def, name=new_name, foreign_keys=foreign_keys)

    return DatabaseSchema.from_definitions(tables=tables, enums=enums, functions=functions)


def _build_enum_steps(
    expected_schema: DatabaseSchema,
    target_schema: DatabaseSchema,
    dialect: PostgreSQLDialect,
) -> list[ConformStep]:
    """
    Build CREATE TYPE steps for ENUM types missing in target.

    ENUMs must be created before tables that reference them.

    Traceability: BR-SQL-004 (ENUM types support).
    """
    steps: list[ConformStep] = []
    for enum_name, enum_def in expected_schema.enums.items():
        if enum_name not in target_schema.enums:
            sql = dialect.create_enum_sql(enum_def)
            steps.append(CreateEnumStep(
                description=f"Create enum type {enum_name}",
                sql=sql,
                enum=enum_def,
            ))
    return steps


def _build_function_steps(
    expected_schema: DatabaseSchema,
    target_schema: DatabaseSchema,
) -> list[ConformStep]:
    """
    Build CREATE FUNCTION steps for functions missing in target.

    Functions may reference tables, so they must be created after tables.

    Traceability: BR-SQL-004 (Functions support).
    """
    steps: list[ConformStep] = []
    for func_name, func_def in expected_schema.functions.items():
        if func_name not in target_schema.functions:
            steps.append(CreateFunctionStep(
                description=f"Create function {func_name}",
                sql=func_def.definition,
                function=func_def,
            ))
    return steps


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
        tables_with_rows = probe_tables_with_rows(connection, dialect, probe_names)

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

        enum_steps = _build_enum_steps(expected_schema, target_db_schema, dialect)
        if enum_steps:
            plan.steps[:0] = enum_steps

        func_steps = _build_function_steps(expected_schema, target_db_schema)
        if func_steps:
            plan.steps.extend(func_steps)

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
        tables_with_rows = probe_tables_with_rows(connection, dialect, probe_names)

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

        enum_steps = _build_enum_steps(expected_schema, target_db_schema, dialect)
        if enum_steps:
            plan.steps[:0] = enum_steps

        func_steps = _build_function_steps(expected_schema, target_db_schema)
        if func_steps:
            plan.steps.extend(func_steps)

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

        apply_err = apply_plan(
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
