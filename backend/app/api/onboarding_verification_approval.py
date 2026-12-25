"""Branch-officer approval of verification cases for low-risk customers.

A Customer Onboarding Officer may approve an identity verification case when
the customer's current risk assessment is LOW. Customers whose risk level is
not LOW must be sent to Compliance via the existing
``POST .../onboarding/branch-fast-track/escalate`` endpoint.
"""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.async_security import require_async_roles
from app.core.database import get_async_db
from app.core.responses import APIResponse
from app.models.customer import Customer
from app.models.customer_risk_profile import CustomerRiskProfile
from app.models.verification_case import IdentityVerificationCase
from app.models.workflow import Workflow, WorkflowExecution
from app.schemas.onboarding_verification_approval import (
    BranchVerificationApprovalRequest,
    BranchVerificationApprovalResponse,
)
from app.services.async_audit_service import AsyncAuditService
from app.utils.enums import (
    AuditEventType,
    CustomerRiskLevel,
    UserRole,
    VerificationStatus,
    WorkflowExecutionStatus,
)
from app.utils.errors import bad_request, forbidden, not_found

router = APIRouter(
    prefix="/api/v1/customers",
    tags=["Onboarding Verification Approval"],
)

_APPROVABLE_STATUSES = {
    VerificationStatus.NOT_STARTED,
    VerificationStatus.PENDING,
    VerificationStatus.UNDER_REVIEW,
}


@router.post(
    "/{customer_id}/onboarding/verification-cases/{case_id}/approve",
    response_model=APIResponse[BranchVerificationApprovalResponse],
    status_code=status.HTTP_200_OK,
    summary="Approve a verification case for a low-risk customer",
    description=(
        "Allows a Customer Onboarding Officer to approve an identity verification "
        "case when the customer's current risk assessment is LOW. Non-low-risk "
        "customers must be sent to Compliance instead."
    ),
)
async def approve_verification_case(
    customer_id: UUID,
    case_id: UUID,
    payload: BranchVerificationApprovalRequest,
    request: Request,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict[str, Any] = Depends(
        require_async_roles(
            UserRole.CUSTOMER_ONBOARDING_OFFICER,
            resource_type="customer_onboarding",
        )
    ),
) -> APIResponse[BranchVerificationApprovalResponse]:
    tenant_id = UUID(current_user["tenant_id"])
    user_id = UUID(current_user["sub"])

    customer = await db.scalar(
        select(Customer).where(
            Customer.id == customer_id,
            Customer.tenant_id == tenant_id,
        )
    )
    if customer is None:
        raise not_found("Customer")

    case = await db.scalar(
        select(IdentityVerificationCase)
        .where(
            IdentityVerificationCase.id == case_id,
            IdentityVerificationCase.tenant_id == tenant_id,
            IdentityVerificationCase.customer_id == customer_id,
        )
        .with_for_update()
    )
    if case is None:
        raise not_found("Verification case")

    if case.status not in _APPROVABLE_STATUSES:
        raise bad_request(
            f"Cannot approve a verification case in status '{case.status.value}'. "
            "Only NOT_STARTED, PENDING, or UNDER_REVIEW cases can be approved."
        )

    active_execution = await db.scalar(
        select(WorkflowExecution)
        .join(Workflow, Workflow.id == WorkflowExecution.workflow_id)
        .where(
            WorkflowExecution.tenant_id == tenant_id,
            WorkflowExecution.entity_type == "customer",
            WorkflowExecution.entity_id == customer_id,
            WorkflowExecution.status == WorkflowExecutionStatus.IN_PROGRESS,
            Workflow.name == "Customer Onboarding",
            Workflow.tenant_id == tenant_id,
        )
        .order_by(WorkflowExecution.started_at.desc())
        .limit(1)
    )
    if active_execution is None:
        raise forbidden(
            "Start the Customer Onboarding workflow for this customer before "
            "approving verification cases."
        )

    profile = await db.scalar(
        select(CustomerRiskProfile).where(
            CustomerRiskProfile.tenant_id == tenant_id,
            CustomerRiskProfile.customer_id == customer_id,
        )
    )
    if profile is None:
        raise bad_request(
            "Calculate a customer risk assessment before approving verification."
        )

    if profile.risk_level != CustomerRiskLevel.LOW:
        raise bad_request(
            f"Customer risk level is {profile.risk_level.value}, not LOW. "
            "Send the verification case to Compliance instead."
        )

    if profile.assessed_at < active_execution.started_at:
        raise bad_request(
            "The existing risk assessment was created before this onboarding. "
            "Recalculate the risk assessment before approving."
        )

    now = datetime.now(timezone.utc)
    previous_status = case.status
    case.status = VerificationStatus.APPROVED
    case.completed_at = now
    await db.flush()

    audit = AsyncAuditService(db)
    await audit.log_event(
        event_type=AuditEventType.VERIFICATION_CASE_APPROVED_BY_BRANCH_OFFICER,
        user_id=user_id,
        email=str(current_user.get("email") or ""),
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
        resource_type="verification_case",
        resource_id=case.id,
        extra_metadata={
            "customer_id": str(customer_id),
            "previous_status": previous_status.value,
            "new_status": case.status.value,
            "risk_level": profile.risk_level.value,
            "risk_score": profile.risk_score,
            "notes": payload.notes,
        },
    )
    await db.commit()
    await db.refresh(case)

    return APIResponse(
        success=True,
        message="Verification case approved successfully.",
        data=BranchVerificationApprovalResponse(
            verification_case_id=case.id,
            customer_id=customer_id,
            status=case.status,
            risk_level=profile.risk_level.value,
            risk_score=profile.risk_score,
            approved_by_user_id=user_id,
        ),
    )
