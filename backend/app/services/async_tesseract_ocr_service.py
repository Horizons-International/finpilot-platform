"""Async OCR orchestration for Tesseract using tenant-scoped file retrieval."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.models.ocr_result import OCRResult
from app.ocr.exceptions import (
    OCRConfigurationError,
    OCRProviderError,
    OCRResponseError,
)
from app.ocr.providers.base import OCRProvider
from app.ocr.schemas.requests import OCRRequest
from app.services.async_document_processing_service import AsyncOCRService
from app.services.async_file_service import AsyncFileService
from app.utils.enums import AuditEventType, OCRProcessingStatus


class AsyncTesseractOCRService(AsyncOCRService):
    """Reuse OCR persistence/auditing while loading file bytes securely."""

    def __init__(
        self,
        db: AsyncSession,
        provider: OCRProvider,
        tenant_id: UUID,
        file_service: AsyncFileService,
    ) -> None:
        super().__init__(db, provider, tenant_id)
        self.file_service = file_service

    async def process_document_by_id(
        self,
        document_id: UUID,
        requested_by: UUID,
        email: str,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> OCRResult:
        document = await self._document(document_id)
        try:
            file_id = UUID(document.file_reference)
        except (TypeError, ValueError) as exc:
            raise OCRProviderError(
                "The stored document does not reference a valid file record."
            ) from exc

        # AsyncFileService performs tenant-scoped lookup and hides foreign
        # tenant file records behind its standard not-found behavior.
        file_content, _, stored_content_type = await self.file_service.read_file(
            file_id
        )

        if stored_content_type != document.file_type:
            raise OCRProviderError(
                "Stored file metadata does not match the customer document."
            )

        result = OCRResult(
            tenant_id=self.tenant_id,
            document_id=document.id,
            provider_name=self.provider.__class__.__name__,
            status=OCRProcessingStatus.SUBMITTED,
        )
        self.db.add(result)
        await self.db.flush()
        await self.audit.log_event(
            event_type=AuditEventType.OCR_REQUESTED,
            user_id=requested_by,
            email=email,
            ip_address=ip_address,
            user_agent=user_agent,
            resource_type="ocr_result",
            resource_id=result.id,
        )
        result.status = OCRProcessingStatus.PROCESSING
        await self.db.commit()

        try:
            provider_response = await run_in_threadpool(
                self.provider.process,
                OCRRequest(
                    document_id=document.id,
                    file_reference=document.file_reference,
                    file_name=document.file_name,
                    file_type=document.file_type,
                    file_content=file_content,
                ),
            )
            if provider_response.document_id != document.id:
                raise OCRResponseError(
                    "OCR provider returned a response for a different document."
                )
            if (
                provider_response.processing_status
                != OCRProcessingStatus.COMPLETED.value
            ):
                raise OCRResponseError("OCR provider did not complete processing.")
            if not provider_response.extracted_text.strip():
                raise OCRResponseError("OCR provider returned empty extracted text.")

            result.provider_name = provider_response.provider_name
            result.request_id = provider_response.request_id
            result.status = OCRProcessingStatus.COMPLETED
            result.extracted_text = provider_response.extracted_text
            result.error_message = None
            await self.audit.log_event(
                event_type=AuditEventType.OCR_COMPLETED,
                user_id=requested_by,
                email=email,
                ip_address=ip_address,
                user_agent=user_agent,
                resource_type="ocr_result",
                resource_id=result.id,
            )
            await self.db.commit()
            await self.db.refresh(result)
            return result
        except (OCRConfigurationError, OCRProviderError, OCRResponseError) as exc:
            result.status = OCRProcessingStatus.FAILED
            result.error_message = str(exc)
            await self.audit.log_event(
                event_type=AuditEventType.OCR_FAILED,
                user_id=requested_by,
                email=email,
                ip_address=ip_address,
                user_agent=user_agent,
                resource_type="ocr_result",
                resource_id=result.id,
            )
            await self.db.commit()
            raise
        except Exception as exc:
            result.status = OCRProcessingStatus.FAILED
            result.error_message = "Unexpected OCR processing error."
            await self.audit.log_event(
                event_type=AuditEventType.OCR_FAILED,
                user_id=requested_by,
                email=email,
                ip_address=ip_address,
                user_agent=user_agent,
                resource_type="ocr_result",
                resource_id=result.id,
            )
            await self.db.commit()
            raise OCRProviderError("OCR processing failed.") from exc
