"""
Reflect a live database into internal schema representation.

Uses SQLAlchemy reflection; target_schema filters which tables are included
(required for PostgreSQL; ignored for SQLite). See docs/requirements/01-functional.md
(Database connection, Target schema) and docs/technical/02-architecture.md.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

from sqlalchemy import MetaData
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.schema import Table

from dbconform.adapters import extract_table_def
from dbconform.internal.objects import EnumDef, FunctionDef, QualifiedName, TableDef
from dbconform.sql_dialect import Dialect, PostgreSQLDialect, dialect_for_engine_name


def _patch_postgresql_check_expressions(
    connection: Connection,
    table_def: TableDef,
) -> TableDef:
    """
    Replace reflected CHECK sqltext with ``pg_get_constraintdef`` bodies (GitHub #12).

    SQLAlchemy's inspector truncates complex CHECK predicates on PostgreSQL.
    """
    catalog = PostgreSQLDialect().fetch_check_expressions_from_catalog(
        connection,
        table_def.name,
    )
    if not catalog:
        return table_def
    new_checks = tuple(
        replace(ck, expression=catalog[ck.name]) if ck.name and ck.name in catalog else ck
        for ck in table_def.check_constraints
    )
    if new_checks == table_def.check_constraints:
        return table_def
    return replace(table_def, check_constraints=new_checks)


class DatabaseSchema:
    """
    Internal schema derived from a live database via reflection.

    Tables are keyed by QualifiedName. Built by from_connection().
    For PostgreSQL, also includes enums and functions.
    """

    def __init__(self) -> None:
        self._tables: dict[QualifiedName, TableDef] = {}
        self._enums: dict[QualifiedName, EnumDef] = {}
        self._functions: dict[QualifiedName, FunctionDef] = {}

    @property
    def tables(self) -> dict[QualifiedName, TableDef]:
        """Tables keyed by qualified name."""
        return self._tables

    @property
    def enums(self) -> dict[QualifiedName, EnumDef]:
        """ENUM types keyed by qualified name (PostgreSQL only)."""
        return self._enums

    @property
    def functions(self) -> dict[QualifiedName, FunctionDef]:
        """Functions keyed by qualified name (PostgreSQL only)."""
        return self._functions

    @classmethod
    def from_definitions(
        cls,
        *,
        tables: Mapping[QualifiedName, TableDef] | None = None,
        enums: Mapping[QualifiedName, EnumDef] | None = None,
        functions: Mapping[QualifiedName, FunctionDef] | None = None,
    ) -> DatabaseSchema:
        """
        Build a DatabaseSchema directly from already-built internal definitions.

        Used when a schema is derived from another schema rather than reflected —
        e.g. remapping scratch-schema objects onto the target schema
        (BR-SQL-002). Avoids callers writing to private attributes.
        """
        instance = cls()
        if tables:
            instance._tables.update(tables)
        if enums:
            instance._enums.update(enums)
        if functions:
            instance._functions.update(functions)
        return instance

    @classmethod
    def from_connection(
        cls,
        connection: Connection,
        target_schema: str | None = None,
    ) -> DatabaseSchema:
        """
        Reflect the database and build DatabaseSchema.

        For databases without schemas (e.g. SQLite), target_schema is ignored
        and all tables are reflected. For PostgreSQL, only tables in
        target_schema are reflected (target_schema must be provided).
        Also introspects ENUM types and functions for PostgreSQL.
        """
        sa_dialect = connection.dialect
        dbconform_dialect: Dialect = dialect_for_engine_name(sa_dialect.name)
        metadata = MetaData()
        if target_schema and sa_dialect.name != "sqlite":
            metadata.reflect(bind=connection, schema=target_schema, only=None)
        else:
            metadata.reflect(bind=connection, only=None)
        instance = cls()
        for table in metadata.tables.values():
            if not isinstance(table, Table):
                continue
            schema = table.schema if table.schema is not None else target_schema
            if target_schema is not None and schema != target_schema:
                continue
            table_def = extract_table_def(
                table,
                target_schema,
                reflection_dialect=sa_dialect,
            )
            if sa_dialect.name == "postgresql" and table_def.check_constraints:
                table_def = _patch_postgresql_check_expressions(connection, table_def)
            table_def = dbconform_dialect.normalize_reflected_table(table_def)
            instance._tables[table_def.name] = table_def

        if sa_dialect.name == "postgresql" and target_schema:
            assert isinstance(dbconform_dialect, PostgreSQLDialect)
            for enum_def in dbconform_dialect.fetch_enum_types(connection, target_schema):
                instance._enums[enum_def.name] = enum_def
            for func_def in dbconform_dialect.fetch_functions(connection, target_schema):
                instance._functions[func_def.name] = func_def

        return instance

    @classmethod
    async def from_connection_async(
        cls,
        connection: AsyncConnection,
        target_schema: str | None = None,
    ) -> DatabaseSchema:
        """
        Reflect the database and build DatabaseSchema using an async connection.

        Uses run_sync to run the sync reflection logic. For databases without schemas
        (e.g. SQLite), target_schema is ignored. For PostgreSQL, only tables in
        target_schema are reflected (target_schema must be provided).
        """

        def _reflect(sync_conn: Connection) -> DatabaseSchema:
            return cls.from_connection(sync_conn, target_schema)

        return await connection.run_sync(_reflect)
