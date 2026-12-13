from datetime import datetime, timezone
from uuid import UUID, uuid4

from app.models.document import CustomerDocument
from app.models.document_extraction import DocumentExtraction
from app.models.ocr_result import OCRResult
from app.utils.enums import (
    DocumentStatus,
    ExtractionReviewStatus,
    ExtractionStatus,
    OCRProcessingStatus,
    ReviewDecision,
    UserRole,
    VerificationStatus,
)
from tests.helpers import (
    authenticate_client,
    create_customer_with_data,
    get_passport_document_type,
)


def initiate_verification(client, customer_id, verification_type="IDENTITY"):
    return client.post(
        f"/api/v1/customers/{customer_id}/verification",
        json={
            "verification_type": verification_type,
        },
    )


def seed_approved_case_evidence(db_session, admin, customer_id, case_id):
    """Create synthetic, already-reviewed evidence for lifecycle integration tests."""
    document_type = get_passport_document_type(db_session)
    document_id = uuid4()

    document = CustomerDocument(
        id=document_id,
        tenant_id=admin.tenant_id,
        customer_id=UUID(str(customer_id)),
        verification_case_id=UUID(str(case_id)),
        document_type_id=document_type.id,
        file_reference=f"test://verification-initiation/{document_id}",
        file_name="synthetic-test-passport.pdf",
        file_type="application/pdf",
        file_size=256,
        status=DocumentStatus.UPLOADED,
        uploaded_by=admin.id,
    )
    db_session.add(document)
    db_session.flush()

    ocr_result = OCRResult(
        tenant_id=admin.tenant_id,
        document_id=document.id,
        provider_name="pytest",
        request_id=uuid4(),
        extracted_text=(
            "John Smith\nPassport Number: TEST123456\nNationality: Sudanese"
        ),
        status=OCRProcessingStatus.COMPLETED,
    )
    db_session.add(ocr_result)
    db_session.flush()

    extraction = DocumentExtraction(
        tenant_id=admin.tenant_id,
        document_id=document.id,
        ocr_result_id=ocr_result.id,
        provider_name="pytest",
        status=ExtractionStatus.COMPLETED,
        review_status=ExtractionReviewStatus.APPROVED,
        reviewed_by=admin.id,
        reviewed_at=datetime.now(timezone.utc),
        first_name="John",
        last_name="Smith",
        document_number="TEST123456",
    )
    db_session.add(extraction)
    db_session.commit()

    return document, ocr_result, extraction


def move_case_to_pending(client, customer_id, case_id):
    response = client.patch(
        f"/api/v1/customers/{customer_id}/verification-cases/{case_id}/status",
        json={"status": VerificationStatus.PENDING.value},
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["status"] == VerificationStatus.PENDING.value
    return response


def assign_and_start_review(
    client,
    customer_id,
    case_id,
    reviewer,
):
    assignment_response = client.patch(
        f"/api/v1/customers/{customer_id}/verification-cases/{case_id}/assignment",
        json={"assigned_to": str(reviewer.id)},
    )
    assert assignment_response.status_code == 200, assignment_response.text

    authenticate_client(client, reviewer)
    start_response = client.post(
        f"/api/v1/customers/{customer_id}/verification-cases/{case_id}/reviews/start"
    )
    assert start_response.status_code == 200, start_response.text
    return start_response


def create_customer_and_draft_case(client, email_prefix):
    customer_response = create_customer_with_data(
        client,
        email=f"{email_prefix}-{uuid4()}@example.com",
    )
    assert customer_response.status_code == 201, customer_response.text
    customer_id = customer_response.json()["data"]["id"]

    case_response = initiate_verification(client, customer_id)
    assert case_response.status_code == 201, case_response.text
    case_id = case_response.json()["data"]["id"]
    return customer_id, case_id, case_response


def test_verification_can_be_initiated(
    client,
    create_test_user,
    cleanup_test_customers,
):
    admin = create_test_user(
        email=f"initiation-admin-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)

    customer_id, _case_id, response = create_customer_and_draft_case(
        client,
        "initiation-customer",
    )

    assert response.status_code == 201
    data = response.json()["data"]
    assert data["customer_id"] == customer_id
    assert data["verification_type"] == "IDENTITY"
    assert data["status"] == VerificationStatus.NOT_STARTED.value
    assert data["assigned_to"] is None
    assert data["completed_at"] is None


def test_duplicate_active_verification_is_rejected(
    client,
    create_test_user,
    cleanup_test_customers,
):
    admin = create_test_user(
        email=f"duplicate-initiation-admin-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)

    customer_id, _case_id, first_response = create_customer_and_draft_case(
        client,
        "duplicate-initiation-customer",
    )
    assert first_response.status_code == 201

    second_response = initiate_verification(client, customer_id)

    # An active-case uniqueness conflict is reported as HTTP 409 Conflict.
    assert second_response.status_code == 409
    assert second_response.json()["success"] is False


def test_duplicate_verification_is_rejected_while_under_review(
    client,
    db_session,
    create_test_user,
    cleanup_test_customers,
):
    admin = create_test_user(
        email=f"under-review-duplicate-admin-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)

    customer_id, case_id, _ = create_customer_and_draft_case(
        client,
        "under-review-duplicate-customer",
    )
    seed_approved_case_evidence(db_session, admin, customer_id, case_id)
    move_case_to_pending(client, customer_id, case_id)

    reviewer = create_test_user(
        email=f"under-review-duplicate-reviewer-{uuid4()}@example.com",
        role=UserRole.REVIEWER,
    )
    assign_and_start_review(client, customer_id, case_id, reviewer)

    # Re-authenticate as administrator before attempting another initiation.
    authenticate_client(client, admin)
    second_response = initiate_verification(client, customer_id)

    assert second_response.status_code == 409
    assert second_response.json()["success"] is False


def test_new_verification_can_be_initiated_after_previous_case_is_approved(
    client,
    db_session,
    create_test_user,
    cleanup_test_customers,
):
    admin = create_test_user(
        email=f"reverification-admin-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)

    customer_id, first_case_id, _ = create_customer_and_draft_case(
        client,
        "reverification-customer",
    )
    seed_approved_case_evidence(db_session, admin, customer_id, first_case_id)
    move_case_to_pending(client, customer_id, first_case_id)

    reviewer = create_test_user(
        email=f"reverification-reviewer-{uuid4()}@example.com",
        role=UserRole.REVIEWER,
    )
    assign_and_start_review(client, customer_id, first_case_id, reviewer)

    approval_response = client.post(
        f"/api/v1/customers/{customer_id}/verification-cases/{first_case_id}/reviews",
        json={
            "decision": ReviewDecision.APPROVE.value,
            "notes": "Synthetic test evidence approved.",
        },
    )
    assert approval_response.status_code == 201, approval_response.text

    # Only a terminal case permits a new case of the same verification type.
    authenticate_client(client, admin)
    second_response = initiate_verification(client, customer_id)

    assert second_response.status_code == 201, second_response.text
    second_data = second_response.json()["data"]
    assert second_data["customer_id"] == customer_id
    assert second_data["verification_type"] == "IDENTITY"
    assert second_data["status"] == VerificationStatus.NOT_STARTED.value
    assert second_data["id"] != first_case_id
