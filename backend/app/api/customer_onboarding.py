from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.async_security import get_async_current_user, require_async_roles
from app.core.database import get_async_db
from app.core.responses import APIResponse
from app.models.user import User
from app.models.verification_case import IdentityVerificationCase
from app.models.workflow import Workflow
from app.schemas.customer_onboarding import (
    CustomerOnboardingAdvanceRequest,
    CustomerOnboardingFailureRequest,
    CustomerOnboardingProgressResponse,
    CustomerOnboardingStartRequest,
)
from app.schemas.verification_case import (
    VerificationCaseCreate,
    VerificationCaseResponse,
)
from app.schemas.workflow import WorkflowExecutionResponse, WorkflowResponse
from app.services.async_audit_service import AsyncAuditService
from app.services.async_customer_onboarding_service import (
    AsyncCustomerOnboardingService,
)
from app.services.async_customer_service import AsyncCustomerService
from app.services.async_verification_service import AsyncVerificationService
from app.services.customer_onboarding_workflow_roles import (
    align_standard_customer_onboarding_roles,
    is_standard_customer_onboarding_steps,
)
from app.utils.enums import CustomerStatus, UserRole, WorkflowStatus
from app.utils.errors import bad_request

router = APIRouter(
    prefix="/api/v1/customers",
    tags=["Customer Onboarding"],
)


_ONBOARDING_OPERATOR_ROLES = (
    UserRole.ADMINISTRATOR,
    UserRole.COMPLIANCE_OFFICER,
    UserRole.REVIEWER,
    UserRole.CUSTOMER_ONBOARDING_OFFICER,
)


def _normalized_role(value: object) -> str:
    """Normalize stored role values and enum names to one comparison key."""
    raw_value = getattr(value, "value", value)
    return "".join(
        character
        for character in str(raw_value or "").casefold()
        if character.isalnum()
    )


def _resolve_onboarding_operator_role(value: object) -> UserRole | None:
    """Resolve both enum values and legacy enum-name strings safely."""
    normalized = _normalized_role(value)
    for role in _ONBOARDING_OPERATOR_ROLES:
        if normalized in {_normalized_role(role.value), _normalized_role(role.name)}:
            return role
    return None


async def require_customer_onboarding_operator(
    request: Request,
    current_user: User = Depends(get_async_current_user),
    db: AsyncSession = Depends(get_async_db),
) -> dict[str, Any]:
    """Authorize operational onboarding using canonical or legacy role strings.

    The users table stores roles as plain strings. This dependency therefore
    accepts both the canonical enum value (for example, ``Customer Onboarding
    Officer``) and the enum member name (``CUSTOMER_ONBOARDING_OFFICER``), then
    returns the canonical value expected by the onboarding service.
    """
    canonical_role = _resolve_onboarding_operator_role(current_user.role)
    if canonical_role is None:
        raw_customer_id = request.path_params.get("customer_id")
        try:
            resource_id = UUID(str(raw_customer_id)) if raw_customer_id else None
        except (TypeError, ValueError):
            resource_id = None
        await AsyncAuditService(db).log_access_denied(
            resource_type="customer_onboarding",
            resource_id=resource_id,
            user_id=current_user.id,
            email=current_user.email,
            ip_address=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent"),
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access this resource.",
        )

    return {
        "sub": str(current_user.id),
        "email": current_user.email,
        "role": canonical_role.value,
        "tenant_id": str(current_user.tenant_id),
        "is_platform_admin": current_user.is_platform_admin,
    }


def _service(db: AsyncSession, current_user: dict) -> AsyncCustomerOnboardingService:
    db.info["tenant_user_id"] = UUID(current_user["sub"])
    db.info["tenant_user_email"] = current_user.get("email")
    return AsyncCustomerOnboardingService(db, UUID(current_user["tenant_id"]))


def _request_metadata(request: Request) -> tuple[str | None, str | None]:
    return (
        request.client.host if request.client else None,
        request.headers.get("user-agent"),
    )


