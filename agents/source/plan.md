# `plan/` — diff → ordered steps → apply

| File | Key types / functions |
|------|----------------------|
| `builder.py` | `ConformPlanBuilder`, topological table ordering |
| `from_schemas.py` | `build_plan_from_schemas`, `tables_to_probe` — I/O-free plan from fetched schemas (FU-005) |
| `steps.py` | `ConformPlan`, step types (`CreateTableStep`, `RebuildTableStep`, …), `SkippedStep` |
| `apply.py` | `apply_plan`, `apply_plan_async`, transaction/savepoint execution |
| `skipped_policy.py` | Skip severity, stderr warnings, blocking skip detection |
| `not_null_backfill.py` | Multi-step ADD NOT NULL on non-empty tables |
| `skipped_types.py` | `SkippedCategory`, `SkippedSeverity` enums |

**Also read:** [../../docs/technical/03-transactions-and-savepoints.md](../../docs/technical/03-transactions-and-savepoints.md), DD-001 in [design-decisions.md](../../docs/technical/design-decisions.md) · **Tests:** `tests/unit/plan/` · **Index:** [INDEX.md](INDEX.md)
