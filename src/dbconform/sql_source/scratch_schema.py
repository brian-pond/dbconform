"""
Scratch schema manager: create, populate, and clean up a temporary PostgreSQL schema.

Uses a scratch schema (not database) to parse DDL via PostgreSQL itself, avoiding
the complexity of a custom DDL parser. The scratch schema is created in the target
database, SQL files are executed against it, and it is dropped after introspection.

See docs/requirements/03-raw-sql-expected.md (BR-SQL-002, BR-SQL-003, BR-SQL-007, BR-SQL-008).
"""

from __future__ import annotations

import signal
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Self

from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError

if TYPE_CHECKING:
    from collections.abc import Generator


class SqlExecutionError(Exception):
    """
    Raised when SQL execution fails in the scratch schema.

    Includes filename and PostgreSQL error message for context (BR-SQL-006).
    """

    def __init__(self, path: Path, pg_error: str, *, line_hint: str | None = None) -> None:
        self.path = path
        self.pg_error = pg_error
        self.line_hint = line_hint
        msg = f"SQL error in {path.name}: {pg_error}"
        if line_hint:
            msg += f" (near {line_hint})"
        super().__init__(msg)


class ScratchSchemaError(Exception):
    """Raised when scratch schema creation or cleanup fails (BR-SQL-006)."""

    pass


class ScratchSchemaManager:
    """
    Manages the lifecycle of a scratch PostgreSQL schema.

    The scratch schema is used to:
    1. Execute raw SQL files (DDL + any DML) in isolation
    2. Introspect the resulting schema to build the Expected model
    3. Clean up after comparison completes

    Critical safety invariant (BR-SQL-003): SQL files execute ONLY against the
    scratch schema, never the target schema.

    Usage:
        with ScratchSchemaManager(connection) as manager:
            manager.execute_sql_files(sql_files)
            # introspect manager.schema_name
        # schema is automatically dropped on exit

    Traceability: BR-SQL-002, BR-SQL-003, BR-SQL-007, BR-SQL-008.
    """

    SCHEMA_PREFIX = "dbconform_scratch_"

    def __init__(self, connection: Connection) -> None:
        """
        Initialize the scratch schema manager.

        Args:
            connection: SQLAlchemy Connection to the target PostgreSQL database.
                       Must have CREATE SCHEMA privilege.
        """
        self._connection = connection
        self._schema_name: str | None = None
        self._original_handler: signal.Handlers | None = None

    @property
    def schema_name(self) -> str:
        """Return the scratch schema name. Raises if not yet created."""
        if self._schema_name is None:
            raise ScratchSchemaError("Scratch schema not created; use as context manager")
        return self._schema_name

    def _generate_schema_name(self) -> str:
        """Generate a unique scratch schema name using UUID4 hex."""
        return f"{self.SCHEMA_PREFIX}{uuid.uuid4().hex}"

    def _create_schema(self) -> None:
        """Create the scratch schema in the target database."""
        self._schema_name = self._generate_schema_name()
        try:
            self._connection.execute(
                text(f'CREATE SCHEMA "{self._schema_name}"')
            )
            self._connection.commit()
        except SQLAlchemyError as e:
            self._schema_name = None
            raise ScratchSchemaError(f"Failed to create scratch schema: {e}") from e

    def _drop_schema(self) -> None:
        """Drop the scratch schema with CASCADE. Best-effort; logs but doesn't raise."""
        if self._schema_name is None:
            return
        try:
            self._connection.execute(
                text(f'DROP SCHEMA IF EXISTS "{self._schema_name}" CASCADE')
            )
            self._connection.commit()
        except SQLAlchemyError:
            pass
        finally:
            self._schema_name = None

    def _install_signal_handler(self) -> None:
        """Install SIGINT handler to attempt cleanup on interrupt (BR-SQL-007)."""
        def _cleanup_on_signal(signum: int, frame: object) -> None:
            self._drop_schema()
            if self._original_handler not in (signal.SIG_IGN, signal.SIG_DFL, None):
                # Call original handler if it was a callable
                if callable(self._original_handler):
                    self._original_handler(signum, frame)
            raise KeyboardInterrupt

        try:
            self._original_handler = signal.signal(signal.SIGINT, _cleanup_on_signal)
        except (ValueError, OSError):
            pass

    def _restore_signal_handler(self) -> None:
        """Restore original SIGINT handler."""
        if self._original_handler is not None:
            try:
                signal.signal(signal.SIGINT, self._original_handler)
            except (ValueError, OSError):
                pass
            self._original_handler = None

    def __enter__(self) -> Self:
        """Create scratch schema and install signal handler."""
        self._create_schema()
        self._install_signal_handler()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: object,
    ) -> None:
        """Drop scratch schema and restore signal handler."""
        self._restore_signal_handler()
        self._drop_schema()

    def execute_sql_files(self, sql_files: list[tuple[Path, str]]) -> None:
        """
        Execute SQL files against the scratch schema.

        Sets search_path to the scratch schema before executing, ensuring all
        objects are created there. DML in the files executes in the scratch
        schema and is discarded when the schema is dropped.

        Args:
            sql_files: List of (path, content) tuples from load_sql_files/load_sql_dir.

        Raises:
            SqlExecutionError: If any SQL statement fails, with filename and error context.

        Traceability: BR-SQL-003 (SQL executes only against scratch schema).
        """
        if self._schema_name is None:
            raise ScratchSchemaError("Scratch schema not created; use as context manager")

        self._connection.execute(
            text(f'SET search_path TO "{self._schema_name}"')
        )

        for path, content in sql_files:
            try:
                self._connection.execute(text(content))
                self._connection.commit()
            except SQLAlchemyError as e:
                error_msg = str(e.orig) if hasattr(e, "orig") and e.orig else str(e)
                line_hint = _extract_line_hint(error_msg)
                raise SqlExecutionError(path, error_msg, line_hint=line_hint) from e

    def reset_search_path(self) -> None:
        """Reset search_path to public (call after introspection if needed)."""
        self._connection.execute(text("SET search_path TO public"))


def _extract_line_hint(error_msg: str) -> str | None:
    """
    Extract line number hint from PostgreSQL error message if available.

    PostgreSQL errors often include "LINE N:" in the message.
    """
    import re

    match = re.search(r"LINE\s+(\d+)", error_msg, re.IGNORECASE)
    if match:
        return f"line {match.group(1)}"
    return None


@contextmanager
def scratch_schema_context(
    connection: Connection,
) -> Generator[ScratchSchemaManager, None, None]:
    """
    Context manager for scratch schema lifecycle.

    Convenience wrapper around ScratchSchemaManager.

    Example:
        with scratch_schema_context(conn) as manager:
            manager.execute_sql_files(files)
            # introspect manager.schema_name
    """
    with ScratchSchemaManager(connection) as manager:
        yield manager
