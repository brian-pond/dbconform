"""
Unit tests for the shared dialect factory (src/dbconform/sql_dialect/__init__.py).

Traceability: docs/requirements/01-functional.md (Database connection — supported
backends), docs/technical/02-architecture.md (Shared boundaries between packages).
"""

import pytest

from dbconform.sql_dialect import (
    SUPPORTED_DIALECT_NAMES,
    PostgreSQLDialect,
    SQLiteDialect,
    dialect_for_engine_name,
)


@pytest.mark.parametrize(
    ("name", "expected_type"),
    [("sqlite", SQLiteDialect), ("postgresql", PostgreSQLDialect)],
)
def test_dialect_for_engine_name_maps_supported_backends(name: str, expected_type: type) -> None:
    """Each supported SQLAlchemy dialect name resolves to its dbconform Dialect."""
    dialect = dialect_for_engine_name(name)
    assert isinstance(dialect, expected_type)
    assert dialect.name == name


def test_dialect_for_engine_name_rejects_unsupported_backend() -> None:
    """An unsupported backend fails loudly and lists what is supported."""
    with pytest.raises(ValueError) as excinfo:
        dialect_for_engine_name("mysql")
    message = str(excinfo.value)
    assert "mysql" in message
    for supported in SUPPORTED_DIALECT_NAMES:
        assert supported in message


def test_supported_dialect_names_matches_factory() -> None:
    """Every advertised name is actually resolvable."""
    for name in SUPPORTED_DIALECT_NAMES:
        assert dialect_for_engine_name(name).name == name
