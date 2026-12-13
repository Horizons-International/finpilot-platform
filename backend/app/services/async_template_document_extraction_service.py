"""Persist template-specific extraction metadata alongside canonical fields."""

from uuid import UUID

from app.extraction.providers.template import TemplateExtractionProvider
from app.models.document_extraction import DocumentExtraction
from app.models.verification_document_type import VerificationDocumentType
from app.services.async_document_processing_service import (
    AsyncDocumentExtractionService,
)


class AsyncTemplateDocumentExtractionService(AsyncDocumentExtractionService):
    """Extend the existing async extraction flow without changing review rules."""

    async def extract_document_by_id(
        self,
        document_id: UUID,
        requested_by: UUID,
        email: str,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> DocumentExtraction:
        # Compare detected content with the document type selected during upload.
        document = await self._document(document_id)
        document_type = await self.db.get(
            VerificationDocumentType, document.document_type_id
        )
        if isinstance(self.provider, TemplateExtractionProvider):
            self.provider.set_expected_document_type(
                document_type.name if document_type is not None else None
            )

        # The parent service remains responsible for tenant-scoped reads, OCR
        # selection, audit events, status transitions, and provider offloading.
        extraction = await super().extract_document_by_id(
            document_id=document_id,
            requested_by=requested_by,
            email=email,
            ip_address=ip_address,
            user_agent=user_agent,
        )
        if not isinstance(self.provider, TemplateExtractionProvider):
            return extraction

        provider_result = self.provider.result_for(document_id)
        if provider_result is None:
            return extraction

        extraction.detected_document_type = provider_result.detected_document_type
        extraction.additional_fields = provider_result.additional_fields
        extraction.validation_warnings = provider_result.validation_warnings
        await self.db.commit()
        await self.db.refresh(extraction)
        return extraction
