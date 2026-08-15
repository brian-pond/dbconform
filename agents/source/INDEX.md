# Source package index

Canonical imports use subpackages below. The `schema/` package is a **backward-compatibility re-export** — prefer `internal`, `adapters`, `compare` for new code.

| Package | One-line role | Detail |
|---------|---------------|--------|
| Entry points, CLI | Public API and Typer CLI | [entry-points.md](entry-points.md) |
| `internal/` | Neutral schema types (frozen dataclasses) | [internal.md](internal.md) |
| `adapters/` | ORM models → internal schema | [adapters.md](adapters.md) |
| `compare/` | Live DB reflection and diff | [compare.md](compare.md) |
| `plan/` | Diff → ordered steps → apply | [plan.md](plan.md) |
| `sql_dialect/` | Internal schema → DDL | [sql-dialect.md](sql-dialect.md) |
| `sql_source/` | Raw SQL file loading, scratch schema | [sql-source.md](sql-source.md) |
| `integrations/dbt/` | Optional dbt `schema.yml` generation | [integrations-dbt.md](integrations-dbt.md) |
| `schema/` | Compatibility re-exports | [schema-compat.md](schema-compat.md) |

**Task routing:** [../routing.md](../routing.md) · **Index:** [../INDEX.md](../INDEX.md)
