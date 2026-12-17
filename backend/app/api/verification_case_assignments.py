from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.async_security import require_async_roles
from app.core.database import get_async_db
from app.core.responses import APIResponse
from app.models.user import User
from app.schemas.verification_case_assignment import (
    AssignedVerificationCaseResponse,
    AssignedVerificationCasesResponse,
    VerificationCaseAssignmentHistoryResponse,
    VerificationCaseAssignmentRequest,
    VerificationCaseAssignmentResponse,
    VerificationReviewerOption,
)
from app.services.async_single_employee_verification_service import (
    AsyncSingleEmployeeVerificationService,
)
from app.services.async_verification_mode_policy import (
    is_single_employee_mode_enabled,
)
from app.services.async_verification_supporting_service import (
    AsyncVerificationCaseAssignmentService,
)
from app.services.verification_case_evidence import require_case_documents_approved
from app.utils.enums import UserRole, UserStatus
from app.utils.errors import unauthorized

router = APIRouter(
    prefix="/api/v1",
    tags=["Verification Case Assignments"],
)


def _get_authenticated_user(current_user: dict[str, Any]) -> tuple[UUID, str]:
    raw_user_id = current_user["sub"]
    try:
        user_id = UUID(str(raw_user_id))
    except (TypeError, ValueError) as exc:
        raise unauthorized("Invalid authenticated user.") from exc

    email = current_user["email"]
    if not isinstance(email, str) or not email:
        raise unauthorized("Authenticated user email is missing.")
    return user_id, email


def _request_metadata(request: Request) -> tuple[str | None, str | None]:
    client_host = request.client.host if request.client is not None else None
    return client_host, request.headers.get("user-agent")


def _service_for_tenant(
    db: AsyncSession,
    current_user: dict[str, Any],
) -> AsyncVerificationCaseAssignmentService:
    return AsyncVerificationCaseAssignmentService(
        db,
        tenant_id=UUID(current_user["tenant_id"]),
    )


@router.get(
    "/verification-cases/reviewers",
    response_model=APIResponse[list[VerificationReviewerOption]],
    status_code=status.HTTP_200_OK,
    summary="List active reviewers available for verification assignment",
)
async def list_verification_reviewers(
    db: AsyncSession = Depends(get_async_db),
    current_user: dict[str, Any] = Depends(
        require_async_roles(
            UserRole.ADMINISTRATOR,
            UserRole.COMPLIANCE_OFFICER,
            resource_type="verification_case",
        )
    ),
) -> APIResponse[list[VerificationReviewerOption]]:
    tenant_id = UUID(current_user["tenant_id"])
    reviewers_result = await db.scalars(
        select(User)
        .where(
            User.tenant_id == tenant_id,
            User.role == UserRole.REVIEWER.value,
            User.status == UserStatus.ACTIVE,
            User.is_deleted.is_(False),
            User.is_platform_admin.is_(False),
        )
        .order_by(User.last_name.asc(), User.first_name.asc(), User.email.asc())
    )
    reviewers = list(reviewers_result.all())
    return APIResponse(
        success=True,
        message="Active verification reviewers retrieved successfully.",
        data=[VerificationReviewerOption.model_validate(item) for item in reviewers],
    )


@router.get(
    "/verification-cases/workflow-policy",
    response_model=APIResponse[dict[str, bool]],
    status_code=status.HTTP_200_OK,
    summary="Get verification workflow policy",
    description=(
        "Returns whether the tenant's current application configuration allows "
        "an Administrator or Compliance Officer in a tenant that has enabled "
        "single-employee verification to review a case assigned to their account."
    ),
)
async def get_verification_workflow_policy(
    db: AsyncSession = Depends(get_async_db),
    current_user: dict[str, Any] = Depends(
        require_async_roles(
            UserRole.ADMINISTRATOR,
            UserRole.COMPLIANCE_OFFICER,
            UserRole.REVIEWER,
            resource_type="verification_case",
        )
    ),
) -> APIResponse[dict[str, bool]]:
    enabled = await is_single_employee_mode_enabled(db, UUID(current_user["tenant_id"]))
    return APIResponse(
        success=True,
        message="Verification workflow policy retrieved successfully.",
        data={"single_employee_mode_enabled": enabled},
    )


