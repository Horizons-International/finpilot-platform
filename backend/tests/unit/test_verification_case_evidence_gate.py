from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services.verification_case_evidence import (
    CaseEvidenceNotReady,
    validate_case_document_reviews,
    validate_case_pending_for_assignment,
)


def make_document():
    return SimpleNamespace(id=uuid4(), file_name="synthetic-id.png")


def make_extraction(*, status="completed", review_status="APPROVED"):
    return SimpleNamespace(status=status, review_status=review_status)


def test_case_evidence_passes_when_every_latest_extraction_is_approved():
    documents = [make_document(), make_document()]
    latest = {document.id: make_extraction() for document in documents}

    validate_case_document_reviews(documents, latest)


def test_case_evidence_rejects_case_without_documents():
    with pytest.raises(CaseEvidenceNotReady, match="At least one document"):
        validate_case_document_reviews([], {})


@pytest.mark.parametrize(
    "extraction",
    [
        None,
        make_extraction(status="processing"),
        make_extraction(status="failed"),
        make_extraction(review_status="PENDING_REVIEW"),
        make_extraction(review_status="REJECTED"),
    ],
)
def test_case_evidence_rejects_missing_incomplete_or_unapproved_extraction(extraction):
    document = make_document()
    latest = {} if extraction is None else {document.id: extraction}

    with pytest.raises(CaseEvidenceNotReady, match="human approval"):
        validate_case_document_reviews([document], latest)


def test_case_evidence_requires_every_document_to_be_approved():
    first = make_document()
    second = make_document()
    latest = {
        first.id: make_extraction(),
        second.id: make_extraction(review_status="PENDING_REVIEW"),
    }

    with pytest.raises(CaseEvidenceNotReady, match=r"1 document\(s\)"):
        validate_case_document_reviews([first, second], latest)


def test_only_pending_cases_can_be_assigned_to_reviewers():
    validate_case_pending_for_assignment("PENDING")

    with pytest.raises(CaseEvidenceNotReady, match="must be PENDING"):
        validate_case_pending_for_assignment("NOT_STARTED")
