# Entry points and CLI

| File | Purpose |
|------|---------|
| `__init__.py` | Public exports |
| `conform.py` | `DbConform`, `AsyncDbConform` — compare/apply for ORM models (I/O; plan via `build_plan_from_schemas`) |
| `sql_conform.py` | Raw SQL path: scratch schema, then `build_plan_from_schemas` / apply |
| `cli.py` | Typer CLI: `test`, `dbt`, `diff`, `converge`, `version` |
| `errors.py` | `ConformError` |
| `options.py` | `ConformOptions` — the eight opt-in flags and their defaults, defined once |

**CLI commands:** [../indexes/cli.md](../indexes/cli.md) · **Routing:** compare/apply → [../routing.md](../routing.md) · **Index:** [INDEX.md](INDEX.md)
