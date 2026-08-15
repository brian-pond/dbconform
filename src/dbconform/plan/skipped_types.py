"""
Category and severity types for skipped conform steps.

A skipped step is a change the plan identified but could not apply, usually
because the enabling opt-in flag is off. Severity decides whether conform may
still report success. See docs/requirements/01-functional.md (Skipped steps,
Opt-in flags) and docs/technical/design-decisions.md (DD-001).
"""

from __future__ import annotations

from enum import StrEnum

from dbconform.internal.objects import ColumnDef


class SkippedCategory(StrEnum):
    """Why a planned step was not applied (01-functional: Skipped steps)."""

    UNSPECIFIED = "unspecified"
    EXTRA_COLUMN = "extra_column"
    MISSING_COLUMN = "missing_column"
    EXTRA_CONSTRAINT = "extra_constraint"
    MISSING_CONSTRAINT = "missing_constraint"
    COLUMN_SHRINK = "column_shrink"


class SkippedSeverity(StrEnum):
    """
    Whether remaining drift is likely benign or harmful to ORM traffic.

    ``ERROR`` makes conform fail rather than report success (DD-001).
    """

    WARNING = "warning"
    ERROR = "error"


def extra_column_severity(column: ColumnDef) -> SkippedSeverity:
    """
    Classify a DB-only column that was not dropped.

    NOT NULL without DEFAULT can break INSERTs that omit the column; nullable or
    defaulted extras are usually benign.
    See docs/requirements/01-functional.md (Skipped steps).
    """
    if not column.nullable and column.default is None:
        return SkippedSeverity.ERROR
    return SkippedSeverity.WARNING
