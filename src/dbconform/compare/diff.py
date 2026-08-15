"""
Compare model-side internal schema to database-side internal schema and produce a structured diff.

Uses the same added/removed/modified pattern as migra/results (db-to-db);
here "from" is DB and "target" is model so we drive toward the model.
See docs/technical/02-architecture.md and docs/requirements/01-functional.md
(Plan and DDL order).
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable, Hashable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, TypeVar

from dbconform.internal.objects import (
    CheckDef,
    ColumnDef,
    ForeignKeyDef,
    IndexDef,
    QualifiedName,
    TableDef,
    UniqueDef,
)

K = TypeVar("K")
V = TypeVar("V")
T = TypeVar("T")


def differences(
    a: Mapping[K, V],
    b: Mapping[K, V],
) -> tuple[OrderedDict[K, V], OrderedDict[K, V], OrderedDict[K, V], OrderedDict[K, V]]:
    """
    Compare two keyed structures; return added, removed, modified, unmodified.

    "Added" = in b not in a; "removed" = in a not in b;
    "modified" = in both but a[k] != b[k]; "unmodified" = in both and equal.
    Keys are sorted for deterministic ordering.
    """
    a_keys = set(a.keys())
    b_keys = set(b.keys())
    keys_added = b_keys - a_keys
    keys_removed = a_keys - b_keys
    keys_common = a_keys & b_keys

    def sort_key(k: K) -> tuple[str, str]:
        if isinstance(k, QualifiedName):
            return (k.schema or "", k.name)
        return (str(k), "")

    added = OrderedDict((k, b[k]) for k in sorted(keys_added, key=sort_key))
    removed = OrderedDict((k, a[k]) for k in sorted(keys_removed, key=sort_key))
    modified = OrderedDict((k, b[k]) for k in sorted(keys_common, key=sort_key) if a[k] != b[k])
    unmodified = OrderedDict((k, b[k]) for k in sorted(keys_common, key=sort_key) if a[k] == b[k])
    return added, removed, modified, unmodified


def _column_key(column: ColumnDef) -> str:
    """Identity of a column for diffing: its name (renames read as add + remove)."""
    return column.name


def _unique_key(unique: UniqueDef) -> tuple[str | None, tuple[str, ...]]:
    """Identity of a UNIQUE constraint: name plus covered columns."""
    return (unique.name, unique.column_names)


def _foreign_key_key(fk: ForeignKeyDef) -> tuple[tuple[str, ...], str, tuple[str, ...]]:
    """
    Identity of a foreign key: its columns and what they reference.

    The constraint name is excluded so an auto-named DB constraint matches the
    equivalent model-side one.
    """
    return (fk.column_names, str(fk.ref_table), fk.ref_column_names)


def _check_key(check: CheckDef) -> tuple[str | None, str]:
    """Identity of a CHECK constraint: name plus normalized expression."""
    return (check.name, check.expression)


def _index_key(index: IndexDef) -> str:
    """Identity of an index: its name (indexes are addressed by name in DDL)."""
    return index.name


def _build_dict_by_key(
    items: Sequence[T],
    key_fn: Callable[[T], Hashable],
) -> dict[Hashable, T]:
    """Index a sequence of definitions by the given identity function."""
    return {key_fn(x): x for x in items}


def _diff_by_key(
    old_items: Sequence[T],
    new_items: Sequence[T],
    key_fn: Callable[[T], Hashable],
) -> tuple[list[T], list[T], list[tuple[T, T]]]:
    """
    Diff two sequences of definitions by identity, returning (added, removed, modified).

    "Added" = only in new_items; "removed" = only in old_items; "modified" = same
    key in both but unequal values, paired as (old, new). Shared by the column,
    unique, foreign-key, check, and index diffs so they stay consistent.
    See docs/requirements/01-functional.md (Plan and DDL order).
    """
    old_by_key = _build_dict_by_key(old_items, key_fn)
    new_by_key = _build_dict_by_key(new_items, key_fn)
    added = [new_by_key[k] for k in new_by_key if k not in old_by_key]
    removed = [old_by_key[k] for k in old_by_key if k not in new_by_key]
    modified = [
        (old_by_key[k], new_by_key[k])
        for k in old_by_key
        if k in new_by_key and old_by_key[k] != new_by_key[k]
    ]
    return added, removed, modified


@dataclass(slots=True)
class TableDiff:
    """
    Per-table diff: what to add, remove, or alter.

    old_table: current DB state; new_table: desired model state.
    """

    old_table: TableDef
    new_table: TableDef
    added_columns: tuple[ColumnDef, ...] = ()
    removed_columns: tuple[ColumnDef, ...] = ()
    modified_columns: tuple[tuple[ColumnDef, ColumnDef], ...] = ()
    added_unique: tuple[UniqueDef, ...] = ()
    removed_unique: tuple[UniqueDef, ...] = ()
    modified_unique: tuple[tuple[UniqueDef, UniqueDef], ...] = ()
    added_foreign_keys: tuple[ForeignKeyDef, ...] = ()
    removed_foreign_keys: tuple[ForeignKeyDef, ...] = ()
    modified_foreign_keys: tuple[tuple[ForeignKeyDef, ForeignKeyDef], ...] = ()
    added_checks: tuple[CheckDef, ...] = ()
    removed_checks: tuple[CheckDef, ...] = ()
    modified_checks: tuple[tuple[CheckDef, CheckDef], ...] = ()
    added_indexes: tuple[IndexDef, ...] = ()
    removed_indexes: tuple[IndexDef, ...] = ()
    modified_indexes: tuple[tuple[IndexDef, IndexDef], ...] = ()


@dataclass(slots=True)
class DiffResult:
    """
    Result of comparing model-side internal schema (target) to database-side internal schema (current).

    - added_tables: in model, not in DB -> emit CREATE.
    - removed_tables: in DB, not in model -> do not DROP unless opt-in; report as "extra".
    - modified_tables: in both but different -> emit ALTER per TableDiff.
    """

    added_tables: OrderedDict[QualifiedName, TableDef] = field(default_factory=OrderedDict)
    removed_tables: OrderedDict[QualifiedName, TableDef] = field(default_factory=OrderedDict)
    modified_tables: OrderedDict[QualifiedName, TableDiff] = field(default_factory=OrderedDict)


def _build_table_diff(old_table: TableDef, new_table: TableDef) -> TableDiff:
    """
    Build a TableDiff between old (DB) and new (model) table.

    Columns, uniques, foreign keys, checks, and indexes are all diffed by their
    identity function via :func:`_diff_by_key`.
    See docs/requirements/01-functional.md (Schema parity scope).
    """
    added_cols, removed_cols, modified_cols = _diff_by_key(
        old_table.columns, new_table.columns, _column_key
    )
    added_uniques, removed_uniques, modified_uniques = _diff_by_key(
        old_table.unique_constraints, new_table.unique_constraints, _unique_key
    )
    added_fks, removed_fks, modified_fks = _diff_by_key(
        old_table.foreign_keys, new_table.foreign_keys, _foreign_key_key
    )
    added_checks, removed_checks, modified_checks = _diff_by_key(
        old_table.check_constraints, new_table.check_constraints, _check_key
    )
    added_indexes, removed_indexes, modified_indexes = _diff_by_key(
        old_table.indexes, new_table.indexes, _index_key
    )
    return TableDiff(
        old_table=old_table,
        new_table=new_table,
        added_columns=tuple(added_cols),
        removed_columns=tuple(removed_cols),
        modified_columns=tuple(modified_cols),
        added_unique=tuple(added_uniques),
        removed_unique=tuple(removed_uniques),
        modified_unique=tuple(modified_uniques),
        added_foreign_keys=tuple(added_fks),
        removed_foreign_keys=tuple(removed_fks),
        modified_foreign_keys=tuple(modified_fks),
        added_checks=tuple(added_checks),
        removed_checks=tuple(removed_checks),
        modified_checks=tuple(modified_checks),
        added_indexes=tuple(added_indexes),
        removed_indexes=tuple(removed_indexes),
        modified_indexes=tuple(modified_indexes),
    )


class SchemaDiffer:
    """
    Compares model-side internal schema (target) to database-side internal schema (current).

    Produces DiffResult: added_tables, removed_tables, modified_tables.
    """

    def diff(
        self,
        model_schema: Any,
        db_schema: Any,
    ) -> DiffResult:
        """
        Compare model-side internal schema to database-side internal schema.

        model_schema and db_schema must have .tables: dict[QualifiedName, TableDef].
        """
        # Convention: a = current (DB), b = target (model)
        added, removed, modified, _ = differences(
            db_schema.tables,
            model_schema.tables,
        )
        modified_diffs: OrderedDict[QualifiedName, TableDiff] = OrderedDict()
        for name, new_table in modified.items():
            old_table = db_schema.tables[name]
            modified_diffs[name] = _build_table_diff(old_table, new_table)
        return DiffResult(
            added_tables=added,
            removed_tables=removed,
            modified_tables=modified_diffs,
        )
