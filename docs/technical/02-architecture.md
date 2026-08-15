# Architecture (high level)

High-level data flow for comparing code models to a live database and producing a conform plan. See [docs/requirements/01-functional.md](../requirements/01-functional.md) for required behavior.

## Core functions

dbconform is organized around four distinct functions:

1. **Internal schema** — Defines a neutral, library-agnostic representation of a SQL table's schema (tables, columns, constraints, indexes). No dependency on SQLAlchemy, Django, or other ORMs.
2. **Adapters (ingest)** — Take well-known third-party models (SQLAlchemy, SQLModel; later Django, Tortoise, Piccolo) and produce the dbconform internal schema. Ingestion is **read-only**: we do not modify the caller's model classes or their `__table__` / columns. Column defaults from models are turned into SQL fragments for DDL; see [05-model-column-defaults.md](05-model-column-defaults.md) for behavior and an incident record (Python `date` defaults vs PostgreSQL). For SQLModel support scope and testing strategy, see [06-regarding-sql-model-support.md](06-regarding-sql-model-support.md).
3. **Compare** — Reflect a live database into the database-side internal schema and compare it to the model-side internal schema; produce a structured diff (added, removed, modified).
4. **DDL generation** — From the comparison result, build an ordered plan and generate dialect-specific DDL to bring the target database into parity with the model.

The following diagram and sections describe how these functions are wired together.

**Package layout:** The codebase is organized as subpackages under `dbconform`: `internal` (neutral schema types and type names), `adapters` (third-party model → internal), `compare` (DB reflection and diff), `plan` (diff → ordered steps, plus `apply` which executes a plan), and `sql_dialect` (steps → DDL; includes `sqlite_rebuild` for SQLite table-rebuild logic when adding constraints). The `schema` package is a **deprecated** backward-compatibility re-export of the public API from internal, adapters, and compare. Nothing under `src/` imports from it, tests use the canonical packages, and it is scheduled for removal in 2.0. Import from `dbconform.internal`, `dbconform.adapters`, and `dbconform.compare` instead.

**Shared boundaries between packages:**

| Shared symbol | Defined in | Used by | Why |
|---|---|---|---|
| `adapters.extract_table_def` | `adapters/model_schema.py` | adapters (model ingestion), compare (reflection) | Both sides build a `TableDef` from a SQLAlchemy `Table`; only the type-resolution strategy differs |
| `sql_dialect.dialect_for_engine_name` | `sql_dialect/__init__.py` | conform, compare | Single place mapping a SQLAlchemy dialect name to a dbconform `Dialect` |
| `plan.apply` | `plan/apply.py` | `conform.py` (models), `sql_conform.py` (raw SQL) | Both entry paths execute plans with identical transaction, logging, and error-mapping semantics |
| `options.ConformOptions` | `options.py` | conform, sql_conform, plan builder | One definition of the eight opt-in flags and their defaults, so signatures cannot diverge (08-follow-up-work FU-001) |
| `plan.build_plan_from_schemas` | `plan/from_schemas.py` | `conform.py` (models), `sql_conform.py` (raw SQL) | I/O-free diff + plan from already-fetched schemas and row-probe results, so sync/async facades contain only connection handling and awaits (08-follow-up-work FU-005) |

**Apply pipeline:** `plan/apply.py` owns plan execution for both entry paths. `executable_steps()` filters out report-only steps; `step_statements()` dispatches per step type (`RebuildTableStep` → dialect rebuild sequence, `CreateFunctionStep` → executed whole because function bodies contain semicolons, everything else → `sql` split on `;`); `apply_plan()` / `apply_plan_async()` wrap the run in a transaction or savepoint. Row probing for NOT NULL backfill (`probe_tables_with_rows`) and apply-step JSON logging (`emit_apply_log`) live here too. See [design-decisions.md](design-decisions.md) DD-003 for why `CreateFunctionStep` is handled on both paths although only the SQL-source path emits it.

## Internal schema: design goals

The **internal schema** is dbconform’s intermediate representation of SQL schema. Its overarching goal:

- **Lightweight, frozen/immutable** — Table, Column, Index, Constraint (and related types) are minimal, immutable structures, so they are easy to compare, hash, and pass around without side effects. The current implementation uses frozen dataclasses (e.g. `@dataclass(frozen=True)`); the design requirement is immutability and minimal surface, not a specific Python mechanism.
- **Lingua franca** — A single representation that sits between **ORMs** (SQLAlchemy, SQLModel, Django, Tortoise, Piccolo) and **databases** (SQLite, PostgreSQL, MariaDB). Each side adapts to or from this representation; the core compare/diff and migration-generation logic speaks only the internal schema.
- **Analogous roles in other ecosystems:**
  - **AST** in compilers: universal intermediate representation between frontends (languages) and backends (targets).
  - **OpenAPI** for REST APIs: language- and implementation-agnostic contract for APIs.
  - **Protocol Buffers** as an IDL: neutral, well-defined schema for serialization and RPC.
