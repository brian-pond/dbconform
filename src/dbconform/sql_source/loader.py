"""
SQL file loading: explicit list and directory-with-sort modes.

See docs/requirements/03-raw-sql-expected.md (BR-SQL-001, BR-SQL-005).
"""

from __future__ import annotations

from pathlib import Path


class SqlFileNotFoundError(Exception):
    """Raised when a specified SQL file does not exist (BR-SQL-006)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        super().__init__(f"SQL file not found: {path}")


def load_sql_files(paths: list[Path]) -> list[tuple[Path, str]]:
    """
    Load SQL files from an explicit ordered list.

    Args:
        paths: List of paths to .sql files in the order they should be applied.

    Returns:
        List of (path, content) tuples in the same order.

    Raises:
        SqlFileNotFoundError: If any file does not exist.

    Traceability: BR-SQL-001, BR-SQL-005 (explicit file list ordering).
    """
    result: list[tuple[Path, str]] = []
    for path in paths:
        path = Path(path)
        if not path.is_file():
            raise SqlFileNotFoundError(path)
        content = path.read_text(encoding="utf-8")
        result.append((path, content))
    return result


def load_sql_dir(directory: Path) -> list[tuple[Path, str]]:
    """
    Load all .sql files from a directory, sorted alphanumerically by filename.

    Args:
        directory: Path to directory containing .sql files.

    Returns:
        List of (path, content) tuples sorted by filename.

    Raises:
        SqlFileNotFoundError: If directory does not exist or contains no .sql files.

    Traceability: BR-SQL-001, BR-SQL-005 (directory with alphanumeric sort).
    """
    directory = Path(directory)
    if not directory.is_dir():
        raise SqlFileNotFoundError(directory)

    sql_files = sorted(directory.glob("*.sql"), key=lambda p: p.name)
    if not sql_files:
        raise SqlFileNotFoundError(directory)

    return load_sql_files(sql_files)
