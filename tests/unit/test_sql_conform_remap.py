"""
Unit tests for scratch-schema remapping and step building in sql_conform.

These previously had integration coverage only, so a regression in the remap
(e.g. a new TableDef field dropped during reconstruction) went unnoticed until a
live PostgreSQL run.

Traceability: docs/requirements/03-raw-sql-expected.md (BR-SQL-002 scratch schema,
BR-SQL-004 ENUM and function support).
"""

from dbconform.compare import DatabaseSchema
from dbconform.internal.objects import (
    CheckDef,
    ColumnDef,
    EnumDef,
    ForeignKeyDef,
    FunctionDef,
    IndexDef,
    PrimaryKeyDef,
    QualifiedName,
    TableDef,
    UniqueDef,
)
from dbconform.plan.steps import CreateEnumStep, CreateFunctionStep
from dbconform.sql_conform import (
    _build_enum_steps,
    _build_function_steps,
    _remap_schema_in_database_schema,
)
from dbconform.sql_dialect import PostgreSQLDialect

SCRATCH = "dbconform_scratch_abc123"
TARGET = "public"


def _scratch_schema() -> DatabaseSchema:
    """Build a schema that looks like an introspected scratch schema."""
    habitat = TableDef(
        name=QualifiedName(SCRATCH, "habitat"),
        columns=(
            ColumnDef(name="id", data_type_name="INTEGER", nullable=False, autoincrement=True),
            ColumnDef(name="name", data_type_name="VARCHAR(100)", nullable=False),
        ),
        primary_key=PrimaryKeyDef(column_names=("id",)),
        unique_constraints=(UniqueDef(name=None, column_names=("name",)),),
        comment="Where animals live",
    )
    animal = TableDef(
        name=QualifiedName(SCRATCH, "animal"),
        columns=(
            ColumnDef(name="id", data_type_name="INTEGER", nullable=False),
            ColumnDef(name="habitat_id", data_type_name="INTEGER", nullable=False),
            ColumnDef(name="status", data_type_name="VARCHAR(20)", nullable=False),
        ),
        primary_key=PrimaryKeyDef(column_names=("id",)),
        foreign_keys=(
            ForeignKeyDef(
                name="animal_habitat_id_fkey",
                column_names=("habitat_id",),
                ref_table=QualifiedName(SCRATCH, "habitat"),
                ref_column_names=("id",),
            ),
        ),
        check_constraints=(CheckDef(name="animal_status_check", expression="status IN ('a', 'b')"),),
        indexes=(IndexDef(name="ix_animal_status", column_names=("status",)),),
    )
    return DatabaseSchema.from_definitions(
        tables={habitat.name: habitat, animal.name: animal},
        enums={
            QualifiedName(SCRATCH, "mood"): EnumDef(
                name=QualifiedName(SCRATCH, "mood"), values=("calm", "feisty")
            )
        },
        functions={
            QualifiedName(SCRATCH, "count_animals"): FunctionDef(
                name=QualifiedName(SCRATCH, "count_animals"),
                definition=(
                    f'CREATE FUNCTION "{SCRATCH}".count_animals() RETURNS bigint AS $$ '
                    f"SELECT count(*) FROM {SCRATCH}.animal; $$ LANGUAGE sql"
                ),
            )
        },
    )


def test_from_definitions_exposes_supplied_definitions() -> None:
    """DatabaseSchema can be built from prepared definitions without reflection."""
    schema = _scratch_schema()
    assert set(schema.tables) == {
        QualifiedName(SCRATCH, "habitat"),
        QualifiedName(SCRATCH, "animal"),
    }
    assert set(schema.enums) == {QualifiedName(SCRATCH, "mood")}
    assert set(schema.functions) == {QualifiedName(SCRATCH, "count_animals")}


def test_from_definitions_defaults_to_empty() -> None:
    """Omitted categories yield empty mappings, not None."""
    schema = DatabaseSchema.from_definitions()
    assert schema.tables == {}
    assert schema.enums == {}
    assert schema.functions == {}


