import uuid

from app.models.audit_log import AuditLog
from app.models.notification import Notification
from app.providers.schemas import (
    VerificationRequest,
    VerificationResponse,
)
from app.providers.verification_provider import VerificationProvider
from app.services.verification_service import VerificationService
from app.utils.enums import (
    AuditEventType,
    NotificationEventType,
    UserRole,
    VerificationStatus,
    VerificationType,
)
from tests.helpers import (
    authenticate_client,
    create_customer_with_data,
    create_verification_case,
)


class FakeVerificationProvider(VerificationProvider):
    def __init__(self):
        self.request = None

    def verify(
        self,
        request: VerificationRequest,
    ) -> VerificationResponse:
        self.request = request

        return VerificationResponse(
            provider_name="fake",
            verification_case_id=request.verification_case_id,
            status=VerificationStatus.APPROVED,
            reference_id="fake-reference-123",
            message="Verification approved.",
        )


def _attach_approved_document_evidence(
    db_session,
    *,
    admin,
    customer_id: str,
    case_id: str,
) -> None:
    """Create synthetic, fully reviewed evidence for verification lifecycle tests.

    This is test-fixture setup only. It does not bypass the application's
    evidence checks: the case receives a document, completed OCR, and a
    completed extraction whose review status is APPROVED.
    """
    from app.models.document import CustomerDocument
    from app.models.document_extraction import DocumentExtraction
    from app.models.ocr_result import OCRResult
    from app.utils.date_time import utc_now
    from app.utils.enums import (
        ExtractionReviewStatus,
        ExtractionStatus,
        OCRProcessingStatus,
    )
    from tests.helpers import get_passport_document_type

    document_type = get_passport_document_type(db_session)
    document_id = uuid.uuid4()
    document = CustomerDocument(
        id=document_id,
        tenant_id=admin.tenant_id,
        customer_id=uuid.UUID(str(customer_id)),
        verification_case_id=uuid.UUID(str(case_id)),
        document_type_id=document_type.id,
        file_reference=f"test-evidence/{uuid.uuid4()}/passport.pdf",
        file_name=f"synthetic-passport-{uuid.uuid4()}.pdf",
        file_type="application/pdf",
        file_size=128,
        uploaded_by=admin.id,
    )
    db_session.add(document)
    db_session.flush()

    ocr_result = OCRResult(
        tenant_id=admin.tenant_id,
        document_id=document_id,
        provider_name="test-fixture",
        request_id=uuid.uuid4(),
        extracted_text="SYNTHETIC TEST DOCUMENT\nPASSPORT NUMBER: TEST-12345",
        status=OCRProcessingStatus.COMPLETED,
    )
    db_session.add(ocr_result)
    db_session.flush()

    extraction = DocumentExtraction(
        tenant_id=admin.tenant_id,
        document_id=document_id,
        ocr_result_id=ocr_result.id,
        provider_name="test-fixture",
        status=ExtractionStatus.COMPLETED,
        review_status=ExtractionReviewStatus.APPROVED,
        reviewed_by=admin.id,
        reviewed_at=utc_now(),
    )
    db_session.add(extraction)
    db_session.commit()


def _make_case_pending(
    client,
    db_session,
    *,
    admin,
    customer_id: str,
    case_id: str,
):
    _attach_approved_document_evidence(
        db_session,
        admin=admin,
        customer_id=customer_id,
        case_id=case_id,
    )
    response = client.patch(
        f"/api/v1/customers/{customer_id}/verification-cases/{case_id}/status",
        json={"status": "PENDING"},
    )
    assert response.status_code == 200, response.text
    return response


