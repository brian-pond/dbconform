"""
Unit tests for ConformOptions, the single carrier of the opt-in safety flags.

Traceability: docs/requirements/01-functional.md (Opt-in flags, Destructive
changes) and docs/technical/08-follow-up-work.md (FU-001).
"""

import dataclasses

import pytest
from sqlalchemy import CheckConstraint, Column, Integer, MetaData, Table, create_engine

from dbconform import ConformOptions, DbConform
from dbconform.errors import ConformError
from dbconform.plan import ConformPlanBuilder
from dbconform.sql_dialect import SQLiteDialect


def test_defaults_are_add_alter_only() -> None:
    """Nothing destructive happens unless the caller opts in (01-functional: Opt-in flags)."""
    options = ConformOptions()
    assert options.allow_drop_extra_tables is False
    assert options.allow_drop_extra_columns is False
    assert options.allow_shrink_column is False
    assert options.allow_not_null_backfill is False
    assert options.backfill_sentinel_timestamps is False
    assert options.allow_drop_extra_constraints is True
    assert options.allow_sqlite_table_rebuild is True
    assert options.report_extra_tables is True


def test_options_are_frozen() -> None:
    """Immutability keeps one options object safe to share across calls."""
    options = ConformOptions()
    with pytest.raises(dataclasses.FrozenInstanceError):
        options.allow_drop_extra_tables = True  # type: ignore[misc]


def test_resolve_without_arguments_yields_defaults() -> None:
    """No options and no keywords means documented defaults."""
    assert ConformOptions.resolve(None, {}) == ConformOptions()


def test_resolve_applies_keyword_overrides_to_defaults() -> None:
    """Individual keywords keep working without an options object."""
    resolved = ConformOptions.resolve(None, {"allow_drop_extra_tables": True})
    assert resolved.allow_drop_extra_tables is True
    assert resolved.allow_drop_extra_columns is False


def test_resolve_keyword_overrides_win_over_options_object() -> None:
    """A keyword refines the supplied options rather than replacing them."""
    base = ConformOptions(allow_drop_extra_tables=True, allow_shrink_column=True)
    resolved = ConformOptions.resolve(base, {"allow_shrink_column": False})
    assert resolved.allow_drop_extra_tables is True
    assert resolved.allow_shrink_column is False
    assert base.allow_shrink_column is True, "the caller's options object must not be mutated"


def test_resolve_rejects_unknown_keyword() -> None:
    """A misspelled flag fails loudly instead of being silently ignored."""
    with pytest.raises(TypeError) as excinfo:
        ConformOptions.resolve(None, {"allow_drop_extra_table": True})
    message = str(excinfo.value)
    assert "allow_drop_extra_table" in message
    assert "allow_drop_extra_tables" in message


def test_builder_accepts_options_object_and_keyword_alike() -> None:
    """ConformPlanBuilder resolves both forms to the same options."""
    from_object = ConformPlanBuilder(
        SQLiteDialect(), options=ConformOptions(allow_drop_extra_tables=True)
    )
    from_keyword = ConformPlanBuilder(SQLiteDialect(), allow_drop_extra_tables=True)
    assert from_object.options == from_keyword.options


def _drifted_model() -> type:
    """Return a model whose CHECK constraint SQLite cannot add to an existing table."""
    metadata = MetaData()

    class ModelWithCheck:
        """Model with a CHECK the live table lacks."""

        __table__ = Table(
            "items",
            metadata,
            Column("id", Integer, primary_key=True),
            CheckConstraint("id > 0", name="items_id_positive"),
        )

    return ModelWithCheck


def _live_table_without_check(db_path) -> None:
    """Create 'items' without the CHECK constraint so compare reports blocking drift."""
    engine = create_engine(f"sqlite:///{db_path}")
    live = MetaData()
    Table("items", live, Column("id", Integer, primary_key=True))
    live.create_all(engine)
    engine.dispose()


def test_compare_accepts_options_object(tmp_path) -> None:
    """compare() takes a ConformOptions instead of individual keywords."""
    db_path = tmp_path / "options.db"
    _live_table_without_check(db_path)

    conform = DbConform(credentials={"url": f"sqlite:///{db_path}"})
    result = conform.compare(
        _drifted_model(),
        options=ConformOptions(allow_sqlite_table_rebuild=False),
    )
    assert isinstance(result, ConformError)
    assert result.plan is not None
    assert result.plan.has_blocking_skipped_steps()


def test_compare_rejects_misspelled_flag(tmp_path) -> None:
    """An unknown comparison keyword raises rather than silently doing nothing."""
    db_path = tmp_path / "options.db"
    _live_table_without_check(db_path)

    conform = DbConform(credentials={"url": f"sqlite:///{db_path}"})
    with pytest.raises(TypeError, match="allow_sqlite_rebuild"):
        conform.compare(_drifted_model(), allow_sqlite_rebuild=False)