def test_remap_rewrites_table_and_foreign_key_schemas() -> None:
    """Tables and their FK targets move to the target schema (BR-SQL-002)."""
    remapped = _remap_schema_in_database_schema(_scratch_schema(), SCRATCH, TARGET)
    animal = remapped.tables[QualifiedName(TARGET, "animal")]
    assert animal.name == QualifiedName(TARGET, "animal")
    assert animal.foreign_keys[0].ref_table == QualifiedName(TARGET, "habitat")


def test_remap_preserves_all_other_table_fields() -> None:
    """Only name and FK targets change; columns, constraints, and comment survive."""
    original = _scratch_schema().tables[QualifiedName(SCRATCH, "habitat")]
    remapped = _remap_schema_in_database_schema(_scratch_schema(), SCRATCH, TARGET)
    moved = remapped.tables[QualifiedName(TARGET, "habitat")]
    assert moved.columns == original.columns
    assert moved.primary_key == original.primary_key
    assert moved.unique_constraints == original.unique_constraints
    assert moved.comment == original.comment


def test_remap_preserves_checks_and_indexes() -> None:
    """CHECK constraints and indexes are carried across unchanged."""
    original = _scratch_schema().tables[QualifiedName(SCRATCH, "animal")]
    remapped = _remap_schema_in_database_schema(_scratch_schema(), SCRATCH, TARGET)
    moved = remapped.tables[QualifiedName(TARGET, "animal")]
    assert moved.check_constraints == original.check_constraints
    assert moved.indexes == original.indexes


def test_remap_rewrites_enum_names() -> None:
    """ENUM types are rekeyed into the target schema (BR-SQL-004)."""
    remapped = _remap_schema_in_database_schema(_scratch_schema(), SCRATCH, TARGET)
    enum_def = remapped.enums[QualifiedName(TARGET, "mood")]
    assert enum_def.name == QualifiedName(TARGET, "mood")
    assert enum_def.values == ("calm", "feisty")


def test_remap_rewrites_schema_references_inside_function_bodies() -> None:
    """Both quoted and bare scratch-schema references in a function body are rewritten."""
    remapped = _remap_schema_in_database_schema(_scratch_schema(), SCRATCH, TARGET)
    func = remapped.functions[QualifiedName(TARGET, "count_animals")]
    assert SCRATCH not in func.definition
    assert f'"{TARGET}".count_animals()' in func.definition
    assert f"FROM {TARGET}.animal" in func.definition


def test_remap_leaves_objects_in_other_schemas_alone() -> None:
    """A table already outside the scratch schema keeps its own schema."""
    other = TableDef(name=QualifiedName("reference", "country"))
    schema = DatabaseSchema.from_definitions(tables={other.name: other})
    remapped = _remap_schema_in_database_schema(schema, SCRATCH, TARGET)
    assert set(remapped.tables) == {QualifiedName("reference", "country")}


def test_build_enum_steps_only_for_missing_enums() -> None:
    """Enums already present in the target produce no step (BR-SQL-004)."""
    expected = _remap_schema_in_database_schema(_scratch_schema(), SCRATCH, TARGET)
    empty_target = DatabaseSchema.from_definitions()
    steps = _build_enum_steps(expected, empty_target, PostgreSQLDialect())
    assert len(steps) == 1
    assert isinstance(steps[0], CreateEnumStep)
    assert steps[0].sql == "CREATE TYPE \"public\".\"mood\" AS ENUM ('calm', 'feisty')"

    assert _build_enum_steps(expected, expected, PostgreSQLDialect()) == []


def test_build_function_steps_uses_definition_as_sql() -> None:
    """Function steps carry the full CREATE FUNCTION body as their SQL (BR-SQL-004)."""
    expected = _remap_schema_in_database_schema(_scratch_schema(), SCRATCH, TARGET)
    steps = _build_function_steps(expected, DatabaseSchema.from_definitions())
    assert len(steps) == 1
    step = steps[0]
    assert isinstance(step, CreateFunctionStep)
    assert step.sql == step.function.definition

    assert _build_function_steps(expected, expected) == []
