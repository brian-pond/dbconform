"""
DbConform facade: compare code models to a live database and produce or apply a conform plan.

Accepts connection or credentials and target_schema; exposes compare(models) and apply_changes(models).
See docs/requirements/01-functional.md (Model discovery, Database connection,
Target schema, Conform flow) and docs/technical/02-architecture.md.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from dbconform.adapters import ModelSchema
from dbconform.compare import DatabaseSchema, SchemaDiffer
from dbconform.errors import ConformError
from dbconform.plan import ConformPlan, ConformPlanBuilder
from dbconform.plan.apply import (
    apply_plan,
    apply_plan_async,
    probe_tables_with_rows,
    probe_tables_with_rows_async,
)
from dbconform.plan.not_null_backfill import tables_needing_row_probe
from dbconform.plan.skipped_policy import finalize_plan_drift
from dbconform.sql_dialect import Dialect, dialect_for_engine_name


def _ensure_sqlite_memory_shared(url: str) -> str:
    """
    For SQLite :memory: URLs, add cache=shared so multiple connections share one DB.

    When using credentials with sqlite:///:memory: or sqlite+aiosqlite:///:memory:,
    each engine would otherwise create a fresh empty DB. Shared cache allows
    compare/apply_changes to use the same logical database across calls.
    """
    if ":memory:" not in url or "cache=shared" in url.lower():
        return url
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}cache=shared"


class DbConform:
    """
    Entry point for comparing code models to a database and building or applying a conform plan.

    Pass either an existing connection (caller manages lifecycle) or
    credentials (dbconform opens, runs, closes). target_schema is required
    for PostgreSQL; omit or None for SQLite.
    """

    def __init__(
        self,
        *,
        connection: Connection | None = None,
        credentials: dict[str, Any] | None = None,
        target_schema: str | None = None,
    ) -> None:
        if connection is not None and credentials is not None:
            raise ValueError("Provide connection or credentials, not both.")
        if connection is None and credentials is None:
            raise ValueError("Provide connection or credentials.")
        self._connection = connection
        self._credentials = credentials
        self._target_schema = target_schema
        self._engine: Engine | None = None
        self._own_connection = connection is None

    def _get_connection(self) -> Connection:
        if self._connection is not None:
            return self._connection
        url = self._credentials.get("url")
        if not url:
            raise ValueError("credentials must include 'url'.")
        url = _ensure_sqlite_memory_shared(url)
        self._engine = create_engine(url)
        return self._engine.connect()

    def _get_dialect(self, connection: Connection) -> Dialect:
        """Return the dbconform Dialect matching the connection's backend."""
        return dialect_for_engine_name(connection.engine.dialect.name)

    def _compare_with_connection(
        self,
        connection: Connection,
        models: type | Sequence[type],
        *,
        allow_drop_extra_tables: bool = False,
        allow_drop_extra_columns: bool = False,
        allow_drop_extra_constraints: bool = True,
        allow_shrink_column: bool = False,
        allow_sqlite_table_rebuild: bool = True,
        report_extra_tables: bool = True,
        allow_not_null_backfill: bool = False,
        backfill_sentinel_timestamps: bool = False,
    ) -> ConformPlan | ConformError:
        """
        Compare models to the database using an open connection; does not close it.

        Returns ConformPlan or ConformError. Used by compare() and apply_changes().
        """
        try:
            dialect = self._get_dialect(connection)
            model_schema = ModelSchema.from_models(
                models,
                target_schema=self._target_schema,
                model_type_dialect=connection.dialect,
                schema_normalizer=dialect,
            )
            db_schema = DatabaseSchema.from_connection(connection, self._target_schema)
            differ = SchemaDiffer()
            diff = differ.diff(model_schema, db_schema)
            probe_names = tables_needing_row_probe(diff)
            tables_with_rows = probe_tables_with_rows(connection, dialect, probe_names)
            builder = ConformPlanBuilder(
                dialect,
                allow_drop_extra_tables=allow_drop_extra_tables,
                allow_drop_extra_columns=allow_drop_extra_columns,
                allow_drop_extra_constraints=allow_drop_extra_constraints,
                allow_shrink_column=allow_shrink_column,
                allow_sqlite_table_rebuild=allow_sqlite_table_rebuild,
                report_extra_tables=report_extra_tables,
                allow_not_null_backfill=allow_not_null_backfill,
                backfill_sentinel_timestamps=backfill_sentinel_timestamps,
                tables_with_rows=tables_with_rows,
            )
            return builder.build(diff)
        except Exception as e:
            e.add_note("During compare (model-side internal schema vs database-side internal schema).")
            return ConformError(
                target_objects=[("compare", "schema")],
                messages=[str(e)],
            )

    def compare(
        self,
        models: type | Sequence[type],
        *,
        allow_drop_extra_tables: bool = False,
        allow_drop_extra_columns: bool = False,
        allow_drop_extra_constraints: bool = True,
        allow_shrink_column: bool = False,
        allow_sqlite_table_rebuild: bool = True,
        report_extra_tables: bool = True,
        allow_not_null_backfill: bool = False,
        backfill_sentinel_timestamps: bool = False,
    ) -> ConformPlan | ConformError:
        """
        Compare models to the database and return a conform plan (no apply).

        models: single model class or sequence of model classes (SQLAlchemy/SQLModel).
        Returns ConformPlan with ordered steps and optional extra_tables; or ConformError on failure.
        """
        conn = None
        try:
            conn = self._get_connection()
            plan_or_error = self._compare_with_connection(
                conn,
                models,
                allow_drop_extra_tables=allow_drop_extra_tables,
                allow_drop_extra_columns=allow_drop_extra_columns,
                allow_drop_extra_constraints=allow_drop_extra_constraints,
                allow_shrink_column=allow_shrink_column,
                allow_sqlite_table_rebuild=allow_sqlite_table_rebuild,
                report_extra_tables=report_extra_tables,
                allow_not_null_backfill=allow_not_null_backfill,
                backfill_sentinel_timestamps=backfill_sentinel_timestamps,
            )
            if isinstance(plan_or_error, ConformError):
                return plan_or_error
            drift_err = finalize_plan_drift(plan_or_error, emit_log=False)
            return drift_err or plan_or_error
        finally:
            if self._own_connection and conn is not None:
                conn.close()
                if self._engine is not None:
                    self._engine.dispose()

    def apply_changes(
        self,
        models: type | Sequence[type],
        *,
        allow_drop_extra_tables: bool = False,
        allow_drop_extra_columns: bool = False,
        allow_drop_extra_constraints: bool = True,
        allow_shrink_column: bool = False,
        allow_sqlite_table_rebuild: bool = True,
        report_extra_tables: bool = True,
        allow_not_null_backfill: bool = False,
        backfill_sentinel_timestamps: bool = False,
        commit_per_step: bool = False,
        emit_log: bool = True,
        log_file: str | None = None,
        raise_on_error: bool = True,
    ) -> ConformPlan | ConformError:
        """
        Compare models to the database and apply the resulting plan (run DDL and data ops).

        Same comparison options as compare(). On success, returns the ConformPlan that was
        applied. On failure (error-severity drift or apply errors), raises ConformError by
        default. Set raise_on_error=False to return ConformError instead of raising for
        advanced inspection scenarios.

        By default apply uses a single transaction (all-or-nothing rollback on failure);
        set commit_per_step=True to commit after each step (01-functional: Transaction behavior).
        Applied steps are logged as JSON lines to stdout when emit_log is True (default).
        Set emit_log=False to suppress stdout. Pass log_file to also append to a file.
        No secrets are written to logs.

        See docs/technical/design-decisions.md (DD-001) for error-handling rationale.
        """
        conn = None
        try:
            conn = self._get_connection()
            plan_or_error = self._compare_with_connection(
                conn,
                models,
                allow_drop_extra_tables=allow_drop_extra_tables,
                allow_drop_extra_columns=allow_drop_extra_columns,
                allow_drop_extra_constraints=allow_drop_extra_constraints,
                allow_shrink_column=allow_shrink_column,
                allow_sqlite_table_rebuild=allow_sqlite_table_rebuild,
                report_extra_tables=report_extra_tables,
                allow_not_null_backfill=allow_not_null_backfill,
                backfill_sentinel_timestamps=backfill_sentinel_timestamps,
            )
            if isinstance(plan_or_error, ConformError):
                if raise_on_error:
                    raise plan_or_error
                return plan_or_error
            drift_err = finalize_plan_drift(
                plan_or_error,
                emit_log=emit_log,
                log_file=log_file,
            )
            if drift_err is not None:
                if raise_on_error:
                    raise drift_err
                return drift_err
            plan: ConformPlan = plan_or_error
            if not commit_per_step and not conn.in_transaction():
                conn.commit()
            apply_err = apply_plan(
                conn,
                plan,
                self._get_dialect(conn),
                commit_per_step=commit_per_step,
                emit_log=emit_log,
                log_file=log_file,
            )
            if apply_err is not None:
                if raise_on_error:
                    raise apply_err
                return apply_err
            if commit_per_step or self._own_connection or conn.in_transaction():
                conn.commit()
            return plan
        except ConformError:
            # Raised deliberately above and already carrying target_objects and plan;
            # the generic handler below would replace both with ("connection", "conform").
            raise
        except Exception as e:
            e.add_note("During connection or apply/conform.")
            err = ConformError(
                target_objects=[("connection", "conform")],
                messages=[str(e)],
            )
            if raise_on_error:
                raise err from e
            return err
        finally:
            if self._own_connection and conn is not None:
                conn.close()
                if self._engine is not None:
                    self._engine.dispose()


