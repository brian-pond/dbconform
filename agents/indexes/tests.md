# Test layout index

| Path | Mirrors | Examples |
|------|---------|----------|
| `tests/unit/internal/` | Internal schema | `test_types.py` |
| `tests/unit/adapters/` | Adapters | `test_model_schema.py`, `test_sa_to_neutral.py` |
| `tests/unit/compare/` | Compare / diff | `test_diff.py` |
| `tests/unit/plan/` | Plan builder, skips, backfill, I/O-free plan | `test_builder.py`, `test_from_schemas.py`, `test_skipped_policy.py` |
| `tests/unit/sql_dialect/` | Dialect DDL | `test_sqlite.py`, `test_postgresql.py` |
| `tests/unit/sql_source/` | Raw SQL loading | `test_loader.py` |
| `tests/unit/integrations/` | dbt | `test_dbt_generate.py` |
| `tests/integration/` | End-to-end with real DB | `test_compare_simple_model.py`, `test_sql_source.py` |
| `tests/unit/` (top level) | Facade behavior | `test_conform_drift.py`, `test_conform_options.py`, `test_errors.py` |

Fixtures: `tests/integration/conftest.py` (`empty_sqlite_db`, `empty_postgres_db`, `empty_db`).

**Run tests:** see [../workflow.md](../workflow.md) · **Index:** [../INDEX.md](../INDEX.md)
