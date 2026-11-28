# Requirements changelog

All notable changes to the requirements docs are documented here.


## [Unreleased]

## [1.2.1] - 2026-08-15

### Added
- **`ConformOptions`:** The eight opt-in flags (`allow_drop_extra_tables`, `allow_drop_extra_columns`, `allow_drop_extra_constraints`, `allow_shrink_column`, `allow_sqlite_table_rebuild`, `report_extra_tables`, `allow_not_null_backfill`, `backfill_sentinel_timestamps`) are now defined once, on a frozen `ConformOptions` dataclass, and can be passed as a unit: `compare(models, options=ConformOptions(allow_shrink_column=True))`. **Not breaking** — the individual keywords still work everywhere they did before, on `compare()`, `apply_changes()`, `compare_from_sql()`, `converge_from_sql()`, and `ConformPlanBuilder`, and override the matching field of `options` when both are given. A keyword that is not a known flag now raises `TypeError` naming the valid flags instead of being silently ignored. Previously each signature re-declared all eight flags and their defaults, so a new flag could be added to `compare()` and forgotten in `apply_changes()`. See 01-functional (Opt-in flags) and docs/technical/08-follow-up-work.md (FU-001).
- **Coverage in the test CLI:** `dbconform test run --coverage` reports **branch** coverage (`--fail-under N` for a CI floor). Requires the `[dev]` extra, which now includes `pytest-cov`. Coverage is off by default. See docs/technical/00-libraries-packages.md and 08-follow-up-work.md (FU-003).
- **Design decisions DD-002, DD-003:** Documented why SQL-source errors form a separate exception tree from `ConformError`, and why `CreateFunctionStep` is executed on both entry paths although only the raw-SQL path emits it. See docs/technical/design-decisions.md.
- **Raw SQL as Expected schema source (03-raw-sql-expected.md):** New CLI options `--expected-sql` and `--expected-sql-dir` allow raw PostgreSQL DDL files to serve as the Expected schema, enabling dbconform to converge databases for non-Python projects. Uses a scratch schema approach (not scratch database) to parse DDL via PostgreSQL itself, avoiding the complexity of a custom DDL parser. Supports tables, columns, constraints, indexes, ENUM types, and functions. PostgreSQL only; CLI is the primary interface. See BR-SQL-001 through BR-SQL-011.

### Changed
- **Facade deduplication (no API change):** `DbConform` and `AsyncDbConform` now resolve caller-connection vs. credentials in one helper (`_run_with_connection`) and hold one copy of the compare and apply I/O (`_compare_with_connection`, `_apply_with_connection`); the raw-SQL path shares one scratch-schema pipeline between `compare_from_sql()` and `converge_from_sql()`. Diff and plan construction are I/O-free (`build_plan_from_schemas`, `tables_to_probe` in `plan/from_schemas.py`) so a third backend or entry path does not need a third copy of that logic. See docs/technical/02-architecture.md and 08-follow-up-work.md (FU-002, FU-005).
- **Internal consolidation (no API change):** The apply pipeline shared by the model and raw-SQL entry paths now lives in `dbconform.plan.apply` (`apply_plan`, `apply_plan_async`, `probe_tables_with_rows`, `emit_apply_log`, `step_target_for_error`, `raise_or_return`); the SQLAlchemy-dialect-name → `Dialect` factory is `dbconform.sql_dialect.dialect_for_engine_name`; and table extraction is public as `dbconform.adapters.extract_table_def`. `DatabaseSchema.from_definitions()` replaces direct writes to private attributes when deriving one schema from another. `SkippedCategory` / `SkippedSeverity` are now `StrEnum`. See docs/technical/02-architecture.md (Shared boundaries between packages).
- **`dbconform.schema` deprecated:** The re-export layer is deprecated and scheduled for removal in 2.0. Import from `dbconform.internal`, `dbconform.adapters`, and `dbconform.compare`.

