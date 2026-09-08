# AGENTS.md — dbconform

Guide for AI agents. End-user docs: [README.md](README.md).

**Do not load this file’s old monolithic content.** Use the split docs below — open only what your task needs.

## Environment & sandbox

Agents here usually run **inside a sandbox**. Some failures report themselves as host
misconfiguration but are artifacts of that sandbox. Do not try to "fix" the host.

| Symptom | Reality |
|---------|---------|
| `Bad owner or permissions on /etc/ssh/ssh_config.d/20-systemd-ssh-proxy.conf` on any `git` remote operation | **False alarm.** Host permissions are correct. Do not `chmod`, `chown`, or edit anything under `/etc/ssh/`. |
| `uv` fails: `Could not acquire lock ... Read-only file system ... /home/sysop/.cache/uv` | Sandbox has a read-only uv cache. `uv run` may be unavailable; read values from files directly instead of shelling out. |

When a command fails in a way that implies the workstation is broken, suspect the sandbox
first and say so — do not recommend privileged repair commands.

## Git & publishing

**Do not push to GitHub.** No tags, branches, or releases; no `git push`, no `gh release create`.
Brian handles all pushing and PyPI publishing himself. Local commits and local tags are fine
when asked for; getting them to the remote is his step, not yours.

## Start here

→ **[agents/INDEX.md](agents/INDEX.md)** — task router and quick maps

## Common entry points

| Need | Doc |
|------|-----|
| Project summary & pipeline | [agents/overview.md](agents/overview.md) |
| How to work (tests, docs-first) | [agents/workflow.md](agents/workflow.md) |
| Change specific behavior | [agents/routing.md](agents/routing.md) |
| Navigate `src/dbconform/` | [agents/source/INDEX.md](agents/source/INDEX.md) |
| Requirements / `BR-*` | [agents/indexes/requirements.md](agents/indexes/requirements.md) |
| Technical / architecture | [agents/indexes/technical.md](agents/indexes/technical.md) |

Full index tables (tests, CLI, cursor rules, repo layout, constraints) live under [agents/](agents/INDEX.md).
