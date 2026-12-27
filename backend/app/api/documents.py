from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Form, Request, UploadFile, status
from fastapi import File as FastAPIFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.async_dependencies import get_async_document_service
from app.core.async_security import require_async_roles
from app.core.database import get_async_db
from app.core.responses import APIResponse
from app.models.document import CustomerDocument
from app.models.document_extraction import DocumentExtraction
from app.schemas.document import (
    CustomerDocumentListResponse,
    CustomerDocumentResponse,
)
from app.services.async_document_service import AsyncDocumentService
from app.utils.enums import DocumentStatus, ExtractionReviewStatus, UserRole
from app.utils.errors import not_found

router = APIRouter(
    prefix="/api/v1/customers/{customer_id}/verification-cases/{verification_case_id}/documents",
    tags=["Customer Documents"],
)

_DOCUMENT_UPLOAD_ROLES = (
    UserRole.ADMINISTRATOR,
    UserRole.COMPLIANCE_OFFICER,
    UserRole.CUSTOMER_ONBOARDING_OFFICER,
)
_DOCUMENT_READ_ROLES = (
    UserRole.ADMINISTRATOR,
    UserRole.COMPLIANCE_OFFICER,
    UserRole.REVIEWER,
    UserRole.CUSTOMER_ONBOARDING_OFFICER,
)


@router.post(
    "",
    response_model=APIResponse[CustomerDocumentResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Upload verification document",
    description="Upload a document for a customer's verification case.",
)
async def upload_document(
    request: Request,
    customer_id: UUID,
    verification_case_id: UUID,
    document_type_id: UUID = Form(...),
    file: UploadFile = FastAPIFile(...),
    current_user: dict[str, Any] = Depends(
        require_async_roles(*_DOCUMENT_UPLOAD_ROLES, resource_type="customer_document")
    ),
    service: AsyncDocumentService = Depends(get_async_document_service),
) -> APIResponse[CustomerDocumentResponse]:
    document = await service.upload_document(
        customer_id=customer_id,
        verification_case_id=verification_case_id,
        document_type_id=document_type_id,
        file=file,
        user_id=UUID(current_user["sub"]),
        email=current_user["email"],
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    return APIResponse(
        success=True,
        message="Document uploaded successfully.",
        data=CustomerDocumentResponse.model_validate(document),
    )


@router.get(
    "",
    response_model=APIResponse[CustomerDocumentListResponse],
    status_code=status.HTTP_200_OK,
    summary="Get verification case documents",
    description="Retrieve all documents belonging to a verification case.",
)
async def get_documents(
    customer_id: UUID,
    verification_case_id: UUID,
    _: dict[str, Any] = Depends(
        require_async_roles(*_DOCUMENT_READ_ROLES, resource_type="customer_document")
    ),
    service: AsyncDocumentService = Depends(get_async_document_service),
) -> APIResponse[CustomerDocumentListResponse]:
    documents = await service.get_documents_by_case(
        customer_id=customer_id,
        verification_case_id=verification_case_id,
    )
    return APIResponse(
        success=True,
        message="Documents retrieved successfully.",
        data=CustomerDocumentListResponse(
            documents=[
                CustomerDocumentResponse.model_validate(document)
                for document in documents
            ],
            total=len(documents),
        ),
    )


@router.get(
    "/{document_id}",
    response_model=APIResponse[CustomerDocumentResponse],
    status_code=status.HTTP_200_OK,
    summary="Get verification document metadata",
    description="Retrieve metadata for a verification document.",
)
async def get_document(
    customer_id: UUID,
    verification_case_id: UUID,
    document_id: UUID,
    _: dict[str, Any] = Depends(
        require_async_roles(*_DOCUMENT_READ_ROLES, resource_type="customer_document")
    ),
    service: AsyncDocumentService = Depends(get_async_document_service),
) -> APIResponse[CustomerDocumentResponse]:
    document = await service.get_document(
        customer_id=customer_id,
        verification_case_id=verification_case_id,
        document_id=document_id,
    )
    return APIResponse(
        success=True,
        message="Document retrieved successfully.",
        data=CustomerDocumentResponse.model_validate(document),
    )


@router.post(
    "/{document_id}/supersede",
    response_model=APIResponse[CustomerDocumentResponse],
    status_code=status.HTTP_200_OK,
    summary="Supersede verification document",
    description=(
        "Mark a verification document as SUPERSEDED so it is excluded from "
        "onboarding evidence. The row and stored file are retained for audit. "
        "Any pending extraction review is automatically rejected so it no "
        "longer appears in the review queue."
    ),
)
async def supersede_document(
    request: Request,
    customer_id: UUID,
    verification_case_id: UUID,
    document_id: UUID,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict[str, Any] = Depends(
        require_async_roles(
            UserRole.ADMINISTRATOR,
            UserRole.COMPLIANCE_OFFICER,
            UserRole.CUSTOMER_ONBOARDING_OFFICER,
            resource_type="customer_document",
        )
    ),
) -> APIResponse[CustomerDocumentResponse]:
    tenant_id = UUID(current_user["tenant_id"])
    document = await db.scalar(
        select(CustomerDocument)
        .where(
            CustomerDocument.id == document_id,
            CustomerDocument.tenant_id == tenant_id,
            CustomerDocument.customer_id == customer_id,
            CustomerDocument.verification_case_id == verification_case_id,
        )
        .with_for_update()
    )
    if document is None:
        raise not_found("Customer Document")
    if document.status != DocumentStatus.SUPERSEDED:
        document.status = DocumentStatus.SUPERSEDED
        # Close any pending extraction review so it does not stay in the
        # Compliance review queue after the document is superseded.
        pending_extractions = await db.scalars(
            select(DocumentExtraction).where(
                DocumentExtraction.tenant_id == tenant_id,
                DocumentExtraction.document_id == document.id,
                DocumentExtraction.review_status
                == ExtractionReviewStatus.PENDING_REVIEW,
            )
        )
        for extraction in pending_extractions:
            extraction.review_status = ExtractionReviewStatus.REJECTED
        await db.flush()
        await db.commit()
        await db.refresh(document)
    return APIResponse(
        success=True,
        message="Document superseded successfully.",
        data=CustomerDocumentResponse.model_validate(document),
    )