### Fixed
- **Async `apply_changes()` did not wrap unexpected errors when given a connection:** `AsyncDbConform.apply_changes()` wrapped only its credentials branch in `try`/`except`, so an unexpected exception (e.g. a driver error during apply) propagated raw when the caller supplied `async_connection`, while the same failure became a `ConformError` with `target_objects=[("connection", "conform")]` on the credentials branch and in both sync paths. Error handling was therefore determined by which constructor argument was used. Both branches now share one handler. See 01-functional (Error handling) and docs/technical/08-follow-up-work.md (FU-002).
- **`ConformError.plan` missing on model-path apply failures:** When a step failed while applying, the raw-SQL path attached the built plan to the error but the model path (`apply_changes()`, sync and async) did not, so the documented plan inspection worked on one entry path only. `plan` is now attached by the shared apply pipeline and is defined as **present whenever a plan was built** — blocking skipped steps and apply-time step failures alike — and `None` only when the failure preceded the plan (connection failure or compare error). See 01-functional (Error handling) and docs/technical/08-follow-up-work.md (FU-004).
- **`ConformError` detail lost when `apply_changes()` raises:** With the default `raise_on_error=True`, the deliberate `raise` for blocking drift or a failed step was caught by the same method's broad `except Exception`, which replaced the error with a generic one — `target_objects` became `[("connection", "conform")]` and **`plan` was dropped**, so the documented `ConformError.plan` inspection was unavailable on the default path. The failure message was unaffected. `raise_on_error=False` was always correct (it returns rather than raises), which is why tests missed it. Both sync and async `apply_changes()` now re-raise `ConformError` unchanged. `compare()` and the raw-SQL path were never affected. See 01-functional (Error handling).
- **Apply rollback on step failure:** When `apply_changes()` / `converge_from_sql()` started its own transaction (connection not already in one) and a step failed, the transaction context exited normally and **committed** the steps that had already succeeded — contradicting the documented all-or-nothing behavior. Rollback is now explicit, so a failed apply leaves the database untouched on backends with transactional DDL (PostgreSQL). The savepoint path (caller-owned transaction) was already correct. Set `commit_per_step=True` to keep the previous partial-apply behavior deliberately. See 01-functional (Transaction behavior) and docs/technical/03-transactions-and-savepoints.md.

## [1.1.0] - 2026-06-21

### Added
- **dbt integration (`dbconform[dbt]`):** New optional extra `[dbt]` (requires `pyyaml>=6`). Adds `dbconform.integrations.dbt` submodule with `generate_schema_yml()` library function and `dbconform dbt generate` CLI command. Generates dbt `schema.yml` (version 2) from SQLAlchemy/SQLModel models, mapping `not_null`, `unique`, `relationships` (FK), and column/table descriptions. See 01-functional (dbt integration, BR-DBT-001 – BR-DBT-007).

## [1.0.6] - 2026-06-11

