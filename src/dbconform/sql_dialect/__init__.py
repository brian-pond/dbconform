"""
SQL dialect-specific DDL generation (identifier quoting, CREATE/ALTER syntax).

See docs/requirements/01-functional.md (Identifiers and quoting) and
docs/technical/02-architecture.md.
"""

from dbconform.sql_dialect.base import Dialect
from dbconform.sql_dialect.postgresql import PostgreSQLDialect
from dbconform.sql_dialect.sqlite import SQLiteDialect

SUPPORTED_DIALECT_NAMES = ("sqlite", "postgresql")


def dialect_for_engine_name(name: str) -> Dialect:
    """
    Return the dbconform Dialect for a SQLAlchemy dialect name.

    ``name`` is ``engine.dialect.name`` or ``connection.dialect.name``. Raises
    ValueError for backends dbconform does not support
    (01-functional.md: Database connection).
    """
    match name:
        case "sqlite":
            return SQLiteDialect()
        case "postgresql":
            return PostgreSQLDialect()
        case _:
            supported = ", ".join(SUPPORTED_DIALECT_NAMES)
            raise ValueError(f"Unsupported dialect: {name}. Supported: {supported}.")


__all__ = [
    "Dialect",
    "PostgreSQLDialect",
    "SQLiteDialect",
    "SUPPORTED_DIALECT_NAMES",
    "dialect_for_engine_name",
]
