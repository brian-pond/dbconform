"""
Adapters: third-party models (SQLAlchemy, SQLModel) → internal schema.

See docs/technical/02-architecture.md (Core functions, Adapters).
"""

from dbconform.adapters.model_schema import ModelSchema, extract_table_def
from dbconform.adapters.sa_to_neutral import sa_column_to_neutral_type

__all__ = [
    "ModelSchema",
    "extract_table_def",
    "sa_column_to_neutral_type",
]
