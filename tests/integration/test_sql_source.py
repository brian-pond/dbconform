"""
Integration tests for raw SQL source support.

Tests scratch schema lifecycle, SQL file execution, and compare/converge operations
using sample PostgreSQL DDL files.

Traceability: docs/requirements/03-raw-sql-expected.md (BR-SQL-001 through BR-SQL-011).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from dbconform.errors import ConformError
from dbconform.sql_conform import (
    SqlSourceError,
    UnsupportedDialectError,
    compare_from_sql,
    converge_from_sql,
)
from dbconform.sql_source import ScratchSchemaManager, load_sql_files


class TestScratchSchemaLifecycle:
    """Tests for scratch schema creation and cleanup (BR-SQL-002, BR-SQL-007)."""

    def test_scratch_schema_created_and_cleaned_up(
        self, empty_postgres_db: tuple[str, str]
    ) -> None:
        """Scratch schema is created on enter and dropped on exit."""
        url, _schema = empty_postgres_db
        engine = create_engine(url)

        with engine.connect() as conn:
            with ScratchSchemaManager(conn) as manager:
                schema_name = manager.schema_name
                assert schema_name.startswith("dbconform_scratch_")

                result = conn.execute(
                    text(
                        "SELECT schema_name FROM information_schema.schemata "
                        "WHERE schema_name = :name"
                    ),
                    {"name": schema_name},
                )
                assert result.fetchone() is not None

            result = conn.execute(
                text(
                    "SELECT schema_name FROM information_schema.schemata "
                    "WHERE schema_name = :name"
                ),
                {"name": schema_name},
            )
            assert result.fetchone() is None

        engine.dispose()

    def test_scratch_schema_cleaned_up_on_error(
        self, empty_postgres_db: tuple[str, str]
    ) -> None:
        """Scratch schema is dropped even when an exception occurs inside the context."""
        url, _schema = empty_postgres_db
        engine = create_engine(url)
        schema_name: str | None = None

        with engine.connect() as conn:
            try:
                with ScratchSchemaManager(conn) as manager:
                    schema_name = manager.schema_name
                    raise ValueError("Simulated error")
            except ValueError:
                pass

            assert schema_name is not None
            result = conn.execute(
                text(
                    "SELECT schema_name FROM information_schema.schemata "
                    "WHERE schema_name = :name"
                ),
                {"name": schema_name},
            )
            assert result.fetchone() is None

        engine.dispose()


class TestSqlFileExecution:
    """Tests for SQL file execution in scratch schema (BR-SQL-003)."""

    def test_ddl_executes_in_scratch_schema(
        self, empty_postgres_db: tuple[str, str], tmp_path: Path
    ) -> None:
        """DDL statements create objects in scratch schema, not public."""
        url, _schema = empty_postgres_db
        engine = create_engine(url)

        sql_file = tmp_path / "schema.sql"
        sql_file.write_text(
            "CREATE TABLE test_table (id BIGINT PRIMARY KEY, name TEXT);",
            encoding="utf-8",
        )

        with engine.connect() as conn:
            with ScratchSchemaManager(conn) as manager:
                files = load_sql_files([sql_file])
                manager.execute_sql_files(files)

                result = conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = :schema AND table_name = 'test_table'"
                    ),
                    {"schema": manager.schema_name},
                )
                assert result.fetchone() is not None

                result = conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = 'public' AND table_name = 'test_table'"
                    )
                )
                assert result.fetchone() is None

        engine.dispose()

    def test_dml_executes_in_scratch_only(
        self, empty_postgres_db: tuple[str, str], tmp_path: Path
    ) -> None:
        """DML (INSERT) executes in scratch schema; data is discarded on cleanup."""
        url, _schema = empty_postgres_db
        engine = create_engine(url)

        sql_file = tmp_path / "schema.sql"
        sql_file.write_text(
            """
            CREATE TABLE items (id BIGINT PRIMARY KEY, name TEXT);
            INSERT INTO items (id, name) VALUES (1, 'Test');
            """,
            encoding="utf-8",
        )

        with engine.connect() as conn:
            with ScratchSchemaManager(conn) as manager:
                files = load_sql_files([sql_file])
                manager.execute_sql_files(files)

                result = conn.execute(
                    text(f'SELECT COUNT(*) FROM "{manager.schema_name}".items')
                )
                assert result.scalar() == 1

        engine.dispose()

    def test_sql_syntax_error_includes_filename(
        self, empty_postgres_db: tuple[str, str], tmp_path: Path
    ) -> None:
        """SQL syntax error includes filename context (BR-SQL-006)."""
        url, _schema = empty_postgres_db
        engine = create_engine(url)

        sql_file = tmp_path / "bad_syntax.sql"
        sql_file.write_text("CREATE TABL broken (", encoding="utf-8")

        from dbconform.sql_source.scratch_schema import SqlExecutionError

        with engine.connect() as conn:
            with ScratchSchemaManager(conn) as manager:
                files = load_sql_files([sql_file])
                with pytest.raises(SqlExecutionError) as exc_info:
                    manager.execute_sql_files(files)

                assert exc_info.value.path == sql_file
                assert "bad_syntax.sql" in str(exc_info.value)

        engine.dispose()


class TestCompareFromSql:
    """Tests for compare_from_sql() (BR-SQL-010, BR-SQL-011)."""

    def test_compare_empty_target_shows_creates(
        self, empty_postgres_db: tuple[str, str], tmp_path: Path
    ) -> None:
        """Comparing SQL files to empty target produces CREATE steps."""
        url, schema = empty_postgres_db

        sql_file = tmp_path / "schema.sql"
        sql_file.write_text(
            "CREATE TABLE users (id BIGINT PRIMARY KEY, email TEXT NOT NULL);",
            encoding="utf-8",
        )

        result = compare_from_sql(
            sql_files=[sql_file],
            target_url=url,
            target_schema=schema,
        )

        assert not isinstance(result, ConformError)
        assert len(result.steps) > 0
        step_descriptions = [s.description for s in result.steps]
        assert any("users" in d.lower() for d in step_descriptions)

    def test_compare_matching_schema_shows_no_diff(
        self, empty_postgres_db: tuple[str, str], tmp_path: Path
    ) -> None:
        """Comparing SQL files to matching target shows no differences."""
        url, schema = empty_postgres_db
        engine = create_engine(url)

        with engine.connect() as conn:
            conn.execute(
                text("CREATE TABLE users (id BIGINT PRIMARY KEY, email TEXT NOT NULL)")
            )
            conn.commit()
        engine.dispose()

        sql_file = tmp_path / "schema.sql"
        sql_file.write_text(
            "CREATE TABLE users (id BIGINT PRIMARY KEY, email TEXT NOT NULL);",
            encoding="utf-8",
        )

        result = compare_from_sql(
            sql_files=[sql_file],
            target_url=url,
            target_schema=schema,
        )

        assert not isinstance(result, ConformError)
        assert len(result.steps) == 0

    def test_compare_with_sql_dir(
        self, empty_postgres_db: tuple[str, str], tmp_path: Path
    ) -> None:
        """compare_from_sql works with sql_dir parameter."""
        url, schema = empty_postgres_db

        (tmp_path / "001-tables.sql").write_text(
            "CREATE TABLE a (id INT PRIMARY KEY);", encoding="utf-8"
        )
        (tmp_path / "002-more.sql").write_text(
            "CREATE TABLE b (id INT PRIMARY KEY);", encoding="utf-8"
        )

        result = compare_from_sql(
            sql_dir=tmp_path,
            target_url=url,
            target_schema=schema,
        )

        assert not isinstance(result, ConformError)
        assert len(result.steps) >= 2

    def test_rejects_non_postgresql(self, empty_sqlite_db: tuple[Path, str]) -> None:
        """compare_from_sql raises UnsupportedDialectError for SQLite (BR-SQL-009)."""
        _path, url = empty_sqlite_db

        with pytest.raises(UnsupportedDialectError) as exc_info:
            compare_from_sql(
                sql_files=[Path("dummy.sql")],
                target_url=url,
                target_schema="main",
            )

        assert "sqlite" in exc_info.value.dialect_name


class TestConvergeFromSql:
    """Tests for converge_from_sql() (BR-SQL-010, BR-SQL-011)."""

    def test_converge_applies_ddl(
        self, empty_postgres_db: tuple[str, str], tmp_path: Path
    ) -> None:
        """converge_from_sql applies DDL to bring target into parity."""
        url, schema = empty_postgres_db

        sql_file = tmp_path / "schema.sql"
        sql_file.write_text(
            "CREATE TABLE products (id BIGINT PRIMARY KEY, name TEXT NOT NULL);",
            encoding="utf-8",
        )

        result = converge_from_sql(
            sql_files=[sql_file],
            target_url=url,
            target_schema=schema,
            emit_log=False,
        )

        assert not isinstance(result, ConformError)

        engine = create_engine(url)
        with engine.connect() as conn:
            result_check = conn.execute(
                text(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = :schema AND table_name = 'products'"
                ),
                {"schema": schema},
            )
            assert result_check.fetchone() is not None
        engine.dispose()

    def test_converge_idempotent(
        self, empty_postgres_db: tuple[str, str], tmp_path: Path
    ) -> None:
        """Running converge twice produces no changes on second run."""
        url, schema = empty_postgres_db

        sql_file = tmp_path / "schema.sql"
        sql_file.write_text(
            "CREATE TABLE orders (id BIGINT PRIMARY KEY);",
            encoding="utf-8",
        )

        result1 = converge_from_sql(
            sql_files=[sql_file],
            target_url=url,
            target_schema=schema,
            emit_log=False,
        )
        assert not isinstance(result1, ConformError)
        assert len(result1.steps) > 0

        result2 = converge_from_sql(
            sql_files=[sql_file],
            target_url=url,
            target_schema=schema,
            emit_log=False,
        )
        assert not isinstance(result2, ConformError)
        assert len(result2.steps) == 0


class TestSampleSchemas:
    """Tests using the sample schemas from docs/scratch/sample-schema/."""

    @pytest.fixture
    def sample_schema_dir(self) -> Path:
        """Return path to sample schema directory."""
        repo_root = Path(__file__).parent.parent.parent
        sample_dir = repo_root / "docs" / "scratch" / "sample-schema"
        if not sample_dir.is_dir():
            pytest.skip("Sample schema directory not found")
        return sample_dir

    @pytest.fixture
    def simple_schema_dir(self, tmp_path: Path) -> Path:
        """Create a simple schema without ENUM types for testing."""
        (tmp_path / "001-party.sql").write_text(
            """
            CREATE TABLE legal_entity (
                id BIGINT PRIMARY KEY,
                name TEXT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            );
            CREATE TABLE supplier (
                id BIGINT PRIMARY KEY,
                legal_entity_id BIGINT NOT NULL REFERENCES legal_entity(id),
                supplier_code TEXT NOT NULL UNIQUE
            );
            """,
            encoding="utf-8",
        )
        (tmp_path / "002-item.sql").write_text(
            """
            CREATE TABLE item (
                id BIGINT PRIMARY KEY,
                item_code TEXT NOT NULL UNIQUE,
                description TEXT NOT NULL
            );
            """,
            encoding="utf-8",
        )
        return tmp_path

    def test_compare_sample_schemas(
        self, empty_postgres_db: tuple[str, str], sample_schema_dir: Path
    ) -> None:
        """Compare sample schemas to empty database shows CREATE steps."""
        url, schema = empty_postgres_db

        result = compare_from_sql(
            sql_dir=sample_schema_dir,
            target_url=url,
            target_schema=schema,
        )

        assert not isinstance(result, ConformError)
        assert len(result.steps) > 0

        descriptions = " ".join(s.description for s in result.steps)
        assert "legal_entity" in descriptions.lower() or "CREATE" in descriptions

    def test_converge_simple_schemas(
        self, empty_postgres_db: tuple[str, str], simple_schema_dir: Path
    ) -> None:
        """Converge simple schemas (no ENUMs) creates all expected objects."""
        url, schema = empty_postgres_db

        result = converge_from_sql(
            sql_dir=simple_schema_dir,
            target_url=url,
            target_schema=schema,
            emit_log=False,
        )

        assert not isinstance(result, ConformError)

        engine = create_engine(url)
        with engine.connect() as conn:
            for table_name in ["legal_entity", "supplier", "item"]:
                result_check = conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = :schema AND table_name = :table"
                    ),
                    {"schema": schema, "table": table_name},
                )
                assert result_check.fetchone() is not None, f"Table {table_name} not created"
        engine.dispose()

    def test_converge_then_recompare_shows_no_diff(
        self, empty_postgres_db: tuple[str, str], simple_schema_dir: Path
    ) -> None:
        """After converge, re-compare shows no differences."""
        url, schema = empty_postgres_db

        converge_from_sql(
            sql_dir=simple_schema_dir,
            target_url=url,
            target_schema=schema,
            emit_log=False,
        )

        result = compare_from_sql(
            sql_dir=simple_schema_dir,
            target_url=url,
            target_schema=schema,
        )

        assert not isinstance(result, ConformError)
        assert len(result.steps) == 0, f"Unexpected drift: {[s.description for s in result.steps]}"

    def test_converge_sample_schemas_with_enums(
        self, empty_postgres_db: tuple[str, str], sample_schema_dir: Path
    ) -> None:
        """Converge sample schemas with ENUMs and functions creates all objects."""
        url, schema = empty_postgres_db

        result = converge_from_sql(
            sql_dir=sample_schema_dir,
            target_url=url,
            target_schema=schema,
            emit_log=False,
        )

        assert not isinstance(result, ConformError)

        engine = create_engine(url)
        with engine.connect() as conn:
            type_result = conn.execute(
                text(
                    "SELECT typname FROM pg_type t "
                    "JOIN pg_namespace n ON t.typnamespace = n.oid "
                    "WHERE n.nspname = :schema AND typname = 'po_status'"
                ),
                {"schema": schema},
            )
            assert type_result.fetchone() is not None, "ENUM type po_status not created"

            for table_name in ["legal_entity", "supplier", "purchase_order"]:
                result_check = conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = :schema AND table_name = :table"
                    ),
                    {"schema": schema, "table": table_name},
                )
                assert result_check.fetchone() is not None, f"Table {table_name} not created"

            func_result = conn.execute(
                text(
                    "SELECT proname FROM pg_proc p "
                    "JOIN pg_namespace n ON p.pronamespace = n.oid "
                    "WHERE n.nspname = :schema AND proname = 'get_on_hand'"
                ),
                {"schema": schema},
            )
            assert func_result.fetchone() is not None, "Function get_on_hand not created"
        engine.dispose()