async def _ensure_operator_workflow_ready(
    service: AsyncCustomerOnboardingService,
    current_user: dict[str, Any],
    *,
    ip_address: str | None,
    user_agent: str | None,
) -> Workflow:
    """Create/activate only the canonical baseline for a branch operator.

    Operators may bootstrap a tenant that has no onboarding definition, or
    activate an untouched DRAFT copy of the canonical seven-step definition.
    Customized DRAFT and deliberately INACTIVE workflows remain administrator
    controlled. No active customer execution is rewritten.
    """
    user_id = UUID(current_user["sub"])
    email = current_user["email"]
    tenant_id = UUID(current_user["tenant_id"])

    workflow = await service._find_workflow()
    if workflow is None:
        workflow = await service.ensure_default_workflow(
            user_id=user_id,
            email=email,
            ip_address=ip_address,
            user_agent=user_agent,
        )

    workflow = await align_standard_customer_onboarding_roles(
        service.db,
        tenant_id=tenant_id,
        workflow_id=workflow.id,
        user_id=user_id,
        email=email,
        ip_address=ip_address,
        user_agent=user_agent,
    )

    if workflow.status == WorkflowStatus.DRAFT:
        steps = await service.workflow_service.repository.get_steps(workflow.id)
        if not is_standard_customer_onboarding_steps(steps):
            raise bad_request(
                "The tenant's customer onboarding workflow is a customized DRAFT. "
                "An Administrator must review and activate it before officers "
                "can use it."
            )
        if await service.workflow_service.repository.has_execution(workflow.id):
            raise bad_request(
                "The DRAFT onboarding workflow has execution history and cannot be "
                "activated automatically. An Administrator must review it."
            )
        workflow = await service.workflow_service.update_workflow_status(
            workflow.id,
            WorkflowStatus.ACTIVE,
            user_id=user_id,
            email=email,
            ip_address=ip_address,
            user_agent=user_agent,
        )
    elif workflow.status != WorkflowStatus.ACTIVE:
        raise bad_request(
            "The tenant's customer onboarding workflow is INACTIVE. "
            "An Administrator must reactivate it before officers can start onboarding."
        )

    return workflow


@router.post(
    "/onboarding/workflow/initialize",
    response_model=APIResponse[WorkflowResponse],
)
async def initialize_customer_onboarding_workflow(
    request: Request,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict = Depends(require_customer_onboarding_operator),
) -> APIResponse[WorkflowResponse]:
    """Initialize the reusable workflow. Officers can bootstrap only the baseline."""
    role = UserRole(current_user["role"])
    if role not in {
        UserRole.ADMINISTRATOR,
        UserRole.CUSTOMER_ONBOARDING_OFFICER,
    }:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Only Administrators or Customer Onboarding Officers can "
                "initialize the customer onboarding workflow."
            ),
        )

    ip_address, user_agent = _request_metadata(request)
    service = _service(db, current_user)

    if role == UserRole.CUSTOMER_ONBOARDING_OFFICER:
        workflow = await _ensure_operator_workflow_ready(
            service,
            current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        )
        message = (
            "The standard customer onboarding workflow is active. "
            "You can now start customer onboarding."
        )
    else:
        workflow = await service.ensure_default_workflow(
            user_id=UUID(current_user["sub"]),
            email=current_user["email"],
            ip_address=ip_address,
            user_agent=user_agent,
        )
        workflow = await align_standard_customer_onboarding_roles(
            db,
            tenant_id=UUID(current_user["tenant_id"]),
            workflow_id=workflow.id,
            user_id=UUID(current_user["sub"]),
            email=current_user["email"],
            ip_address=ip_address,
            user_agent=user_agent,
        )
        message = (
            "Customer onboarding workflow is ready. Standard branch steps are "
            "assigned to Customer Onboarding Officers; compliance steps remain "
            "assigned to Compliance Officers."
        )

    return APIResponse(
        success=True,
        message=message,
        data=WorkflowResponse.model_validate(workflow),
    )


