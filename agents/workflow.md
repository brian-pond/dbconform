# How to work here

Documentation-driven development. Before changing behavior:

1. Read the relevant doc under `docs/requirements/` — see [indexes/requirements.md](indexes/requirements.md).
2. State which section or `BR-XXX-NNN` identifier you are implementing.
3. If requirements are missing or ambiguous, **ask** — do not infer.
4. Add docstring traceability to new/changed functions.
5. Update requirement docs (and [CHANGELOG](../docs/requirements/CHANGELOG.md)) when behavior changes.

**Cursor rules** (always-on and file-specific) live in `.cursor/rules/` — see [indexes/cursor-rules.md](indexes/cursor-rules.md).

## Tests

```bash
cd /home/sysop/projects/python/dbconform && uv run dbconform test run 2>&1
```

Do not use raw `pytest` for full-suite runs unless debugging a single test. See [tests/TESTS_README.md](../tests/TESTS_README.md) and [indexes/tests.md](indexes/tests.md).

Add `--coverage` (optionally `--fail-under N`) for a branch-coverage report — useful when the change adds a conditional path.

**Linting:** Ruff (`pyproject.toml`). **Package manager:** uv.

**README vs internal docs:** `docs/` is for maintainers and agents only. Do not reference `docs/` paths in README.md.

**Index:** [INDEX.md](INDEX.md)
