# Project overview

**dbconform** compares a live SQL database to a desired schema and produces (optionally applies) DDL to fix **schema drift**.

| Input (Expected) | Input (Actual) | Output |
|------------------|----------------|--------|
| SQLAlchemy / SQLModel classes | Live DB connection | `ConformPlan` (ordered DDL steps, extra tables, skipped steps) |
| Raw PostgreSQL DDL files (CLI / library) | PostgreSQL target | Same plan pipeline via scratch-schema diff |

**Supported databases:** SQLite, PostgreSQL (MariaDB planned). **Python:** 3.11+.

**Not in scope:** migration history (Alembic-style), databases beyond SQLite/PostgreSQL/MariaDB, sequences/triggers/enums for model-based conform (enums/functions supported on the raw-SQL path only).

## Core pipeline

```
Models or SQL files  →  Adapters (ingest)  →  ModelSchema
Live DB              →  Compare (reflect)  →  DatabaseSchema
                              ↓
                         SchemaDiffer (diff)
                              ↓
                    ConformPlanBuilder (plan)
                              ↓
                    sql_dialect (DDL) + plan/apply (execute)
                              ↓
                         ConformPlan
```

Details: [docs/technical/02-architecture.md](../docs/technical/02-architecture.md)

## Public API surface

| Symbol | Module | Role |
|--------|--------|------|
| `DbConform`, `AsyncDbConform` | `conform.py` | Main facade: `compare()`, `apply_changes()` |
| `ConformOptions` | `options.py` | Frozen carrier of the eight opt-in flags; also accepted as individual keywords |
| `ConformPlan`, `SkippedStep`, … | `plan/steps.py` | Plan result; `sql()`, `statements()`, `print_summary()` |
| `ConformError` | `errors.py` | Structured failure; carries `plan`, `messages`, `target_objects` |
| `compare_from_sql`, `converge_from_sql` | `sql_conform.py` | Raw PostgreSQL DDL file entry points |
| `generate_schema_yml` | `integrations/dbt/` | Optional dbt `schema.yml` generation |

Re-exported from `dbconform` package `__init__.py`.

**Next:** [workflow.md](workflow.md) · **Index:** [INDEX.md](INDEX.md)
