from uuid import UUID

from app.models.document_extraction import DocumentExtraction
from app.models.ocr_result import OCRResult
from app.models.verification_document_type import VerificationDocumentType
from app.utils.enums import (
    ExtractionReviewStatus,
    ExtractionStatus,
    OCRProcessingStatus,
    UserRole,
)
from tests.helpers import (
    authenticate_client,
    create_customer_with_data,
    create_verification_case,
    get_passport_document_type,
    upload_document,
)


def test_customer_onboarding_can_start(
    client,
    create_test_user,
    cleanup_test_customers,
    cleanup_workflow_executions,
):
    admin = create_test_user(
        email="onboarding-start-admin@example.com",
        role=UserRole.ADMINISTRATOR,
    )

    authenticate_client(
        client,
        admin,
    )

    customer = create_customer_with_data(
        client,
        email="onboarding-start@example.com",
    )

    customer_id = customer.json()["data"]["id"]

    response = client.post(
        f"/api/v1/customers/{customer_id}/onboarding",
    )

    assert response.status_code == 200

    data = response.json()["data"]

    assert data["entity_id"] == customer_id
    assert data["status"] == "IN_PROGRESS"
    assert data["current_step_id"] is not None
    assert len(data["step_executions"]) == 7

    assert data["step_executions"][0]["step_name"] == "Create Account"
    assert data["step_executions"][0]["status"] == "IN_PROGRESS"

    assert all(step["status"] == "PENDING" for step in data["step_executions"][1:])