@router.post(
    "/{customer_id}/onboarding",
    response_model=APIResponse[WorkflowExecutionResponse],
)
async def start_onboarding(
    customer_id: UUID,
    request: Request,
    payload: CustomerOnboardingStartRequest | None = None,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict = Depends(require_customer_onboarding_operator),
) -> APIResponse[WorkflowExecutionResponse]:
    service = _service(db, current_user)
    ip_address, user_agent = _request_metadata(request)

    # A branch officer may bootstrap the fixed baseline on first use. This is
    # intentionally limited to the standard seven-step workflow; a customized
    # or deliberately inactive definition remains Administrator-controlled.
    if UserRole(current_user["role"]) == UserRole.CUSTOMER_ONBOARDING_OFFICER:
        await _ensure_operator_workflow_ready(
            service,
            current_user,
            ip_address=ip_address,
            user_agent=user_agent,
        )
    else:
        workflow = await service._find_workflow()
        if workflow is not None:
            await align_standard_customer_onboarding_roles(
                db,
                tenant_id=UUID(current_user["tenant_id"]),
                workflow_id=workflow.id,
                user_id=UUID(current_user["sub"]),
                email=current_user["email"],
                ip_address=ip_address,
                user_agent=user_agent,
            )

    execution = await service.start(
        customer_id=customer_id,
        user_id=UUID(current_user["sub"]),
        email=current_user["email"],
        actor_role=UserRole(current_user["role"]),
        intake_channel=(
            payload.intake_channel
            if payload is not None
            else CustomerOnboardingStartRequest().intake_channel
        ),
        ip_address=ip_address,
        user_agent=user_agent,
    )
    return APIResponse(
        success=True,
        message="Customer onboarding started successfully.",
        data=WorkflowExecutionResponse.model_validate(execution),
    )


@router.get(
    "/{customer_id}/onboarding",
    response_model=APIResponse[WorkflowExecutionResponse],
)
async def get_onboarding(
    customer_id: UUID,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict = Depends(require_customer_onboarding_operator),
) -> APIResponse[WorkflowExecutionResponse]:
    execution = await _service(db, current_user).get(customer_id=customer_id)
    return APIResponse(
        success=True,
        message="Customer onboarding retrieved successfully.",
        data=WorkflowExecutionResponse.model_validate(execution),
    )


@router.get(
    "/{customer_id}/onboarding/verification-cases",
    response_model=APIResponse[list[VerificationCaseResponse]],
)
async def get_onboarding_verification_cases(
    customer_id: UUID,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict = Depends(require_customer_onboarding_operator),
) -> APIResponse[list[VerificationCaseResponse]]:
    """Return read-only verification outcomes for the onboarding stepper.

    This grants onboarding staff visibility into status only. It does not grant
    case creation, assignment, review or decision permissions.
    """
    service = _service(db, current_user)
    await service._require_customer(customer_id)
    result = await db.scalars(
        select(IdentityVerificationCase)
        .where(
            IdentityVerificationCase.tenant_id == service.tenant_id,
            IdentityVerificationCase.customer_id == customer_id,
        )
        .order_by(IdentityVerificationCase.created_at.asc())
    )
    cases = list(result.all())
    return APIResponse(
        success=True,
        message="Customer verification outcomes retrieved successfully.",
        data=[VerificationCaseResponse.model_validate(case) for case in cases],
    )


@router.post(
    "/{customer_id}/onboarding/verification-cases",
    response_model=APIResponse[VerificationCaseResponse],
    status_code=201,
)
async def create_onboarding_verification_case(
    customer_id: UUID,
    payload: VerificationCaseCreate,
    request: Request,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict = Depends(require_customer_onboarding_operator),
) -> APIResponse[VerificationCaseResponse]:
    """Create a draft evidence case for staff-assisted document collection.

    This narrow onboarding operation allows the branch officer to open the
    customer's draft identity/address case. It does not allow queue submission,
    reviewer assignment, provider submission, or a verification decision.
    """
    role = UserRole(current_user["role"])
    if role not in {UserRole.ADMINISTRATOR, UserRole.CUSTOMER_ONBOARDING_OFFICER}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Only Administrators and Customer Onboarding Officers "
                "can create draft onboarding evidence cases."
            ),
        )

    service = _service(db, current_user)
    await service._require_customer(customer_id)
    ip_address, user_agent = _request_metadata(request)
    verification_service = AsyncVerificationService(db, UUID(current_user["tenant_id"]))
    case = await verification_service.create_case(
        customer_id=customer_id,
        case_data=payload,
        user_id=UUID(current_user["sub"]),
        email=current_user["email"],
        ip_address=ip_address,
        user_agent=user_agent,
    )
    return APIResponse(
        success=True,
        message="Draft verification case created for onboarding document collection.",
        data=VerificationCaseResponse.model_validate(case),
    )


