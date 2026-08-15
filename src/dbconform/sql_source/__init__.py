"""
SQL source module: load raw SQL files and manage scratch schema lifecycle.

Provides support for using raw PostgreSQL DDL files as the Expected schema source,
enabling dbconform to converge databases for projects that don't use SQLAlchemy/SQLModel.

See docs/requirements/03-raw-sql-expected.md (BR-SQL-001 through BR-SQL-011).
"""

from dbconform.sql_source.loader import load_sql_dir, load_sql_files
from dbconform.sql_source.scratch_schema import ScratchSchemaManager

__all__ = [
    "ScratchSchemaManager",
    "load_sql_dir",
    "load_sql_files",
]
