# Follow-Up Work

**Date**: 2026-08-15
**Status**: Open
**Context**: Recommendations arising from the code review refactor completed 2026-08-15 (deduplication, dead code, shared abstractions). The refactor itself is done and recorded in [docs/requirements/CHANGELOG.md](../requirements/CHANGELOG.md); this document tracks what was deliberately left undone, ranked by leverage.

None of the items below are attempted. Each states the problem, the evidence, and the suggested action.

---

## FU-001: Options object for the eight `allow_*` flags

**Priority**: High — this is the cause of the duplication the refactor treated as a symptom.

**Problem**: Eight comparison flags (`allow_drop_extra_tables`, `allow_drop_extra_columns`, `allow_drop_extra_constraints`, `allow_shrink_column`, `allow_sqlite_table_rebuild`, `report_extra_tables`, `allow_not_null_backfill`, `backfill_sentinel_timestamps`) are declared and forwarded by hand at every layer. `allow_drop_extra_tables` alone appears **14 times** in `conform.py`, across four method signatures and their pass-through call sites, and again in `sql_conform.py` and `plan/builder.py`.

Nothing structurally prevents a new flag being added to `compare()` and forgotten in `apply_changes()`, or added to the sync class and forgotten in the async one. The defaults are also duplicated per signature, so they can silently diverge.

**Action**: Introduce a frozen `ConformOptions` dataclass (`slots=True`) carrying the eight flags with their defaults in one place. Accept it as a single optional keyword on `compare()` / `apply_changes()`. Removes roughly 200 lines of plumbing.

**Caution**: The flags are part of the public keyword API. Either keep accepting the individual keywords and build the options object internally, or treat the change as breaking and schedule it for 2.0.

---

## FU-002: Async error-handling asymmetry and duplicated method bodies

**Priority**: High — a correctness gap, not only a tidiness one.

**Problem**: `AsyncDbConform.apply_changes` wraps only its **credentials** branch in `try`/`except`. The caller-supplied-connection branch has no handler, so an unexpected exception propagates raw from there, while the sync equivalent converts it to `ConformError`. Behavior therefore depends on which constructor argument was used.

This was confirmed while fixing the `ConformError` re-wrapping bug: of the four regression tests added in `tests/unit/test_conform_drift.py`, three failed before the fix and the async caller-connection one passed, precisely because that branch never reaches a handler.

Both `AsyncDbConform.compare` and `AsyncDbConform.apply_changes` also duplicate their entire body once per branch (caller connection vs. credentials), which is what let the two drift apart.

**Action**: Extract an inner coroutine that takes an `AsyncConnection` and holds the single copy of the logic; have both branches call it and share one `try`/`except`. Fixes the asymmetry and the duplication together.

---

## FU-003: No coverage measurement

**Priority**: Medium — cheapest guard against recurrence.

**Problem**: There is no `pytest-cov` dependency and no coverage configuration in `pyproject.toml`. The `ConformError` re-wrapping bug survived because every test asserting `ConformError.plan` after `apply_changes()` passed `raise_on_error=False` — the branch that returns rather than raises. The default path was entirely uncovered, and nothing reported that.

**Action**: Add `pytest-cov` (see [.cursor/rules/libraries-packages.mdc](../../.cursor/rules/libraries-packages.mdc) before changing dependencies) and wire a coverage report into `dbconform test run`. Branch coverage matters more than line coverage here, since the gaps are in `if raise_on_error:` arms.

---

## FU-004: `ConformError.plan` is inconsistent between entry paths

**Priority**: Medium.

**Problem**: `sql_conform.py` sets `apply_err.plan = plan` before raising or returning an apply-time failure. `conform.py` does not — `apply_plan()` constructs the `ConformError` with no plan, and the model path never attaches one. So drift-time failures carry a plan on both paths, but apply-time failures carry one only on the raw-SQL path.

**Action**: Decide whether `plan` is documented as "present whenever a plan was built" (then attach it in `conform.py` too, or inside `plan/apply.py`) or strictly "present for blocking-skip failures" (then remove the raw-SQL assignment). Update the `ConformError` docstring and 01-functional (Error handling) to match whichever is chosen.

---

## FU-005: Sync/async structural split

**Priority**: Low urgency, high effort — the deferred root fix.

**Problem**: `DbConform` and `AsyncDbConform` mirror each other. The 2026-08-15 refactor removed the duplicated apply helpers (about 180 lines) but left the two compare orchestrations parallel, because the sync/async distinction is threaded through the I/O calls inside them.

**Action**: Make plan building fully I/O-free — a function taking already-fetched model and database schemas plus the row-probe results — so each facade contains only connection handling and awaits. Larger than a cleanup commit; worth doing before adding a third backend or a third entry path.

---

## FU-006: Largest untouched modules

**Priority**: Low.

`cli.py` (818 lines) and `sql_dialect/postgresql.py` (715 lines) are now the two largest modules and were out of scope for the review. `cli.py` holds nearly all remaining Ruff debt: the `B008` findings are the standard `typer.Option(...)`-in-defaults pattern (arguably a permanent per-file ignore rather than a fix), alongside genuine `I001` import-ordering issues. Two `SIM102` findings remain in `integrations/dbt/_generate.py`.

**Action**: If the `typer` `B008` pattern is intentional, add a scoped `per-file-ignores` entry for `cli.py` so the real findings are not buried.

---

## FU-007: `pyproject.toml` version out of sync with commitizen

**Status**: Resolved 2026-08-15.

**Problem**: `[project] version` was `1.1.0` while `[tool.commitizen] version` was `1.0.7`. Because `version_files = ["pyproject.toml:^version"]` and commitizen bumps from its **own** recorded version, the next `cz bump` would have computed `1.0.8` and written it over the `1.1.0`, effectively downgrading the published version. `1.1.0` had been hand-edited without updating commitizen.

**Resolution**: `[tool.commitizen] version` set to `1.1.0`. Recorded here because the failure mode is silent — nothing warns when the two keys diverge, and the damage only appears at release time. Prefer `cz bump` over hand-editing the version. See [00-libraries-packages.md](00-libraries-packages.md).
