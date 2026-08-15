"""
Unit tests for SchemaDiffer and differences().

Traceability: docs/requirements/01-functional.md (Plan and DDL order);
docs/technical/02-architecture.md (Core functions: Compare). Scenarios: added, removed, modified tables.
"""

from dbconform.compare import SchemaDiffer, differences
from dbconform.compare.diff import _diff_by_key
from dbconform.internal import (
    CheckDef,
    ColumnDef,
    ForeignKeyDef,
    IndexDef,
    QualifiedName,
    TableDef,
    UniqueDef,
)


def test_differences_added_removed_modified() -> None:
    """differences() returns added (in b not a), removed (in a not b), modified, unmodified."""
    a = {"x": 1, "y": 2, "z": 3}
    b = {"y": 2, "z": 99, "w": 4}
    added, removed, modified, unmodified = differences(a, b)
    assert list(added.keys()) == ["w"]
    assert added["w"] == 4
    assert list(removed.keys()) == ["x"]
    assert removed["x"] == 1
    assert list(modified.keys()) == ["z"]
    assert modified["z"] == 99
    assert list(unmodified.keys()) == ["y"]
    assert unmodified["y"] == 2


def test_schema_differ_added_table() -> None:
    """Model has table, DB does not -> added_tables (scenario 1)."""
    model_tables = {
        QualifiedName(None, "foo"): TableDef(
            name=QualifiedName(None, "foo"),
            columns=(ColumnDef("id", "INTEGER", nullable=False),),
        ),
    }
    db_tables: dict[QualifiedName, TableDef] = {}
    model_schema = type("M", (), {"tables": model_tables})()
    db_schema = type("D", (), {"tables": db_tables})()
    result = SchemaDiffer().diff(model_schema, db_schema)
    assert len(result.added_tables) == 1
    assert result.added_tables[QualifiedName(None, "foo")].name.name == "foo"
    assert len(result.removed_tables) == 0
    assert len(result.modified_tables) == 0


def test_schema_differ_removed_table() -> None:
    """DB has table, model does not -> removed_tables (scenario 2, report as extra)."""
    model_tables: dict[QualifiedName, TableDef] = {}
    db_tables = {
        QualifiedName(None, "orphan"): TableDef(
            name=QualifiedName(None, "orphan"),
            columns=(ColumnDef("id", "INTEGER", nullable=False),),
        ),
    }
    model_schema = type("M", (), {"tables": model_tables})()
    db_schema = type("D", (), {"tables": db_tables})()
    result = SchemaDiffer().diff(model_schema, db_schema)
    assert len(result.added_tables) == 0
    assert len(result.removed_tables) == 1
    assert result.removed_tables[QualifiedName(None, "orphan")].name.name == "orphan"
    assert len(result.modified_tables) == 0


def test_schema_differ_modified_table() -> None:
    """Both have table but different columns -> modified_tables (scenario 3)."""
    qualified = QualifiedName(None, "t")
    model_tables = {
        qualified: TableDef(
            name=qualified,
            columns=(
                ColumnDef("id", "INTEGER", nullable=False),
                ColumnDef("name", "VARCHAR(255)", nullable=False),
            ),
        ),
    }
    db_tables = {
        qualified: TableDef(
            name=qualified,
            columns=(ColumnDef("id", "INTEGER", nullable=False),),
        ),
    }
    model_schema = type("M", (), {"tables": model_tables})()
    db_schema = type("D", (), {"tables": db_tables})()
    result = SchemaDiffer().diff(model_schema, db_schema)
    assert len(result.added_tables) == 0
    assert len(result.removed_tables) == 0
    assert len(result.modified_tables) == 1
    td = result.modified_tables[qualified]
    assert len(td.added_columns) == 1
    assert td.added_columns[0].name == "name"


def test_diff_by_key_classifies_added_removed_modified() -> None:
    """The shared constraint differ pairs modified items as (old, new)."""
    old = (
        ColumnDef("id", "INTEGER", nullable=False),
        ColumnDef("name", "VARCHAR(50)"),
        ColumnDef("legacy", "TEXT"),
    )
    new = (
        ColumnDef("id", "INTEGER", nullable=False),
        ColumnDef("name", "VARCHAR(100)"),
        ColumnDef("created_at", "TIMESTAMPTZ"),
    )
    added, removed, modified = _diff_by_key(old, new, lambda c: c.name)
    assert [c.name for c in added] == ["created_at"]
    assert [c.name for c in removed] == ["legacy"]
    assert [(o.data_type_name, n.data_type_name) for o, n in modified] == [
        ("VARCHAR(50)", "VARCHAR(100)")
    ]


def test_diff_by_key_preserves_input_order() -> None:
    """Deterministic ordering keeps generated DDL stable across runs."""
    old: tuple[ColumnDef, ...] = ()
    new = (ColumnDef("b", "TEXT"), ColumnDef("a", "TEXT"), ColumnDef("c", "TEXT"))
    added, _, _ = _diff_by_key(old, new, lambda c: c.name)
    assert [c.name for c in added] == ["b", "a", "c"]


def test_diff_table_reports_all_constraint_categories() -> None:
    """Uniques, foreign keys, checks, and indexes each diff independently."""
    qualified = QualifiedName("public", "animal")
    ref = QualifiedName("public", "habitat")
    common_columns = (ColumnDef("id", "INTEGER", nullable=False),)
    db_table = TableDef(
        name=qualified,
        columns=common_columns,
        unique_constraints=(UniqueDef(name="uq_old", column_names=("id",)),),
        indexes=(IndexDef(name="ix_old", column_names=("id",)),),
    )
    model_table = TableDef(
        name=qualified,
        columns=common_columns,
        foreign_keys=(
            ForeignKeyDef(
                name="fk_new",
                column_names=("id",),
                ref_table=ref,
                ref_column_names=("id",),
            ),
        ),
        check_constraints=(CheckDef(name="ck_new", expression="id > 0"),),
        indexes=(IndexDef(name="ix_new", column_names=("id",)),),
    )
    model_schema = type("M", (), {"tables": {qualified: model_table}})()
    db_schema = type("D", (), {"tables": {qualified: db_table}})()
    td = SchemaDiffer().diff(model_schema, db_schema).modified_tables[qualified]
    assert [u.name for u in td.removed_unique] == ["uq_old"]
    assert [fk.name for fk in td.added_foreign_keys] == ["fk_new"]
    assert [ck.name for ck in td.added_checks] == ["ck_new"]
    assert [i.name for i in td.added_indexes] == ["ix_new"]
    assert [i.name for i in td.removed_indexes] == ["ix_old"]
