# Follow-Up Work

**Date**: 2026-08-15
**Status**: All items resolved 2026-08-15
**Context**: Recommendations arising from the code review refactor completed 2026-08-15 (deduplication, dead code, shared abstractions). The refactor itself is done and recorded in [docs/requirements/CHANGELOG.md](../requirements/CHANGELOG.md); this document tracks what was deliberately left undone, ranked by leverage.

Each item states the problem, the evidence, and the action taken.

---

## FU-001: Options object for the eight `allow_*` flags

**Status**: Resolved 2026-08-15 (non-breaking).

**Priority**: High — this is the cause of the duplication the refactor treated as a symptom.

**Problem**: Eight comparison flags (`allow_drop_extra_tables`, `allow_drop_extra_columns`, `allow_drop_extra_constraints`, `allow_shrink_column`, `allow_sqlite_table_rebuild`, `report_extra_tables`, `allow_not_null_backfill`, `backfill_sentinel_timestamps`) are declared and forwarded by hand at every layer. `allow_drop_extra_tables` alone appears **14 times** in `conform.py`, across four method signatures and their pass-through call sites, and again in `sql_conform.py` and `plan/builder.py`.

Nothing structurally prevents a new flag being added to `compare()` and forgotten in `apply_changes()`, or added to the sync class and forgotten in the async one. The defaults are also duplicated per signature, so they can silently diverge.

**Resolution**: `ConformOptions` (`src/dbconform/options.py`) is a frozen, slotted dataclass holding the eight flags and their defaults in one place — the only place they are now written. `compare()`, `apply_changes()`, `compare_from_sql()`, `converge_from_sql()`, and `ConformPlanBuilder` take `options=` plus `**flag_overrides`, so the individual keywords still work unchanged and no release is broken. `ConformOptions.resolve()` merges the two forms (keywords win) and raises `TypeError` naming the valid flags when a keyword is not a known option, so a misspelling fails loudly rather than being absorbed by `**kwargs`. Adding a flag now means editing one dataclass. See [01-functional](../requirements/01-functional.md) (Opt-in flags).

---

## FU-002: Async error-handling asymmetry and duplicated method bodies

**Status**: Resolved 2026-08-15.

**Priority**: High — a correctness gap, not only a tidiness one.

**Problem**: `AsyncDbConform.apply_changes` wraps only its **credentials** branch in `try`/`except`. The caller-supplied-connection branch has no handler, so an unexpected exception propagates raw from there, while the sync equivalent converts it to `ConformError`. Behavior therefore depends on which constructor argument was used.

This was confirmed while fixing the `ConformError` re-wrapping bug: of the four regression tests added in `tests/unit/test_conform_drift.py`, three failed before the fix and the async caller-connection one passed, precisely because that branch never reaches a handler.

Both `AsyncDbConform.compare` and `AsyncDbConform.apply_changes` also duplicate their entire body once per branch (caller connection vs. credentials), which is what let the two drift apart.

**Resolution**: `AsyncDbConform._run_with_connection()` holds the branch (caller connection vs. engine from credentials) and takes the body as a coroutine, so `compare()` and `apply_changes()` each contain one copy of their logic and one `try`/`except` covering both branches. `_apply_with_connection()` holds the apply flow. `DbConform` gained the same two seams, so the sync and async facades now differ only in `await`. Regression tests in `tests/unit/test_conform_drift.py` assert that an unexpected apply-stage exception becomes a `ConformError` on the async caller-connection branch, both raising and returning.

---

## FU-003: No coverage measurement

**Status**: Resolved 2026-08-15.

**Priority**: Medium — cheapest guard against recurrence.

**Problem**: There is no `pytest-cov` dependency and no coverage configuration in `pyproject.toml`. The `ConformError` re-wrapping bug survived because every test asserting `ConformError.plan` after `apply_changes()` passed `raise_on_error=False` — the branch that returns rather than raises. The default path was entirely uncovered, and nothing reported that.

