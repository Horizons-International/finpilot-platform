from typing import Any
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.async_dependencies import get_async_file_service
from app.core.async_security import require_async_roles
from app.core.config import settings
from app.core.database import get_async_db
from app.core.document_review_settings import document_review_settings
from app.core.responses import APIResponse
from app.models.document import CustomerDocument
from app.schemas.customer import CustomerResponse
from app.schemas.document_review import (
    DocumentReviewResponse,
    ReviewDocumentResponse,
    ReviewOCRResponse,
)
from app.schemas.extraction_review import (
    ExtractionReviewReject,
    ExtractionReviewResponse,
    ExtractionReviewUpdate,
)
from app.services.async_file_service import AsyncFileService
from app.services.async_structured_document_review_service import (
    AsyncStructuredDocumentReviewService,
)
from app.services.document_review_helpers import synthetic_approval_enabled
from app.utils.enums import UserRole
from app.utils.errors import bad_request, not_found

router = APIRouter(prefix="/api/v1/documents", tags=["Document Review"])
_REVIEW_ROLES = (
    UserRole.ADMINISTRATOR,
    UserRole.COMPLIANCE_OFFICER,
    UserRole.REVIEWER,
    UserRole.CUSTOMER_ONBOARDING_OFFICER,
)
_PREVIEW_CONTENT_TYPES = {"application/pdf", "image/png", "image/jpeg"}


def _service(
    db: AsyncSession, user: dict[str, Any]
) -> AsyncStructuredDocumentReviewService:
    return AsyncStructuredDocumentReviewService(db, UUID(user["tenant_id"]))


def _synthetic_approval_enabled() -> bool:
    """Return the effective test-only capability advertised to the review UI."""
    return synthetic_approval_enabled(
        settings.ENVIRONMENT,
        document_review_settings.ALLOW_SYNTHETIC_DOCUMENT_APPROVAL,
    )


@router.get(
    "/{document_id}/review",
    response_model=APIResponse[DocumentReviewResponse],
    status_code=status.HTTP_200_OK,
    summary="Get document review",
    description=(
        "Retrieves OCR, structured extraction, and customer context for review. "
        "Also reports whether synthetic test-document approval is enabled in this "
        "non-production environment."
    ),
)
async def get_document_review(
    document_id: UUID,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict[str, Any] = Depends(
        require_async_roles(*_REVIEW_ROLES, resource_type="document_review")
    ),
) -> APIResponse[DocumentReviewResponse]:
    document, ocr, extraction, customer = await _service(db, current_user).get_review(
        document_id
    )
    return APIResponse(
        success=True,
        message="Document review retrieved successfully.",
        data=DocumentReviewResponse(
            document=ReviewDocumentResponse.model_validate(document),
            ocr_result=ReviewOCRResponse.model_validate(ocr),
            extraction=ExtractionReviewResponse.model_validate(extraction),
            customer=CustomerResponse.model_validate(customer),
            synthetic_approval_enabled=_synthetic_approval_enabled(),
        ),
    )


@router.get(
    "/{document_id}/preview",
    summary="Preview an uploaded verification document",
    description="Returns a tenant-scoped PDF or image for the authenticated review UI.",
)
async def preview_document(
    request: Request,
    document_id: UUID,
    db: AsyncSession = Depends(get_async_db),
    file_service: AsyncFileService = Depends(get_async_file_service),
    current_user: dict[str, Any] = Depends(
        require_async_roles(*_REVIEW_ROLES, resource_type="document_review")
    ),
) -> Response:
    tenant_id = UUID(current_user["tenant_id"])
    document = await db.scalar(
        select(CustomerDocument).where(
            CustomerDocument.id == document_id,
            CustomerDocument.tenant_id == tenant_id,
        )
    )
    if document is None:
        await _service(db, current_user)._document(document_id)
        raise not_found("Customer document")

    try:
        file_id = UUID(document.file_reference)
    except (ValueError, TypeError) as exc:
        raise not_found("Stored document") from exc

    content, filename, content_type = await file_service.download_file(
        file_id=file_id,
        user_id=UUID(current_user["sub"]),
        email=current_user["email"],
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    if content_type not in _PREVIEW_CONTENT_TYPES:
        raise bad_request("This document type cannot be previewed in the browser.")

    safe_filename = (
        "".join(
            character
            for character in filename
            if character.isascii() and (character.isalnum() or character in "._- ")
        ).strip()
        or "document"
    )
    disposition_name = quote(safe_filename)
    return Response(
        content=content,
        media_type=content_type,
        headers={
            "Content-Disposition": (
                f'inline; filename="{safe_filename}"; '
                f"filename*=UTF-8''{disposition_name}"
            ),
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.patch(
    "/{document_id}/review",
    response_model=APIResponse[ExtractionReviewResponse],
    status_code=status.HTTP_200_OK,
    summary="Patch document review",
    description="Updates canonical and template-specific extraction fields.",
)
async def update_document_review(
    request: Request,
    document_id: UUID,
    data: ExtractionReviewUpdate,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict[str, Any] = Depends(
        require_async_roles(*_REVIEW_ROLES, resource_type="document_review")
    ),
) -> APIResponse[ExtractionReviewResponse]:
    extraction = await _service(db, current_user).update_extraction(
        document_id=document_id,
        reviewer_id=UUID(current_user["sub"]),
        data=data,
        email=current_user["email"],
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    return APIResponse(
        success=True,
        message="Document extraction updated successfully.",
        data=ExtractionReviewResponse.model_validate(extraction),
    )


@router.post(
    "/{document_id}/review/approve",
    response_model=APIResponse[ExtractionReviewResponse],
    status_code=status.HTTP_200_OK,
    summary="Approve document review",
    description=(
        "Approves extraction and applies supported canonical identity fields "
        "to the customer. Synthetic fixture approval remains restricted to the "
        "explicit development/testing setting."
    ),
)
async def approve_document_review(
    request: Request,
    document_id: UUID,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict[str, Any] = Depends(
        require_async_roles(*_REVIEW_ROLES, resource_type="document_review")
    ),
) -> APIResponse[ExtractionReviewResponse]:
    extraction = await _service(db, current_user).approve(
        document_id=document_id,
        reviewer_id=UUID(current_user["sub"]),
        email=current_user["email"],
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    return APIResponse(
        success=True,
        message="Document extraction approved successfully.",
        data=ExtractionReviewResponse.model_validate(extraction),
    )


@router.post(
    "/{document_id}/review/reject",
    response_model=APIResponse[ExtractionReviewResponse],
    status_code=status.HTTP_200_OK,
    summary="Reject document review",
    description="Rejects an extraction and records the reviewer reason.",
)
async def reject_document_review(
    request: Request,
    document_id: UUID,
    data: ExtractionReviewReject,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict[str, Any] = Depends(
        require_async_roles(*_REVIEW_ROLES, resource_type="document_review")
    ),
) -> APIResponse[ExtractionReviewResponse]:
    extraction = await _service(db, current_user).reject(
        document_id=document_id,
        reviewer_id=UUID(current_user["sub"]),
        reason=data.reason,
        email=current_user["email"],
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    return APIResponse(
        success=True,
        message="Document extraction rejected successfully.",
        data=ExtractionReviewResponse.model_validate(extraction),
    )