### Added
- **Skipped-step severity:** `SkippedStep` carries `category` and `severity` (`warning` | `error`). Harmful drift (missing model columns/constraints; extra NOT NULL columns without DEFAULT) causes `compare()` / `apply_changes()` to return `ConformError`. Benign drift (nullable extras, column shrink blocked, extra constraints not dropped) emits stderr warnings only. See 01-functional (Skipped steps).
- **NOT NULL backfill (GitHub #12 Gap 1):** Adding a NOT NULL column to a non-empty table is skipped by default; opt in with `allow_not_null_backfill=True` for multi-step add → UPDATE backfill → SET NOT NULL. Backfill via `Column.info["dbconform_backfill"]`, `Column.info["dbconform_backfill_sql"]`, column default, or — when `backfill_sentinel_timestamps=True` — sentinel date/timestamp literals. See 01-functional (Opt-in flags, Data operations).
- **`ConformError.plan`:** When compare/apply fails due to blocking skipped steps, the built `ConformPlan` is attached on `ConformError.plan` for inspection without re-running compare. See 01-functional (Error handling).

### Changed
- **BREAKING: `apply_changes()` error handling:** `apply_changes()` now **raises** `ConformError` by default when error-severity skipped steps prevent conformity (rather than returning it). This reflects the execution semantics: "make it conform" should interrupt flow on failure. `compare()` continues to **return** `ConformError` (analysis operation; drift is expected). Users requiring the old return behavior for `apply_changes()` can set `raise_on_error=False`. See 01-functional (Error handling) and docs/technical/design-decisions.md (DD-001).

### Fixed
- **CHECK constraint DDL parentheses (GitHub #12 Gaps 2–3):** Emitted `ADD CHECK` / `CREATE TABLE` CHECK clauses wrap the full predicate so top-level `OR` and boolean `(A) = (B)` forms parse correctly on PostgreSQL.
- **CHECK constraint compare normalization (GitHub #12 Gap 4):** Safe outer-paren stripping during compare (base dialect + PostgreSQL) avoids spurious drift when reflected text differs only by wrapping (e.g. `(col IN (...))` vs `col IN (...)`). PostgreSQL reflection uses ``pg_get_constraintdef`` instead of SQLAlchemy's truncated CHECK ``sqltext``.
- **CHECK constraint updates with drops disabled:** When a same-name CHECK constraint expression changes (e.g. SQLAlchemy ``Enum`` member add/remove), compare reports removed + added checks. With ``allow_drop_extra_constraints=False``, the plan no longer emits ``ADD CONSTRAINT`` for the replacement (which caused PostgreSQL ``DuplicateObjectError``); the step is recorded in ``plan.skipped_steps`` instead. See 01-functional (Opt-in flags) (GitHub #11).

## [1.0.5] - 2026-06-09

### Fixed
- **PostgreSQL ALTER COLUMN type casts:** Cross-type alters that PostgreSQL cannot auto-cast (e.g. ``VARCHAR`` → ``TIMESTAMPTZ`` when migrating tables created with wrong types before #10) now emit an explicit ``USING`` clause with the appropriate cast.

## [1.0.4] - 2026-06-09

### Fixed
- **TypeDecorator columns:** Model-side schema now resolves ``TypeDecorator`` subclasses via ``load_dialect_impl()`` using the conform target dialect, so dialect-specific types (e.g. ``UtcDateTime`` → ``TIMESTAMPTZ`` on PostgreSQL, ``VARCHAR(32)`` on SQLite) no longer fall back to SQLite compilation and produce wrong DDL (GitHub #10).

## [1.0.3] - 2026-06-09

### Fixed
- **PostgreSQL Enum CHECK constraints:** Reflected ``Enum(..., native_enum=False, create_constraint=True)`` CHECK expressions (``col::text = ANY (ARRAY[...])``) now normalize to the same canonical form as model-side ``IN (...)`` clauses, so re-compare and re-apply do not emit spurious drop/add steps or ``DuplicateObjectError`` when ``allow_drop_extra_constraints=False`` (GitHub #9).

## [1.0.2] - 2026-05-28

### Fixed
- **PostgreSQL BLOB/BYTEA:** Neutral `BLOB` now maps to `BYTEA` in PostgreSQL DDL; reflected `BYTEA` normalizes to neutral `BLOB` for stable compare. Fixes apply failure `type "blob" does not exist` (GitHub #3, #7).
- **SQLModel implicit autoincrement:** Single integer PK with `Field(default=None, primary_key=True)` and empty `ColumnDefault(None)` placeholders no longer block implicit autoincrement; explicit `Identity()` maps to autoincrement (GitHub #2).
- **PostgreSQL JSONB and TIMESTAMPTZ:** Neutral `JSONB` and `TIMESTAMPTZ` types preserve SQLAlchemy `JSONB` and `DateTime(timezone=True)` fidelity in PostgreSQL DDL and compare; plain `JSON` and naive `TIMESTAMP` remain distinct (GitHub #4, #5).
- **Partial indexes:** Index extraction and DDL now preserve `postgresql_where` partial predicates, `text()` expressions, and column sort order (`DESC`/`ASC`) in `CREATE INDEX` (GitHub #6).
- **Non-public schema compare:** Verified compare detects existing tables in non-`public` PostgreSQL schemas when `target_schema` matches; spurious `CreateTableStep` in issue #8 was likely caused by type/index drift now fixed (GitHub #8).

## [1.0.1] - 2026-04-18

### Changed
- **Version 1.0:** first production release (PyPI classifier "Production/Stable"). No requirements changes.

## [0.2.6] - 2026-03-20

### Fixed
- **Model → DDL column defaults:** Python scalars on SQLAlchemy/SQLModel columns (e.g. `Field(default=date(1970, 1, 1))` on `DATE`) were emitted as `DEFAULT 1970-01-01`, which PostgreSQL parses as integer subtraction, not a date literal, causing datatype errors. dbconform now emits proper quoted literals for common scalar types and keeps `str(default.arg)` only for SQLAlchemy `ClauseElement` args (e.g. `server_default=text(...)`). See docs/technical/05-model-column-defaults.md.

## [0.2.3] - 2026-03-16

### Added
- **Shrink-related skips:** When a column-length change would shrink data and `allow_shrink_column=False`, dbconform now records the would-be ALTER as an entry in `plan.skipped_steps` and emits a `"skipped_step"` log event so callers can see that drift remains and optionally re-run with `allow_shrink_column=True`. See 01-functional (Data operations, Data-loss risk) and 02-non-functional (Observability).

## [0.1.5] - 2026-03-04

### Added
- **SQLite constraint rebuild:** SQLite cannot add CHECK, UNIQUE, or FOREIGN KEY constraints to existing tables via ALTER TABLE. dbconform now rebuilds such tables by default (create new with constraints, copy data, drop old, rename) to achieve full schema parity. Opt-out via `allow_sqlite_table_rebuild=False`; skipped steps are recorded in `plan.skipped_steps` and logged (`event: skipped_step`). See 01-functional (Schema parity scope, Opt-in flags).
- **allow_drop_extra_tables**: compare() and do_sync() accept allow_drop_extra_tables=False; when True, plan may include DROP TABLE steps for tables in DB but not in model. DropTableStep and Dialect.drop_table_sql() added.
- **allow_drop_extra_columns**: compare() and do_sync() accept allow_drop_extra_columns=False; when True, plan may include DROP COLUMN steps for columns in DB but not in model. Dialect.drop_column_sql() added (SQLite 3.35+).
- **allow_drop_extra_constraints**: compare() and do_sync() accept allow_drop_extra_constraints=True (default); when True, plan may include DROP CONSTRAINT / DROP INDEX for removed unique, foreign key, check, or index. Default True (no data loss, easily reversible). Dialect drop_unique_sql, drop_foreign_key_sql, drop_check_sql, drop_index_sql added (SQLite: only drop_index_sql; constraint drops return None).

## [0.1.4] - 2026-03-03

First release with files on PyPI. Includes all earlier work (from 2026-02-06).

### Added
- **Transaction-awareness:** When the connection is already in a transaction (e.g. from `engine.begin()`), `apply_changes()` uses a savepoint for the apply block instead of calling `connection.begin()`. Both `engine.connect()` and `engine.begin()` are supported. See 01-functional (Transaction behavior).
- **SQLite :memory: shared cache:** When using credentials with `sqlite:///:memory:` or `sqlite+aiosqlite:///:memory:`, the URL is rewritten to use `?cache=shared` so multiple `compare()` / `apply_changes()` calls share one logical in-memory database. See 01-functional (Database connection).
- **Indexes on new tables:** The plan builder now emits `CreateIndexStep` for indexes on newly added tables, so one `apply_changes()` run fully syncs new tables and their indexes (previously required a second pass).
- **emit_log option:** `apply_changes()` accepts `emit_log=False` to suppress JSON-line logs to stdout. Useful when the caller manages logging. `log_file` still appends when provided. See 02-non-functional (Observability).
- **Async support:** `AsyncDbConform` for async database connections. Pass `async_connection` (SQLAlchemy `AsyncConnection`) or `credentials` with async driver URLs (`sqlite+aiosqlite://`, `postgresql+asyncpg://`). Use `await conform.compare()` and `await conform.apply_changes()`. Optional `[async]` extra provides `aiosqlite` and `asyncpg`. See 01-functional (Database connection) and README.
- **Ingestion read-only contract:** Adapters (model ingestion) are documented as read-only: we do not mutate the caller's model classes or their `__table__` / columns. See adapters/model_schema.py docstring and docs/technical/02-architecture.md. A regression test (tests/unit/adapters/test_model_schema.py) asserts that ModelSchema.from_models() does not change the passed-in model's table fingerprint.
- **Model frameworks (in-scope):** Django Models, Tortoise ORM, and Piccolo ORM added as supported model frameworks alongside SQLAlchemy and SQLModel. Support for these may be implemented via adapters that produce the same internal schema (01-functional: Model discovery and API; 00-overview: In-scope).
- **Internal schema, neutral types, data_type_name:** Terminology and implementation updates: "canonical schema" renamed to "internal schema" across docs and code; ColumnDef attribute `type_expr` renamed to `data_type_name`; dialect method `to_canonical_type_expr` renamed to `to_neutral_type`. Design goals for internal schema (lightweight, frozen/immutable, lingua franca between ORMs and DBs) documented in docs/technical/02-architecture.md. Neutral type vocabulary (Option B) to be adopted in a follow-up: model-side schema will not depend on target dialect for type strings.
- **Four core functions:** Documentation of the four core functions (internal schema, adapters/ingest, compare, DDL generation) added to docs/technical/02-architecture.md and referenced in docs/requirements/00-overview.md. Codebase refactored into subpackages `internal`, `adapters`, and `compare`; `schema` retained as a backward-compatibility re-export.
- **Test CLI**: `dbconform test` with subcommands `check-container`, `postgres up`, `postgres down`, and `run`. With [postgres] extra and Docker/Podman, `test run` auto-starts the Postgres container, runs full suite, then stops it; otherwise runs SQLite tests only. Manual `postgres up`/`down` for persistent container. See 01-functional (CLI scope) and docs/technical/01-test-database.md.
- **PostgreSQL support**: New `PostgreSQLDialect` (DDL for create/alter/drop; schema-qualified identifiers). ModelSync accepts `postgresql` engines; target_schema required. Integration tests run identically against SQLite and PostgreSQL via parametrized `empty_db` fixture; PostgreSQL uses `DBCONFORM_TEST_POSTGRES_URL` (see docs/technical/01-test-database.md). Optional extra `postgres` (psycopg).
- **01-functional / API**: ModelSync.do_sync(models) — compare then apply the plan in a single transaction; returns SyncPlan on success or SyncError on failure. compare() remains the dry-run entry point.
- **allow_shrink_column**: compare() and do_sync() accept allow_shrink_column=False; when True, plan may include ALTER COLUMN steps that shrink the column (e.g. reduce VARCHAR length). Dialect.would_shrink() added; default false to avoid data-loss risk without explicit opt-in.
- **Transaction behavior**: do_sync(..., commit_per_step=True) commits after each step (configurable per 01-functional).
- **Error handling**: SyncError.target_objects populated on compare or apply failure so callers can identify which target failed (01-functional: Error handling).
- **02-non-functional / Observability**: Applied steps logged as JSON lines to stdout (machine-parseable); do_sync(..., log_file=path) optionally appends to a file. No secrets in logs.
- Integration tests (table lifecycle, columns add/extra, column type/length/nullability/default) following the 7-step pattern: create table, compare, assert plan, do_sync or no-op, recompare, assert parity or expected ongoing diff. New test modules: test_integration_table_lifecycle.py, test_integration_columns.py, test_integration_column_types.py.
- Test shared models renamed to avoid "record" (row): SimpleRecord → SimpleTable, OtherRecord → OtherTable, SimpleRecordWideName → SimpleTableWideName; table names simple_table, other_table, simple_table_wide.
- Initial requirements scaffold (00-overview, 01-functional, 02-non-functional).
- **00-overview**: Goals (single source of truth, safe by default, CI/CD and scriptable, auditability); in-scope models (SQLAlchemy, SQLModel) and DBs (SQLite, PostgreSQL, MariaDB); out-of-scope (other DBs, migration/versioning); technology stack (library-first, CLI for tests in Phase 1).
- **01-functional**: Feature list; sync flow and confirmation (CLI prompt, API apply default no, output-only); default add/alter only (no drops unless opted in); schema parity scope (tables, columns, keys, constraints, indexes, comments; future: sequences, triggers, enums); data operations (backfill, type change, data-loss warning); column rename as Phase 2; model discovery and API (no auto-discovery, pass one or many models to e.g. `compare()` / `do_sync()`); database connection (caller passes connection or credentials); CLI scope (Phase 1: primarily for running tests); acceptance criteria as unit-test scenarios.
- **02-non-functional**: Security (no secrets in logs); deployment (Linux Phase 1, PyPI/pip); observability (structured, machine-parseable logs to stdout; optional log file).
- **01-functional:** Transaction behavior (configurable; default all-or-nothing, rollback on failure). Plan and DDL order (valid execution order, dependencies respected). Connection lifecycle when credentials passed (dbconform opens, runs sync, closes). Target schema mandatory for schema-supporting DBs (e.g. PostgreSQL). Error handling: structured Error object identifying which objects failed and why. NOT NULL on column with NULLs: apply default if present, else error and require caller to backfill. Identifiers and quoting: follow target database rules (e.g. PostgreSQL double quotes, MariaDB backticks).
- **02-non-functional:** Dependencies: Phase 1 support latest LTS versions of SQLAlchemy and SQLModel.
- **docs/technical/00-libraries-packages.md:** Version policy (Phase 1) referencing 02-non-functional.
- **01-functional:** Target schema: for DBs without schemas (e.g. SQLite), target-schema argument may be omitted or ignored.
- **02-non-functional:** Documentation: public API must be documented (e.g. README and API reference).

### Changed
- **ConformError:** Now inherits from `Exception`, allowing `raise X from conform_error` and `except ConformError`. The API still returns it as a value; `isinstance(result, ConformError)` continues to work as before.
- **API rename:** `do_conform()` → `apply_changes()`; clearer name for applying schema changes. Docs and tests updated.
- **Internal naming:** CLI `_run` → `_run_subprocess`; `_get_container_cmd` → `_get_container_runtime_path`; `test_run` → `run_test_suite`; conform `_step_target` → `_step_target_for_error`; compare/diff `_dict_from` → `_build_dict_by_key`, `_fk_key` → `_foreign_key_key`; spelled-out abbrevs in `_build_table_diff`.
- **Package rename modelsync → dbconform:** Package, CLI, and env vars renamed to avoid confusion with Python sync/async. `modelsync` → `dbconform`; `ModelSync` → `DbConform`; `do_sync` → `do_conform` (later renamed to `apply_changes`); `SyncPlan` → `ConformPlan`; `SyncError` → `ConformError`; `SyncPlanBuilder` → `ConformPlanBuilder`; `SyncStep` → `ConformStep`. Env vars: `MODELSYNC_*` → `DBCONFORM_*`. PyPI package name will be `dbconform`.
- **Package rename:** The `dialect` subpackage was renamed to `sql_dialect` for clarity (DDL generation for SQL backends). Update imports from `dbconform.dialect` to `dbconform.sql_dialect`. Unit tests moved from `tests/unit/dialect/` to `tests/unit/sql_dialect/`. See docs/technical/02-architecture.md (Package layout).
- **Review (all docs):** Clarified and tightened wording; removed duplication; fixed typo ("is become" → "is to become"); overview tagline and single-sentence core function; in-scope as bullet list; feature list condensed; sync flow ordered API-first with CLI conditional; acceptance criteria merged into one required-coverage list; NFRs: Performance placeholder and non-functional acceptance criteria added.
