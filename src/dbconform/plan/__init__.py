"""
Conform plan: ordered DDL and data-operation steps.

See docs/requirements/01-functional.md (Plan and DDL order, Conform flow)
and docs/technical/02-architecture.md.
"""

from dbconform.plan.builder import ConformPlanBuilder
from dbconform.plan.from_schemas import build_plan_from_schemas, tables_to_probe
from dbconform.plan.skipped_types import SkippedCategory, SkippedSeverity
from dbconform.plan.steps import (
    AlterTableStep,
    ConformPlan,
    ConformStep,
    CreateEnumStep,
    CreateFunctionStep,
    CreateIndexStep,
    CreateTableStep,
    DropTableStep,
    RebuildTableStep,
    SkippedStep,
)

__all__ = [
    "AlterTableStep",
    "CreateEnumStep",
    "CreateFunctionStep",
    "CreateIndexStep",
    "CreateTableStep",
    "DropTableStep",
    "RebuildTableStep",
    "SkippedStep",
    "SkippedCategory",
    "SkippedSeverity",
    "ConformPlan",
    "ConformPlanBuilder",
    "ConformStep",
    "build_plan_from_schemas",
    "tables_to_probe",
]