- **Minimal, ORM-agnostic, DB-agnostic** — Only what is needed for **comparison and migration generation**. No ORM or database specifics; those are handled by adapters (model → internal) and dialects (internal → DDL / reflection → internal).

Keeping the internal schema minimal and immutable ensures it remains a stable, auditable basis for diff and plan building.

```mermaid
flowchart LR
  subgraph inputs [Inputs]
    Models[Code models\nSQLAlchemy / SQLModel /\nDjango / Tortoise / Piccolo]
    DB[(Live DB)]
  end
  subgraph internal [Internal schema]
    MS[ModelSchema]
    DS[DatabaseSchema]
  end
  subgraph core [Core]
    Diff[SchemaDiffer]
    Plan[ConformPlanBuilder]
  end
  subgraph output [Output]
    PlanOut[ConformPlan]
  end
  Models --> MS
  DB --> DS
  MS --> Diff
  DS --> Diff
  Diff --> Plan
  MS --> Plan
  DS --> Plan
  Plan --> PlanOut
```

- **ModelSchema** / **DatabaseSchema**: Internal schema (lightweight, frozen/immutable) representation of tables, columns, constraints, and indexes so the two sides can be compared by name/identity. See "Internal schema: design goals" above.
- **SchemaDiffer**: Compares model-side internal schema to database-side internal schema; produces added, removed, modified, and extra (unmanaged) tables.
- **ConformPlanBuilder**: Builds an ordered list of DDL and data-operation steps from the diff, with dependency-safe ordering and configurable drop behavior. For SQLite, when adding CHECK/UNIQUE/FK constraints to existing tables, emits `RebuildTableStep` (table rebuild) when `allow_sqlite_table_rebuild=True`; otherwise records skipped steps in `plan.skipped_steps`.
- **DbConform** (facade): Library entry point; accepts connection or credentials and target schema, exposes `compare()` returning a **ConformPlan**. The plan includes `steps`, `extra_tables`, and `skipped_steps` (steps that could not be applied, e.g. SQLite constraint add when rebuild is disabled). Both facades split connection handling from work: `_run_with_connection()` resolves caller connection vs. credentials once; `_compare_with_connection()` / `_apply_with_connection()` hold I/O (reflect, probe, apply) and await. Diff and plan construction live in `build_plan_from_schemas()` and are shared with the raw-SQL path (08-follow-up-work FU-002, FU-005).

## Types

Column types are represented in the internal schema as **data_type_name** (a string on `ColumnDef`). Two explicit resolution strategies feed the same neutral vocabulary:

1. **Model ingestion → internal** (`_ingest_model_column_type`): SQLAlchemy column types are mapped to neutral names by class name (INTEGER, VARCHAR(n), JSONB, BLOB, etc.). This path does **not** compile types with the target dialect, so models may declare dialect-specific types (e.g. `postgresql.BYTEA`) and still ingest correctly when the conform target is another backend (BYTEA → neutral BLOB). When the conform target connection dialect is known, it is passed as `model_type_dialect` so `TypeDecorator` subclasses resolve via `load_dialect_impl()` (GitHub #10); without it, `TypeDecorator` uses its `impl`. Optionally, the backend Dialect's **normalize_reflected_table** rewrites the table so model-side strings match reflected-side normalization (e.g. SERIAL/nextval handling).
2. **Reflection → internal** (`_reflect_column_type`): Reflected columns are compiled with the connection dialect (`column.type.compile(reflection_dialect)`), producing platform type strings. The backend Dialect's **normalize_reflected_table** and **to_neutral_type** then rewrite columns to the same neutral strings as ingestion (e.g. `CHARACTER VARYING(255)` → `VARCHAR(255)`, SERIAL/nextval → `default=None`, `autoincrement=True`).
3. **Neutral → DDL**: When generating SQL, each Dialect maps **data_type_name** to platform-specific DDL (e.g. SQLite maps `JSONB` → `JSON`; PostgreSQL maps INTEGER + autoincrement PK → SERIAL, `BLOB` → `BYTEA`, `JSONB` → `JSONB`, `TIMESTAMPTZ` → `TIMESTAMPTZ`). Shared parsing (e.g. VARCHAR length) lives on the base Dialect (`_parse_varchar_length`).

Do not use the reflection compile path for model ingestion: compiling dialect-specific model types against the wrong backend fails (e.g. `BYTEA` on SQLite) and `TypeDecorator` names are not visible to the compiler without `load_dialect_impl`.

Neutral vocabulary includes distinct types where backends differ: e.g. `JSON` vs `JSONB`, `TIMESTAMP` vs `TIMESTAMPTZ`, and `BLOB` (binary) mapped per dialect.

A single neutral type set and per-dialect “to neutral” / “to DDL” mapping keeps comparison and DDL generation consistent and makes adding a new backend (e.g. MariaDB) a matter of implementing one Dialect.
