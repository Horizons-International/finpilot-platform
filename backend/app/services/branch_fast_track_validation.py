"""Pure validation helpers for branch fast-track onboarding."""

from collections.abc import Sequence
from typing import Any, Protocol
from uuid import UUID

from app.utils.enums import WorkflowStepExecutionStatus


class _AddressLike(Protocol):
    address_line_1: str
    city: str
    country: str


class _StepExecutionLike(Protocol):
    id: UUID
    workflow_step_id: UUID
    step_name: str
    status: WorkflowStepExecutionStatus


class _WorkflowExecutionLike(Protocol):
    current_step_id: UUID | None


def has_usable_primary_address(addresses: Sequence[_AddressLike]) -> bool:
    """Require exactly one primary address with the required non-empty fields.

    Callers should pass addresses already filtered to the tenant/customer and
    ``is_primary is true``. Requiring exactly one also fails closed when legacy
    data contains multiple primary addresses.
    """
    if len(addresses) != 1:
        return False

    address = addresses[0]
    return all(
        str(getattr(address, field, None) or "").strip()
        for field in ("address_line_1", "city", "country")
    )


def has_current_identity_verification_step(
    execution: _WorkflowExecutionLike,
    steps: Sequence[_StepExecutionLike],
) -> bool:
    """Ensure the one active snapshot step matches the workflow pointer."""
    identity_steps = [
        step for step in steps if step.step_name == "Identity Verification"
    ]
    active_steps = [
        step for step in steps if step.status == WorkflowStepExecutionStatus.IN_PROGRESS
    ]
    if len(identity_steps) != 1 or len(active_steps) != 1:
        return False

    identity_step = identity_steps[0]
    return (
        identity_step.status == WorkflowStepExecutionStatus.IN_PROGRESS
        and active_steps[0].id == identity_step.id
        and execution.current_step_id == identity_step.workflow_step_id
    )


def get_assessment_id_for_actor(
    calculation_details: dict[str, Any] | None,
    actor_id: UUID,
) -> str | None:
    """Return the current assessment correlation ID only for its recorded actor."""
    if not isinstance(calculation_details, dict):
        return None
    if calculation_details.get("assessed_by") != str(actor_id):
        return None

    assessment_id = calculation_details.get("assessment_id")
    if not isinstance(assessment_id, str) or not assessment_id.strip():
        return None
    return assessment_id.strip()
