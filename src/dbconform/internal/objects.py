"""
Internal schema object definitions for diff and DDL generation.

These types represent tables, columns, and constraints in a dialect-agnostic
form so ModelSchema and DatabaseSchema can be compared. See docs/requirements/01-functional.md
(Schema parity scope) and docs/technical/02-architecture.md.

BR: Schema parity — tables, columns, primary keys, unique, foreign keys, indexes, check constraints.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class QualifiedName:
    """
    Schema-qualified identifier for a table or other object.

    For SQLite, schema is None. For PostgreSQL/MariaDB, schema is the
    target schema (e.g. 'public'). Used as key for table identity in diff.
    """

    schema: str | None
    name: str

    def __str__(self) -> str:
        if self.schema is None:
            return self.name
        return f"{self.schema}.{self.name}"

    def with_schema(self, schema: str | None) -> QualifiedName:
        """Return a new QualifiedName with the given schema."""
        return QualifiedName(schema=schema, name=self.name)


@dataclass(frozen=True, slots=True)
class EnumDef:
    """
    PostgreSQL ENUM type definition.

    Stores the type name and ordered list of allowed values.
    Used for CREATE TYPE ... AS ENUM DDL generation.

    Traceability: BR-SQL-004 (ENUM types support).
    """

    name: QualifiedName
    values: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class FunctionDef:
    """
    PostgreSQL function definition.

    Stores the function name and the full CREATE FUNCTION statement.
    Used for function creation in DDL generation.

    Traceability: BR-SQL-004 (Functions support).
    """

    name: QualifiedName
    definition: str


@dataclass(frozen=True, slots=True)
class ColumnDef:
    """
    Internal schema column definition.

    data_type_name: neutral type name (e.g. 'INTEGER', 'VARCHAR(255)')
    for comparison; dialect modules produce backend-specific DDL.
    """

    name: str
    data_type_name: str
    nullable: bool = True
    default: str | None = None
    comment: str | None = None
    # For PK identity / autoincrement; dialect-specific representation
    autoincrement: bool = False
    # Opt-in backfill for ADD NOT NULL on non-empty tables (GitHub #12 Gap 1)
    backfill_column: str | None = None
    backfill_sql: str | None = None

    def __eq__(self, other: Any) -> bool:
        if not isinstance(other, ColumnDef):
            return NotImplemented
        return (
            self.name == other.name
            and self.data_type_name == other.data_type_name
            and self.nullable == other.nullable
            and self.default == other.default
            and self.comment == other.comment
            and self.autoincrement == other.autoincrement
            and self.backfill_column == other.backfill_column
            and self.backfill_sql == other.backfill_sql
        )

    def __hash__(self) -> int:
        return hash(
            (
                self.name,
                self.data_type_name,
                self.nullable,
                self.default,
                self.comment,
                self.autoincrement,
                self.backfill_column,
                self.backfill_sql,
            )
        )


@dataclass(frozen=True, slots=True)
class PrimaryKeyDef:
    """Primary key constraint: table + ordered column names."""

    column_names: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class UniqueDef:
    """Unique constraint: optional name + column names."""

    name: str | None
    column_names: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ForeignKeyDef:
    """Foreign key: columns on this table referencing another table's columns."""

    name: str | None
    column_names: tuple[str, ...]
    ref_table: QualifiedName
    ref_column_names: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CheckDef:
    """Check constraint: name + SQL expression (dialect-specific)."""

    name: str | None
    expression: str


@dataclass(frozen=True, slots=True)
class IndexDef:
    """
    Index: name, columns, optional expressions, partial predicate, unique flag.

    column_exprs holds DDL fragments (e.g. ``priority DESC``); when empty,
    column_names are quoted for CREATE INDEX. See GitHub #6.
    """

    name: str
    column_names: tuple[str, ...]
    unique: bool = False
    column_exprs: tuple[str, ...] = ()
    where: str | None = None


@dataclass(frozen=True, slots=True)
class TableDef:
    """
    Internal schema table definition for diff and DDL.

    Columns are ordered by definition order. Constraints and indexes
    are collected for dependency-aware DDL ordering. Comments per
    docs/requirements/01-functional.md (table and column comments).
    """

    name: QualifiedName
    columns: tuple[ColumnDef, ...] = ()
    primary_key: PrimaryKeyDef | None = None
    unique_constraints: tuple[UniqueDef, ...] = ()
    foreign_keys: tuple[ForeignKeyDef, ...] = ()
    check_constraints: tuple[CheckDef, ...] = ()
    indexes: tuple[IndexDef, ...] = ()
    comment: str | None = None

    def column_by_name(self) -> dict[str, ColumnDef]:
        """Return a dict of column name -> ColumnDef for lookup."""
        return {c.name: c for c in self.columns}
