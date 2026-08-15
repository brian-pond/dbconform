"""
dbconform CLI: test workflow (container check, Postgres lifecycle, run tests).

See docs/requirements/01-functional.md (CLI scope) and .cursor/rules/cli-conventions.mdc.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as pkg_version
from pathlib import Path

try:
    import typer
except ImportError:
    print(
        "To enable the CLI, install dbconform with optional development packages:\n\tpip install dbconform[dev]",  # noqa: E501
        file=sys.stderr,
    )
    sys.exit(1)


from dbconform.sql_dialect.postgresql import try_connect_to_postgres

# Container constants (match tests/docker-compose.yml image)
POSTGRES_IMAGE = "postgres:16-alpine"
CONTAINER_NAME = "dbconform-postgres"
POSTGRES_PORT = 15432
POSTGRES_URL = f"postgresql://postgres:postgres@127.0.0.1:{POSTGRES_PORT}/postgres"
def _get_container_runtime_path_or_none() -> str | None:
    """Return docker or podman path if available, else None. Does not echo or exit."""
    cmd = os.environ.get("DBCONFORM_CONTAINER_CMD", "").strip()
    if cmd:
        return shutil.which(cmd)
    for name in ("docker", "podman"):
        path = shutil.which(name)
        if path:
            return path
    return None


def _get_container_runtime_path() -> str:
    """
    Return docker or podman binary path: DBCONFORM_CONTAINER_CMD, or first of docker/podman in PATH.
    Exits 1 with message if not found.
    """
    path = _get_container_runtime_path_or_none()
    if path:
        return path
    typer.echo(
        "Container runtime not found (docker/podman). Set DBCONFORM_CONTAINER_CMD or install Docker/Podman.",
        err=True,
    )
    raise typer.Exit(1)


def _run_subprocess(
    args: list[str],
    *,
    capture: bool = True,
    timeout: int | None = 120,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess:
    """Run a subprocess; return CompletedProcess. Raises on timeout.
    If env is set, it replaces the process env."""
    kwargs: dict = {"capture_output": capture, "text": True, "timeout": timeout}
    if env is not None:
        kwargs["env"] = env
    return subprocess.run(args, **kwargs)


# --- Root app ---
app = typer.Typer(
    name="dbconform",
    help="Conform database schema to models. Use 'test' for running tests and Postgres lifecycle.",
)


@app.callback(invoke_without_command=True)
def _main_callback(ctx: typer.Context) -> None:
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())
        raise typer.Exit(0)


@app.command("version")
def show_version() -> None:
    """
    Show the installed dbconform package version.

    See docs/requirements/02-non-functional.md (Deployment).
    """
    try:
        v = pkg_version("dbconform")
    except PackageNotFoundError:
        typer.echo(
            "dbconform package version is unknown (distribution not installed).",
            err=True,
        )
        raise typer.Exit(1)  # noqa: B904
    typer.echo(v)


# --- test group ---
test_app = typer.Typer(help="Test workflow: check container, Postgres up/down, run tests.")
app.add_typer(test_app, name="test")


@test_app.callback(invoke_without_command=True)
def _test_callback(ctx: typer.Context) -> None:
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())
        raise typer.Exit(0)


@test_app.command("check-container")
def check_container() -> None:
    """
    Verify container runtime and Postgres image: run a short-lived container, then remove it.
    Exit 0 on success; exit 1 with a clear message on failure
    (runtime not found, image pull, start).
    """
    runtime_path = _get_container_runtime_path()
    # --rm: remove when done. We use "sleep 2" (not pg_isready) because overriding CMD
    # prevents the image from starting Postgres, so pg_isready would have nothing to connect to.
    # This still verifies runtime + image pull + container start.
    proc = _run_subprocess(
        [runtime_path, "run", "--rm", POSTGRES_IMAGE, "sleep", "2"],
        timeout=30,
    )
    if proc.returncode == 0:
        typer.echo("Container runtime and Postgres image OK.")
        return
    stderr = (proc.stderr or "").strip().lower()
    if "pull" in stderr or "not found" in stderr or "does not exist" in stderr:
        typer.echo(f"Image pull failed: {proc.stderr or proc.stdout or 'unknown'}", err=True)
    else:
        typer.echo(f"Container start failed: {proc.stderr or proc.stdout or 'unknown'}", err=True)
    raise typer.Exit(1)


# --- test postgres subgroup ---
postgres_app = typer.Typer(help="Start or stop the long-lived Postgres container for tests.")
test_app.add_typer(postgres_app, name="postgres")


@postgres_app.callback(invoke_without_command=True)
def _postgres_callback(ctx: typer.Context) -> None:
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())
        raise typer.Exit(0)


def _container_exists(container_cmd: str) -> bool:
    """Return True if CONTAINER_NAME exists (running or stopped)."""
    proc = _run_subprocess([container_cmd, "ps", "-a", "-q", "-f", f"name={CONTAINER_NAME}"], timeout=5)
    return proc.returncode == 0 and bool(proc.stdout.strip())


def _container_running(container_cmd: str) -> bool:
    """Return True if CONTAINER_NAME is running (not just existing)."""
    proc = _run_subprocess([container_cmd, "ps", "-q", "-f", f"name={CONTAINER_NAME}"], timeout=5)
    return proc.returncode == 0 and bool(proc.stdout.strip())


def _psycopg_available() -> bool:
    """Return True if psycopg is installed (postgres extra)."""
    try:
        import psycopg  # noqa: F401

        return True
    except ImportError:
        return False


def _ensure_postgres_container_up(container_cmd: str) -> bool:
    """
    Ensure Postgres container is running. Start it if needed; wait for connection.
    Returns True if Postgres is ready at POSTGRES_URL; False on any failure.
    Cleans up partially-created containers on failure.
    """
    if _container_running(container_cmd):
        ok, _ = try_connect_to_postgres(POSTGRES_URL, timeout=3)
        return ok
    if _container_exists(container_cmd):
        _run_subprocess([container_cmd, "start", CONTAINER_NAME], timeout=10)
    else:
        proc = _run_subprocess(
            [
                container_cmd,
                "run",
                "-d",
                "--name",
                CONTAINER_NAME,
                "-p",
                f"{POSTGRES_PORT}:5432",
                "-e",
                "POSTGRES_PASSWORD=postgres",
                POSTGRES_IMAGE,
            ],
            timeout=300,
        )
        if proc.returncode != 0:
            _run_subprocess([container_cmd, "rm", "-f", CONTAINER_NAME], timeout=5)
            return False
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        ok, err_msg = try_connect_to_postgres(POSTGRES_URL, timeout=3)
        if ok:
            return True
        if err_msg and "password authentication failed" in err_msg:
            _run_subprocess([container_cmd, "stop", CONTAINER_NAME], timeout=10)
            _run_subprocess([container_cmd, "rm", "-f", CONTAINER_NAME], timeout=5)
            return False
        time.sleep(1)
    _run_subprocess([container_cmd, "stop", CONTAINER_NAME], timeout=10)
    _run_subprocess([container_cmd, "rm", "-f", CONTAINER_NAME], timeout=5)
    return False


def _teardown_postgres_container(container_cmd: str) -> None:
    """Stop and remove the Postgres container. Idempotent if it does not exist."""
    if not _container_exists(container_cmd):
        return
    _run_subprocess([container_cmd, "stop", CONTAINER_NAME], timeout=30)
    _run_subprocess([container_cmd, "rm", CONTAINER_NAME], timeout=10)


@postgres_app.command("up")
def postgres_up() -> None:
    """
    Start a long-lived Postgres container (name dbconform-postgres, port 15432).
    Prints DBCONFORM_TEST_POSTGRES_URL to set before running tests.
    """
    container_cmd = _get_container_runtime_path()
    if _container_exists(container_cmd):
        typer.echo(
            f"Container {CONTAINER_NAME} already exists. Run 'dbconform test postgres down' first.",
            err=True,
        )
        raise typer.Exit(1)
    proc = _run_subprocess(
        [
            container_cmd,
            "run",
            "-d",
            "--name",
            CONTAINER_NAME,
            "-p",
            f"{POSTGRES_PORT}:5432",
            "-e",
            "POSTGRES_PASSWORD=postgres",
            POSTGRES_IMAGE,
        ],
        timeout=300,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        # Remove partially-created container (podman may create then fail on port bind)
        _run_subprocess([container_cmd, "rm", "-f", CONTAINER_NAME], timeout=5)
        # Distinguish port conflict from container name conflict
        if "bind" in err and "already in use" in err:
            typer.echo(
                f"Port {POSTGRES_PORT} is already in use. "
                f"Stop the process using it, or run 'dbconform test postgres down' first.",
                err=True,
            )
        elif "already in use" in err or "Conflict" in err or "exists" in err:
            typer.echo(
                f"Container {CONTAINER_NAME} already exists. Run 'dbconform test postgres down' first.",
                err=True,
            )
        else:
            typer.echo(f"Start failed: {err}", err=True)
        raise typer.Exit(1)
    # Wait for Postgres to accept TCP connections with our password (up to 30s)
    ok, err_msg = try_connect_to_postgres(POSTGRES_URL, timeout=3)
    if err_msg == "psycopg not installed":
        typer.echo(f"Set: DBCONFORM_TEST_POSTGRES_URL={POSTGRES_URL}")
        typer.echo(
            "Run 'dbconform test run' to run tests. (Install [postgres] extra to verify connection at start.)"
        )
        return
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        ok, err_msg = try_connect_to_postgres(POSTGRES_URL, timeout=3)
        if ok:
            typer.echo(f"Set: DBCONFORM_TEST_POSTGRES_URL={POSTGRES_URL}")
            typer.echo("Connection verified (SELECT 1).")
            typer.echo("Run 'dbconform test run' to run tests.")
            return
        if err_msg and "password authentication failed" in err_msg:
            _run_subprocess([container_cmd, "stop", CONTAINER_NAME], timeout=10)
            _run_subprocess([container_cmd, "rm", CONTAINER_NAME], timeout=5)
            typer.echo(
                f"Port {POSTGRES_PORT} is in use by another Postgres (password rejected). "
                "Stop that service, then run 'dbconform test postgres up' again. "
                "Or use a different port by setting DBCONFORM_TEST_POSTGRES_URL "
                "to your own instance.",
                err=True,
            )
            raise typer.Exit(1)
        time.sleep(1)
    _run_subprocess([container_cmd, "stop", CONTAINER_NAME], timeout=10)
    _run_subprocess([container_cmd, "rm", CONTAINER_NAME], timeout=5)
    typer.echo(
        "Container did not accept connections in 30s; removed it. "
        f"If another process was using port {POSTGRES_PORT}, stop it and "
        "run 'dbconform test postgres up' again.",
        err=True,
    )
    raise typer.Exit(1)


@postgres_app.command("down")
def postgres_down() -> None:
    """Stop and remove the long-lived Postgres container. Idempotent if container does not exist."""
    container_cmd = _get_container_runtime_path()
    if not _container_exists(container_cmd):
        return  # idempotent: nothing to do, exit 0
    stop = _run_subprocess([container_cmd, "stop", CONTAINER_NAME], timeout=30)
    if stop.returncode != 0:
        typer.echo(f"Stop failed: {stop.stderr or stop.stdout or 'unknown'}", err=True)
        raise typer.Exit(1)
    rm = _run_subprocess([container_cmd, "rm", CONTAINER_NAME], timeout=10)
    if rm.returncode != 0:
        typer.echo(f"Remove failed: {rm.stderr or rm.stdout or 'unknown'}", err=True)
        raise typer.Exit(1)
    typer.echo("Container stopped and removed.")


@postgres_app.command("status")
def postgres_status() -> None:
    """
    Check that the long-lived Postgres container is running and accepting connections.
    Runs SELECT 1 inside the container via exec. Exit 0 on success;
    1 if container not running or query fails.
    """
    container_cmd = _get_container_runtime_path()
    if not _container_running(container_cmd):
        typer.echo(
            f"Container {CONTAINER_NAME} is not running. Run 'dbconform test postgres up' to start it.",
            err=True,
        )
        raise typer.Exit(1)
    proc = _run_subprocess(
        [
            container_cmd,
            "exec",
            CONTAINER_NAME,
            "psql",
            "-U",
            "postgres",
            "-d",
            "postgres",
            "-t",
            "-c",
            "SELECT 1",
        ],
        timeout=10,
    )
    if proc.returncode != 0:
        typer.echo(
            f"Query failed: {proc.stderr or proc.stdout or 'unknown'}",
            err=True,
        )
        raise typer.Exit(1)
    typer.echo("Postgres is running and accepting connections.")


def _coverage_args(fail_under: int | None) -> list[str]:
    """
    Return pytest-cov arguments, or exit 1 when pytest-cov is not installed.

    Branch coverage is on because the gaps this guards against are untaken
    branches (e.g. the `if raise_on_error:` arms), not unreached lines.
    See docs/technical/08-follow-up-work.md (FU-003).
    """
    try:
        import pytest_cov  # noqa: F401
    except ImportError:
        typer.echo(
            "Coverage requires pytest-cov. Install with: pip install -e '.[dev]'",
            err=True,
        )
        raise typer.Exit(1)  # noqa: B904
    args = ["--cov=dbconform", "--cov-branch", "--cov-report=term-missing"]
    if fail_under is not None:
        args.append(f"--cov-fail-under={fail_under}")
    return args


@test_app.command("run")
def run_test_suite(
    coverage: bool = typer.Option(
        False,
        "--coverage",
        "-c",
        help="Measure branch coverage of dbconform and print a term-missing report.",
    ),
    fail_under: int | None = typer.Option(
        None,
        "--fail-under",
        help="With --coverage, exit non-zero when total coverage is below this percentage.",
    ),
) -> None:
    """
    Run the test suite (pytest). Exit 0 if all pass; 1 on test failure.

    With [postgres] extra and container runtime: auto-starts Postgres, runs tests,
    stops container. Otherwise: runs SQLite tests only.

    Pass --coverage for a branch-coverage report (requires the [dev] extra).
    """
    if fail_under is not None and not coverage:
        typer.echo("--fail-under requires --coverage.", err=True)
        raise typer.Exit(1)
    pytest_args = _coverage_args(fail_under) if coverage else []

    pytest_env = dict(os.environ)
    container_cmd = _get_container_runtime_path_or_none()
    use_postgres = False

    if _psycopg_available() and container_cmd and _ensure_postgres_container_up(container_cmd):
        use_postgres = True
        pytest_env["DBCONFORM_TEST_POSTGRES_URL"] = POSTGRES_URL
        typer.echo("Postgres container started. Running tests...")

    pkg_root = Path(__file__).resolve().parent.parent.parent
    tests_dir = pkg_root / "tests"
    if not tests_dir.is_dir():
        typer.echo(f"Tests directory not found: {tests_dir}", err=True)
        raise typer.Exit(1)

    for key, value in pytest_env.items():
        os.environ[key] = value

    try:
        import pytest as pytest_module

        exit_code = pytest_module.main([str(tests_dir), "-v", "-rs", *pytest_args])
    finally:
        if use_postgres and container_cmd:
            _teardown_postgres_container(container_cmd)
            typer.echo("Postgres container stopped.")

    raise typer.Exit(exit_code)


# --- dbt group ---
dbt_app = typer.Typer(help="dbt integration: generate schema.yml from SQLAlchemy models.")
app.add_typer(dbt_app, name="dbt")


@dbt_app.callback(invoke_without_command=True)
def _dbt_callback(ctx: typer.Context) -> None:
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())
        raise typer.Exit(0)


def _load_model_class(spec: str) -> type:
    """
    Load a model class from a ``module.path:ClassName`` specifier.

    Raises ``typer.Exit(1)`` with a clear message on any import or attribute error.
    Traceability: docs/requirements/01-functional.md (BR-DBT-006).
    """
    import importlib

    if ":" not in spec:
        typer.echo(
            f"Invalid model specifier {spec!r}. Expected format: myapp.models:ClassName",
            err=True,
        )
        raise typer.Exit(1)

    module_path, class_name = spec.rsplit(":", 1)
    try:
        module = importlib.import_module(module_path)
    except ModuleNotFoundError as exc:
        typer.echo(f"Cannot import module {module_path!r}: {exc}", err=True)
        raise typer.Exit(1)  # noqa: B904

    cls = getattr(module, class_name, None)
    if cls is None:
        typer.echo(f"Class {class_name!r} not found in module {module_path!r}.", err=True)
        raise typer.Exit(1)
    return cls


@dbt_app.command("generate")
def dbt_generate(
    model_specs: list[str] = typer.Argument(
        ...,
        metavar="MODULE:CLASS",
        help=(
            "One or more model specifiers in the form 'myapp.models:ClassName'. "
            "The caller's virtualenv must include the models package."
        ),
    ),
    output: Path | None = typer.Option(
        None,
        "--output",
        "-o",
        help="Write unified schema.yml to FILE (default: print to stdout).",
    ),
    output_dir: Path | None = typer.Option(
        None,
        "--output-dir",
        help="Directory for per-model schema files. Use with --per-model.",
    ),
    per_model: bool = typer.Option(
        False,
        "--per-model",
        help="Write one <table>.schema.yml per model into --output-dir.",
    ),
) -> None:
    """
    Generate a dbt schema.yml from SQLAlchemy/SQLModel model classes.

    Requires the [dbt] extra: pip install 'dbconform[dbt]'

    Examples:

        dbconform dbt generate myapp.models:User --output schema.yml

        dbconform dbt generate myapp.models:User myapp.models:Order --output-dir ./models/ --per-model

    Traceability: docs/requirements/01-functional.md (BR-DBT-006).
    """
    try:
        from dbconform.integrations.dbt import generate_schema_yml
    except ImportError:
        typer.echo(
            "The [dbt] extra is required. Install with: pip install 'dbconform[dbt]'",
            err=True,
        )
        raise typer.Exit(1)  # noqa: B904

    if not model_specs:
        typer.echo("At least one MODEL:CLASS specifier is required.", err=True)
        raise typer.Exit(1)

    models = [_load_model_class(spec) for spec in model_specs]

    try:
        result = generate_schema_yml(
            models,
            output_path=output,
            output_dir=output_dir,
            per_model=per_model,
        )
    except ValueError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1)  # noqa: B904

    if result is not None:
        typer.echo(result, nl=False)


# --- diff command (raw SQL source) ---


@app.command("diff")
def diff_command(
    target: str = typer.Option(
        ...,
        "--target",
        "-t",
        help="PostgreSQL connection URL (e.g., postgresql://user:pass@host/db).",
    ),
    expected_sql: list[Path] | None = typer.Option(
        None,
        "--expected-sql",
        help="One or more .sql files in explicit order (mutually exclusive with --expected-sql-dir).",
    ),
    expected_sql_dir: Path | None = typer.Option(
        None,
        "--expected-sql-dir",
        help="Directory containing .sql files, sorted alphanumerically.",
    ),
    target_schema: str = typer.Option(
        "public",
        "--schema",
        "-s",
        help="Target schema to compare against (default: public).",
    ),
    allow_drop_extra_tables: bool = typer.Option(
        False,
        "--allow-drop-extra-tables",
        help="Include DROP TABLE steps for tables in DB but not in SQL files.",
    ),
    allow_drop_extra_columns: bool = typer.Option(
        False,
        "--allow-drop-extra-columns",
        help="Include DROP COLUMN steps for extra columns.",
    ),
    output: Path | None = typer.Option(
        None,
        "--output",
        "-o",
        help="Write DDL to file instead of stdout.",
    ),
) -> None:
    """
    Compare raw SQL DDL files to a PostgreSQL target and show the diff.

    Uses a scratch schema to parse the DDL files, then compares to the target schema.
    Outputs the DDL steps needed to bring the target into parity.

    Examples:

        dbconform diff --expected-sql 001-tables.sql 002-indexes.sql --target postgresql://localhost/mydb

        dbconform diff --expected-sql-dir ./schema/ --target postgresql://localhost/mydb --output diff.sql

    Traceability: docs/requirements/03-raw-sql-expected.md (BR-SQL-001, BR-SQL-010).
    """
    from dbconform.errors import ConformError
    from dbconform.sql_conform import (
        SqlSourceError,
        UnsupportedDialectError,
        compare_from_sql,
    )

    if (expected_sql is None) == (expected_sql_dir is None):
        typer.echo(
            "Provide exactly one of --expected-sql or --expected-sql-dir.",
            err=True,
        )
        raise typer.Exit(1)

    try:
        result = compare_from_sql(
            sql_files=expected_sql,
            sql_dir=expected_sql_dir,
            target_url=target,
            target_schema=target_schema,
            allow_drop_extra_tables=allow_drop_extra_tables,
            allow_drop_extra_columns=allow_drop_extra_columns,
        )
    except SqlSourceError as e:
        typer.echo(f"SQL source error: {e}", err=True)
        raise typer.Exit(1)  # noqa: B904
    except UnsupportedDialectError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(1)  # noqa: B904

    if isinstance(result, ConformError):
        typer.echo(f"Comparison error: {result}", err=True)
        raise typer.Exit(1)

    plan = result
    if not plan.steps and not plan.extra_tables and not plan.skipped_steps:
        typer.echo("No differences found. Target schema matches SQL files.")
        return

    ddl_lines: list[str] = []
    if plan.steps:
        ddl_lines.append("-- DDL to apply:")
        for step in plan.steps:
            if step.sql:
                ddl_lines.append(f"-- {step.description}")
                ddl_lines.append(step.sql)
                ddl_lines.append("")

    if plan.extra_tables:
        ddl_lines.append("-- Extra tables (in DB but not in SQL files):")
        for table in plan.extra_tables:
            ddl_lines.append(f"--   {table}")
        ddl_lines.append("")

    if plan.skipped_steps:
        ddl_lines.append("-- Skipped steps (blocked by safety flags):")
        for skip in plan.skipped_steps:
            ddl_lines.append(f"--   [{skip.severity.value}] {skip.category.value}: {skip.description}")
        ddl_lines.append("")

    ddl_output = "\n".join(ddl_lines)

    if output:
        output.write_text(ddl_output, encoding="utf-8")
        typer.echo(f"DDL written to {output}")
    else:
        typer.echo(ddl_output)


@app.command("converge")
def converge_command(
    target: str = typer.Option(
        ...,
        "--target",
        "-t",
        help="PostgreSQL connection URL (e.g., postgresql://user:pass@host/db).",
    ),
    expected_sql: list[Path] | None = typer.Option(
        None,
        "--expected-sql",
        help="One or more .sql files in explicit order (mutually exclusive with --expected-sql-dir).",
    ),
    expected_sql_dir: Path | None = typer.Option(
        None,
        "--expected-sql-dir",
        help="Directory containing .sql files, sorted alphanumerically.",
    ),
    target_schema: str = typer.Option(
        "public",
        "--schema",
        "-s",
        help="Target schema to compare against (default: public).",
    ),
    allow_drop_extra_tables: bool = typer.Option(
        False,
        "--allow-drop-extra-tables",
        help="Include DROP TABLE steps for tables in DB but not in SQL files.",
    ),
    allow_drop_extra_columns: bool = typer.Option(
        False,
        "--allow-drop-extra-columns",
        help="Include DROP COLUMN steps for extra columns.",
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        "-n",
        help="Show what would be done without applying changes.",
    ),
    apply: bool = typer.Option(
        False,
        "--apply",
        help="Skip confirmation prompt and apply changes.",
    ),
    log_file: Path | None = typer.Option(
        None,
        "--log-file",
        help="Append JSON log lines to this file.",
    ),
) -> None:
    """
    Compare raw SQL DDL files to a PostgreSQL target and apply the diff.

    Uses a scratch schema to parse the DDL files, compares to the target schema,
    then applies the DDL to bring the target into parity.

    By default, prompts for confirmation before applying. Use --apply to skip.
    Use --dry-run to see what would be done without applying.

    Examples:

        dbconform converge --expected-sql-dir ./schema/ --target postgresql://localhost/mydb

        dbconform converge --expected-sql-dir ./schema/ --target postgresql://localhost/mydb --apply

        dbconform converge --expected-sql-dir ./schema/ --target postgresql://localhost/mydb --dry-run

    Traceability: docs/requirements/03-raw-sql-expected.md (BR-SQL-001, BR-SQL-010).
    """
    from dbconform.errors import ConformError
    from dbconform.sql_conform import (
        SqlSourceError,
        UnsupportedDialectError,
        compare_from_sql,
        converge_from_sql,
    )

    if (expected_sql is None) == (expected_sql_dir is None):
        typer.echo(
            "Provide exactly one of --expected-sql or --expected-sql-dir.",
            err=True,
        )
        raise typer.Exit(1)

    try:
        plan_result = compare_from_sql(
            sql_files=expected_sql,
            sql_dir=expected_sql_dir,
            target_url=target,
            target_schema=target_schema,
            allow_drop_extra_tables=allow_drop_extra_tables,
            allow_drop_extra_columns=allow_drop_extra_columns,
        )
    except SqlSourceError as e:
        typer.echo(f"SQL source error: {e}", err=True)
        raise typer.Exit(1)  # noqa: B904
    except UnsupportedDialectError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(1)  # noqa: B904

    if isinstance(plan_result, ConformError):
        typer.echo(f"Comparison error: {plan_result}", err=True)
        raise typer.Exit(1)

    plan = plan_result
    if not plan.steps:
        typer.echo("No changes needed. Target schema already matches SQL files.")
        return

    typer.echo(f"Found {len(plan.steps)} change(s) to apply:")
    for step in plan.steps:
        typer.echo(f"  - {step.description}")

    if plan.extra_tables:
        typer.echo(f"\nExtra tables in DB (not in SQL files): {len(plan.extra_tables)}")
        for table in plan.extra_tables:
            typer.echo(f"  - {table}")

    if plan.skipped_steps:
        typer.echo(f"\nSkipped steps (blocked by safety flags): {len(plan.skipped_steps)}")
        for skip in plan.skipped_steps:
            typer.echo(f"  - [{skip.severity.value}] {skip.category.value}: {skip.description}")

    if dry_run:
        typer.echo("\n--dry-run: No changes applied.")
        return

    if not apply:
        confirm = typer.confirm("\nApply these changes?", default=False)
        if not confirm:
            typer.echo("Aborted.")
            raise typer.Exit(0)

    typer.echo("\nApplying changes...")

    try:
        result = converge_from_sql(
            sql_files=expected_sql,
            sql_dir=expected_sql_dir,
            target_url=target,
            target_schema=target_schema,
            allow_drop_extra_tables=allow_drop_extra_tables,
            allow_drop_extra_columns=allow_drop_extra_columns,
            emit_log=True,
            log_file=str(log_file) if log_file else None,
            raise_on_error=False,
        )
    except SqlSourceError as e:
        typer.echo(f"SQL source error: {e}", err=True)
        raise typer.Exit(1)  # noqa: B904

    if isinstance(result, ConformError):
        typer.echo(f"\nConverge failed: {result}", err=True)
        raise typer.Exit(1)

    typer.echo(f"\nSuccess: Applied {len(result.steps)} change(s).")


def main() -> None:
    """Entry point for the dbconform script."""
    app()


if __name__ == "__main__":
    main()
