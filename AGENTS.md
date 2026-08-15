# AGENTS.md — dbconform

Guide for AI agents working in this repository. For end-user usage, see [README.md](README.md).

## What this project is

**dbconform** is a Python library that compares a live SQL database to a desired schema and produces (optionally applies) DDL to fix **schema drift**.

| Input (Expected) | Input (Actual) | Output |
|------------------|----------------|--------|
| SQLAlchemy / SQLModel classes | Live DB connection | `ConformPlan` (ordered DDL steps, extra tables, skipped steps) |
| Raw PostgreSQL DDL files (CLI / library) | PostgreSQL target | Same plan pipeline via scratch-schema diff |

**Supported databases:** SQLite, PostgreSQL (MariaDB planned). **Python:** 3.11+.

**Not in scope:** migration history (Alembic-style), databases beyond SQLite/PostgreSQL/MariaDB, sequences/triggers/enums for model-based conform (enums/functions supported on the raw-SQL path only).

### Core pipeline (four functions)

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

Details: [docs/technical/02-architecture.md](docs/technical/02-architecture.md)

### Public API surface

| Symbol | Module | Role |
|--------|--------|------|
| `DbConform`, `AsyncDbConform` | `conform.py` | Main facade: `compare()`, `apply_changes()` |
| `ConformPlan`, `SkippedStep`, … | `plan/steps.py` | Plan result; `sql()`, `statements()`, `print_summary()` |
| `ConformError` | `errors.py` | Structured failure; carries `plan`, `messages`, `target_objects` |
| `compare_from_sql`, `converge_from_sql` | `sql_conform.py` | Raw PostgreSQL DDL file entry points |
| `generate_schema_yml` | `integrations/dbt/` | Optional dbt `schema.yml` generation |

Re-exported from `dbconform` package `__init__.py`.

---

## How to work here

This project follows **documentation-driven development**. Before changing behavior:

