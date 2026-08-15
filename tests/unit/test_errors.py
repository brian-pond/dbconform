"""
Unit tests for ConformError (src/dbconform/errors.py).

Traceability: docs/requirements/01-functional.md (Error handling),
docs/technical/design-decisions.md (DD-001: returned vs raised).
"""

import pytest

from dbconform.errors import ConformError
from dbconform.internal.objects import QualifiedName
from dbconform.plan.steps import ConformPlan


def test_conform_error_defaults_are_empty() -> None:
    """A bare ConformError carries no targets, messages, or plan."""
    err = ConformError()
    assert err.target_objects == []
    assert err.messages == []
    assert err.plan is None


def test_conform_error_without_messages_has_placeholder_text() -> None:
    """str() stays informative even when no message was supplied."""
    assert str(ConformError()) == "ConformError(no messages)"


def test_conform_error_joins_messages() -> None:
    """Multiple messages are joined into one readable summary."""
    err = ConformError(messages=["first failure", "second failure"])
    assert str(err) == "first failure; second failure"


def test_conform_error_exception_args_match_formatted_message() -> None:
    """Exception.args carries the same text, so logging the exception is enough."""
    err = ConformError(messages=["boom"])
    assert err.args == ("boom",)


def test_conform_error_retains_target_objects_and_plan() -> None:
    """Callers can inspect which objects failed and what would have been applied."""
    plan = ConformPlan(extra_tables=[QualifiedName("public", "orphan")])
    err = ConformError(
        target_objects=[("table", "public.animal")],
        messages=["column type mismatch"],
        plan=plan,
    )
    assert err.target_objects == [("table", "public.animal")]
    assert err.plan is plan


def test_conform_error_is_raisable() -> None:
    """ConformError is an Exception subclass so callers may raise a returned value (DD-001)."""
    err = ConformError(messages=["not conformant"])
    with pytest.raises(ConformError, match="not conformant"):
        raise err