def test_customer_onboarding_steps_execute_in_order(
    client,
    db_session,
    create_test_user,
    cleanup_test_customers,
    cleanup_workflow_executions,
    cleanup_test_files,
):
    admin = create_test_user(
        email="onboarding-order-admin@example.com",
        role=UserRole.ADMINISTRATOR,
    )

    authenticate_client(
        client,
        admin,
    )

    reviewer = create_test_user(
        email="onboarding-order-reviewer@example.com",
        role=UserRole.REVIEWER,
    )

    customer = create_customer_with_data(
        client,
        email="onboarding-order@example.com",
    )

    customer_id = customer.json()["data"]["id"]

    start_response = client.post(
        f"/api/v1/customers/{customer_id}/onboarding",
    )

    assert start_response.status_code == 200

    start_data = start_response.json()["data"]

    initial_step = next(
        step
        for step in start_data["step_executions"]
        if step["status"] == "IN_PROGRESS"
    )

    assert initial_step["step_name"] == "Create Account"

    expected_steps = [
        "Customer Information",
        "Address Collection",
        "Document Upload",
        "Identity Verification",
        "Compliance Review",
        "Approved",
    ]

    for expected_step in expected_steps:
        if expected_step == "Document Upload":
            address_response = client.post(
                f"/api/v1/customers/{customer_id}/addresses",
                json={
                    "address_line_1": "123 Main Street",
                    "city": "Khartoum",
                    "country": "SD",
                    "address_type": "residential",
                    "is_primary": True,
                },
            )
            assert address_response.status_code == 201, address_response.text

        if expected_step == "Identity Verification":
            # Create verification cases.
            identity_case = create_verification_case(
                client,
                customer_id,
                verification_type="IDENTITY",
            )

            address_case = create_verification_case(
                client,
                customer_id,
                verification_type="ADDRESS",
            )

            # Retrieve document types.
            passport_type = get_passport_document_type(db_session)

            proof_of_address_type = (
                db_session.query(VerificationDocumentType)
                .filter(
                    VerificationDocumentType.name == "Proof of Address",
                    VerificationDocumentType.is_active.is_(True),
                )
                .first()
            )

            assert proof_of_address_type is not None

            # Upload identity document.
            identity_upload = upload_document(
                client,
                customer_id,
                identity_case["id"],
                passport_type.id,
                filename="passport.png",
                content_type="image/png",
                content=b"\x89PNG\r\n\x1a\n test passport",
            )

            assert identity_upload.status_code == 201, identity_upload.text
            cleanup_test_files(identity_upload.json()["data"]["file_reference"])

            # Upload proof of address.
            address_upload = upload_document(
                client,
                customer_id,
                address_case["id"],
                proof_of_address_type.id,
                filename="proof-of-address.png",
                content_type="image/png",
                content=b"\x89PNG\r\n\x1a\n test proof of address",
            )

            assert address_upload.status_code == 201, address_upload.text
            cleanup_test_files(address_upload.json()["data"]["file_reference"])

            # Prepare completed OCR and extraction results for both documents.
            uploaded_documents = [
                (
                    identity_upload,
                    "Passport Number: TEST-PASSPORT-001. Identity document.",
                ),
                (
                    address_upload,
                    "Proof of Address: 123 Main Street, Khartoum, Sudan.",
                ),
            ]

            document_ids = []

            for upload_response, extracted_text in uploaded_documents:
                document_id = UUID(upload_response.json()["data"]["id"])
                document_ids.append(document_id)

                ocr_result = OCRResult(
                    tenant_id=admin.tenant_id,
                    document_id=document_id,
                    provider_name="pytest",
                    extracted_text=extracted_text,
                    status=OCRProcessingStatus.COMPLETED,
                )

                db_session.add(ocr_result)
                db_session.flush()

                extraction = DocumentExtraction(
                    tenant_id=admin.tenant_id,
                    document_id=document_id,
                    ocr_result_id=ocr_result.id,
                    provider_name="pytest",
                    status=ExtractionStatus.COMPLETED,
                    review_status=ExtractionReviewStatus.PENDING_REVIEW,
                    document_number="TEST-ONBOARDING-DOCUMENT",
                    address="123 Main Street, Khartoum, Sudan",
                )

                db_session.add(extraction)

            db_session.commit()

            # Approve both documents through the API.
            for document_id in document_ids:
                approval_response = client.post(
                    f"/api/v1/documents/{document_id}/review/approve",
                )

                assert approval_response.status_code == 200, approval_response.text

                assert (
                    approval_response.json()["data"]["review_status"]
                    == ExtractionReviewStatus.APPROVED.value
                )

            # Move both verification cases into the reviewer queue.
            verification_cases = [
                identity_case,
                address_case,
            ]

            for verification_case in verification_cases:
                verification_case_id = verification_case["id"]

                # Move the draft case to PENDING.
                status_response = client.patch(
                    (
                        f"/api/v1/customers/{customer_id}/verification-cases/"
                        f"{verification_case_id}/status"
                    ),
                    json={"status": "PENDING"},
                )

                assert status_response.status_code == 200, status_response.text

                # Assign the case to the Reviewer.
                assignment_response = client.patch(
                    (
                        f"/api/v1/customers/{customer_id}/verification-cases/"
                        f"{verification_case_id}/assignment"
                    ),
                    json={"assigned_to": str(reviewer.id)},
                )

                assert assignment_response.status_code == 200, assignment_response.text

            # Authenticate as the Reviewer.
            authenticate_client(client, reviewer)

            for verification_case in verification_cases:
                verification_case_id = verification_case["id"]

                # Start the verification review.
                review_response = client.post(
                    (
                        f"/api/v1/customers/{customer_id}/verification-cases/"
                        f"{verification_case_id}/reviews/start"
                    ),
                )

                assert review_response.status_code == 200, review_response.text

                # Record the actual verification decision.
                review_response = client.post(
                    (
                        f"/api/v1/customers/{customer_id}/verification-cases/"
                        f"{verification_case_id}/reviews"
                    ),
                    json={
                        "decision": "APPROVE",
                        "notes": (
                            "Test verification approved after reviewing documents."
                        ),
                    },
                )

                assert review_response.status_code == 201, review_response.text

            # Restore the Administrator's authentication.
            authenticate_client(client, admin)

        # Add decision notes when completing the Compliance Review step.
        advance_payload = {}

        if expected_step == "Approved":
            advance_payload["notes"] = (
                "Compliance review completed. Identity documents and "
                "verification decisions were reviewed and approved."
            )

        # Advance onboarding after the required setup for this step.
        response = client.post(
            f"/api/v1/customers/{customer_id}/onboarding/advance",
            json=advance_payload,
        )

        assert response.status_code == 200, response.text

        data = response.json()["data"]
        current_step = next(
            step for step in data["step_executions"] if step["status"] == "IN_PROGRESS"
        )

        assert current_step["step_name"] == expected_step

    final_response = client.post(
        f"/api/v1/customers/{customer_id}/onboarding/advance",
        json={
            "notes": (
                "Final customer onboarding approval completed "
                "after all required checks and reviews."
            )
        },
    )

    assert final_response.status_code == 200, final_response.text

    data = final_response.json()["data"]

    assert data["status"] == "COMPLETED"
    assert data["current_step_id"] is None

    assert all(step["status"] == "COMPLETED" for step in data["step_executions"])


