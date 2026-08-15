"""Unit tests: compare/apply_changes fail on error-severity skipped steps."""

import pytest
from sqlalchemy import CheckConstraint, Column, Integer, MetaData, Table, create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import create_async_engine

from dbconform import AsyncDbConform, DbConform
from dbconform.errors import ConformError


def _drifted_model() -> type:
    """
    Return a model whose CHECK constraint SQLite cannot add to an existing table.

    A fresh MetaData per call keeps repeated use in one module from colliding on
    the 'items' table name.
    """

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


def _create_live_table_without_check(engine: Engine) -> None:
    """Create 'items' without the CHECK constraint so compare reports blocking drift."""
    live = MetaData()
    Table("items", live, Column("id", Integer, primary_key=True))
    live.create_all(engine)


def _assert_error_is_specific(err: ConformError) -> None:
    """
    Assert the raised error is the drift error itself, not a re-wrapped generic one.

    Regression guard: the deliberate ``raise`` inside apply_changes used to be caught
    by the method's own broad ``except Exception``, which replaced target_objects with
    ("connection", "conform") and dropped plan. See docs/requirements/01-functional.md
    (Error handling) and ConformError.plan.
    """
    assert err.plan is not None, "plan must survive the raise path"
    assert err.plan.has_blocking_skipped_steps()
    assert ("connection", "conform") not in err.target_objects, (
        f"error was re-wrapped by the generic handler: {err.target_objects}"
    )
    assert any(kind == "skipped_step" for kind, _ in err.target_objects), err.target_objects


def test_compare_returns_conform_error_for_missing_check_on_sqlite(tmp_path) -> None:
    """SQLite add CHECK skipped (rebuild disabled) is error-severity → ConformError."""
    db_path = tmp_path / "drift.db"
    engine = create_engine(f"sqlite:///{db_path}")

    live = MetaData()
    Table("items", live, Column("id", Integer, primary_key=True))
    live.create_all(engine)

    expected = MetaData()

    class ModelWithCheck:
        __table__ = Table(
            "items",
            expected,
            Column("id", Integer, primary_key=True),
            CheckConstraint("id > 0", name="items_id_positive"),
        )

    with engine.connect() as conn:
        conform = DbConform(connection=conn)
        result = conform.compare(
            [ModelWithCheck],
            allow_sqlite_table_rebuild=False,
        )
    assert isinstance(result, ConformError)
    assert result.plan is not None
    assert result.plan.has_blocking_skipped_steps()
    assert "check" in str(result).lower() or "constraint" in str(result).lower()


def test_apply_changes_raise_preserves_error_sync_connection(tmp_path) -> None:
    """Sync + caller connection: raised ConformError keeps plan and target_objects."""
    db_path = tmp_path / "drift.db"
    engine = create_engine(f"sqlite:///{db_path}")
    _create_live_table_without_check(engine)
    with engine.connect() as conn:
        conform = DbConform(connection=conn)
        with pytest.raises(ConformError) as excinfo:
            conform.apply_changes(
                _drifted_model(),
                allow_sqlite_table_rebuild=False,
                emit_log=False,
            )
    engine.dispose()
    _assert_error_is_specific(excinfo.value)


def test_apply_changes_raise_preserves_error_sync_credentials(tmp_path) -> None:
    """Sync + credentials: raised ConformError keeps plan and target_objects."""
    db_path = tmp_path / "drift.db"
    engine = create_engine(f"sqlite:///{db_path}")
    _create_live_table_without_check(engine)
    engine.dispose()

    conform = DbConform(credentials={"url": f"sqlite:///{db_path}"})
    with pytest.raises(ConformError) as excinfo:
        conform.apply_changes(
            _drifted_model(),
            allow_sqlite_table_rebuild=False,
            emit_log=False,
        )
    _assert_error_is_specific(excinfo.value)


