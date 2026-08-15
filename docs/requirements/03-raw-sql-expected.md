# Raw SQL as Expected Schema Source

**Tracking:** [GitHub #13](https://github.com/brian-pond/dbconform/issues/13)

This document specifies requirements for using raw PostgreSQL DDL files as the Expected schema source, enabling dbconform to converge databases for projects that don't use SQLAlchemy/SQLModel.

## Overview

Projects that define their schema in raw SQL files cannot use dbconform's existing model-based API. This feature adds support for an ordered set of `.sql` files as the Expected side, using a scratch schema approach to parse and introspect the DDL.

**Primary interface:** CLI (this feature targets non-Python workflows where the library API is not applicable).

## BR-SQL-001: CLI arguments for SQL file input

The CLI accepts raw SQL files as the Expected schema source via two mutually exclusive options:

- `--expected-sql FILE [FILE ...]` — One or more `.sql` files in explicit order.
- `--expected-sql-dir DIR` — A directory; files are sorted alphanumerically (e.g., `001-types.sql`, `002-tables.sql`).

When either option is provided, the model-based `--model` argument must not be used (mutually exclusive).

### Examples

```bash
# Explicit file list
dbconform diff \
  --expected-sql 001-party.sql 002-item.sql 003-purchasing.sql \
  --target postgresql://localhost/mydb

# Directory with alphanumeric sort
dbconform diff \
  --expected-sql-dir ./schema/ \
  --target postgresql://localhost/mydb
```

## BR-SQL-002: Scratch schema approach

Rather than parsing PostgreSQL DDL directly, dbconform uses a scratch schema to build the Expected model:

1. **Create scratch schema** — Generate a unique schema name (e.g., `dbconform_scratch_<uuid>`) in the target database.
2. **Apply SQL files** — Execute the SQL files in order against the scratch schema (with `search_path` set appropriately).
3. **Introspect scratch schema** — Use existing introspection logic to build the Expected model.
4. **Diff** — Compare the introspected Expected model against the target schema.
5. **Cleanup** — Drop the scratch schema with `CASCADE`.

This approach ensures 100% fidelity with PostgreSQL's own parser and leverages dbconform's existing introspection code.

### Rationale

- PostgreSQL DDL has a long tail of syntax (partial indexes, expression indexes, custom types, etc.). Parsing it correctly is a large undertaking.
- The scratch schema approach reuses existing introspection paths, guaranteeing apples-to-apples comparison.
- A scratch *schema* (not database) avoids requiring `CREATE DATABASE` privileges; only `CREATE SCHEMA` is needed.

## BR-SQL-003: SQL file execution scope

**Critical safety invariant:** SQL files are executed **only** against the scratch schema, never the target.

- The SQL files may contain DML (e.g., `INSERT` statements for seed data). This DML executes in the scratch schema and is discarded when the schema is dropped.
- The target schema receives only the generated DDL diff from the comparison—never DML from the source files.
- dbconform does not compare or synchronize row data; it is strictly a schema convergence tool.

## BR-SQL-004: Supported DDL objects

The following PostgreSQL objects are supported when present in SQL files:

| Object | Supported | Notes |
|--------|-----------|-------|
| Tables | Yes | Including all column options |
| Columns | Yes | Types, nullability, defaults, GENERATED |
| Primary keys | Yes | |
| Unique constraints | Yes | |
| Foreign keys | Yes | |
| Check constraints | Yes | |
| Indexes | Yes | Including partial, expression, GIN/GiST |
| ENUM types | Partial | Columns using ENUMs work when the type already exists in target; automatic `CREATE TYPE` not yet implemented |
| Functions | Yes | `CREATE FUNCTION` / `CREATE OR REPLACE FUNCTION` |
| Table/column comments | Yes | `COMMENT ON` |

**Out of scope (for this feature):**
- Triggers (future consideration)
- Views (future consideration)
- Sequences (standalone; identity columns are supported via tables)
- Extensions (`CREATE EXTENSION`)
- Roles/permissions

## BR-SQL-005: File ordering requirements

- **Explicit list (`--expected-sql`)**: Files are applied in the order specified on the command line.
- **Directory (`--expected-sql-dir`)**: Files are sorted alphanumerically by filename. Only files with `.sql` extension are included.
- File ordering must respect dependencies (e.g., type definitions before tables that use them, referenced tables before foreign keys). This is the user's responsibility; dbconform does not reorder files.

## BR-SQL-006: Error handling

| Error condition | Behavior |
|-----------------|----------|
| File not found | Exit with error, message includes filename |
| SQL syntax error | Exit with error, message includes filename and PostgreSQL error (line number when available) |
| Scratch schema creation fails | Exit with error (e.g., insufficient privileges) |
| Dependency error (e.g., FK to missing table) | Exit with error, message includes filename and PostgreSQL error |
| Target connection failure | Exit with error |

On any error, dbconform attempts to drop the scratch schema before exiting (best-effort cleanup).

## BR-SQL-007: Scratch schema cleanup

- The scratch schema is dropped with `DROP SCHEMA ... CASCADE` after introspection completes (success or failure).
- If dbconform is interrupted (e.g., SIGINT), it should attempt cleanup via a signal handler.
- If cleanup fails (e.g., connection lost), the orphan schema remains. Users can manually drop schemas matching `dbconform_scratch_*`.

## BR-SQL-008: Privilege requirements

To use raw SQL file mode, the database user must have:

- `CREATE` privilege on the target database (to create the scratch schema)
- Sufficient privileges to execute the DDL in the SQL files (e.g., `CREATE TYPE` if files include custom types)
- `DROP` privilege on schemas they own (for cleanup)

The user does **not** need `CREATE DATABASE` privilege.

## BR-SQL-009: PostgreSQL only

Raw SQL file support is PostgreSQL-specific. The scratch schema approach relies on PostgreSQL's schema isolation model.

- Using `--expected-sql` or `--expected-sql-dir` with a non-PostgreSQL target URL is an error.
- Future consideration: SQLite support via attached database (different mechanism; out of scope for this feature).

## BR-SQL-010: CLI commands supported

The following CLI commands accept the raw SQL options:

| Command | Description |
|---------|-------------|
| `dbconform diff` | Compare Expected (from SQL files) to target; output diff |
| `dbconform converge` | Compare and apply changes (with confirmation) |

Existing flags apply as normal:
- `--allow-drop-extra-tables`, `--allow-drop-extra-columns`, etc.
- `--dry-run` / `--apply`
- `--output` for DDL script output

## BR-SQL-011: Library API (secondary)

While CLI is the primary interface for this feature, a library API is also provided for programmatic use:

```python
from dbconform import compare_from_sql, converge_from_sql
from pathlib import Path

# Explicit file list
plan = compare_from_sql(
    sql_files=[Path("001-party.sql"), Path("002-item.sql")],
    target_url="postgresql://localhost/mydb",
    target_schema="public",
)

# Directory
plan = compare_from_sql(
    sql_dir=Path("./schema/"),
    target_url="postgresql://localhost/mydb",
    target_schema="public",
)

# Apply changes
result = converge_from_sql(
    sql_dir=Path("./schema/"),
    target_url="postgresql://localhost/mydb",
    target_schema="public",
)
```

The library handles scratch schema lifecycle internally.

## Acceptance criteria

- [ ] `dbconform diff --expected-sql` accepts one or more SQL files and produces a valid diff
- [ ] `dbconform diff --expected-sql-dir` accepts a directory and sorts files alphanumerically
- [ ] Scratch schema is created, used for introspection, and dropped (visible in logs at debug level)
- [ ] SQL files containing DML execute successfully (DML runs in scratch only)
- [ ] `CREATE TYPE ... AS ENUM` in SQL files is correctly introspected and diffed
- [ ] `CREATE FUNCTION` in SQL files is correctly introspected and diffed
- [ ] SQL syntax errors report the filename and PostgreSQL error message
- [ ] Using `--expected-sql` with a non-PostgreSQL target URL produces a clear error
- [ ] Scratch schema cleanup occurs even on error (best-effort)
- [ ] Existing `--allow-*` flags work correctly with SQL file input
