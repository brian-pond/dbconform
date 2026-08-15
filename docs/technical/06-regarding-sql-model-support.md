# Regarding SQLModel support

This document explains how dbconform supports SQLModel for newcomers and maintainers who wonder whether SQLModel is first-class or requires special handling.

**Short answer:** SQLModel is fully supported for schema conformance. Pass SQLModel table classes to `compare()` and `apply_changes()` the same way you would SQLAlchemy models.

## How dbconform sees your models

dbconform does **not** import or depend on SQLModel at runtime. SQLModel builds normal SQLAlchemy `Table` objects; dbconform reads those via `model.__table__` in [`src/dbconform/adapters/model_schema.py`](../../src/dbconform/adapters/model_schema.py).

From dbconform's point of view:

- SQLAlchemy declarative models → supported
- SQLModel `table=True` models → supported (they become SQLAlchemy tables)

There is no separate "SQLModel mode." If your model is a mapped table with a `__table__`, dbconform can use it.

## What "fully supported" means here

**Supported** means **schema parity**: tables, columns, types, nullability, defaults, primary keys, foreign keys, indexes, check constraints, and the DDL needed to bring a database into alignment.

**Not in scope** (for any ORM):

- Pydantic validation on `Field(...)`
- `Relationship()` wiring (relationships are not table DDL)
- Runtime session or ORM behavior

If it affects the database schema, dbconform aims to handle it — whether you defined it with SQLAlchemy or SQLModel.

## Practical examples

**SQLModel (works):**

```python
from sqlmodel import Field, SQLModel

class Product(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(max_length=255)
```

**SQLAlchemy 2.0 style (also works):**

```python
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

class Base(DeclarativeBase):
    pass

class Product(Base):
    __tablename__ = "product"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(nullable=False)
```

Both produce SQLAlchemy table metadata that dbconform compares against your database.

## SQLModel-specific quirks (already handled)

Most SQLModel patterns work because they map cleanly to SQLAlchemy metadata. Two patterns caused real defects in the past; dbconform handles them explicitly at the SQLAlchemy-metadata layer:

1. **Python defaults on columns** — e.g. `Field(default=date(1970, 1, 1))` must become valid SQL such as `'1970-01-01'`, not bare `1970-01-01`. See [05-model-column-defaults.md](05-model-column-defaults.md).
2. **Implicit integer PK autoincrement** — `Field(default=None, primary_key=True)` leaves a harmless `ColumnDefault(None)` placeholder that must not block autoincrement detection. See requirements [CHANGELOG](../requirements/CHANGELOG.md) (GitHub #2).

Callers should not need workarounds for these; they are part of supported behavior.

## How we test it

Tests use both styles on purpose:

- Many **integration** tests use SQLModel models in [`tests/shared_models.py`](../../tests/shared_models.py) — a common real-world usage path.
- **Unit** adapter tests often use plain SQLAlchemy because that is what dbconform actually inspects (`Table`, columns, constraints).
- SQLModel gets **explicit** tests only where its metadata differs from typical hand-written SQLAlchemy (date defaults, implicit PK autoincrement).

A small number of SQLModel-only test cases does **not** mean limited support. It reflects that dbconform works at the SQLAlchemy metadata layer, not the SQLModel API layer.

| Layer | SQLModel | SQLAlchemy |
|-------|----------|------------|
| Unit adapter tests | Explicit tests for known SQLModel metadata quirks | Most adapter unit tests |
| Integration tests | `shared_models` drives bulk compare/apply coverage | PostgreSQL edge cases often use `DeclarativeBase` |
| End-to-end regressions | `BomDateDefaults`, `ProductSupplier`, etc. | Parallel tests where metadata is equivalent |

SQLModel is listed in the **`[dev]`** optional extra in `pyproject.toml` (for tests), not as a runtime dependency. Your application installs SQLModel if you use it; dbconform does not require it in production.

## Quick reference

| Question | Answer |
|----------|--------|
| Can I use SQLModel? | Yes |
| Do I need `pip install sqlmodel` for dbconform itself? | No — only for your app if you use SQLModel |
| Is SQLModel second-class? | No — it is a supported way to define the same SQLAlchemy tables dbconform already understands |
| When might I hit issues? | Unusual `Field` / `sa_column` combinations, or schema features dbconform does not yet support for any ORM |

## Bottom line

If your SQLModel classes are valid mapped tables (`table=True`, `__tablename__`, etc.), dbconform treats them as first-class inputs. You define schema in SQLModel; dbconform compares and conforms the database to that schema.

## Traceability

- **Requirements:** [docs/requirements/00-overview.md](../requirements/00-overview.md) (in-scope model frameworks); [docs/requirements/01-functional.md](../requirements/01-functional.md) (Model discovery and API).
- **Architecture:** [02-architecture.md](02-architecture.md) (adapters ingest SQLAlchemy/SQLModel via `__table__`).
- **Implementation:** [`src/dbconform/adapters/model_schema.py`](../../src/dbconform/adapters/model_schema.py).
- **Tests:** [`tests/shared_models.py`](../../tests/shared_models.py); [`tests/unit/adapters/test_model_schema.py`](../../tests/unit/adapters/test_model_schema.py); [`tests/integration/test_compare_simple_model.py`](../../tests/integration/test_compare_simple_model.py).

## Related reading

- [05-model-column-defaults.md](05-model-column-defaults.md) — Python `date` defaults and DDL quoting (SQLModel/SQLAlchemy).
- [00-libraries-packages.md](00-libraries-packages.md) — Runtime vs dev dependencies.
