"""
I/O-free plan building from already-fetched schemas and row-probe results.

Compare orchestration used to live inside both ``DbConform`` and
``AsyncDbConform`` (and again on the raw-SQL path), so the sync/async
distinction was threaded through diff and plan construction. Those steps
do not touch the database. This module is the single copy: facades fetch
schemas, probe rows, then call here.

See docs/technical/08-follow-up-work.md (FU-005) and
docs/technical/02-architecture.md (Shared boundaries).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol

from dbconform.compare.diff import SchemaDiffer
from dbconform.internal.objects import QualifiedName, TableDef
from dbconform.options import ConformOptions
from dbconform.plan.builder import ConformPlanBuilder
from dbconform.plan.not_null_backfill import tables_needing_row_probe
from dbconform.plan.steps import ConformPlan
from dbconform.sql_dialect.base import Dialect


class HasTables(Protocol):
    """ModelSchema or DatabaseSchema: tables keyed by qualified name."""

    @property
    def tables(self) -> Mapping[QualifiedName, TableDef]: ...


def tables_to_probe(
    expected_schema: HasTables,
    actual_schema: HasTables,
) -> list[QualifiedName]:
    """
    Return tables that need a row-existence probe, from already-fetched schemas.

    No I/O. Callers probe these names (``probe_tables_with_rows`` /
    ``probe_tables_with_rows_async``) and pass the result into
    :func:`build_plan_from_schemas`.
    See docs/requirements/01-functional.md (Data operations: NOT NULL backfill).
    """
    diff = SchemaDiffer().diff(expected_schema, actual_schema)
    return tables_needing_row_probe(diff)


def build_plan_from_schemas(
    expected_schema: HasTables,
    actual_schema: HasTables,
    dialect: Dialect,
    *,
    options: ConformOptions | None = None,
    tables_with_rows: frozenset[QualifiedName] | None = None,
) -> ConformPlan:
    """
    Diff already-fetched schemas and build a ConformPlan. No I/O.

    ``expected_schema`` is the desired state (models or remapped SQL scratch);
    ``actual_schema`` is the live database. ``tables_with_rows`` is the result
    of probing :func:`tables_to_probe` (or empty if the caller skipped probing).

    See docs/requirements/01-functional.md (Plan and DDL order, Opt-in flags)
    and docs/technical/08-follow-up-work.md (FU-005).
    """
    diff = SchemaDiffer().diff(expected_schema, actual_schema)
    return ConformPlanBuilder(
        dialect,
        options=options,
        tables_with_rows=tables_with_rows,
    ).build(diff)