**Resolution**: `pytest-cov` added to the `[dev]` extra, with `[tool.coverage.run] branch = true` in `pyproject.toml` — branch coverage matters more than line coverage here, since the gaps are in `if raise_on_error:` arms. `dbconform test run --coverage` prints a term-missing report; `--fail-under N` turns a coverage floor into a non-zero exit for CI. Coverage stays off by default so ordinary runs are unaffected. See [00-libraries-packages.md](00-libraries-packages.md).

---

## FU-004: `ConformError.plan` is inconsistent between entry paths

**Status**: Resolved 2026-08-15.

**Priority**: Medium.

**Problem**: `sql_conform.py` sets `apply_err.plan = plan` before raising or returning an apply-time failure. `conform.py` does not — `apply_plan()` constructs the `ConformError` with no plan, and the model path never attaches one. So drift-time failures carry a plan on both paths, but apply-time failures carry one only on the raw-SQL path.

**Resolution**: `plan` is documented as **present whenever a plan was built**. `apply_plan()` / `apply_plan_async()` attach the plan to the `ConformError` they return, which is the one place both entry paths pass through; the manual assignment in `sql_conform.py` is gone. `plan` is `None` only when the failure preceded the plan (connection failure or an error during compare). The `ConformError` docstring and [01-functional](../requirements/01-functional.md) (Error handling) state the contract.

---

## FU-005: Sync/async structural split

**Status**: Resolved 2026-08-15.

**Priority**: Low urgency, high effort — the deferred root fix.

**Problem**: `DbConform` and `AsyncDbConform` mirror each other. The 2026-08-15 refactor removed the duplicated apply helpers (about 180 lines) but left the two compare orchestrations parallel, because the sync/async distinction is threaded through the I/O calls inside them. FU-002 narrowed the mirrored surface to `_compare_with_connection` and `_apply_with_connection`, but did not remove it.

**Resolution**: Plan building is I/O-free. `build_plan_from_schemas()` (`src/dbconform/plan/from_schemas.py`) takes already-fetched expected and actual schemas plus row-probe results and returns a `ConformPlan`; `tables_to_probe()` names the tables to probe. Both facades now contain only connection handling, reflection, probing, and awaits — they share `_ingest_from_connection()` for model ingestion and call the same plan builder. The raw-SQL path (`_build_plan_from_sql`) uses the same functions after the scratch schema is reflected. Adding a third backend or entry path does not require a third copy of diff/plan logic. See [02-architecture.md](02-architecture.md) (Shared boundaries).

---

## FU-006: Largest untouched modules

**Status**: Resolved 2026-08-15 (lint debt only; the modules were not split).

**Priority**: Low.

`cli.py` (818 lines) and `sql_dialect/postgresql.py` (715 lines) are now the two largest modules and were out of scope for the review. `cli.py` holds nearly all remaining Ruff debt: the `B008` findings are the standard `typer.Option(...)`-in-defaults pattern (arguably a permanent per-file ignore rather than a fix), alongside genuine `I001` import-ordering issues. Two `SIM102` findings remain in `integrations/dbt/_generate.py`.

**Resolution**: `[tool.ruff.lint.per-file-ignores]` now scopes `B008` to `src/dbconform/cli.py` — the typer pattern is intentional, and suppressing it per file keeps real findings visible. The `I001` findings in `cli.py` and both `SIM102` findings in `integrations/dbt/_generate.py` are fixed. `src/` is Ruff-clean; splitting the two large modules remains unnecessary for now.

---

## FU-007: `pyproject.toml` version out of sync with commitizen

**Status**: Resolved 2026-08-15.

**Problem**: `[project] version` was `1.1.0` while `[tool.commitizen] version` was `1.0.7`. Because `version_files = ["pyproject.toml:^version"]` and commitizen bumps from its **own** recorded version, the next `cz bump` would have computed `1.0.8` and written it over the `1.1.0`, effectively downgrading the published version. `1.1.0` had been hand-edited without updating commitizen.

**Resolution**: `[tool.commitizen] version` set to `1.1.0`. Recorded here because the failure mode is silent — nothing warns when the two keys diverge, and the damage only appears at release time. Prefer `cz bump` over hand-editing the version. See [00-libraries-packages.md](00-libraries-packages.md).
