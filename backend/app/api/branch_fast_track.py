import hashlib
import json
from typing import Any, Protocol
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.async_security import require_async_roles
from app.core.database import get_async_db
from app.core.responses import APIResponse
from app.models.customer import Customer
from app.models.document import CustomerDocument
from app.models.workflow import Workflow, WorkflowExecution, WorkflowStepExecution
from app.schemas.branch_fast_track import (
    BranchFastTrackCompleteRequest,
    BranchFastTrackEscalationRequest,
    BranchFastTrackEscalationResponse,
    BranchFastTrackPolicyResponse,
)
from app.schemas.document_fraud_analysis import DocumentFraudAnalysisResponse
from app.schemas.risk_factor_catalogue import RiskFactorCatalogueEntryResponse
from app.schemas.workflow import WorkflowExecutionResponse
from app.services.async_branch_fast_track_escalation_service import (
    AsyncBranchFastTrackEscalationService,
)
from app.services.async_branch_fast_track_service import (
    AsyncBranchFastTrackService,
)
from app.services.async_document_processing_service import (
    AsyncDocumentFraudAnalysisService,
)
from app.services.risk_factor_catalogue import get_risk_factor_definition
from app.utils.enums import (
    DocumentStatus,
    UserRole,
    WorkflowExecutionStatus,
    WorkflowStepExecutionStatus,
)
from app.utils.errors import bad_request, forbidden, not_found


class IdentityWorkflowStepLike(Protocol):
    """Minimum interface required for branch fast-track step promotion."""

    status: WorkflowStepExecutionStatus
    assigned_role: str


router = APIRouter(prefix="/api/v1", tags=["Branch Fast-Track Onboarding"])


def _service(db: AsyncSession, user: dict[str, Any]) -> AsyncBranchFastTrackService:
    db.info["tenant_user_id"] = UUID(user["sub"])
    db.info["tenant_user_email"] = user.get("email")
    return AsyncBranchFastTrackService(db, UUID(user["tenant_id"]))


def _policy_details(
    policy: Any,
) -> tuple[bool, list[str], list[RiskFactorCatalogueEntryResponse]]:
    entries: list[RiskFactorCatalogueEntryResponse] = []
    unsupported: set[str] = set()
    for key in policy.risk_factor_keys:
        definition = get_risk_factor_definition(key)
        if definition is None:
            unsupported.add(key)
            continue
        entries.append(
            RiskFactorCatalogueEntryResponse.model_validate(definition.to_dict())
        )
        if not definition.selectable_for_new_rules:
            unsupported.add(key)
    usable = bool(
        policy.enabled
        and policy.max_risk_score is not None
        and policy.risk_factor_keys
        and not unsupported
    )
    return usable, sorted(unsupported), entries


