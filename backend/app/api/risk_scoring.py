"""Async customer risk-scoring and preview endpoints."""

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
    RiskScorePreviewResponse,
    RiskScoringRequest,
    RiskScoringResponse,
)
from app.services.async_customer_risk_factor_service import (
    AsyncCustomerRiskFactorService,
)
from app.services.async_risk_scoring_service import AsyncRiskScoringService
from app.services.risk_factor_catalogue import get_unsupported_factor_keys
from app.utils.enums import UserRole, WorkflowExecutionStatus
from app.utils.errors import bad_request

router = APIRouter(prefix="/api/v1/customers", tags=["Risk Scoring"])


def validate_branch_fast_track_risk_factors(
    submitted_factors: dict[str, Any],
    required_factor_keys: set[str],
) -> None:
    """Require exactly the supported active tenant factor keys for a branch score."""
    if not required_factor_keys:
        raise ValueError(
            "The tenant has no active customer risk-scoring rules. An Administrator "
            "must configure them before branch fast-track can be used."
        )
    unsupported = get_unsupported_factor_keys(required_factor_keys)
    if unsupported:
        raise ValueError(
            "Branch fast-track cannot use deprecated or unsupported risk factors: "
            + ", ".join(unsupported)
            + ". Deactivate those rules and replace with supported catalogue factors."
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
            "Risk factor keys must exactly match the tenant's active scoring rules ("
            + "; ".join(details)
            + ")."
        )


async def _branch_factors(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    user_id: UUID,
    customer_id: UUID,
    submitted_factors: dict[str, Any],
) -> dict[str, Any]:
    del user_id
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
        raise bad_request(
            "Start the Customer Onboarding workflow for this customer "
            "before calculating its branch risk assessment."
        )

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
            submitted_factors,
            required_factor_keys,
        )
        # Only the submitted names are used. Values are rebuilt server-side.
        return await AsyncCustomerRiskFactorService(db, tenant_id).build_factors(
            customer_id
        )
    except ValueError as exc:
        raise bad_request(str(exc)) from exc


@router.post(
    "/{customer_id}/risk-score/preview",
    response_model=APIResponse[RiskScorePreviewResponse],
    status_code=status.HTTP_200_OK,
    summary="Preview customer risk score without saving",
    description=(
        "Calculate the customer's risk score using configured rules and the "
        "applicable threshold bands. No risk profile or history row is written."
    ),
)
async def preview_customer_risk_score(
    customer_id: UUID,
    payload: RiskScoringRequest,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict[str, Any] = Depends(
        require_async_roles(
            UserRole.ADMINISTRATOR,
            UserRole.COMPLIANCE_OFFICER,
            UserRole.CUSTOMER_ONBOARDING_OFFICER,
            resource_type="risk_score",
        )
    ),
) -> APIResponse[RiskScorePreviewResponse]:
    tenant_id = UUID(current_user["tenant_id"])
    user_id = UUID(current_user["sub"])
    actor_role = UserRole(current_user["role"])

    if actor_role == UserRole.CUSTOMER_ONBOARDING_OFFICER:
        factors = await _branch_factors(
            db,
            tenant_id=tenant_id,
            user_id=user_id,
            customer_id=customer_id,
            submitted_factors=payload.factors,
        )
        risk_category = "CUSTOMER_ONBOARDING"
        assessment_source = "BRANCH_FAST_TRACK"
    else:
        factors = payload.factors
        risk_category = payload.risk_category
        assessment_source = payload.assessment_source

    try:
        result = await AsyncRiskScoringService(db, tenant_id).preview(factors=factors)
    except ValueError as exc:
        raise bad_request(str(exc)) from exc

    return APIResponse(
        success=True,
        message="Customer risk score preview calculated successfully.",
        data=RiskScorePreviewResponse(
            customer_id=customer_id,
            risk_score=result.score,
            risk_level=result.risk_level,
            risk_category=risk_category,
            assessment_source=assessment_source,
            applied_rules=[
                AppliedRiskRuleResponse.model_validate(rule)
                for rule in result.applied_rules
            ],
            persisted=False,
        ),
    )


@router.post(
    "/{customer_id}/risk-score",
    response_model=APIResponse[RiskScoringResponse],
    status_code=status.HTTP_200_OK,
    summary="Calculate customer risk score",
    description=(
        "Calculate a customer's risk score using configured risk-scoring "
        "rules and store the resulting risk profile. Branch onboarding officers "
        "may perform one first-line assessment during an onboarding workflow. "
        "For branch officers, factor values are derived by the server."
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

    existing_profile = None
    factors = payload.factors
    if actor_role == UserRole.CUSTOMER_ONBOARDING_OFFICER:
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
            raise bad_request(
                "Start the Customer Onboarding workflow for this customer "
                "before calculating its branch risk assessment."
            )

        existing_profile = await db.scalar(
            select(CustomerRiskProfile).where(
                CustomerRiskProfile.tenant_id == tenant_id,
                CustomerRiskProfile.customer_id == customer_id,
            )
        )
        if existing_profile is not None and (
            existing_profile.assessed_at < active_execution.started_at
        ):
            raise bad_request(
                "A risk assessment already exists from before this onboarding. "
                "Contact Compliance if a reassessment is required."
            )

        factors = await _branch_factors(
            db,
            tenant_id=tenant_id,
            user_id=user_id,
            customer_id=customer_id,
            submitted_factors=payload.factors,
        )
        risk_category = "CUSTOMER_ONBOARDING"
        assessment_source = "BRANCH_FAST_TRACK"
    else:
        risk_category = payload.risk_category
        assessment_source = payload.assessment_source

    profile = existing_profile
    if profile is None:
        try:
            profile = await AsyncRiskScoringService(db, tenant_id).calculate_and_store(
                customer_id=customer_id,
                factors=factors,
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
