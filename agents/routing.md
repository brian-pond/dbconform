# Task → file routing

Use this when you need to change a specific behavior. Open the **Start in** file and **Also read** docs before coding.

| If you are working on… | Start in… | Also read… |
|------------------------|-----------|------------|
| Public compare/apply API | `conform.py` | `01-functional.md`, `plan/apply.py` |
| Adding or changing an opt-in flag | `options.py` | `01-functional.md` (Opt-in flags) |
| Raw SQL diff/converge | `sql_conform.py`, `sql_source/` | `03-raw-sql-expected.md` |
| Model ingestion / defaults | `adapters/model_schema.py` | `05-model-column-defaults.md` |
| DB reflection | `compare/db_schema.py` | `02-architecture.md` (type resolution) |
| Diff algorithm | `compare/diff.py` | `02-architecture.md` |
| Plan ordering / drops | `plan/builder.py`, `plan/from_schemas.py` | `01-functional.md` (flags) |
| Skipped steps / severity | `plan/skipped_policy.py`, `skipped_types.py` | `01-functional.md`, DD-001 |
| NOT NULL backfill | `plan/not_null_backfill.py` | `01-functional.md` |
| SQLite table rebuild | `sql_dialect/sqlite_rebuild.py` | `04-sqlite-vs-postgres-differences.md` |
| PostgreSQL-specific DDL | `sql_dialect/postgresql.py` | `04-sqlite-vs-postgres-differences.md` |
| Transactions on apply | `plan/apply.py` | `03-transactions-and-savepoints.md` |
| dbt YAML output | `integrations/dbt/` | `01-functional.md` (BR-DBT-*) |
| New CLI command | `cli.py` | `cli-conventions.mdc`, `01-functional.md` |
| New dependency | `pyproject.toml` | `libraries-packages.mdc`, `00-libraries-packages.md` |

Paths under **Also read** are in `docs/requirements/` or `docs/technical/` unless noted as `.cursor/rules/*.mdc`. See [indexes/requirements.md](indexes/requirements.md) and [indexes/technical.md](indexes/technical.md).

**Source detail:** [source/INDEX.md](source/INDEX.md) · **Index:** [INDEX.md](INDEX.md)
