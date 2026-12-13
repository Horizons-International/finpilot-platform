"""Review extensions for template-specific structured extraction fields."""

from uuid import UUID

from app.core.config import settings
from app.core.document_review_settings import document_review_settings
from app.models.document_extraction import DocumentExtraction
from app.models.document_extraction_review_log import DocumentExtractionReviewLog
from app.schemas.extraction_review import ExtractionReviewUpdate
from app.services.async_document_processing_service import AsyncDocumentReviewService
from app.services.document_review_helpers import (
    has_document_type_mismatch,
    is_synthetic_sample,
    merge_additional_fields,
    synthetic_approval_enabled,
)
from app.utils.enums import AuditEventType
from app.utils.errors import bad_request


class AsyncStructuredDocumentReviewService(AsyncDocumentReviewService):
    """Extend the existing async review lifecycle without duplicating its rules."""

    async def update_extraction(
        self,
        *,
        document_id: UUID,
        reviewer_id: UUID,
        data: ExtractionReviewUpdate,
        email: str,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> DocumentExtraction:
        _, _, extraction, _ = await self.get_review(document_id)
        self._ensure_pending(extraction)

        changes = data.model_dump(exclude_unset=True)
        has_additional_update = "additional_fields" in changes
        additional_updates = changes.pop("additional_fields", None)
        if has_additional_update and additional_updates is None:
            raise bad_request("Additional extraction fields cannot be null.")
        if not changes and not has_additional_update:
            raise bad_request("No extraction fields were provided for update.")

        additional_fields = None
        if has_additional_update:
            additional_fields = merge_additional_fields(
                extraction.additional_fields,
                additional_updates,
            )

        changed = False
        for field, new_value in changes.items():
            old_value = getattr(extraction, field)
            if old_value == new_value:
                continue
            setattr(extraction, field, new_value)
            self.db.add(
                DocumentExtractionReviewLog(
                    tenant_id=self.tenant_id,
                    document_extraction_id=extraction.id,
                    reviewer_id=reviewer_id,
                    field_name=field,
                    # Extracted identity fields are sensitive. Keep the audit
                    # trail of which field changed without copying its value
                    # into the plaintext review-log table.
                    old_value="[REDACTED]" if old_value is not None else None,
                    new_value="[REDACTED]" if new_value is not None else None,
                    action="UPDATE",
                )
            )
            changed = True

        if additional_fields is not None and additional_fields != (
            extraction.additional_fields or {}
        ):
            for key, new_value in additional_updates.items():
                old_value = (extraction.additional_fields or {}).get(key)
                if old_value == new_value:
                    continue
                self.db.add(
                    DocumentExtractionReviewLog(
                        tenant_id=self.tenant_id,
                        document_extraction_id=extraction.id,
                        reviewer_id=reviewer_id,
                        field_name=f"additional_fields.{key}",
                        old_value="[REDACTED]" if old_value is not None else None,
                        new_value="[REDACTED]" if new_value is not None else None,
                        action="UPDATE",
                    )
                )
                changed = True
            extraction.additional_fields = additional_fields

        if not changed:
            return extraction

        await self.audit.log_event(
            event_type=AuditEventType.DOCUMENT_EXTRACTION_REVIEW_UPDATED,
            user_id=reviewer_id,
            email=email,
            ip_address=ip_address,
            user_agent=user_agent,
            resource_type="document_extraction",
            resource_id=extraction.id,
        )
        await self.db.commit()
        await self.db.refresh(extraction)
        return extraction

    async def approve(
        self,
        *,
        document_id: UUID,
        reviewer_id: UUID,
        email: str,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> DocumentExtraction:
        _, _, extraction, _ = await self.get_review(document_id)
        self._ensure_pending(extraction)
        if is_synthetic_sample(extraction.additional_fields) and not (
            synthetic_approval_enabled(
                settings.ENVIRONMENT,
                document_review_settings.ALLOW_SYNTHETIC_DOCUMENT_APPROVAL,
            )
        ):
            raise bad_request(
                "Approval of fictional test documents is disabled. Set "
                "ALLOW_SYNTHETIC_DOCUMENT_APPROVAL=true in a development or "
                "testing environment to enable this testing-only path."
            )
        if has_document_type_mismatch(extraction.validation_warnings):
            raise bad_request(
                "The selected document type does not match the OCR-detected type. "
                "Re-upload the file under the matching document type before approval."
            )
        return await super().approve(
            document_id=document_id,
            reviewer_id=reviewer_id,
            email=email,
            ip_address=ip_address,
            user_agent=user_agent,
        )
