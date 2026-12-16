from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.async_security import require_async_roles
from app.core.database import get_async_db
from app.core.responses import APIResponse
from app.schemas.verification_review import (
    VerificationReviewCreate,
    VerificationReviewResponse,
)
from app.services.async_verification_mode_policy import (
    is_single_employee_mode_enabled,
)
from app.services.async_verification_supporting_service import (
    AsyncVerificationReviewService,
)
from app.services.verification_case_evidence import require_case_documents_approved
from app.services.verification_single_employee_policy import (
    ensure_single_employee_manager,
)
from app.utils.enums import UserRole

router = APIRouter(
    prefix=(
        "/api/v1/customers/{customer_id}"
        "/verification-cases/{verification_case_id}/reviews"
    ),
    tags=["Verification Reviews"],
)


async def _authorize_case_reviewer(
    current_user: dict[str, Any],
    db: AsyncSession,
) -> None:
    """Permit Reviewers, or tenant-enabled managers assigned to themselves."""
    actor_role = UserRole(current_user["role"])
    if actor_role == UserRole.REVIEWER:
        return
    enabled = await is_single_employee_mode_enabled(db, UUID(current_user["tenant_id"]))
    ensure_single_employee_manager(actor_role, enabled=enabled)


@router.post(
    "/start",
    response_model=APIResponse[None],
    status_code=status.HTTP_200_OK,
    summary="Start verification case review",
    description="Starts review after confirming all attached documents are approved.",
)
async def start_review(
    request: Request,
    customer_id: UUID,
    verification_case_id: UUID,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict[str, Any] = Depends(
        require_async_roles(
            UserRole.REVIEWER,
            UserRole.ADMINISTRATOR,
            UserRole.COMPLIANCE_OFFICER,
            resource_type="verification_case",
        )
    ),
) -> APIResponse[None]:
    await _authorize_case_reviewer(current_user, db)
    reviewer_id = UUID(current_user["sub"])
    tenant_id = UUID(current_user["tenant_id"])
    await require_case_documents_approved(
        db,
        tenant_id=tenant_id,
        customer_id=customer_id,
        verification_case_id=verification_case_id,
        reviewer_id=reviewer_id,
    )
    service = AsyncVerificationReviewService(db, tenant_id)

    await service.start_review(
        customer_id=customer_id,
        verification_case_id=verification_case_id,
        reviewer_id=reviewer_id,
        email=current_user["email"],
        ip_address=(request.client.host if request.client else None),
        user_agent=request.headers.get("user-agent"),
    )

    return APIResponse(
        success=True,
        message="Verification review started successfully.",
        data=None,
    )


@router.post(
    "",
    response_model=APIResponse[VerificationReviewResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Review a verification case",
    description=(
        "Creates a case-level reviewer decision after confirming approved evidence."
    ),
)
async def create_review(
    request: Request,
    customer_id: UUID,
    verification_case_id: UUID,
    review_data: VerificationReviewCreate,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict[str, Any] = Depends(
        require_async_roles(
            UserRole.REVIEWER,
            UserRole.ADMINISTRATOR,
            UserRole.COMPLIANCE_OFFICER,
            resource_type="verification_case",
        )
    ),
) -> APIResponse[VerificationReviewResponse]:
    await _authorize_case_reviewer(current_user, db)
    reviewer_id = UUID(current_user["sub"])
    tenant_id = UUID(current_user["tenant_id"])
    await require_case_documents_approved(
        db,
        tenant_id=tenant_id,
        customer_id=customer_id,
        verification_case_id=verification_case_id,
        reviewer_id=reviewer_id,
    )
    service = AsyncVerificationReviewService(db, tenant_id)

    review = await service.create_review(
        customer_id=customer_id,
        verification_case_id=verification_case_id,
        reviewer_id=reviewer_id,
        email=current_user["email"],
        decision=review_data.decision,
        notes=review_data.notes,
        ip_address=(request.client.host if request.client else None),
        user_agent=request.headers.get("user-agent"),
    )

    return APIResponse(
        success=True,
        message="Verification review created successfully.",
        data=VerificationReviewResponse.model_validate(review),
    )