1. Read the relevant doc under `docs/requirements/` (see [Requirements index](#requirements-index)).
2. State which section or `BR-XXX-NNN` identifier you are implementing.
3. If requirements are missing or ambiguous, **ask** — do not infer.
4. Add docstring traceability to new/changed functions.
5. Update requirement docs (and [CHANGELOG](docs/requirements/CHANGELOG.md)) when behavior changes.

**Cursor rules** (always-on and file-specific) live in `.cursor/rules/` — see [Cursor rules index](#cursor-rules-index).

**Run tests** (project convention):

```bash
cd /home/sysop/projects/python/dbconform && uv run dbconform test run 2>&1
```

Do not use raw `pytest` for full-suite runs unless debugging a single test. See [tests/TESTS_README.md](tests/TESTS_README.md).

**Linting:** Ruff (`pyproject.toml`). **Package manager:** uv.

**README vs internal docs:** `docs/` is for maintainers and agents only. Do not reference `docs/` paths in README.md.

---

## Repository layout

```
dbconform/
├── AGENTS.md                 ← this file
├── README.md                 ← external user documentation
├── pyproject.toml            ← package metadata, deps, ruff, scripts
├── uv.lock
├── Makefile
│
├── src/dbconform/            ← application source (see Source index)
│
├── tests/
│   ├── TESTS_README.md       ← test organization
│   ├── conftest.py           ← shared pytest fixtures
│   ├── shared_models.py      ← SQLModel fixtures (not collected)
│   ├── unit/                 ← no real DB; mirrors architecture
│   └── integration/          ← SQLite + PostgreSQL (Docker/Podman)
│
├── docs/
│   ├── requirements/         ← what the system must do (source of truth)
│   ├── technical/            ← architecture, design decisions, how-to
│   └── scratch/              ← sample SQL, experiments (not requirements)
│
├── .cursor/rules/            ← persistent AI/editor rules (.mdc)
└── scratch/                  ← local dev scratch (gitignored patterns may apply)
```

---

## Source package index

Canonical imports use subpackages below. The `schema/` package is a **backward-compatibility re-export** — prefer `internal`, `adapters`, `compare` for new code.

### Entry points and CLI

| File | Purpose |
|------|---------|
| `__init__.py` | Public exports |
| `conform.py` | `DbConform`, `AsyncDbConform` — compare/apply for ORM models |
| `sql_conform.py` | Raw SQL path: scratch schema, diff, `compare_from_sql` / `converge_from_sql` |
| `cli.py` | Typer CLI: `test`, `dbt`, `diff`, `converge`, `version` |
| `errors.py` | `ConformError` |

### `internal/` — neutral schema types

Immutable dataclasses representing tables, columns, constraints. No ORM or DB dependencies.

| File | Key types |
|------|-----------|
| `objects.py` | `QualifiedName`, `TableDef`, `ColumnDef`, `PrimaryKeyDef`, `UniqueDef`, `ForeignKeyDef`, `CheckDef`, `IndexDef`, `EnumDef`, `FunctionDef` |
| `types.py` | `CanonicalType`, `canonical_varchar`, … |

### `adapters/` — model → internal schema

| File | Key types / functions |
|------|----------------------|
| `model_schema.py` | `ModelSchema`, `extract_table_def`, column type ingestion, defaults |
| `sa_to_neutral.py` | SQLAlchemy type → neutral type name |

Read-only ingestion: never mutates caller model classes.

### `compare/` — DB reflection and diff

| File | Key types / functions |
|------|----------------------|
| `db_schema.py` | `DatabaseSchema` — reflect live DB to internal schema |
| `diff.py` | `SchemaDiffer`, `DiffResult`, `TableDiff`, `differences()` |

### `plan/` — diff → ordered steps → apply

| File | Key types / functions |
|------|----------------------|
| `builder.py` | `ConformPlanBuilder`, topological table ordering |
| `steps.py` | `ConformPlan`, step types (`CreateTableStep`, `RebuildTableStep`, …), `SkippedStep` |
| `apply.py` | `apply_plan`, `apply_plan_async`, transaction/savepoint execution |
| `skipped_policy.py` | Skip severity, stderr warnings, blocking skip detection |
| `not_null_backfill.py` | Multi-step ADD NOT NULL on non-empty tables |
| `skipped_types.py` | `SkippedCategory`, `SkippedSeverity` enums |

### `sql_dialect/` — internal schema → DDL

| File | Purpose |
|------|---------|
| `base.py` | Abstract `Dialect` — type mapping, DDL generation |
| `sqlite.py` | SQLite dialect |
| `postgresql.py` | PostgreSQL dialect |
| `sqlite_rebuild.py` | SQLite table rebuild for CHECK/UNIQUE/FK adds |
| `check_expression.py` | CHECK constraint expression handling |
| `__init__.py` | `dialect_for_engine_name()` |

When changing SQLite behavior, also update [docs/technical/04-sqlite-vs-postgres-differences.md](docs/technical/04-sqlite-vs-postgres-differences.md) per `.cursor/rules/sqlite-dialect.mdc`.

### `sql_source/` — raw SQL file loading

| File | Purpose |
|------|---------|
| `loader.py` | Load SQL files / directories |
| `scratch_schema.py` | Create/drop PostgreSQL scratch schema, execute DDL |

### `integrations/dbt/` — optional dbt extra

| File | Purpose |
|------|---------|
| `_generate.py` | YAML generation logic |
| `__init__.py` | `generate_schema_yml` export |

### `schema/` — compatibility re-exports

Re-exports from `internal`, `adapters`, `compare`. See `schema/__init__.py`.

---

## Requirements index

| Document | Contents |
|----------|----------|
| [00-overview.md](docs/requirements/00-overview.md) | Goals, in/out of scope, inspiration |
| [01-functional.md](docs/requirements/01-functional.md) | Features, API flows, opt-in flags, error handling, dbt rules |
| [02-non-functional.md](docs/requirements/02-non-functional.md) | Performance, security, deployment |
| [03-raw-sql-expected.md](docs/requirements/03-raw-sql-expected.md) | Raw PostgreSQL DDL as Expected schema (`BR-SQL-001`–`011`) |
| [CHANGELOG.md](docs/requirements/CHANGELOG.md) | Requirement change history |

### Business rule identifiers (quick lookup)

| Prefix | Topic | Document |
|--------|-------|----------|
| `BR-SQL-*` | Raw SQL CLI/library, scratch schema, PostgreSQL-only | `03-raw-sql-expected.md` |
| `BR-DBT-*` | dbt schema.yml generation | `01-functional.md` (dbt section) |

Functional requirements in `01-functional.md` also define behavior for compare/apply, flags, transactions, and skipped-step severity without separate BR IDs.

---

## Technical documentation index

| Document | Topic |
|----------|-------|
| [02-architecture.md](docs/technical/02-architecture.md) | **Start here** — data flow, package layout, type resolution |
| [design-decisions.md](docs/technical/design-decisions.md) | DD-001 (compare vs apply errors), DD-003 (function steps), … |
| [01-test-database.md](docs/technical/01-test-database.md) | Test CLI, Postgres container, env vars |
| [03-transactions-and-savepoints.md](docs/technical/03-transactions-and-savepoints.md) | Transaction vs savepoint when applying |
| [04-sqlite-vs-postgres-differences.md](docs/technical/04-sqlite-vs-postgres-differences.md) | Backend-specific behavior matrix |
| [05-model-column-defaults.md](docs/technical/05-model-column-defaults.md) | Python defaults → SQL literals |
| [06-regarding-sql-model-support.md](docs/technical/06-regarding-sql-model-support.md) | SQLModel scope and testing |
| [00-libraries-packages.md](docs/technical/00-libraries-packages.md) | Dependencies, uv, commitizen |
| [08-follow-up-work.md](docs/technical/08-follow-up-work.md) | Known technical debt and deferred work (FU-001…007) |

---

## Cursor rules index

| Rule file | When it applies |
|-----------|-----------------|
| [core.mdc](.cursor/rules/core.mdc) | Always — doc-driven dev, traceability, test command |
| [requirements.mdc](.cursor/rules/requirements.mdc) | Always — requirements doc table |
| [python-features.mdc](.cursor/rules/python-features.mdc) | Always — modern Python 3.11+ patterns |
| [tests.mdc](.cursor/rules/tests.mdc) | Always — use `dbconform test run` |
| [cli-conventions.mdc](.cursor/rules/cli-conventions.mdc) | CLI files — show help on empty subcommand |
| [sqlite-dialect.mdc](.cursor/rules/sqlite-dialect.mdc) | SQLite dialect changes — keep tech doc in sync |
| [libraries-packages.mdc](.cursor/rules/libraries-packages.mdc) | `pyproject.toml`, deps, ruff changes |
| [cleanup.mdc](.cursor/rules/cleanup.mdc) | Empty-folder / cleanup checks |

---

## Test layout index

| Path | Mirrors | Examples |
|------|---------|----------|
| `tests/unit/internal/` | Internal schema | `test_types.py` |
| `tests/unit/adapters/` | Adapters | `test_model_schema.py`, `test_sa_to_neutral.py` |
| `tests/unit/compare/` | Compare / diff | `test_diff.py` |
| `tests/unit/plan/` | Plan builder, skips, backfill | `test_builder.py`, `test_skipped_policy.py` |
| `tests/unit/sql_dialect/` | Dialect DDL | `test_sqlite.py`, `test_postgresql.py` |
| `tests/unit/sql_source/` | Raw SQL loading | `test_loader.py` |
| `tests/unit/integrations/` | dbt | `test_dbt_generate.py` |
| `tests/integration/` | End-to-end with real DB | `test_compare_simple_model.py`, `test_sql_source.py` |

Fixtures: `tests/integration/conftest.py` (`empty_sqlite_db`, `empty_postgres_db`, `empty_db`).

---

## CLI command index

| Command | Purpose |
|---------|---------|
| `dbconform version` | Installed version |
| `dbconform test run` | Full test suite (Postgres via container if available) |
| `dbconform test check-container` | Verify Docker/Podman + Postgres image |
| `dbconform test postgres up/down/status` | Manual Postgres lifecycle |
| `dbconform dbt generate` | Generate dbt schema.yml from model classes |
| `dbconform diff` | Compare raw SQL files to PostgreSQL target (dry run) |
| `dbconform converge` | Apply diff to PostgreSQL target |

Subcommand groups show help when invoked without a subcommand (see `cli-conventions.mdc`).

---

## Task → file routing

Use this when you need to change a specific behavior:

| If you are working on… | Start in… | Also read… |
|------------------------|-----------|------------|
| Public compare/apply API | `conform.py` | `01-functional.md`, `plan/apply.py` |
| Raw SQL diff/converge | `sql_conform.py`, `sql_source/` | `03-raw-sql-expected.md` |
| Model ingestion / defaults | `adapters/model_schema.py` | `05-model-column-defaults.md` |
| DB reflection | `compare/db_schema.py` | `02-architecture.md` (type resolution) |
| Diff algorithm | `compare/diff.py` | `02-architecture.md` |
| Plan ordering / drops | `plan/builder.py` | `01-functional.md` (flags) |
| Skipped steps / severity | `plan/skipped_policy.py`, `skipped_types.py` | `01-functional.md`, DD-001 |
| NOT NULL backfill | `plan/not_null_backfill.py` | `01-functional.md` |
| SQLite table rebuild | `sql_dialect/sqlite_rebuild.py` | `04-sqlite-vs-postgres-differences.md` |
| PostgreSQL-specific DDL | `sql_dialect/postgresql.py` | `04-sqlite-vs-postgres-differences.md` |
| Transactions on apply | `plan/apply.py` | `03-transactions-and-savepoints.md` |
| dbt YAML output | `integrations/dbt/` | `01-functional.md` (BR-DBT-*) |
| New CLI command | `cli.py` | `cli-conventions.mdc`, `01-functional.md` |
| New dependency | `pyproject.toml` | `libraries-packages.mdc`, `00-libraries-packages.md` |

---

## Key design constraints (short)

- **Safe by default:** no DROP TABLE/COLUMN unless opted in; blocking skipped steps prevent apply.
- **`compare()` vs `apply_changes()`:** compare returns errors; apply raises by default (DD-001).
- **Internal schema is immutable** — frozen dataclasses, dialect-agnostic comparison.
- **Dependency-ordered DDL** — tables before FKs; topological sort in plan builder.
- **SQLite constraint limits** — rebuild table or skip (configurable).
- **PostgreSQL `target_schema`** is mandatory for model-based conform on PostgreSQL.
