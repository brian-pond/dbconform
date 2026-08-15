# CLI command index

| Command | Purpose |
|---------|---------|
| `dbconform version` | Installed version |
| `dbconform test run` | Full test suite (Postgres via container if available); `--coverage`, `--fail-under N` |
| `dbconform test check-container` | Verify Docker/Podman + Postgres image |
| `dbconform test postgres up/down/status` | Manual Postgres lifecycle |
| `dbconform dbt generate` | Generate dbt schema.yml from model classes |
| `dbconform diff` | Compare raw SQL files to PostgreSQL target (dry run) |
| `dbconform converge` | Apply diff to PostgreSQL target |

Subcommand groups show help when invoked without a subcommand (see `cli-conventions.mdc`).

**Source:** [../source/entry-points.md](../source/entry-points.md) · **Index:** [../INDEX.md](../INDEX.md)
