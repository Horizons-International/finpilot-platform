"""Keep the standard customer onboarding workflow assigned to the right roles.

The workflow definition is shared by every customer in a tenant. Each execution
stores a snapshot of its step roles, so aligning this standard definition only
affects new executions and does not rewrite existing customer workflow history.
"""

from collections.abc import Sequence
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.workflow import Workflow, WorkflowStep
from app.services.async_workflow_service import AsyncWorkflowService
from app.utils.enums import AuditEventType, UserRole


class WorkflowStepLike(Protocol):
    """Minimal interface required for onboarding step comparisons."""

    @property
    def order_number(self) -> int: ...

    @property
    def name(self) -> str: ...


_STANDARD_STEP_ROLES: tuple[tuple[str, UserRole], ...] = (
    ("Create Account", UserRole.CUSTOMER_ONBOARDING_OFFICER),
    ("Customer Information", UserRole.CUSTOMER_ONBOARDING_OFFICER),
    ("Address Collection", UserRole.CUSTOMER_ONBOARDING_OFFICER),
    ("Document Upload", UserRole.CUSTOMER_ONBOARDING_OFFICER),
    ("Identity Verification", UserRole.CUSTOMER_ONBOARDING_OFFICER),
    ("Compliance Review", UserRole.COMPLIANCE_OFFICER),
    ("Approved", UserRole.COMPLIANCE_OFFICER),
)


def is_standard_customer_onboarding_steps(
    steps: Sequence[WorkflowStepLike],
) -> bool:
    """Return whether steps exactly match the canonical seven-step template."""
    return len(steps) == len(_STANDARD_STEP_ROLES) and all(
        step.order_number == index and step.name == expected_name
        for index, (step, (expected_name, _)) in enumerate(
            zip(steps, _STANDARD_STEP_ROLES, strict=True),
            start=1,
        )
    )


async def align_standard_customer_onboarding_roles(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    workflow_id: UUID,
    user_id: UUID,
    email: str,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> Workflow:
    """Align the canonical seven-step workflow and return its refreshed record.

    Custom workflows are left untouched. Only the exact, standard seven-step
    definition is eligible for automatic role alignment.
    """
    workflow_service = AsyncWorkflowService(db, tenant_id)
    result = await db.scalars(
        select(WorkflowStep)
        .where(
            WorkflowStep.tenant_id == tenant_id,
            WorkflowStep.workflow_id == workflow_id,
        )
        .order_by(WorkflowStep.order_number.asc())
    )
    steps = list(result.all())

    if is_standard_customer_onboarding_steps(steps):
        changed = False
        for step, (_, expected_role) in zip(steps, _STANDARD_STEP_ROLES, strict=True):
            if step.assigned_role != expected_role.value:
                step.assigned_role = expected_role.value
                changed = True

        if changed:
            await workflow_service.audit.log_event(
                event_type=AuditEventType.WORKFLOW_UPDATED,
                user_id=user_id,
                email=email,
                ip_address=ip_address,
                user_agent=user_agent,
                resource_type="workflow",
                resource_id=workflow_id,
            )
            await db.commit()

    return await workflow_service.get_workflow(workflow_id)