async def test_apply_changes_raise_preserves_error_async_connection(tmp_path) -> None:
    """Async + caller connection: raised ConformError keeps plan and target_objects."""
    db_path = tmp_path / "drift.db"
    sync_engine = create_engine(f"sqlite:///{db_path}")
    _create_live_table_without_check(sync_engine)
    sync_engine.dispose()

    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    async with engine.connect() as conn:
        conform = AsyncDbConform(async_connection=conn)
        with pytest.raises(ConformError) as excinfo:
            await conform.apply_changes(
                _drifted_model(),
                allow_sqlite_table_rebuild=False,
                emit_log=False,
            )
    await engine.dispose()
    _assert_error_is_specific(excinfo.value)


async def test_apply_changes_raise_preserves_error_async_credentials(tmp_path) -> None:
    """Async + credentials: raised ConformError keeps plan and target_objects."""
    db_path = tmp_path / "drift.db"
    sync_engine = create_engine(f"sqlite:///{db_path}")
    _create_live_table_without_check(sync_engine)
    sync_engine.dispose()

    conform = AsyncDbConform(credentials={"url": f"sqlite+aiosqlite:///{db_path}"})
    with pytest.raises(ConformError) as excinfo:
        await conform.apply_changes(
            _drifted_model(),
            allow_sqlite_table_rebuild=False,
            emit_log=False,
        )
    _assert_error_is_specific(excinfo.value)


def _conforming_model() -> type:
    """Return a model matching the live table, so apply reaches the apply stage."""
    metadata = MetaData()

    class MatchingModel:
        """Model identical to the live 'items' table."""

        __table__ = Table("items", metadata, Column("id", Integer, primary_key=True))

    return MatchingModel


def test_apply_changes_wraps_unexpected_error_sync(tmp_path, monkeypatch) -> None:
    """An unexpected apply-stage exception becomes a ConformError, not a raw exception."""
    db_path = tmp_path / "unexpected.db"
    engine = create_engine(f"sqlite:///{db_path}")
    _create_live_table_without_check(engine)
    engine.dispose()

    def boom(*args, **kwargs):
        raise RuntimeError("driver exploded")

    monkeypatch.setattr("dbconform.conform.apply_plan", boom)

    conform = DbConform(credentials={"url": f"sqlite:///{db_path}"})
    with pytest.raises(ConformError) as excinfo:
        conform.apply_changes(_conforming_model(), emit_log=False)
    assert ("connection", "conform") in excinfo.value.target_objects


async def test_apply_changes_wraps_unexpected_error_async_connection(tmp_path, monkeypatch) -> None:
    """
    Async + caller connection: unexpected exceptions are wrapped like every other path.

    Regression guard: only the credentials branch used to sit inside try/except, so
    the same failure surfaced as a raw exception here and as a ConformError there.
    See docs/technical/08-follow-up-work.md (FU-002).
    """
    db_path = tmp_path / "unexpected.db"
    sync_engine = create_engine(f"sqlite:///{db_path}")
    _create_live_table_without_check(sync_engine)
    sync_engine.dispose()

    async def boom(*args, **kwargs):
        raise RuntimeError("driver exploded")

    monkeypatch.setattr("dbconform.conform.apply_plan_async", boom)

    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    async with engine.connect() as conn:
        conform = AsyncDbConform(async_connection=conn)
        with pytest.raises(ConformError) as excinfo:
            await conform.apply_changes(_conforming_model(), emit_log=False)
    await engine.dispose()
    assert ("connection", "conform") in excinfo.value.target_objects


async def test_apply_changes_unexpected_error_returned_when_not_raising(tmp_path, monkeypatch) -> None:
    """raise_on_error=False returns the wrapped error on the async caller-connection branch."""
    db_path = tmp_path / "unexpected.db"
    sync_engine = create_engine(f"sqlite:///{db_path}")
    _create_live_table_without_check(sync_engine)
    sync_engine.dispose()

    async def boom(*args, **kwargs):
        raise RuntimeError("driver exploded")

    monkeypatch.setattr("dbconform.conform.apply_plan_async", boom)

    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    async with engine.connect() as conn:
        conform = AsyncDbConform(async_connection=conn)
        result = await conform.apply_changes(
            _conforming_model(),
            emit_log=False,
            raise_on_error=False,
        )
    await engine.dispose()
    assert isinstance(result, ConformError)
    assert ("connection", "conform") in result.target_objects
