"""Evidence readiness rules for the customer verification-case lifecycle.

The pure validation helpers intentionally have no application imports so they can
be unit-tested without creating a database session or importing the full app.
"""

from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID


class CaseEvidenceNotReady(ValueError):
    """Raised when a case does not meet its document-evidence requirements."""


def _enum_value(value: Any) -> Any:
    return getattr(value, "value", value)


def validate_case_document_reviews(
    documents: Sequence[Any],
    latest_extractions: Mapping[UUID, Any],
) -> None:
    """Require at least one case document and an approved latest extraction per file.

    The latest extraction is deliberately used: a newer failed or pending extraction
    must not inherit approval from an older run.
    """
    if not documents:
        raise CaseEvidenceNotReady(
            "At least one document must be attached to the verification case "
            "before it can be sent to a reviewer."
        )

    not_ready = 0
    for document in documents:
        extraction = latest_extractions.get(document.id)
        if (
            extraction is None
            or _enum_value(extraction.status) != "completed"
            or _enum_value(extraction.review_status) != "APPROVED"
        ):
            not_ready += 1

    if not_ready:
        raise CaseEvidenceNotReady(
            f"{not_ready} document(s) still need completed OCR/extraction and "
            "human approval before this verification case can enter the reviewer queue."
        )


def validate_case_pending_for_assignment(case_status: Any) -> None:
    """Only a PENDING verification case with ready evidence can be assigned."""
    if _enum_value(case_status) != "PENDING":
        raise CaseEvidenceNotReady(
            "A verification case must be PENDING before it can be "
            "assigned to a reviewer."
        )


async def require_case_documents_approved(
    db: Any,
    *,
    tenant_id: UUID,
    customer_id: UUID,
    verification_case_id: UUID,
    reviewer_id: UUID | None = None,
    require_pending: bool = False,
) -> None:
    # Validate that every active document attached to this tenant's case is approved.
    from sqlalchemy import select

    from app.models.document import CustomerDocument
    from app.models.document_extraction import DocumentExtraction
    from app.models.verification_case import IdentityVerificationCase
    from app.utils.enums import DocumentStatus
    from app.utils.errors import bad_request, not_found

    case = await db.scalar(
        select(IdentityVerificationCase).where(
            IdentityVerificationCase.id == verification_case_id,
            IdentityVerificationCase.customer_id == customer_id,
            IdentityVerificationCase.tenant_id == tenant_id,
        )
    )
    if case is None:
        raise not_found("Verification case")

    if reviewer_id is not None and case.assigned_to != reviewer_id:
        # Match the existing reviewer API's not-found behavior for unassigned cases.
        raise not_found("Verification case")

    try:
        if require_pending:
            validate_case_pending_for_assignment(case.status)

        documents_result = await db.scalars(
            select(CustomerDocument)
            .where(
                CustomerDocument.tenant_id == tenant_id,
                CustomerDocument.customer_id == customer_id,
                CustomerDocument.verification_case_id == verification_case_id,
                CustomerDocument.status != DocumentStatus.SUPERSEDED,
            )
            .order_by(CustomerDocument.created_at.asc())
        )
        documents = list(documents_result.all())
        if not documents:
            validate_case_document_reviews(documents, {})
            return

        document_ids = [document.id for document in documents]
        extraction_result = await db.scalars(
            select(DocumentExtraction)
            .where(
                DocumentExtraction.tenant_id == tenant_id,
                DocumentExtraction.document_id.in_(document_ids),
            )
            .order_by(
                DocumentExtraction.document_id.asc(),
                DocumentExtraction.created_at.desc(),
                DocumentExtraction.id.desc(),
            )
        )

        latest_extractions: dict[UUID, Any] = {}
        for extraction in extraction_result.all():
            latest_extractions.setdefault(extraction.document_id, extraction)

        validate_case_document_reviews(documents, latest_extractions)
    except CaseEvidenceNotReady as exc:
        raise bad_request(str(exc)) from exc
