import pytest

from app.services.async_document_service import should_supersede_document
from app.utils.enums import (
    DocumentStatus,
    ExtractionReviewStatus,
    ExtractionStatus,
)


@pytest.mark.parametrize(
    ("document_status", "extraction_status", "review_status", "expected"),
    [
        (DocumentStatus.REJECTED, None, None, True),
        (DocumentStatus.EXPIRED, None, None, True),
        (
            DocumentStatus.UPLOADED,
            ExtractionStatus.FAILED,
            ExtractionReviewStatus.PENDING_REVIEW,
            True,
        ),
        (
            DocumentStatus.UPLOADED,
            ExtractionStatus.COMPLETED,
            ExtractionReviewStatus.REJECTED,
            True,
        ),
        (DocumentStatus.UPLOADED, None, None, False),
        (
            DocumentStatus.UPLOADED,
            ExtractionStatus.COMPLETED,
            ExtractionReviewStatus.PENDING_REVIEW,
            False,
        ),
        (
            DocumentStatus.VERIFIED,
            ExtractionStatus.COMPLETED,
            ExtractionReviewStatus.APPROVED,
            False,
        ),
    ],
)
def test_document_superseding_policy(
    document_status: object,
    extraction_status: object | None,
    review_status: object | None,
    expected: bool,
) -> None:
    assert (
        should_supersede_document(
            document_status,
            extraction_status,
            review_status,
        )
        is expected
    )


def test_superseded_is_a_document_status() -> None:
    assert DocumentStatus.SUPERSEDED.value == "SUPERSEDED"