def test_failed_onboarding_step_can_be_retried(
    client,
    create_test_user,
    cleanup_test_customers,
    cleanup_workflow_executions,
):
    admin = create_test_user(
        email="onboarding-retry-admin@example.com",
        role=UserRole.ADMINISTRATOR,
    )

    authenticate_client(
        client,
        admin,
    )

    customer = create_customer_with_data(
        client,
        email="onboarding-retry@example.com",
    )

    customer_id = customer.json()["data"]["id"]

    start_response = client.post(
        f"/api/v1/customers/{customer_id}/onboarding",
    )

    assert start_response.status_code == 200

    fail_response = client.post(
        f"/api/v1/customers/{customer_id}/onboarding/fail",
        json={
            "notes": "Required customer information is incomplete.",
        },
    )

    assert fail_response.status_code == 200

    failed_data = fail_response.json()["data"]

    assert failed_data["status"] == "FAILED"

    failed_step = next(
        step
        for step in failed_data["step_executions"]
        if step["step_name"] == "Create Account"
    )

    assert failed_step["status"] == "FAILED"
    assert failed_step["notes"] == ("Required customer information is incomplete.")

    retry_response = client.post(
        f"/api/v1/customers/{customer_id}/onboarding/retry",
    )

    assert retry_response.status_code == 200

    retry_data = retry_response.json()["data"]

    assert retry_data["status"] == "IN_PROGRESS"

    retried_step = next(
        step
        for step in retry_data["step_executions"]
        if step["step_name"] == "Create Account"
    )

    assert retried_step["status"] == "IN_PROGRESS"

    advance_response = client.post(
        f"/api/v1/customers/{customer_id}/onboarding/advance",
        json={},
    )

    assert advance_response.status_code == 200

    data = advance_response.json()["data"]

    current_step = next(
        step for step in data["step_executions"] if step["status"] == "IN_PROGRESS"
    )

    assert current_step["step_name"] == "Customer Information"


def test_customer_cannot_start_duplicate_onboarding(
    client,
    create_test_user,
    cleanup_test_customers,
    cleanup_workflow_executions,
):
    admin = create_test_user(
        email="onboarding-duplicate-admin@example.com",
        role=UserRole.ADMINISTRATOR,
    )

    authenticate_client(
        client,
        admin,
    )

    customer = create_customer_with_data(
        client,
        email="onboarding-duplicate@example.com",
    )

    customer_id = customer.json()["data"]["id"]

    first_response = client.post(
        f"/api/v1/customers/{customer_id}/onboarding",
    )

    assert first_response.status_code == 200

    second_response = client.post(
        f"/api/v1/customers/{customer_id}/onboarding",
    )

    assert second_response.status_code == 400

    data = second_response.json()

    assert data["success"] is False


def test_onboarding_advance_moves_only_one_step_at_a_time(
    client,
    create_test_user,
    cleanup_test_customers,
    cleanup_workflow_executions,
):
    admin = create_test_user(
        email="onboarding-no-skip-admin@example.com",
        role=UserRole.ADMINISTRATOR,
    )

    authenticate_client(
        client,
        admin,
    )

    customer = create_customer_with_data(
        client,
        email="onboarding-no-skip@example.com",
    )

    customer_id = customer.json()["data"]["id"]

    response = client.post(
        f"/api/v1/customers/{customer_id}/onboarding",
    )

    assert response.status_code == 200

    response = client.post(
        f"/api/v1/customers/{customer_id}/onboarding/advance",
        json={},
    )

    assert response.status_code == 200

    data = response.json()["data"]

    completed_steps = [
        step for step in data["step_executions"] if step["status"] == "COMPLETED"
    ]

    in_progress_steps = [
        step for step in data["step_executions"] if step["status"] == "IN_PROGRESS"
    ]

    assert len(completed_steps) == 1
    assert completed_steps[0]["step_name"] == "Create Account"

    assert len(in_progress_steps) == 1
    assert in_progress_steps[0]["step_name"] == "Customer Information"


def test_customer_onboarding_officer_can_run_operational_onboarding_steps(
    client,
    create_test_user,
    cleanup_test_customers,
    cleanup_workflow_executions,
):
    officer = create_test_user(
        email="onboarding-officer-workflow@example.com",
        role=UserRole.CUSTOMER_ONBOARDING_OFFICER,
    )
    authenticate_client(client, officer)

    customer = create_customer_with_data(
        client, email="onboarding-officer-customer@example.com"
    )
    assert customer.status_code == 201
    customer_id = customer.json()["data"]["id"]

    started = client.post(f"/api/v1/customers/{customer_id}/onboarding")
    assert started.status_code == 200
    first_step = started.json()["data"]["step_executions"][0]
    assert first_step["assigned_role"] == UserRole.CUSTOMER_ONBOARDING_OFFICER.value

    advanced = client.post(
        f"/api/v1/customers/{customer_id}/onboarding/advance", json={}
    )
    assert advanced.status_code == 200
    assert advanced.json()["data"]["step_executions"][0]["status"] == "COMPLETED"