def _policy_version(policy: Any) -> str:
    """Stable hash of the policy fields that affect branch fast-track eligibility.

    The officer form includes this token so the backend can detect a stale
    form without needing to compare the full key set on every request.
    """
    payload = {
        "enabled": bool(policy.enabled),
        "max_risk_score": policy.max_risk_score,
        "risk_factor_keys": sorted(policy.risk_factor_keys),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _require_usable_policy(policy: Any) -> None:
    usable, unsupported, _ = _policy_details(policy)
    if not usable:
        if unsupported:
            raise forbidden(
                "Branch fast-track is unavailable because active risk rules "
                "contain deprecated or unsupported factors: "
                + ", ".join(unsupported)
                + "."
            )
        raise forbidden("Branch fast-track onboarding is not enabled for this tenant.")


def _promote_identity_step_for_branch_fast_track(
    identity_step: IdentityWorkflowStepLike | None,
    *,
    policy_enabled: bool,
    actor_is_starter: bool,
) -> bool:
    """Allow the initiating branch officer to own only the active identity step."""
    if (
        not policy_enabled
        or not actor_is_starter
        or identity_step is None
        or identity_step.status != WorkflowStepExecutionStatus.IN_PROGRESS
        or identity_step.assigned_role != UserRole.REVIEWER.value
    ):
        return False
    identity_step.assigned_role = UserRole.CUSTOMER_ONBOARDING_OFFICER.value
    return True


@router.get(
    "/onboarding/branch-fast-track/policy",
    response_model=APIResponse[BranchFastTrackPolicyResponse],
    status_code=status.HTTP_200_OK,
    summary="Get branch fast-track onboarding policy",
)
async def get_branch_fast_track_policy(
    db: AsyncSession = Depends(get_async_db),
    current_user: dict[str, Any] = Depends(
        require_async_roles(
            UserRole.CUSTOMER_ONBOARDING_OFFICER,
            resource_type="customer_onboarding",
        )
    ),
) -> APIResponse[BranchFastTrackPolicyResponse]:
    policy = await _service(db, current_user).get_policy()
    usable, unsupported, entries = _policy_details(policy)
    return APIResponse(
        success=True,
        message="Branch fast-track onboarding policy retrieved successfully.",
        data=BranchFastTrackPolicyResponse(
            enabled=usable,
            max_risk_score=policy.max_risk_score,
            risk_factor_keys=list(policy.risk_factor_keys),
            risk_factors=entries,
            unsupported_factor_keys=unsupported,
            policy_version=_policy_version(policy),
        ),
    )


@router.post(
    "/customers/{customer_id}/onboarding/branch-fast-track/analyze-documents",
    response_model=APIResponse[list[DocumentFraudAnalysisResponse]],
    status_code=status.HTTP_200_OK,
    summary="Run deterministic document authenticity checks for branch onboarding",
)
async def analyze_branch_onboarding_documents(
    customer_id: UUID,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict[str, Any] = Depends(
        require_async_roles(
            UserRole.CUSTOMER_ONBOARDING_OFFICER,
            resource_type="customer_onboarding",
        )
    ),
) -> APIResponse[list[DocumentFraudAnalysisResponse]]:
    user_id = UUID(current_user["sub"])
    tenant_id = UUID(current_user["tenant_id"])
    service = _service(db, current_user)
    policy = await service.get_policy()
    _require_usable_policy(policy)

    customer = await db.scalar(
        select(Customer).where(
            Customer.id == customer_id,
            Customer.tenant_id == tenant_id,
        )
    )
    if customer is None:
        raise not_found("Customer")

    execution = await db.scalar(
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
    if execution is None:
        raise forbidden(
            "Start the Customer Onboarding workflow with this account before "
            "running branch document checks."
        )

    document_result = await db.scalars(
        select(CustomerDocument.id).where(
            CustomerDocument.tenant_id == tenant_id,
            CustomerDocument.customer_id == customer_id,
            CustomerDocument.status != DocumentStatus.SUPERSEDED,
        )
    )
    document_ids = list(document_result.all())
    if not document_ids:
        raise bad_request(
            "Upload the customer's documents before running fraud checks."
        )

    fraud_service = AsyncDocumentFraudAnalysisService(db, tenant_id)
    results: list[DocumentFraudAnalysisResponse] = []
    for document_id in document_ids:
        results.append(
            await fraud_service.analyze(
                document_id,
                user_id=user_id,
                use_ai=False,
            )
        )

    return APIResponse(
        success=True,
        message=(
            "Deterministic document authenticity checks completed. Any flagged "
            "document requires Compliance review."
        ),
        data=results,
    )


@router.post(
    "/customers/{customer_id}/onboarding/branch-fast-track/complete",
    response_model=APIResponse[WorkflowExecutionResponse],
    status_code=status.HTTP_200_OK,
    summary="Complete an eligible branch onboarding without a separate Compliance step",
    description=(
        "Completes a low-risk customer onboarding when the tenant has enabled "
        "branch fast-track and configured only supported system-owned risk factors."
    ),
)
async def complete_branch_fast_track(
    customer_id: UUID,
    payload: BranchFastTrackCompleteRequest,
    request: Request,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict[str, Any] = Depends(
        require_async_roles(
            UserRole.CUSTOMER_ONBOARDING_OFFICER,
            resource_type="customer_onboarding",
        )
    ),
) -> APIResponse[WorkflowExecutionResponse]:
    actor_id = UUID(current_user["sub"])
    tenant_id = UUID(current_user["tenant_id"])
    service = _service(db, current_user)

    policy = await service.get_policy()
    _require_usable_policy(policy)

    active_execution = await db.scalar(
        select(WorkflowExecution)
        .join(Workflow, Workflow.id == WorkflowExecution.workflow_id)
        .where(
            WorkflowExecution.tenant_id == tenant_id,
            WorkflowExecution.entity_type == "customer",
            WorkflowExecution.entity_id == customer_id,
            WorkflowExecution.status == WorkflowExecutionStatus.IN_PROGRESS,
            WorkflowExecution.started_by == actor_id,
            Workflow.name == "Customer Onboarding",
            Workflow.tenant_id == tenant_id,
        )
        .with_for_update()
    )
    if active_execution is not None:
        step_result = await db.scalars(
            select(WorkflowStepExecution)
            .where(
                WorkflowStepExecution.tenant_id == tenant_id,
                WorkflowStepExecution.workflow_execution_id == active_execution.id,
            )
            .order_by(WorkflowStepExecution.order_number.asc())
            .with_for_update()
        )
        steps = list(step_result.all())
        identity_step = next(
            (step for step in steps if step.step_name == "Identity Verification"),
            None,
        )
        if _promote_identity_step_for_branch_fast_track(
            identity_step,
            policy_enabled=True,
            actor_is_starter=active_execution.started_by == actor_id,
        ):
            await db.flush()

    ip_address = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    execution = await service.complete(
        customer_id=customer_id,
        actor_id=actor_id,
        actor_role=UserRole(current_user["role"]),
        email=str(current_user.get("email") or ""),
        notes=payload.notes,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    return APIResponse(
        success=True,
        message=(
            "Customer onboarding completed through the branch fast-track process."
        ),
        data=WorkflowExecutionResponse.model_validate(execution),
    )


@router.post(
    "/customers/{customer_id}/onboarding/branch-fast-track/escalate",
    response_model=APIResponse[BranchFastTrackEscalationResponse],
    status_code=status.HTTP_200_OK,
    summary="Send an onboarding identity exception to an independent Reviewer",
)
async def escalate_branch_fast_track_exception(
    customer_id: UUID,
    payload: BranchFastTrackEscalationRequest,
    request: Request,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict[str, Any] = Depends(
        require_async_roles(
            UserRole.CUSTOMER_ONBOARDING_OFFICER,
            resource_type="customer_onboarding",
        )
    ),
) -> APIResponse[BranchFastTrackEscalationResponse]:
    actor_id = UUID(current_user["sub"])
    tenant_id = UUID(current_user["tenant_id"])
    db.info["tenant_user_id"] = actor_id
    db.info["tenant_user_email"] = current_user.get("email")
    service = AsyncBranchFastTrackEscalationService(db, tenant_id)
    result = await service.escalate(
        customer_id=customer_id,
        actor_id=actor_id,
        actor_email=str(current_user.get("email") or ""),
        request=payload,
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    return APIResponse(
        success=True,
        message="The onboarding exception was sent to an independent Reviewer.",
        data=result,
    )
