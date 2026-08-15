# Repository layout

```
dbconform/
├── AGENTS.md                 ← thin router → agents/INDEX.md
├── agents/                   ← AI agent docs (this folder)
├── README.md                 ← external user documentation
├── pyproject.toml            ← package metadata, deps, ruff, scripts
├── uv.lock
├── Makefile
│
├── src/dbconform/            ← application source (see source/INDEX.md)
│
├── tests/
│   ├── TESTS_README.md       ← test organization
│   ├── conftest.py           ← shared pytest fixtures
│   ├── shared_models.py      ← SQLModel fixtures (not collected)
│   ├── unit/                 ← no real DB; mirrors architecture
│   └── integration/          ← SQLite + PostgreSQL (Docker/Podman)
│
├── docs/
│   ├── requirements/         ← what the system must do (source of truth)
│   ├── technical/            ← architecture, design decisions, how-to
│   └── scratch/              ← sample SQL, experiments (not requirements)
│
├── .cursor/rules/            ← persistent AI/editor rules (.mdc)
└── scratch/                  ← local dev scratch (gitignored patterns may apply)
```

**Source detail:** [source/INDEX.md](source/INDEX.md) · **Index:** [INDEX.md](INDEX.md)
