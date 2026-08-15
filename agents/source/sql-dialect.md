# `sql_dialect/` — internal schema → DDL

| File | Purpose |
|------|---------|
| `base.py` | Abstract `Dialect` — type mapping, DDL generation |
| `sqlite.py` | SQLite dialect |
| `postgresql.py` | PostgreSQL dialect |
| `sqlite_rebuild.py` | SQLite table rebuild for CHECK/UNIQUE/FK adds |
| `check_expression.py` | CHECK constraint expression handling |
| `__init__.py` | `dialect_for_engine_name()` |

When changing SQLite behavior, also update [../../docs/technical/04-sqlite-vs-postgres-differences.md](../../docs/technical/04-sqlite-vs-postgres-differences.md) per `.cursor/rules/sqlite-dialect.mdc`.

**Tests:** `tests/unit/sql_dialect/` · **Index:** [INDEX.md](INDEX.md)