def _assign_and_start_case_review(
    client,
    *,
    customer_id: str,
    case_id: str,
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


def _submit_case_review(
    client,
    *,
    customer_id: str,
    case_id: str,
    decision: str,
):
    return client.post(
        f"/api/v1/customers/{customer_id}/verification-cases/{case_id}/reviews",
        json={"decision": decision, "notes": "Lifecycle integration test."},
    )


def test_create_identity_verification_case(
    client,
    create_test_user,
    cleanup_test_customers,
):
    admin = create_test_user(
        email="verification-admin@example.com",
        role=UserRole.ADMINISTRATOR,
    )

    authenticate_client(client, admin)

    customer_reponse = create_customer_with_data(
        client,
        first_name="Verification",
        last_name="Customer",
        email="verification-customer@example.com",
    )

    customer_id = customer_reponse.json()["data"]["id"]

    response = client.post(
        f"/api/v1/customers/{customer_id}/verification-cases",
        json={
            "verification_type": "IDENTITY",
        },
    )

    assert response.status_code == 201

    data = response.json()["data"]

    assert data["id"] is not None
    assert data["customer_id"] == str(customer_id)
    assert data["verification_type"] == "IDENTITY"
    assert data["status"] == "NOT_STARTED"
    assert data["assigned_to"] is None
    assert data["completed_at"] is None
    assert data["created_at"] is not None
    assert data["updated_at"] is not None


def test_create_address_verification_case(
    client,
    create_test_user,
    cleanup_test_customers,
):
    admin = create_test_user(
        email="address-verification-admin@example.com",
        role=UserRole.ADMINISTRATOR,
    )

    authenticate_client(client, admin)

    customer_reponse = create_customer_with_data(
        client,
        first_name="Address",
        last_name="Verification",
        email="address-verification@example.com",
    )

    customer_id = customer_reponse.json()["data"]["id"]

    response = client.post(
        f"/api/v1/customers/{customer_id}/verification-cases",
        json={
            "verification_type": "ADDRESS",
        },
    )

    assert response.status_code == 201

    data = response.json()["data"]

    assert data["customer_id"] == str(customer_id)
    assert data["verification_type"] == "ADDRESS"
    assert data["status"] == "NOT_STARTED"


def test_get_customer_verification_cases(
    client,
    create_test_user,
    cleanup_test_customers,
):
    admin = create_test_user(
        email="verification-list-admin@example.com",
        role=UserRole.ADMINISTRATOR,
    )

    authenticate_client(client, admin)

    customer = create_customer_with_data(
        client,
        first_name="Verification",
        last_name="List",
        email="verification-list@example.com",
    )

    customer_id = customer.json()["data"]["id"]

    first_response = client.post(
        f"/api/v1/customers/{customer_id}/verification-cases",
        json={
            "verification_type": "IDENTITY",
        },
    )

    assert first_response.status_code == 201

    second_response = client.post(
        f"/api/v1/customers/{customer_id}/verification-cases",
        json={
            "verification_type": "ADDRESS",
        },
    )

    assert second_response.status_code == 201

    response = client.get(
        f"/api/v1/customers/{customer_id}/verification-cases",
    )

    assert response.status_code == 200

    data = response.json()["data"]

    assert len(data) == 2

    verification_types = {case["verification_type"] for case in data}

    assert verification_types == {
        "IDENTITY",
        "ADDRESS",
    }


def test_multiple_verification_cases_can_exist_for_customer(
    client,
    create_test_user,
    cleanup_test_customers,
):
    admin = create_test_user(
        email="multiple-cases-admin@example.com",
        role=UserRole.ADMINISTRATOR,
    )

    authenticate_client(client, admin)

    customer = create_customer_with_data(
        client,
        first_name="Multiple",
        last_name="Cases",
        email="multiple-cases@example.com",
    )

    customer_id = customer.json()["data"]["id"]

    first_response = client.post(
        f"/api/v1/customers/{customer_id}/verification-cases",
        json={
            "verification_type": "IDENTITY",
        },
    )

    second_response = client.post(
        f"/api/v1/customers/{customer_id}/verification-cases",
        json={
            "verification_type": "ADDRESS",
        },
    )

    assert first_response.status_code == 201
    assert second_response.status_code == 201

    first_id = first_response.json()["data"]["id"]
    second_id = second_response.json()["data"]["id"]

    assert first_id != second_id


def test_create_verification_case_for_nonexistent_customer(
    client,
    create_test_user,
):
    admin = create_test_user(
        email="verification-not-found-admin@example.com",
        role=UserRole.ADMINISTRATOR,
    )

    authenticate_client(client, admin)

    response = client.post(
        "/api/v1/customers/00000000-0000-0000-0000-000000000000/verification-cases",
        json={
            "verification_type": "IDENTITY",
        },
    )

    assert response.status_code == 404


def test_compliance_officer_can_create_verification_case(
    client,
    create_test_user,
    cleanup_test_customers,
):
    admin = create_test_user(
        email="verification-compliance-admin@example.com",
        role=UserRole.ADMINISTRATOR,
    )

    authenticate_client(client, admin)

    customer_response = create_customer_with_data(
        client,
        first_name="Compliance",
        last_name="Verification",
        email="compliance-verification@example.com",
    )

    assert customer_response.status_code == 201

    customer_id = customer_response.json()["data"]["id"]

    client.headers.clear()

    compliance_officer = create_test_user(
        email="verification-compliance@example.com",
        role=UserRole.COMPLIANCE_OFFICER,
    )

    authenticate_client(client, compliance_officer)

    response = client.post(
        f"/api/v1/customers/{customer_id}/verification-cases",
        json={
            "verification_type": "IDENTITY",
        },
    )

    assert response.status_code == 201

    data = response.json()["data"]

    assert data["customer_id"] == customer_id
    assert data["verification_type"] == "IDENTITY"
    assert data["status"] == "NOT_STARTED"


def test_standard_user_cannot_view_verification_cases(
    client,
    create_test_user,
    cleanup_test_customers,
):
    admin = create_test_user(
        email="verification-view-standard@example.com",
        role=UserRole.ADMINISTRATOR,
    )

    authenticate_client(client, admin)

    customer = create_customer_with_data(
        client,
        first_name="Protected",
        last_name="Verification",
        email="protected-view@example.com",
    )

    customer_id = customer.json()["data"]["id"]

    assert customer.status_code == 201

    client.headers.clear()

    user = create_test_user(
        email="verification-reviewer@example.com",
        role=UserRole.AUDITOR,
    )

    authenticate_client(client, user)

    response = client.get(
        f"/api/v1/customers/{customer_id}/verification-cases",
    )

    assert response.status_code == 403


def test_reviewer_can_view_verification_cases(
    client,
    create_test_user,
    cleanup_test_customers,
):
    admin = create_test_user(
        email="verification-review-admin@example.com",
        role=UserRole.ADMINISTRATOR,
    )

    authenticate_client(client, admin)

    customer = create_customer_with_data(
        client,
        first_name="Reviewer",
        last_name="Verification",
        email="reviewer-verification@example.com",
    )

    customer_id = customer.json()["data"]["id"]

    create_response = client.post(
        f"/api/v1/customers/{customer_id}/verification-cases",
        json={
            "verification_type": "IDENTITY",
        },
    )

    assert create_response.status_code == 201

    client.headers.clear()

    reviewer = create_test_user(
        email="verification-reviewer@example.com",
        role=UserRole.REVIEWER,
    )

    authenticate_client(client, reviewer)

    response = client.get(
        f"/api/v1/customers/{customer_id}/verification-cases",
    )

    assert response.status_code == 200


def test_verification_case_creation_is_audited(
    client,
    create_test_user,
    cleanup_test_customers,
    db_session,
):
    admin = create_test_user(
        email="verification-audit@example.com",
        role=UserRole.ADMINISTRATOR,
    )

    authenticate_client(client, admin)

    customer = create_customer_with_data(
        client,
        first_name="Audit",
        last_name="Verification",
        email="audit-verification@example.com",
    )

    customer_id = customer.json()["data"]["id"]

    response = client.post(
        f"/api/v1/customers/{customer_id}/verification-cases",
        json={
            "verification_type": "IDENTITY",
        },
    )

    assert response.status_code == 201

    case_id = response.json()["data"]["id"]

    audit_log = (
        db_session.query(AuditLog)
        .filter(
            AuditLog.user_id == admin.id,
            AuditLog.event_type == AuditEventType.VERIFICATION_CASE_CREATED,
            AuditLog.resource_type == "verification_case",
        )
        .order_by(AuditLog.timestamp.desc())
        .first()
    )

    assert audit_log is not None
    assert audit_log.resource_id is not None
    assert str(audit_log.resource_id) == case_id


def test_not_started_can_transition_to_pending(
    client,
    db_session,
    create_test_user,
    cleanup_test_customers,
):
    admin = create_test_user(
        email=f"workflow-pending-admin-{uuid.uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)

    customer_response = create_customer_with_data(
        client,
        email=f"workflow-pending-customer-{uuid.uuid4()}@example.com",
    )
    assert customer_response.status_code == 201
    customer_id = customer_response.json()["data"]["id"]
    case = create_verification_case(client, customer_id)
    case_id = case["id"]

    response = _make_case_pending(
        client,
        db_session,
        admin=admin,
        customer_id=customer_id,
        case_id=case_id,
    )
    data = response.json()["data"]
    assert data["id"] == case_id
    assert data["customer_id"] == customer_id
    assert data["status"] == "PENDING"
    assert data["completed_at"] is None


def test_pending_can_transition_to_under_review(
    client,
    db_session,
    create_test_user,
    cleanup_test_customers,
    cleanup_verification_case_assignments,
    cleanup_notifications,
):
    admin = create_test_user(
        email=f"workflow-review-admin-{uuid.uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    reviewer = create_test_user(
        email=f"workflow-reviewer-{uuid.uuid4()}@example.com",
        role=UserRole.REVIEWER,
    )
    authenticate_client(client, admin)

    customer_response = create_customer_with_data(
        client,
        email=f"workflow-review-customer-{uuid.uuid4()}@example.com",
    )
    assert customer_response.status_code == 201
    customer_id = customer_response.json()["data"]["id"]
    case = create_verification_case(client, customer_id)
    case_id = case["id"]

    _make_case_pending(
        client,
        db_session,
        admin=admin,
        customer_id=customer_id,
        case_id=case_id,
    )
    _assign_and_start_case_review(
        client,
        customer_id=customer_id,
        case_id=case_id,
        reviewer=reviewer,
    )

    cases_response = client.get(f"/api/v1/customers/{customer_id}/verification-cases")
    assert cases_response.status_code == 200, cases_response.text
    updated_case = next(
        item for item in cases_response.json()["data"] if item["id"] == case_id
    )
    assert updated_case["status"] == "UNDER_REVIEW"
    assert updated_case["completed_at"] is None


def test_under_review_can_transition_to_approved(
    client,
    db_session,
    create_test_user,
    cleanup_test_customers,
    cleanup_verification_case_assignments,
    cleanup_notifications,
):
    admin = create_test_user(
        email=f"workflow-approved-admin-{uuid.uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    reviewer = create_test_user(
        email=f"workflow-approved-reviewer-{uuid.uuid4()}@example.com",
        role=UserRole.REVIEWER,
    )
    authenticate_client(client, admin)

    customer_response = create_customer_with_data(
        client,
        email=f"workflow-approved-customer-{uuid.uuid4()}@example.com",
    )
    assert customer_response.status_code == 201
    customer_id = customer_response.json()["data"]["id"]
    case = create_verification_case(client, customer_id)
    case_id = case["id"]

    _make_case_pending(
        client,
        db_session,
        admin=admin,
        customer_id=customer_id,
        case_id=case_id,
    )
    _assign_and_start_case_review(
        client,
        customer_id=customer_id,
        case_id=case_id,
        reviewer=reviewer,
    )
    response = _submit_case_review(
        client,
        customer_id=customer_id,
        case_id=case_id,
        decision="APPROVE",
    )
    assert response.status_code == 201, response.text
    assert response.json()["data"]["decision"] == "APPROVE"

    cases_response = client.get(f"/api/v1/customers/{customer_id}/verification-cases")
    assert cases_response.status_code == 200, cases_response.text
    updated_case = next(
        item for item in cases_response.json()["data"] if item["id"] == case_id
    )
    assert updated_case["status"] == "APPROVED"
    assert updated_case["completed_at"] is not None

    db_session.expire_all()
    notification = (
        db_session.query(Notification)
        .filter(
            Notification.event_type
            == NotificationEventType.VERIFICATION_COMPLETED.value,
            Notification.resource_type == "verification_case",
            Notification.resource_id == case_id,
        )
        .order_by(Notification.created_at.desc())
        .first()
    )
    assert notification is not None
    assert notification.status.value == "UNREAD"


def test_under_review_can_transition_to_rejected(
    client,
    db_session,
    create_test_user,
    cleanup_test_customers,
    cleanup_verification_case_assignments,
    cleanup_notifications,
):
    admin = create_test_user(
        email=f"workflow-rejected-admin-{uuid.uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    reviewer = create_test_user(
        email=f"workflow-rejected-reviewer-{uuid.uuid4()}@example.com",
        role=UserRole.REVIEWER,
    )
    authenticate_client(client, admin)

    customer_response = create_customer_with_data(
        client,
        email=f"workflow-rejected-customer-{uuid.uuid4()}@example.com",
    )
    assert customer_response.status_code == 201
    customer_id = customer_response.json()["data"]["id"]
    case = create_verification_case(client, customer_id)
    case_id = case["id"]

    _make_case_pending(
        client,
        db_session,
        admin=admin,
        customer_id=customer_id,
        case_id=case_id,
    )
    _assign_and_start_case_review(
        client,
        customer_id=customer_id,
        case_id=case_id,
        reviewer=reviewer,
    )
    response = _submit_case_review(
        client,
        customer_id=customer_id,
        case_id=case_id,
        decision="REJECT",
    )
    assert response.status_code == 201, response.text
    assert response.json()["data"]["decision"] == "REJECT"

    cases_response = client.get(f"/api/v1/customers/{customer_id}/verification-cases")
    assert cases_response.status_code == 200, cases_response.text
    updated_case = next(
        item for item in cases_response.json()["data"] if item["id"] == case_id
    )
    assert updated_case["status"] == "REJECTED"
    assert updated_case["completed_at"] is not None

    db_session.expire_all()
    notification = (
        db_session.query(Notification)
        .filter(
            Notification.event_type
            == NotificationEventType.VERIFICATION_COMPLETED.value,
            Notification.resource_type == "verification_case",
            Notification.resource_id == case_id,
        )
        .order_by(Notification.created_at.desc())
        .first()
    )
    assert notification is not None
    assert notification.status.value == "UNREAD"


def test_invalid_verification_status_transition_is_rejected(
    client,
    create_test_user,
    cleanup_test_customers,
):
    admin = create_test_user(
        email="workflow-invalid-admin@example.com",
        role=UserRole.ADMINISTRATOR,
    )

    authenticate_client(client, admin)

    customer_response = create_customer_with_data(
        client,
        email="workflow-invalid-customer@example.com",
    )

    assert customer_response.status_code == 201

    customer_id = customer_response.json()["data"]["id"]

    case = create_verification_case(client, customer_id)
    case_id = case["id"]

    response = client.patch(
        f"/api/v1/customers/{customer_id}/verification-cases/{case_id}/status",
        json={
            "status": "APPROVED",
        },
    )

    assert response.status_code == 400

    data = response.json()

    assert data["success"] is False


def test_approved_cannot_transition_to_pending(
    client,
    db_session,
    create_test_user,
    cleanup_test_customers,
    cleanup_verification_case_assignments,
    cleanup_notifications,
):
    admin = create_test_user(
        email=f"workflow-terminal-admin-{uuid.uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    reviewer = create_test_user(
        email=f"workflow-terminal-reviewer-{uuid.uuid4()}@example.com",
        role=UserRole.REVIEWER,
    )
    authenticate_client(client, admin)

    customer_response = create_customer_with_data(
        client,
        email=f"workflow-terminal-customer-{uuid.uuid4()}@example.com",
    )
    assert customer_response.status_code == 201
    customer_id = customer_response.json()["data"]["id"]
    case = create_verification_case(client, customer_id)
    case_id = case["id"]

    _make_case_pending(
        client,
        db_session,
        admin=admin,
        customer_id=customer_id,
        case_id=case_id,
    )
    _assign_and_start_case_review(
        client,
        customer_id=customer_id,
        case_id=case_id,
        reviewer=reviewer,
    )
    approve_response = _submit_case_review(
        client,
        customer_id=customer_id,
        case_id=case_id,
        decision="APPROVE",
    )
    assert approve_response.status_code == 201, approve_response.text

    authenticate_client(client, admin)
    response = client.patch(
        f"/api/v1/customers/{customer_id}/verification-cases/{case_id}/status",
        json={"status": "PENDING"},
    )
    assert response.status_code == 400


def test_invalid_transition_does_not_change_status(
    client,
    create_test_user,
    cleanup_test_customers,
):
    admin = create_test_user(
        email=f"workflow-no-change-admin-{uuid.uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)

    customer_response = create_customer_with_data(
        client,
        email=f"workflow-no-change-customer-{uuid.uuid4()}@example.com",
    )
    assert customer_response.status_code == 201
    customer_id = customer_response.json()["data"]["id"]
    case = create_verification_case(client, customer_id)
    case_id = case["id"]

    response = client.patch(
        f"/api/v1/customers/{customer_id}/verification-cases/{case_id}/status",
        json={"status": "APPROVED"},
    )
    assert response.status_code == 400

    cases_response = client.get(f"/api/v1/customers/{customer_id}/verification-cases")
    assert cases_response.status_code == 200, cases_response.text
    unchanged_case = next(
        item for item in cases_response.json()["data"] if item["id"] == case_id
    )
    assert unchanged_case["status"] == "NOT_STARTED"


def test_verification_status_change_is_audited(
    client,
    db_session,
    create_test_user,
    cleanup_test_customers,
):
    admin = create_test_user(
        email=f"workflow-audit-admin-{uuid.uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)

    customer_response = create_customer_with_data(
        client,
        email=f"workflow-audit-customer-{uuid.uuid4()}@example.com",
    )
    assert customer_response.status_code == 201
    customer_id = customer_response.json()["data"]["id"]
    case = create_verification_case(client, customer_id)
    case_id = case["id"]

    _make_case_pending(
        client,
        db_session,
        admin=admin,
        customer_id=customer_id,
        case_id=case_id,
    )

    db_session.expire_all()
    audit_log = (
        db_session.query(AuditLog)
        .filter(
            AuditLog.user_id == admin.id,
            AuditLog.event_type == AuditEventType.VERIFICATION_CASE_STATUS_CHANGED,
            AuditLog.resource_type == "verification_case",
        )
        .order_by(AuditLog.timestamp.desc())
        .first()
    )
    assert audit_log is not None
    assert audit_log.resource_id is not None
    assert str(audit_log.resource_id) == case_id


def test_standard_user_cannot_update_verification_status(
    client,
    create_test_user,
    cleanup_test_customers,
):
    admin = create_test_user(
        email="workflow-rbac-admin@example.com",
        role=UserRole.ADMINISTRATOR,
    )

    authenticate_client(client, admin)

    customer_response = create_customer_with_data(
        client,
        email="workflow-rbac-customer@example.com",
    )

    assert customer_response.status_code == 201

    customer_id = customer_response.json()["data"]["id"]

    case = create_verification_case(client, customer_id)
    case_id = case["id"]

    client.headers.clear()

    user = create_test_user(
        email="workflow-rbac-user@example.com",
        role=UserRole.AUDITOR,
    )

    authenticate_client(client, user)

    response = client.patch(
        f"/api/v1/customers/{customer_id}/verification-cases/{case_id}/status",
        json={
            "status": "PENDING",
        },
    )

    assert response.status_code == 403


def test_update_nonexistent_verification_case_returns_404(
    client,
    create_test_user,
    cleanup_test_customers,
):
    admin = create_test_user(
        email="workflow-not-found-admin@example.com",
        role=UserRole.ADMINISTRATOR,
    )

    authenticate_client(client, admin)

    customer_response = create_customer_with_data(
        client,
        email="workflow-not-found-customer@example.com",
    )

    assert customer_response.status_code == 201

    customer_id = customer_response.json()["data"]["id"]

    response = client.patch(
        f"/api/v1/customers/{customer_id}/verification-cases/"
        "00000000-0000-0000-0000-000000000000/status",
        json={
            "status": "PENDING",
        },
    )

    assert response.status_code == 404


def test_submit_verification_to_mock_provider(
    create_test_user,
    cleanup_test_customers,
    client,
):
    admin = create_test_user(
        role=UserRole.ADMINISTRATOR,
        email=f"admin-{uuid.uuid4()}@example.com",
    )

    authenticate_client(client, admin)

    customer_response = create_customer_with_data(
        client,
        email="workflow-rbac-customer@example.com",
    )

    assert customer_response.status_code == 201

    customer_id = customer_response.json()["data"]["id"]

    case = create_verification_case(client, customer_id)
    case_id = case["id"]

    response = client.post(
        f"/api/v1/customers/{customer_id}/{case_id}/provider-verification"
    )

    assert response.status_code == 201, response.text

    data = response.json()["data"]

    assert data["provider_name"] == "mock"
    assert data["verification_case_id"] == case_id
    assert data["status"] == VerificationStatus.UNDER_REVIEW.value
    assert data["reference_id"]
    assert data["message"] == ("Verification request accepted by the mock provider.")


def test_providers_does_not_change_core_logic(
    client,
    db_session,
    create_test_user,
    cleanup_test_customers,
):
    admin = create_test_user(
        role=UserRole.ADMINISTRATOR,
        email=f"admin-{uuid.uuid4()}@example.com",
    )

    authenticate_client(client, admin)

    customer_response = create_customer_with_data(
        client,
        email="workflow-rbac-customer@example.com",
    )

    assert customer_response.status_code == 201

    customer_id = customer_response.json()["data"]["id"]

    case = create_verification_case(client, customer_id)
    case_id = case["id"]

    provider = FakeVerificationProvider()

    service = VerificationService(
        db=db_session,
        provider=provider,
        tenant_id=admin.tenant_id,
    )

    response = service.submit_to_provider(
        user_id=None,
        email=None,
        customer_id=customer_id,
        verification_case_id=case_id,
    )

    assert provider.request is not None
    assert provider.request.customer_id == customer_id
    assert provider.request.verification_case_id == uuid.UUID(case_id)
    assert provider.request.verification_type == VerificationType.IDENTITY

    assert response.provider_name == "fake"
    assert response.verification_case_id == uuid.UUID(case_id)
    assert response.status == VerificationStatus.APPROVED
    assert response.reference_id == "fake-reference-123"
    assert response.message == "Verification approved."


def test_customer_onboarding_officer_cannot_make_case_level_verification_decision(
    client, create_test_user, cleanup_test_customers
):
    officer = create_test_user(
        email="onboarding-officer-no-final-approval@example.com",
        role=UserRole.CUSTOMER_ONBOARDING_OFFICER,
    )
    authenticate_client(client, officer)
    customer = create_customer_with_data(
        client, email="onboarding-officer-no-final-approval-customer@example.com"
    )
    assert customer.status_code == 201
    customer_id = customer.json()["data"]["id"]
    case = create_verification_case(client, customer_id)
    case_id = case["id"]

    start_review = client.post(
        (f"/api/v1/customers/{customer_id}/verification-cases/{case_id}/reviews/start")
    )
    assert start_review.status_code == 403

    self_assignment = client.patch(
        f"/api/v1/customers/{customer_id}/verification-cases/{case_id}/assignment",
        json={"assigned_to": str(officer.id)},
    )
    assert self_assignment.status_code == 403
