from dataclasses import dataclass

import pytest

from app.api.branch_fast_track import _promote_identity_step_for_branch_fast_track
from app.utils.enums import UserRole, WorkflowStepExecutionStatus


@dataclass
class IdentityWorkflowStepStub:
    status: WorkflowStepExecutionStatus
    assigned_role: str


@pytest.mark.parametrize(
    ("policy_enabled", "actor_is_starter", "step_status", "assigned_role", "expected"),
    [
        (
            True,
            True,
            WorkflowStepExecutionStatus.IN_PROGRESS,
            UserRole.REVIEWER.value,
            True,
        ),
        (
            False,
            True,
            WorkflowStepExecutionStatus.IN_PROGRESS,
            UserRole.REVIEWER.value,
            False,
        ),
        (
            True,
            False,
            WorkflowStepExecutionStatus.IN_PROGRESS,
            UserRole.REVIEWER.value,
            False,
        ),
        (
            True,
            True,
            WorkflowStepExecutionStatus.PENDING,
            UserRole.REVIEWER.value,
            False,
        ),
        (
            True,
            True,
            WorkflowStepExecutionStatus.IN_PROGRESS,
            UserRole.COMPLIANCE_OFFICER.value,
            False,
        ),
    ],
)
def test_only_enabled_fast_track_starter_can_take_active_identity_step(
    policy_enabled: bool,
    actor_is_starter: bool,
    step_status: WorkflowStepExecutionStatus,
    assigned_role: str,
    expected: bool,
) -> None:
    step = IdentityWorkflowStepStub(
        status=step_status,
        assigned_role=assigned_role,
    )

    changed = _promote_identity_step_for_branch_fast_track(
        step,
        policy_enabled=policy_enabled,
        actor_is_starter=actor_is_starter,
    )

    assert changed is expected
    if expected:
        assert step.assigned_role == UserRole.CUSTOMER_ONBOARDING_OFFICER.value
    else:
        assert step.assigned_role == assigned_role


def test_missing_identity_step_is_not_promoted() -> None:
    assert (
        _promote_identity_step_for_branch_fast_track(
            None,
            policy_enabled=True,
            actor_is_starter=True,
        )
        is False
    )
