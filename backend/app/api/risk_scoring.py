"""Async customer risk-scoring endpoint."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.async_security import require_async_roles
from app.core.database import get_async_db
from app.core.responses import APIResponse
from app.models.customer_risk_profile import CustomerRiskProfile
from app.models.risk_scoring_rule import RiskScoringRule
from app.models.workflow import Workflow, WorkflowExecution
from app.schemas.risk_scoring import (
    AppliedRiskRuleResponse,
    RiskScoringRequest,
    RiskScoringResponse,
)
from app.services.async_risk_scoring_service import AsyncRiskScoringService
from app.utils.enums import UserRole, WorkflowExecutionStatus
from app.utils.errors import bad_request

router = APIRouter(prefix="/api/v1/customers", tags=["Risk Scoring"])


def validate_branch_fast_track_risk_factors(
    submitted_factors: dict[str, Any],
    required_factor_keys: set[str],
) -> None:
    """Require the exact active tenant factor set for a branch assessment."""
    if not required_factor_keys:
        raise ValueError(
            "The tenant has no active customer risk-scoring rules. An Administrator "
            "must configure them before branch fast-track can be used."
        )
    submitted_keys = set(submitted_factors)
    missing = sorted(required_factor_keys - submitted_keys)
    unexpected = sorted(submitted_keys - required_factor_keys)
    if missing or unexpected:
        details: list[str] = []
        if missing:
            details.append("missing: " + ", ".join(missing))
        if unexpected:
            details.append("not configured: " + ", ".join(unexpected))
        raise ValueError(
            "Risk factors must exactly match the tenant's active scoring rules ("
            + "; ".join(details)
            + ")."
        )


@router.post(
    "/{customer_id}/risk-score",
    response_model=APIResponse[RiskScoringResponse],
    status_code=status.HTTP_200_OK,
    summary="Calculate customer risk score",
    description=(
        "Calculate a customer's risk score using configured risk-scoring "
        "rules and store the resulting risk profile. Branch onboarding officers "
        "may perform one first-line assessment during an onboarding workflow."
    ),
)
async def calculate_customer_risk_score(
    customer_id: UUID,
    payload: RiskScoringRequest,
    request: Request,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict[str, Any] = Depends(
        require_async_roles(
            UserRole.ADMINISTRATOR,
            UserRole.COMPLIANCE_OFFICER,
            UserRole.CUSTOMER_ONBOARDING_OFFICER,
            resource_type="risk_score",
        )
    ),
) -> APIResponse[RiskScoringResponse]:
    tenant_id = UUID(current_user["tenant_id"])
    user_id = UUID(current_user["sub"])
    actor_role = UserRole(current_user["role"])

    # The branch role can submit one assessment using the tenant's active rule
    # keys. It cannot change an existing profile or repeatedly rescore until a
    # customer falls below the fast-track threshold. Admin/Compliance retain the
    # existing recalculation workflow.
    existing_profile = None
    if actor_role == UserRole.CUSTOMER_ONBOARDING_OFFICER:
        active_execution = await db.scalar(
            select(WorkflowExecution)
            .join(Workflow, Workflow.id == WorkflowExecution.workflow_id)
            .where(
                WorkflowExecution.tenant_id == tenant_id,
                WorkflowExecution.entity_type == "customer",
                WorkflowExecution.entity_id == customer_id,
                WorkflowExecution.status == WorkflowExecutionStatus.IN_PROGRESS,
                WorkflowExecution.started_by == user_id,
                Workflow.name == "Customer Onboarding",
                Workflow.tenant_id == tenant_id,
            )
        )
        if active_execution is None:
            raise bad_request(
                "Start the Customer Onboarding workflow with this account before "
                "calculating its branch risk assessment."
            )

        existing_profile = await db.scalar(
            select(CustomerRiskProfile).where(
                CustomerRiskProfile.tenant_id == tenant_id,
                CustomerRiskProfile.customer_id == customer_id,
            )
        )
        if existing_profile is not None:
            if existing_profile.assessed_at < active_execution.started_at:
                raise bad_request(
                    "A risk assessment already exists from before this onboarding. "
                    "Contact Compliance if a reassessment is required."
                )
            profile = existing_profile
        else:
            profile = None

        factor_result = await db.scalars(
            select(RiskScoringRule.factor_key)
            .where(
                RiskScoringRule.tenant_id == tenant_id,
                RiskScoringRule.is_active.is_(True),
            )
            .distinct()
        )
        required_factor_keys = set(factor_result.all())
        try:
            validate_branch_fast_track_risk_factors(
                payload.factors,
                required_factor_keys,
            )
        except ValueError as exc:
            raise bad_request(str(exc)) from exc

        risk_category = "CUSTOMER_ONBOARDING"
        assessment_source = "BRANCH_FAST_TRACK"
    else:
        risk_category = payload.risk_category
        assessment_source = payload.assessment_source
        profile = None

    if profile is None:
        try:
            profile = await AsyncRiskScoringService(db, tenant_id).calculate_and_store(
                customer_id=customer_id,
                factors=payload.factors,
                risk_category=risk_category,
                assessment_source=assessment_source,
                user_id=user_id,
                email=str(current_user.get("email") or ""),
                ip_address=request.client.host if request.client else None,
                user_agent=request.headers.get("user-agent"),
            )
        except ValueError as exc:
            raise bad_request(str(exc)) from exc
    applied_rules_data: list[dict[str, Any]] = []
    if profile.calculation_details:
        raw_rules = profile.calculation_details.get("applied_rules", [])
        if isinstance(raw_rules, list):
            applied_rules_data = [item for item in raw_rules if isinstance(item, dict)]
    return APIResponse(
        success=True,
        message="Customer risk score calculated successfully.",
        data=RiskScoringResponse(
            id=profile.id,
            customer_id=profile.customer_id,
            risk_score=profile.risk_score,
            risk_level=profile.risk_level,
            risk_category=profile.risk_category,
            assessment_source=profile.assessment_source,
            applied_rules=[
                AppliedRiskRuleResponse.model_validate(item)
                for item in applied_rules_data
            ],
        ),
    )
