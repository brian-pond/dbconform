# Key design constraints

- **Safe by default:** no DROP TABLE/COLUMN unless opted in; blocking skipped steps prevent apply.
- **`compare()` vs `apply_changes()`:** compare returns errors; apply raises by default (DD-001).
- **Internal schema is immutable** — frozen dataclasses, dialect-agnostic comparison.
- **Dependency-ordered DDL** — tables before FKs; topological sort in plan builder.
- **SQLite constraint limits** — rebuild table or skip (configurable).
- **PostgreSQL `target_schema`** is mandatory for model-based conform on PostgreSQL.

**Design decisions:** [indexes/technical.md](indexes/technical.md) · **Index:** [INDEX.md](INDEX.md)
