"""
Shared apply pipeline: execute a ConformPlan against a live connection.

Used by both entry paths — ``conform.py`` (models) and ``sql_conform.py`` (raw SQL) —
so transaction handling, step logging, and error mapping behave identically.

See docs/requirements/01-functional.md (Conform flow, Transaction behavior,
Error handling), docs/requirements/02-non-functional.md (Observability), and
docs/technical/03-transactions-and-savepoints.md.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence

from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncConnection

from dbconform.errors import ConformError
from dbconform.internal.objects import QualifiedName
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
from dbconform.sql_dialect import Dialect
from dbconform.sql_dialect.sqlite_rebuild import build_rebuild_statements


def raise_or_return(error: ConformError, *, raise_on_error: bool) -> ConformError:
    """
    Raise the error when raise_on_error, otherwise hand it back to the caller.

    Apply entry points (``apply_changes``, ``converge_from_sql``) raise by default
    — execution semantics — but return for callers that opt into inspection.
    See docs/requirements/01-functional.md (Error handling) and
    docs/technical/design-decisions.md (DD-001).
    """
    if raise_on_error:
        raise error
    return error


def _row_probe_sql(dialect: Dialect, name: QualifiedName) -> str:
    """Return a statement that yields a boolean 'table has at least one row'."""
    return f"SELECT EXISTS (SELECT 1 FROM {dialect.qualified_table(name)} LIMIT 1)"


def probe_tables_with_rows(
    connection: Connection,
    dialect: Dialect,
    table_names: Sequence[QualifiedName],
) -> frozenset[QualifiedName]:
    """
    Return the subset of table_names that contain at least one row.

    Used to decide whether ADD NOT NULL needs a backfill (GitHub #12 Gap 1).
    See docs/requirements/01-functional.md (Data operations: NOT NULL backfill).
    """
    if not table_names:
        return frozenset()
    found: set[QualifiedName] = set()
    for name in table_names:
        result = connection.execute(text(_row_probe_sql(dialect, name)))
        if result.scalar():
            found.add(name)
    return frozenset(found)


async def probe_tables_with_rows_async(
    connection: AsyncConnection,
    dialect: Dialect,
    table_names: Sequence[QualifiedName],
) -> frozenset[QualifiedName]:
    """Async variant of :func:`probe_tables_with_rows`."""
    if not table_names:
        return frozenset()
    found: set[QualifiedName] = set()
    for name in table_names:
        result = await connection.execute(text(_row_probe_sql(dialect, name)))
        if result.scalar():
            found.add(name)
    return frozenset(found)


def emit_apply_log(
    step_index: int,
    description: str,
    *,
    emit_log: bool = True,
    log_file: str | None = None,
) -> None:
    """
    Emit a structured (JSON) log line for an applied step.

    No secrets or connection data are included. When emit_log is True, writes to
    stdout; when log_file is given, also appends there.
    See docs/requirements/02-non-functional.md (Observability).
    """
    record = {"event": "apply_step", "step_index": step_index, "description": description}
    line = json.dumps(record) + "\n"
    if emit_log:
        sys.stdout.write(line)
        sys.stdout.flush()
    if log_file:
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(line)


def step_target_for_error(step: ConformStep, index: int) -> tuple[str, str]:
    """
    Return (object_type, identifier) describing which object a failed step touched.

    Feeds ConformError.target_objects. See docs/requirements/01-functional.md
    (Error handling).
    """
    match step:
        case DropTableStep() | RebuildTableStep():
            return ("table", str(step.table_name))
        case CreateTableStep() | AlterTableStep() | CreateIndexStep():
            if hasattr(step, "table_name") and step.table_name:
                return ("table", str(step.table_name))
            if getattr(step, "table", None):
                return ("table", str(step.table.name))
    return ("step", f"step_{index}")


def executable_steps(plan: ConformPlan) -> list[ConformStep]:
    """
    Return plan steps that execute SQL (report-only steps carry no SQL).

    RebuildTableStep has sql=None; its statements are generated at apply time.
    """
    return [
        s for s in plan.steps
        if isinstance(s, RebuildTableStep) or (s.sql and s.sql.strip())
    ]


def step_statements(step: ConformStep, dialect: Dialect) -> list[str]:
    """
    Return the SQL statements to execute for one step, in order.

    - RebuildTableStep: dialect-specific rebuild sequence (SQLite).
    - CreateFunctionStep: the body is executed whole; function bodies contain
      semicolons and must not be split (BR-SQL-004).
    - Other steps: ``step.sql`` split on ``;`` so multi-statement ALTERs work.
    """
    match step:
        case RebuildTableStep():
            return list(
                build_rebuild_statements(
                    dialect, step.table_name, step.target_table, step.old_table
                )
            )
        case CreateFunctionStep():
            assert step.sql
            return [step.sql]
        case _:
            assert step.sql
            return [p.strip() for p in step.sql.split(";") if p.strip()]


def apply_plan(
    connection: Connection,
    plan: ConformPlan,
    dialect: Dialect,
    *,
    commit_per_step: bool = False,
    emit_log: bool = True,
    log_file: str | None = None,
) -> ConformError | None:
    """
    Execute all DDL and data-operation steps in the plan.

    Skipped steps are reported earlier by ``finalize_plan_drift``; drift remains
    for those. When the connection is already in a transaction, a savepoint is
    used; otherwise ``connection.begin()``. With commit_per_step=False (default)
    all steps run in one transaction and are rolled back on failure
    (01-functional: Transaction behavior;
    docs/technical/03-transactions-and-savepoints.md).

    Returns None on success, or a ConformError whose target_objects identify the
    step that failed and whose ``plan`` is the plan being applied
    (01-functional: Error handling).
    """
    steps = executable_steps(plan)
    if not steps:
        return None

    def run_step(index: int, step: ConformStep) -> ConformError | None:
        try:
            for stmt in step_statements(step, dialect):
                connection.execute(text(stmt))
            emit_apply_log(index, step.description, emit_log=emit_log, log_file=log_file)
            if commit_per_step:
                connection.commit()
            return None
        except Exception as e:
            e.add_note(f"Step {index}: {step.description}")
            return ConformError(
                target_objects=[step_target_for_error(step, index)],
                messages=[str(e)],
                plan=plan,
            )

    def run_all() -> ConformError | None:
        for index, step in enumerate(steps):
            err = run_step(index, step)
            if err is not None:
                return err
        return None

    if commit_per_step:
        return run_all()

    # A failing step returns rather than raises, so the rollback must be explicit:
    # letting the transaction context exit normally would commit the partial work.
    trans = connection.begin_nested() if connection.in_transaction() else connection.begin()
    try:
        err = run_all()
    except Exception:
        trans.rollback()
        raise
    if err is not None:
        trans.rollback()
        return err
    trans.commit()
    return None


async def apply_plan_async(
    connection: AsyncConnection,
    plan: ConformPlan,
    dialect: Dialect,
    *,
    commit_per_step: bool = False,
    emit_log: bool = True,
    log_file: str | None = None,
) -> ConformError | None:
    """Async variant of :func:`apply_plan`, with identical semantics."""
    steps = executable_steps(plan)
    if not steps:
        return None

    async def run_step(index: int, step: ConformStep) -> ConformError | None:
        try:
            for stmt in step_statements(step, dialect):
                await connection.execute(text(stmt))
            emit_apply_log(index, step.description, emit_log=emit_log, log_file=log_file)
            if commit_per_step:
                await connection.commit()
            return None
        except Exception as e:
            e.add_note(f"Step {index}: {step.description}")
            return ConformError(
                target_objects=[step_target_for_error(step, index)],
                messages=[str(e)],
                plan=plan,
            )

    async def run_all() -> ConformError | None:
        for index, step in enumerate(steps):
            err = await run_step(index, step)
            if err is not None:
                return err
        return None

    if commit_per_step:
        return await run_all()

    # See apply_plan: the rollback on a returned error must be explicit.
    trans = (
        await connection.begin_nested()
        if connection.in_transaction()
        else await connection.begin()
    )
    try:
        err = await run_all()
    except Exception:
        await trans.rollback()
        raise
    if err is not None:
        await trans.rollback()
        return err
    await trans.commit()
    return None
