from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.async_dependencies import get_async_file_service
from app.core.async_security import require_async_roles
from app.core.config import settings
from app.core.database import get_async_db
from app.core.responses import APIResponse
from app.ocr.providers.factory import get_ocr_provider
from app.schemas.ocr import OCRResultResponse
from app.services.async_document_processing_service import AsyncOCRService
from app.services.async_file_service import AsyncFileService
from app.services.async_tesseract_ocr_service import AsyncTesseractOCRService
from app.utils.enums import UserRole
from app.utils.errors import not_found

router = APIRouter(prefix="/api/v1/documents", tags=["OCR"])


_DOCUMENT_OPERATOR_ROLES = (
    UserRole.ADMINISTRATOR,
    UserRole.CUSTOMER_ONBOARDING_OFFICER,
)


def _service(
    db: AsyncSession,
    user: dict[str, Any],
    file_service: AsyncFileService | None = None,
) -> AsyncOCRService:
    provider = get_ocr_provider()
    tenant_id = UUID(user["tenant_id"])
    if settings.OCR_PROVIDER.lower() == "tesseract":
        if file_service is None:
            raise RuntimeError("Tesseract OCR requires the tenant-scoped file service.")
        return AsyncTesseractOCRService(db, provider, tenant_id, file_service)
    return AsyncOCRService(db, provider, tenant_id)


@router.post(
    "/{document_id}/ocr",
    response_model=APIResponse[OCRResultResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Create OCR",
    description="Creates OCR for a document uploaded during customer onboarding.",
)
async def process_document_ocr(
    request: Request,
    document_id: UUID,
    db: AsyncSession = Depends(get_async_db),
    file_service: AsyncFileService = Depends(get_async_file_service),
    current_user: dict[str, Any] = Depends(
        require_async_roles(*_DOCUMENT_OPERATOR_ROLES, resource_type="OCR")
    ),
) -> APIResponse[OCRResultResponse]:
    result = await _service(db, current_user, file_service).process_document_by_id(
        document_id=document_id,
        requested_by=UUID(current_user["sub"]),
        email=current_user["email"],
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    return APIResponse(
        success=True,
        message="OCR created successfully.",
        data=OCRResultResponse.model_validate(result),
    )


@router.get(
    "/{document_id}/ocr",
    response_model=APIResponse[OCRResultResponse],
    status_code=status.HTTP_200_OK,
    summary="Get OCR",
    description="Retrieve an OCR result by document ID.",
)
async def get_document_ocr(
    document_id: UUID,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict[str, Any] = Depends(
        require_async_roles(*_DOCUMENT_OPERATOR_ROLES, resource_type="OCR")
    ),
) -> APIResponse[OCRResultResponse]:
    service = AsyncOCRService(
        db,
        get_ocr_provider(),
        UUID(current_user["tenant_id"]),
    )
    result = await service.get_latest_result(document_id)
    if result is None:
        raise not_found("OCR result")
    return APIResponse(
        success=True,
        message="OCR retrieved successfully.",
        data=OCRResultResponse.model_validate(result),
    )
