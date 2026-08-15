"""Re-export builder for model-side internal schema. Canonical: dbconform.adapters.model_schema."""

from dbconform.adapters.model_schema import ModelSchema, extract_table_def

# Retained for backward compatibility; ``extract_table_def`` is the public name.
_extract_table_def = extract_table_def

__all__ = [
    "ModelSchema",
    "extract_table_def",
    "_extract_table_def",
]