class AsyncDbConform:
    """
    Async entry point for comparing code models to a database and building or applying a conform plan.

    Pass either an existing async connection (caller manages lifecycle) or
    credentials with an async URL (sqlite+aiosqlite://..., postgresql+asyncpg://...).
    target_schema is required for PostgreSQL; omit or None for SQLite.
    """

    def __init__(
        self,
        *,
        async_connection: AsyncConnection | None = None,
        credentials: dict[str, Any] | None = None,
        target_schema: str | None = None,
    ) -> None:
        if async_connection is not None and credentials is not None:
            raise ValueError("Provide async_connection or credentials, not both.")
        if async_connection is None and credentials is None:
            raise ValueError("Provide async_connection or credentials.")
        self._async_connection = async_connection
        self._credentials = credentials
        self._target_schema = target_schema
        self._engine: AsyncEngine | None = None
        self._own_connection = async_connection is None

    def _get_dialect(self, connection: AsyncConnection) -> Dialect:
        """Return the dbconform Dialect matching the async connection's backend."""
        return dialect_for_engine_name(connection.engine.dialect.name)

    async def _compare_with_connection(
        self,
        connection: AsyncConnection,
        models: type | Sequence[type],
        *,
        allow_drop_extra_tables: bool = False,
        allow_drop_extra_columns: bool = False,
        allow_drop_extra_constraints: bool = True,
        allow_shrink_column: bool = False,
        allow_sqlite_table_rebuild: bool = True,
        report_extra_tables: bool = True,
        allow_not_null_backfill: bool = False,
        backfill_sentinel_timestamps: bool = False,
    ) -> ConformPlan | ConformError:
        """
        Compare models to the database using an open async connection; does not close it.

        Returns ConformPlan or ConformError. Used by compare() and apply_changes().
        """
        try:
            dialect = self._get_dialect(connection)
            model_schema = ModelSchema.from_models(
                models,
                target_schema=self._target_schema,
                model_type_dialect=connection.dialect,
                schema_normalizer=dialect,
            )
            db_schema = await DatabaseSchema.from_connection_async(connection, self._target_schema)
            differ = SchemaDiffer()
            diff = differ.diff(model_schema, db_schema)
            probe_names = tables_needing_row_probe(diff)
            tables_with_rows = await probe_tables_with_rows_async(connection, dialect, probe_names)
            builder = ConformPlanBuilder(
                dialect,
                allow_drop_extra_tables=allow_drop_extra_tables,
                allow_drop_extra_columns=allow_drop_extra_columns,
                allow_drop_extra_constraints=allow_drop_extra_constraints,
                allow_shrink_column=allow_shrink_column,
                allow_sqlite_table_rebuild=allow_sqlite_table_rebuild,
                report_extra_tables=report_extra_tables,
                allow_not_null_backfill=allow_not_null_backfill,
                backfill_sentinel_timestamps=backfill_sentinel_timestamps,
                tables_with_rows=tables_with_rows,
            )
            return builder.build(diff)
        except Exception as e:
            e.add_note("During compare (model-side internal schema vs database-side internal schema).")
            return ConformError(
                target_objects=[("compare", "schema")],
                messages=[str(e)],
            )

    async def compare(
        self,
        models: type | Sequence[type],
        *,
        allow_drop_extra_tables: bool = False,
        allow_drop_extra_columns: bool = False,
        allow_drop_extra_constraints: bool = True,
        allow_shrink_column: bool = False,
        allow_sqlite_table_rebuild: bool = True,
        report_extra_tables: bool = True,
        allow_not_null_backfill: bool = False,
        backfill_sentinel_timestamps: bool = False,
    ) -> ConformPlan | ConformError:
        """
        Compare models to the database and return a conform plan (no apply).

        models: single model class or sequence of model classes (SQLAlchemy/SQLModel).
        Returns ConformPlan with ordered steps and optional extra_tables; or ConformError on failure.
        """
        if self._async_connection is not None:
            plan_or_error = await self._compare_with_connection(
                self._async_connection,
                models,
                allow_drop_extra_tables=allow_drop_extra_tables,
                allow_drop_extra_columns=allow_drop_extra_columns,
                allow_drop_extra_constraints=allow_drop_extra_constraints,
                allow_shrink_column=allow_shrink_column,
                allow_sqlite_table_rebuild=allow_sqlite_table_rebuild,
                report_extra_tables=report_extra_tables,
                allow_not_null_backfill=allow_not_null_backfill,
                backfill_sentinel_timestamps=backfill_sentinel_timestamps,
            )
            if isinstance(plan_or_error, ConformError):
                return plan_or_error
            drift_err = finalize_plan_drift(plan_or_error, emit_log=False)
            return drift_err or plan_or_error

        url = self._credentials.get("url")
        if not url:
            raise ValueError("credentials must include 'url'.")
        url = _ensure_sqlite_memory_shared(url)
        self._engine = create_async_engine(url)
        try:
            async with self._engine.connect() as conn:
                plan_or_error = await self._compare_with_connection(
                    conn,
                    models,
                    allow_drop_extra_tables=allow_drop_extra_tables,
                    allow_drop_extra_columns=allow_drop_extra_columns,
                    allow_drop_extra_constraints=allow_drop_extra_constraints,
                    allow_shrink_column=allow_shrink_column,
                    allow_sqlite_table_rebuild=allow_sqlite_table_rebuild,
                    report_extra_tables=report_extra_tables,
                    allow_not_null_backfill=allow_not_null_backfill,
                    backfill_sentinel_timestamps=backfill_sentinel_timestamps,
                )
                if isinstance(plan_or_error, ConformError):
                    return plan_or_error
                drift_err = finalize_plan_drift(plan_or_error, emit_log=False)
                return drift_err or plan_or_error
        finally:
            await self._engine.dispose()

    async def apply_changes(
        self,
        models: type | Sequence[type],
        *,
        allow_drop_extra_tables: bool = False,
        allow_drop_extra_columns: bool = False,
        allow_drop_extra_constraints: bool = True,
        allow_shrink_column: bool = False,
        allow_sqlite_table_rebuild: bool = True,
        report_extra_tables: bool = True,
        allow_not_null_backfill: bool = False,
        backfill_sentinel_timestamps: bool = False,
        commit_per_step: bool = False,
        emit_log: bool = True,
        log_file: str | None = None,
        raise_on_error: bool = True,
    ) -> ConformPlan | ConformError:
        """
        Compare models to the database and apply the resulting plan (run DDL and data ops).

        Same comparison options as compare(). On success, returns the ConformPlan that was
        applied. On failure (error-severity drift or apply errors), raises ConformError by
        default. Set raise_on_error=False to return ConformError instead of raising for
        advanced inspection scenarios.

        Set emit_log=False to suppress apply-step logs to stdout.

        See docs/technical/design-decisions.md (DD-001) for error-handling rationale.
        """
        if self._async_connection is not None:
            conn = self._async_connection
            plan_or_error = await self._compare_with_connection(
                conn,
                models,
                allow_drop_extra_tables=allow_drop_extra_tables,
                allow_drop_extra_columns=allow_drop_extra_columns,
                allow_drop_extra_constraints=allow_drop_extra_constraints,
                allow_shrink_column=allow_shrink_column,
                allow_sqlite_table_rebuild=allow_sqlite_table_rebuild,
                report_extra_tables=report_extra_tables,
                allow_not_null_backfill=allow_not_null_backfill,
                backfill_sentinel_timestamps=backfill_sentinel_timestamps,
            )
            if isinstance(plan_or_error, ConformError):
                if raise_on_error:
                    raise plan_or_error
                return plan_or_error
            drift_err = finalize_plan_drift(
                plan_or_error,
                emit_log=emit_log,
                log_file=log_file,
            )
            if drift_err is not None:
                if raise_on_error:
                    raise drift_err
                return drift_err
            plan = plan_or_error
            if not commit_per_step and not conn.in_transaction():
                await conn.commit()
            apply_err = await apply_plan_async(
                conn,
                plan,
                self._get_dialect(conn),
                commit_per_step=commit_per_step,
                emit_log=emit_log,
                log_file=log_file,
            )
            if apply_err is not None:
                if raise_on_error:
                    raise apply_err
                return apply_err
            if commit_per_step or self._own_connection or conn.in_transaction():
                await conn.commit()
            return plan

        url = self._credentials.get("url")
        if not url:
            raise ValueError("credentials must include 'url'.")
        url = _ensure_sqlite_memory_shared(url)
        self._engine = create_async_engine(url)
        try:
            async with self._engine.connect() as conn:
                plan_or_error = await self._compare_with_connection(
                    conn,
                    models,
                    allow_drop_extra_tables=allow_drop_extra_tables,
                    allow_drop_extra_columns=allow_drop_extra_columns,
                    allow_drop_extra_constraints=allow_drop_extra_constraints,
                    allow_shrink_column=allow_shrink_column,
                    allow_sqlite_table_rebuild=allow_sqlite_table_rebuild,
                    report_extra_tables=report_extra_tables,
                    allow_not_null_backfill=allow_not_null_backfill,
                    backfill_sentinel_timestamps=backfill_sentinel_timestamps,
                )
                if isinstance(plan_or_error, ConformError):
                    if raise_on_error:
                        raise plan_or_error
                    return plan_or_error
                drift_err = finalize_plan_drift(
                    plan_or_error,
                    emit_log=emit_log,
                    log_file=log_file,
                )
                if drift_err is not None:
                    if raise_on_error:
                        raise drift_err
                    return drift_err
                plan = plan_or_error
                if not commit_per_step and not conn.in_transaction():
                    await conn.commit()
                apply_err = await apply_plan_async(
                    conn,
                    plan,
                    self._get_dialect(conn),
                    commit_per_step=commit_per_step,
                    emit_log=emit_log,
                    log_file=log_file,
                )
                if apply_err is not None:
                    if raise_on_error:
                        raise apply_err
                    return apply_err
                if commit_per_step or self._own_connection or conn.in_transaction():
                    await conn.commit()
                return plan
        except ConformError:
            # See DbConform.apply_changes: preserve the specific error, do not re-wrap.
            raise
        except Exception as e:
            e.add_note("During connection or apply/conform.")
            err = ConformError(
                target_objects=[("connection", "conform")],
                messages=[str(e)],
            )
            if raise_on_error:
                raise err from e
            return err
        finally:
            await self._engine.dispose()
