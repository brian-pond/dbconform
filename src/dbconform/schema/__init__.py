"""
Deprecated re-export layer; canonical homes are dbconform.internal, .adapters, and .compare.

Retained only for external callers who imported ``dbconform.schema.*`` before the
packages were split. Nothing under ``src/`` imports from here, and new code must
not: import ``CheckDef``/``ColumnDef``/``TableDef`` and friends from
``dbconform.internal``, ``ModelSchema`` from ``dbconform.adapters``, and
``DatabaseSchema``/``SchemaDiffer``/``DiffResult`` from ``dbconform.compare``.

Scheduled for removal in the next major version (2.0). See
docs/technical/02-architecture.md (Package layout).
"""

from dbconform.adapters import ModelSchema, sa_column_to_neutral_type
from dbconform.compare import DatabaseSchema, DiffResult, SchemaDiffer, TableDiff, differences
from dbconform.internal import (
    CheckDef,
    ColumnDef,
    ForeignKeyDef,
    IndexDef,
    PrimaryKeyDef,
    QualifiedName,
    TableDef,
    UniqueDef,
)

__all__ = [
    "CheckDef",
    "ColumnDef",
    "DatabaseSchema",
    "DiffResult",
    "ForeignKeyDef",
    "IndexDef",
    "ModelSchema",
    "PrimaryKeyDef",
    "QualifiedName",
    "SchemaDiffer",
    "TableDef",
    "TableDiff",
    "UniqueDef",
    "differences",
    "sa_column_to_neutral_type",
]
