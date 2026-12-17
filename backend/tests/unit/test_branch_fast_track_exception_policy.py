import pytest

from app.schemas.branch_fast_track import BranchFastTrackExceptionType
from app.services.async_branch_fast_track_escalation_service import (
    exception_destination,
)


@pytest.mark.parametrize(
    ("exception_type", "expected"),
    [
        (BranchFastTrackExceptionType.IDENTITY_DOCUMENT_MISMATCH, "REVIEWER"),
        (BranchFastTrackExceptionType.UNCLEAR_IDENTITY_VERIFICATION, "REVIEWER"),
        (
            BranchFastTrackExceptionType.SUSPECTED_DOCUMENT_FRAUD,
            "REVIEWER_AND_COMPLIANCE",
        ),
        (
            BranchFastTrackExceptionType.POSSIBLE_SANCTIONS_MATCH,
            "REVIEWER_AND_COMPLIANCE",
        ),
        (
            BranchFastTrackExceptionType.HIGH_RISK_CUSTOMER,
            "REVIEWER_AND_COMPLIANCE",
        ),
        (
            BranchFastTrackExceptionType.UNUSUAL_SOURCE_OF_FUNDS,
            "REVIEWER_AND_COMPLIANCE",
        ),
    ],
)
def test_exception_destination_is_server_controlled(
    exception_type: BranchFastTrackExceptionType,
    expected: str,
) -> None:
    assert exception_destination(exception_type) == expected
