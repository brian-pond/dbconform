"""
Comparison options shared by every entry path (models, raw SQL, plan builder).

Holds the opt-in safety flags documented in docs/requirements/01-functional.md
(Opt-in flags) in one place, so a new flag cannot be added to ``compare()`` and
forgotten in ``apply_changes()`` or in the async facade.

See docs/technical/08-follow-up-work.md (FU-001).
"""

from __future__ import annotations

from dataclasses import dataclass, fields, replace
from typing import Any


@dataclass(frozen=True, slots=True)
class ConformOptions:
    """
    Opt-in flags controlling which differences a plan is allowed to correct.

    Defaults are add/alter only: nothing destructive happens without the caller
    asking for it. Instances are immutable; use :func:`dataclasses.replace` or
    :meth:`resolve` to derive a variant.

    Traceability: docs/requirements/01-functional.md (Opt-in flags, Destructive
    changes, Data operations).
    """

    allow_drop_extra_tables: bool = False
    allow_drop_extra_columns: bool = False
    allow_drop_extra_constraints: bool = True
    allow_shrink_column: bool = False
    allow_sqlite_table_rebuild: bool = True
    report_extra_tables: bool = True
    allow_not_null_backfill: bool = False
    backfill_sentinel_timestamps: bool = False

    @classmethod
    def field_names(cls) -> tuple[str, ...]:
        """Return the flag names accepted as keyword overrides."""
        return tuple(f.name for f in fields(cls))

    @classmethod
    def resolve(
        cls,
        options: ConformOptions | None,
        overrides: dict[str, Any],
    ) -> ConformOptions:
        """
        Combine an optional options object with individual keyword overrides.

        ``options`` supplies the base (defaults when None); ``overrides`` wins
        per flag, which keeps the individual keywords of ``compare()`` and
        ``apply_changes()`` working unchanged. Raises TypeError naming the valid
        flags when an override is not a known option, so a misspelled keyword
        fails loudly instead of being silently ignored.
        """
        base = options if options is not None else cls()
        if not overrides:
            return base
        unknown = sorted(set(overrides) - set(cls.field_names()))
        if unknown:
            raise TypeError(
                f"Unexpected keyword argument(s): {', '.join(unknown)}. "
                f"Valid comparison options: {', '.join(cls.field_names())}."
            )
        return replace(base, **overrides)