@router.patch(
    "/customers/{customer_id}/verification-cases/{verification_case_id}/assignment",
    response_model=APIResponse[VerificationCaseAssignmentResponse],
    status_code=status.HTTP_200_OK,
    summary="Assign a verification case",
    description=(
        "Assign or reassign a PENDING verification case to an active Reviewer. "
        "When single-employee mode is enabled, an Administrator or Compliance "
        "Officer may instead assign the case to their own account. All attached "
        "documents must have completed, human-approved extractions."
    ),
)
async def assign_verification_case(
    customer_id: UUID,
    verification_case_id: UUID,
    payload: VerificationCaseAssignmentRequest,
    request: Request,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict[str, Any] = Depends(
        require_async_roles(
            UserRole.ADMINISTRATOR,
            UserRole.COMPLIANCE_OFFICER,
            resource_type="verification_case",
        )
    ),
) -> APIResponse[VerificationCaseAssignmentResponse]:
    user_id, email = _get_authenticated_user(current_user)
    actor_role = UserRole(current_user["role"])
    tenant_id = UUID(current_user["tenant_id"])

    # Prevent draft cases, missing documents, and unfinished/rejected extraction
    # reviews from being placed in a reviewer's workload queue.
    await require_case_documents_approved(
        db,
        tenant_id=tenant_id,
        customer_id=customer_id,
        verification_case_id=verification_case_id,
        require_pending=True,
    )
    ip_address, user_agent = _request_metadata(request)
    if payload.assigned_to == user_id:
        history = await AsyncSingleEmployeeVerificationService(
            db, tenant_id=tenant_id
        ).assign_case_to_self(
            customer_id=customer_id,
            verification_case_id=verification_case_id,
            actor_id=user_id,
            actor_role=actor_role,
            actor_email=email,
            ip_address=ip_address,
            user_agent=user_agent,
        )
    else:
        history = await _service_for_tenant(db, current_user).assign_case(
            customer_id=customer_id,
            verification_case_id=verification_case_id,
            reviewer_id=payload.assigned_to,
            assigned_by=user_id,
            assigned_by_email=email,
            ip_address=ip_address,
            user_agent=user_agent,
        )
    response = VerificationCaseAssignmentResponse(
        verification_case_id=history.verification_case_id,
        assigned_to=history.assigned_to,
        assigned_at=history.assigned_at,
        assigned_by=history.assigned_by,
        previous_reviewer=history.previous_reviewer,
    )
    return APIResponse(
        success=True,
        message="Verification case assigned successfully.",
        data=response,
    )


@router.get(
    (
        "/customers/{customer_id}/verification-cases/"
        "{verification_case_id}/assignment-history"
    ),
    response_model=APIResponse[list[VerificationCaseAssignmentHistoryResponse]],
    status_code=status.HTTP_200_OK,
    summary="Get verification case assignment history",
    description="Return assignment and reassignment history for a verification case.",
)
async def get_verification_case_assignment_history(
    customer_id: UUID,
    verification_case_id: UUID,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict[str, Any] = Depends(
        require_async_roles(
            UserRole.ADMINISTRATOR,
            UserRole.COMPLIANCE_OFFICER,
            UserRole.REVIEWER,
            resource_type="verification_case",
        )
    ),
) -> APIResponse[list[VerificationCaseAssignmentHistoryResponse]]:
    history = await _service_for_tenant(db, current_user).get_assignment_history(
        customer_id=customer_id,
        verification_case_id=verification_case_id,
    )
    return APIResponse(
        success=True,
        message="Verification case assignment history retrieved successfully.",
        data=[
            VerificationCaseAssignmentHistoryResponse.model_validate(item)
            for item in history
        ],
    )


@router.get(
    "/verification-cases/assigned-to-me",
    response_model=APIResponse[AssignedVerificationCasesResponse],
    status_code=status.HTTP_200_OK,
    summary="Get assigned verification cases",
    description="Return verification cases assigned to the authenticated user.",
)
async def get_my_assigned_verification_cases(
    db: AsyncSession = Depends(get_async_db),
    current_user: dict[str, Any] = Depends(
        require_async_roles(
            UserRole.ADMINISTRATOR,
            UserRole.COMPLIANCE_OFFICER,
            UserRole.REVIEWER,
            resource_type="verification_case",
        )
    ),
) -> APIResponse[AssignedVerificationCasesResponse]:
    user_id, _ = _get_authenticated_user(current_user)
    cases = await _service_for_tenant(db, current_user).get_assigned_cases(user_id)
    response_cases = [
        AssignedVerificationCaseResponse(
            verification_case_id=case.id,
            customer_id=case.customer_id,
            verification_type=case.verification_type.value,
            status=case.status.value,
            assigned_to=case.assigned_to,
            assigned_at=case.assigned_at,
            assigned_by=case.assigned_by,
            created_at=case.created_at,
            updated_at=case.updated_at,
            completed_at=case.completed_at,
        )
        for case in cases
        if case.assigned_to is not None
    ]
    return APIResponse(
        success=True,
        message="Assigned verification cases retrieved successfully.",
        data=AssignedVerificationCasesResponse(
            total=len(response_cases), cases=response_cases
        ),
    )


@router.get(
    "/verification-cases/assigned",
    response_model=APIResponse[AssignedVerificationCasesResponse],
    status_code=status.HTTP_200_OK,
    summary="Get all assigned verification cases",
    description=(
        "Return assigned verification cases for workload management. "
        "Only administrators and compliance officers can access this endpoint."
    ),
)
async def get_all_assigned_verification_cases(
    db: AsyncSession = Depends(get_async_db),
    current_user: dict[str, Any] = Depends(
        require_async_roles(
            UserRole.ADMINISTRATOR,
            UserRole.COMPLIANCE_OFFICER,
            resource_type="verification_case",
        )
    ),
) -> APIResponse[AssignedVerificationCasesResponse]:
    cases = await _service_for_tenant(db, current_user).get_all_assigned_cases()
    response_cases = [
        AssignedVerificationCaseResponse(
            verification_case_id=case.id,
            customer_id=case.customer_id,
            verification_type=case.verification_type.value,
            status=case.status.value,
            assigned_to=case.assigned_to,
            assigned_at=case.assigned_at,
            assigned_by=case.assigned_by,
            created_at=case.created_at,
            updated_at=case.updated_at,
            completed_at=case.completed_at,
        )
        for case in cases
        if case.assigned_to is not None
    ]
    return APIResponse(
        success=True,
        message="Assigned verification cases retrieved successfully.",
        data=AssignedVerificationCasesResponse(
            total=len(response_cases), cases=response_cases
        ),
    )
