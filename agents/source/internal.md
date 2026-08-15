# `internal/` — neutral schema types

Immutable dataclasses representing tables, columns, constraints. No ORM or DB dependencies.

| File | Key types |
|------|-----------|
| `objects.py` | `QualifiedName`, `TableDef`, `ColumnDef`, `PrimaryKeyDef`, `UniqueDef`, `ForeignKeyDef`, `CheckDef`, `IndexDef`, `EnumDef`, `FunctionDef` |
| `types.py` | `CanonicalType`, `canonical_varchar`, … |

**Tests:** `tests/unit/internal/` · **Index:** [INDEX.md](INDEX.md)
