"""
Unit tests for SQL file loading.

Traceability: docs/requirements/03-raw-sql-expected.md (BR-SQL-001, BR-SQL-005, BR-SQL-006).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from dbconform.sql_source.loader import (
    SqlFileNotFoundError,
    load_sql_dir,
    load_sql_files,
)


class TestLoadSqlFiles:
    """Tests for load_sql_files() with explicit file list."""

    def test_load_single_file(self, tmp_path: Path) -> None:
        """Load a single SQL file returns (path, content) tuple."""
        sql_file = tmp_path / "schema.sql"
        sql_file.write_text("CREATE TABLE foo (id INT);", encoding="utf-8")

        result = load_sql_files([sql_file])

        assert len(result) == 1
        assert result[0][0] == sql_file
        assert result[0][1] == "CREATE TABLE foo (id INT);"

    def test_load_multiple_files_preserves_order(self, tmp_path: Path) -> None:
        """Multiple files are loaded in the order specified."""
        file_a = tmp_path / "a.sql"
        file_b = tmp_path / "b.sql"
        file_c = tmp_path / "c.sql"

        file_a.write_text("-- A", encoding="utf-8")
        file_b.write_text("-- B", encoding="utf-8")
        file_c.write_text("-- C", encoding="utf-8")

        result = load_sql_files([file_c, file_a, file_b])

        assert [r[0].name for r in result] == ["c.sql", "a.sql", "b.sql"]
        assert [r[1] for r in result] == ["-- C", "-- A", "-- B"]

    def test_file_not_found_raises(self, tmp_path: Path) -> None:
        """Missing file raises SqlFileNotFoundError with path context (BR-SQL-006)."""
        missing = tmp_path / "missing.sql"

        with pytest.raises(SqlFileNotFoundError) as exc_info:
            load_sql_files([missing])

        assert exc_info.value.path == missing
        assert "missing.sql" in str(exc_info.value)

    def test_empty_list_returns_empty(self) -> None:
        """Empty file list returns empty result."""
        result = load_sql_files([])
        assert result == []

    def test_utf8_content(self, tmp_path: Path) -> None:
        """UTF-8 content is preserved."""
        sql_file = tmp_path / "unicode.sql"
        content = "-- Überprüfung: ñoño 日本語"
        sql_file.write_text(content, encoding="utf-8")

        result = load_sql_files([sql_file])

        assert result[0][1] == content


class TestLoadSqlDir:
    """Tests for load_sql_dir() with directory and alphanumeric sort."""

    def test_alphanumeric_sort(self, tmp_path: Path) -> None:
        """Files are sorted alphanumerically by filename (BR-SQL-005)."""
        (tmp_path / "003-indexes.sql").write_text("-- 3", encoding="utf-8")
        (tmp_path / "001-types.sql").write_text("-- 1", encoding="utf-8")
        (tmp_path / "002-tables.sql").write_text("-- 2", encoding="utf-8")

        result = load_sql_dir(tmp_path)

        assert [r[0].name for r in result] == [
            "001-types.sql",
            "002-tables.sql",
            "003-indexes.sql",
        ]
        assert [r[1] for r in result] == ["-- 1", "-- 2", "-- 3"]

    def test_only_sql_extension(self, tmp_path: Path) -> None:
        """Only .sql files are included; other files are ignored."""
        (tmp_path / "schema.sql").write_text("-- SQL", encoding="utf-8")
        (tmp_path / "README.md").write_text("# Readme", encoding="utf-8")
        (tmp_path / "data.json").write_text("{}", encoding="utf-8")

        result = load_sql_dir(tmp_path)

        assert len(result) == 1
        assert result[0][0].name == "schema.sql"

    def test_directory_not_found_raises(self, tmp_path: Path) -> None:
        """Missing directory raises SqlFileNotFoundError (BR-SQL-006)."""
        missing_dir = tmp_path / "missing"

        with pytest.raises(SqlFileNotFoundError) as exc_info:
            load_sql_dir(missing_dir)

        assert exc_info.value.path == missing_dir

    def test_empty_directory_raises(self, tmp_path: Path) -> None:
        """Directory with no .sql files raises SqlFileNotFoundError."""
        (tmp_path / "README.md").write_text("# Empty", encoding="utf-8")

        with pytest.raises(SqlFileNotFoundError) as exc_info:
            load_sql_dir(tmp_path)

        assert exc_info.value.path == tmp_path

    def test_subdirectories_ignored(self, tmp_path: Path) -> None:
        """Subdirectories are not traversed (only top-level .sql files)."""
        (tmp_path / "schema.sql").write_text("-- top level", encoding="utf-8")
        subdir = tmp_path / "subdir"
        subdir.mkdir()
        (subdir / "nested.sql").write_text("-- nested", encoding="utf-8")

        result = load_sql_dir(tmp_path)

        assert len(result) == 1
        assert result[0][0].name == "schema.sql"
