from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.async_security import require_async_roles
from app.core.database import get_async_db
from app.core.responses import APIResponse
from app.schemas.customer_onboarding import (
    CustomerOnboardingAdvanceRequest,
    CustomerOnboardingFailureRequest,
    CustomerOnboardingProgressResponse,
    CustomerOnboardingStartRequest,
)
from app.schemas.workflow import WorkflowExecutionResponse, WorkflowResponse
from app.services.async_customer_onboarding_service import (
    AsyncCustomerOnboardingService,
)
from app.utils.enums import UserRole

router = APIRouter(
    prefix="/api/v1/customers",
    tags=["Customer Onboarding"],
)


def _service(db: AsyncSession, current_user: dict) -> AsyncCustomerOnboardingService:
    db.info["tenant_user_id"] = UUID(current_user["sub"])
    db.info["tenant_user_email"] = current_user.get("email")
    return AsyncCustomerOnboardingService(db, UUID(current_user["tenant_id"]))


def _request_metadata(request: Request) -> tuple[str | None, str | None]:
    return (
        request.client.host if request.client else None,
        request.headers.get("user-agent"),
    )


@router.post(
    "/onboarding/workflow/initialize",
    response_model=APIResponse[WorkflowResponse],
)
async def initialize_customer_onboarding_workflow(
    request: Request,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict = Depends(
        require_async_roles(UserRole.ADMINISTRATOR, resource_type="workflow")
    ),
) -> APIResponse[WorkflowResponse]:
    """Ensure that this tenant has a baseline customer onboarding workflow."""
    ip_address, user_agent = _request_metadata(request)
    workflow = await _service(db, current_user).ensure_default_workflow(
        user_id=UUID(current_user["sub"]),
        email=current_user["email"],
        ip_address=ip_address,
        user_agent=user_agent,
    )
    return APIResponse(
        success=True,
        message="Customer onboarding workflow is ready for review.",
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
    current_user: dict = Depends(
        require_async_roles(
            UserRole.ADMINISTRATOR,
            UserRole.COMPLIANCE_OFFICER,
            UserRole.REVIEWER,
        )
    ),
) -> APIResponse[WorkflowExecutionResponse]:
    service = _service(db, current_user)
    ip_address, user_agent = _request_metadata(request)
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
    current_user: dict = Depends(
        require_async_roles(
            UserRole.ADMINISTRATOR,
            UserRole.COMPLIANCE_OFFICER,
            UserRole.REVIEWER,
        )
    ),
) -> APIResponse[WorkflowExecutionResponse]:
    execution = await _service(db, current_user).get(customer_id=customer_id)
    return APIResponse(
        success=True,
        message="Customer onboarding retrieved successfully.",
        data=WorkflowExecutionResponse.model_validate(execution),
    )


@router.get(
    "/{customer_id}/onboarding/progress",
    response_model=APIResponse[CustomerOnboardingProgressResponse],
)
async def get_onboarding_progress(
    customer_id: UUID,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict = Depends(
        require_async_roles(
            UserRole.ADMINISTRATOR,
            UserRole.COMPLIANCE_OFFICER,
            UserRole.REVIEWER,
        )
    ),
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
    current_user: dict = Depends(
        require_async_roles(
            UserRole.ADMINISTRATOR,
            UserRole.COMPLIANCE_OFFICER,
            UserRole.REVIEWER,
        )
    ),
) -> APIResponse[WorkflowExecutionResponse]:
    ip_address, user_agent = _request_metadata(request)
    execution = await _service(db, current_user).advance(
        customer_id=customer_id,
        user_id=UUID(current_user["sub"]),
        email=current_user["email"],
        actor_role=UserRole(current_user["role"]),
        notes=payload.notes,
        result=payload.result,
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
    current_user: dict = Depends(
        require_async_roles(
            UserRole.ADMINISTRATOR,
            UserRole.COMPLIANCE_OFFICER,
            UserRole.REVIEWER,
        )
    ),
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
