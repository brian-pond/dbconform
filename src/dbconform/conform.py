"""
DbConform facade: compare code models to a live database and produce or apply a conform plan.

Accepts connection or credentials and target_schema; exposes compare(models) and apply_changes(models).
See docs/requirements/01-functional.md (Model discovery, Database connection,
Target schema, Conform flow) and docs/technical/02-architecture.md.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from dbconform.adapters import ModelSchema
from dbconform.compare import DatabaseSchema
from dbconform.errors import ConformError
from dbconform.options import ConformOptions
from dbconform.plan import ConformPlan, build_plan_from_schemas, tables_to_probe
from dbconform.plan.apply import (
    apply_plan,
    apply_plan_async,
    probe_tables_with_rows,
    probe_tables_with_rows_async,
    raise_or_return,
)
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


def _wrap_unexpected(e: Exception, *, raise_on_error: bool) -> ConformError:
    """Convert an unexpected connection/apply exception into a ConformError."""
    e.add_note("During connection or apply/conform.")
    err = ConformError(
        target_objects=[("connection", "conform")],
        messages=[str(e)],
    )
    if raise_on_error:
        raise err from e
    return err


def _compare_failure(e: Exception) -> ConformError:
    """Wrap a compare-stage exception as ConformError (01-functional: Error handling)."""
    e.add_note("During compare (model-side internal schema vs database-side internal schema).")
    return ConformError(
        target_objects=[("compare", "schema")],
        messages=[str(e)],
    )


def _ingest_from_connection(
    connection: Connection | AsyncConnection,
    models: type | Sequence[type],
    target_schema: str | None,
) -> tuple[Dialect, ModelSchema]:
    """
    Build model-side schema from models using the connection's dialect. No I/O.

    Shared by the sync and async facades so type resolution cannot diverge
    (docs/technical/08-follow-up-work.md, FU-005).
    """
    dialect = dialect_for_engine_name(connection.engine.dialect.name)
    model_schema = ModelSchema.from_models(
        models,
        target_schema=target_schema,
        model_type_dialect=connection.dialect,
        schema_normalizer=dialect,
    )
    return dialect, model_schema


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

    def _run_with_connection(
        self,
        body: Callable[[Connection], ConformPlan | ConformError],
    ) -> ConformPlan | ConformError:
        """
        Run body against the caller's connection, or one opened from credentials.

        A dbconform-owned connection (and its engine) is closed on the way out;
        a caller-supplied one is left untouched
        (01-functional: Database connection).
        """
        conn = None
        try:
            conn = self._get_connection()
            return body(conn)
        finally:
            if self._own_connection and conn is not None:
                conn.close()
                if self._engine is not None:
                    self._engine.dispose()

    def _compare_with_connection(
        self,
        connection: Connection,
        models: type | Sequence[type],
        options: ConformOptions,
    ) -> ConformPlan | ConformError:
        """
        Fetch schemas and row-probe results, then build a plan. No plan logic here.

        Plan construction is I/O-free (:func:`build_plan_from_schemas`). This
        method only reflects, probes, and wraps compare-stage failures
        (docs/technical/08-follow-up-work.md, FU-005).
        """
        try:
            dialect, model_schema = _ingest_from_connection(
                connection, models, self._target_schema
            )
            db_schema = DatabaseSchema.from_connection(connection, self._target_schema)
            tables_with_rows = probe_tables_with_rows(
                connection, dialect, tables_to_probe(model_schema, db_schema)
            )
            return build_plan_from_schemas(
                model_schema,
                db_schema,
                dialect,
                options=options,
                tables_with_rows=tables_with_rows,
            )
        except Exception as e:
            return _compare_failure(e)

    def _apply_with_connection(
        self,
        connection: Connection,
        models: type | Sequence[type],
        options: ConformOptions,
        *,
        commit_per_step: bool,
        emit_log: bool,
        log_file: str | None,
        raise_on_error: bool,
    ) -> ConformPlan | ConformError:
        """
        Compare then apply against an open connection; single copy of the apply flow.

        See docs/requirements/01-functional.md (Conform flow, Transaction behavior,
        Error handling).
        """
        plan_or_error = self._compare_with_connection(connection, models, options)
        if isinstance(plan_or_error, ConformError):
            return raise_or_return(plan_or_error, raise_on_error=raise_on_error)
        drift_err = finalize_plan_drift(plan_or_error, emit_log=emit_log, log_file=log_file)
        if drift_err is not None:
            return raise_or_return(drift_err, raise_on_error=raise_on_error)

        plan: ConformPlan = plan_or_error
        if not commit_per_step and not connection.in_transaction():
            connection.commit()
        apply_err = apply_plan(
            connection,
            plan,
            dialect_for_engine_name(connection.engine.dialect.name),
            commit_per_step=commit_per_step,
            emit_log=emit_log,
            log_file=log_file,
        )
        if apply_err is not None:
            return raise_or_return(apply_err, raise_on_error=raise_on_error)
        if commit_per_step or self._own_connection or connection.in_transaction():
            connection.commit()
        return plan

    def compare(
        self,
        models: type | Sequence[type],
        *,
        options: ConformOptions | None = None,
        **flag_overrides: bool,
    ) -> ConformPlan | ConformError:
        """
        Compare models to the database and return a conform plan (no apply).

        models: single model class or sequence of model classes (SQLAlchemy/SQLModel).
        options: a ConformOptions object; individual opt-in flags (e.g.
        allow_drop_extra_tables=True) may be passed as keywords instead of, or in
        addition to, options and take precedence over it.
        Returns ConformPlan with ordered steps and optional extra_tables; or ConformError on failure.
        See docs/requirements/01-functional.md (Opt-in flags).
        """
        resolved = ConformOptions.resolve(options, flag_overrides)

        def body(connection: Connection) -> ConformPlan | ConformError:
            plan_or_error = self._compare_with_connection(connection, models, resolved)
            if isinstance(plan_or_error, ConformError):
                return plan_or_error
            drift_err = finalize_plan_drift(plan_or_error, emit_log=False)
            return drift_err or plan_or_error

        return self._run_with_connection(body)

    def apply_changes(
        self,
        models: type | Sequence[type],
        *,
        options: ConformOptions | None = None,
        commit_per_step: bool = False,
        emit_log: bool = True,
        log_file: str | None = None,
        raise_on_error: bool = True,
        **flag_overrides: bool,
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
        resolved = ConformOptions.resolve(options, flag_overrides)

        def body(connection: Connection) -> ConformPlan | ConformError:
            return self._apply_with_connection(
                connection,
                models,
                resolved,
                commit_per_step=commit_per_step,
                emit_log=emit_log,
                log_file=log_file,
                raise_on_error=raise_on_error,
            )

        try:
            return self._run_with_connection(body)
        except ConformError:
            # Raised deliberately above and already carrying target_objects and plan;
            # the generic handler below would replace both with ("connection", "conform").
            raise
        except Exception as e:
            return _wrap_unexpected(e, raise_on_error=raise_on_error)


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

    async def _run_with_connection(
        self,
        body: Callable[[AsyncConnection], Awaitable[ConformPlan | ConformError]],
    ) -> ConformPlan | ConformError:
        """
        Run body against the caller's connection, or one opened from credentials.

        Both branches call the same body, so error handling cannot differ between
        them (docs/technical/08-follow-up-work.md, FU-002).
        """
        if self._async_connection is not None:
            return await body(self._async_connection)

        url = self._credentials.get("url")
        if not url:
            raise ValueError("credentials must include 'url'.")
        url = _ensure_sqlite_memory_shared(url)
        self._engine = create_async_engine(url)
        try:
            async with self._engine.connect() as conn:
                return await body(conn)
        finally:
            await self._engine.dispose()

    async def _compare_with_connection(
        self,
        connection: AsyncConnection,
        models: type | Sequence[type],
        options: ConformOptions,
    ) -> ConformPlan | ConformError:
        """
        Fetch schemas and row-probe results, then build a plan. No plan logic here.

        Async counterpart of :meth:`DbConform._compare_with_connection`; only the
        I/O calls are awaited (docs/technical/08-follow-up-work.md, FU-005).
        """
        try:
            dialect, model_schema = _ingest_from_connection(
                connection, models, self._target_schema
            )
            db_schema = await DatabaseSchema.from_connection_async(
                connection, self._target_schema
            )
            tables_with_rows = await probe_tables_with_rows_async(
                connection, dialect, tables_to_probe(model_schema, db_schema)
            )
            return build_plan_from_schemas(
                model_schema,
                db_schema,
                dialect,
                options=options,
                tables_with_rows=tables_with_rows,
            )
        except Exception as e:
            return _compare_failure(e)

    async def _apply_with_connection(
        self,
        connection: AsyncConnection,
        models: type | Sequence[type],
        options: ConformOptions,
        *,
        commit_per_step: bool,
        emit_log: bool,
        log_file: str | None,
        raise_on_error: bool,
    ) -> ConformPlan | ConformError:
        """Async variant of :meth:`DbConform._apply_with_connection`, same semantics."""
        plan_or_error = await self._compare_with_connection(connection, models, options)
        if isinstance(plan_or_error, ConformError):
            return raise_or_return(plan_or_error, raise_on_error=raise_on_error)
        drift_err = finalize_plan_drift(plan_or_error, emit_log=emit_log, log_file=log_file)
        if drift_err is not None:
            return raise_or_return(drift_err, raise_on_error=raise_on_error)

        plan: ConformPlan = plan_or_error
        if not commit_per_step and not connection.in_transaction():
            await connection.commit()
        apply_err = await apply_plan_async(
            connection,
            plan,
            dialect_for_engine_name(connection.engine.dialect.name),
            commit_per_step=commit_per_step,
            emit_log=emit_log,
            log_file=log_file,
        )
        if apply_err is not None:
            return raise_or_return(apply_err, raise_on_error=raise_on_error)
        if commit_per_step or self._own_connection or connection.in_transaction():
            await connection.commit()
        return plan

    async def compare(
        self,
        models: type | Sequence[type],
        *,
        options: ConformOptions | None = None,
        **flag_overrides: bool,
    ) -> ConformPlan | ConformError:
        """
        Compare models to the database and return a conform plan (no apply).

        models: single model class or sequence of model classes (SQLAlchemy/SQLModel).
        options: a ConformOptions object; individual opt-in flags may be passed as
        keywords instead of, or in addition to, options and take precedence over it.
        Returns ConformPlan with ordered steps and optional extra_tables; or ConformError on failure.
        """
        resolved = ConformOptions.resolve(options, flag_overrides)

        async def body(connection: AsyncConnection) -> ConformPlan | ConformError:
            plan_or_error = await self._compare_with_connection(connection, models, resolved)
            if isinstance(plan_or_error, ConformError):
                return plan_or_error
            drift_err = finalize_plan_drift(plan_or_error, emit_log=False)
            return drift_err or plan_or_error

        return await self._run_with_connection(body)

    async def apply_changes(
        self,
        models: type | Sequence[type],
        *,
        options: ConformOptions | None = None,
        commit_per_step: bool = False,
        emit_log: bool = True,
        log_file: str | None = None,
        raise_on_error: bool = True,
        **flag_overrides: bool,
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
        resolved = ConformOptions.resolve(options, flag_overrides)

        async def body(connection: AsyncConnection) -> ConformPlan | ConformError:
            return await self._apply_with_connection(
                connection,
                models,
                resolved,
                commit_per_step=commit_per_step,
                emit_log=emit_log,
                log_file=log_file,
                raise_on_error=raise_on_error,
            )

        try:
            return await self._run_with_connection(body)
        except ConformError:
            # See DbConform.apply_changes: preserve the specific error, do not re-wrap.
            raise
        except Exception as e:
            return _wrap_unexpected(e, raise_on_error=raise_on_error)
