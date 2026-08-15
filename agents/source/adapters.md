# `adapters/` — model → internal schema

| File | Key types / functions |
|------|----------------------|
| `model_schema.py` | `ModelSchema`, `extract_table_def`, column type ingestion, defaults |
| `sa_to_neutral.py` | SQLAlchemy type → neutral type name |

Read-only ingestion: never mutates caller model classes.

**Also read:** [../../docs/technical/05-model-column-defaults.md](../../docs/technical/05-model-column-defaults.md) · **Tests:** `tests/unit/adapters/` · **Index:** [INDEX.md](INDEX.md)