@router.get(
    "/{customer_id}/onboarding/progress",
    response_model=APIResponse[CustomerOnboardingProgressResponse],
)
async def get_onboarding_progress(
    customer_id: UUID,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict = Depends(require_customer_onboarding_operator),
) -> APIResponse[CustomerOnboardingProgressResponse]:
    progress = await _service(db, current_user).get_progress(customer_id=customer_id)
    return APIResponse(
        success=True,
        message="Customer onboarding progress retrieved successfully.",
        data=progress,
    )


@router.post(
    "/{customer_id}/onboarding/advance",
    response_model=APIResponse[WorkflowExecutionResponse],
)
async def advance_onboarding(
    customer_id: UUID,
    payload: CustomerOnboardingAdvanceRequest,
    request: Request,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict = Depends(require_customer_onboarding_operator),
) -> APIResponse[WorkflowExecutionResponse]:
    ip_address, user_agent = _request_metadata(request)
    service = _service(db, current_user)

    execution = await service.advance(
        customer_id=customer_id,
        user_id=UUID(current_user["sub"]),
        email=current_user["email"],
        actor_role=UserRole(current_user["role"]),
        notes=payload.notes,
        result=payload.result,
        ip_address=ip_address,
        user_agent=user_agent,
    )

    # Completing the final, Compliance-owned "Approved" step is the only
    # ordinary workflow action that promotes the customer to VERIFIED. The
    # status service records the status history, audit event and webhook.
    completed_steps = sorted(
        execution.step_executions, key=lambda item: item.order_number
    )
    final_step = completed_steps[-1] if completed_steps else None
    if (
        execution.status.value == "COMPLETED"
        and final_step is not None
        and final_step.step_name.strip().casefold() == "approved"
    ):
        customer_service = AsyncCustomerService(db, UUID(current_user["tenant_id"]))
        customer = await customer_service.get_customer(customer_id)
        if customer.status == CustomerStatus.NEW:
            customer = await customer_service.update_status(
                customer_id=customer_id,
                new_status=CustomerStatus.PENDING_VERIFICATION,
                changed_by=UUID(current_user["sub"]),
                email=current_user["email"],
                ip_address=ip_address,
                user_agent=user_agent,
            )
        if customer.status == CustomerStatus.PENDING_VERIFICATION:
            await customer_service.update_status(
                customer_id=customer_id,
                new_status=CustomerStatus.VERIFIED,
                changed_by=UUID(current_user["sub"]),
                email=current_user["email"],
                ip_address=ip_address,
                user_agent=user_agent,
            )

    return APIResponse(
        success=True,
        message="Customer onboarding step completed successfully.",
        data=WorkflowExecutionResponse.model_validate(execution),
    )


@router.post(
    "/{customer_id}/onboarding/fail",
    response_model=APIResponse[WorkflowExecutionResponse],
)
async def fail_onboarding(
    customer_id: UUID,
    payload: CustomerOnboardingFailureRequest,
    request: Request,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict = Depends(
        require_async_roles(
            UserRole.ADMINISTRATOR,
            UserRole.COMPLIANCE_OFFICER,
            UserRole.REVIEWER,
        )
    ),
) -> APIResponse[WorkflowExecutionResponse]:
    ip_address, user_agent = _request_metadata(request)
    execution = await _service(db, current_user).fail(
        customer_id=customer_id,
        user_id=UUID(current_user["sub"]),
        email=current_user["email"],
        actor_role=UserRole(current_user["role"]),
        notes=payload.notes,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    return APIResponse(
        success=True,
        message="Customer onboarding step failed.",
        data=WorkflowExecutionResponse.model_validate(execution),
    )


@router.post(
    "/{customer_id}/onboarding/retry",
    response_model=APIResponse[WorkflowExecutionResponse],
)
async def retry_onboarding(
    customer_id: UUID,
    request: Request,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict = Depends(require_customer_onboarding_operator),
) -> APIResponse[WorkflowExecutionResponse]:
    ip_address, user_agent = _request_metadata(request)
    execution = await _service(db, current_user).retry(
        customer_id=customer_id,
        user_id=UUID(current_user["sub"]),
        email=current_user["email"],
        actor_role=UserRole(current_user["role"]),
        ip_address=ip_address,
        user_agent=user_agent,
    )
    return APIResponse(
        success=True,
        message="Customer onboarding step retry started.",
        data=WorkflowExecutionResponse.model_validate(execution),
    )
