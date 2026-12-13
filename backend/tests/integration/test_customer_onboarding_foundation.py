from app.utils.enums import UserRole
from tests.helpers import authenticate_client, create_customer_with_data


def test_customer_onboarding_workflow_initialization_is_idempotent(
    client,
    create_test_user,
    cleanup_workflows,
):
    admin = create_test_user(
        email="onboarding-workflow-setup@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)

    first = client.post("/api/v1/customers/onboarding/workflow/initialize")
    second = client.post("/api/v1/customers/onboarding/workflow/initialize")

    assert first.status_code == 200
    assert second.status_code == 200

    first_workflow = first.json()["data"]
    second_workflow = second.json()["data"]
    assert first_workflow["id"] == second_workflow["id"]
    assert first_workflow["name"] == "Customer Onboarding"
    assert len(first_workflow["steps"]) == 7


def test_customer_onboarding_records_staff_assisted_intake_and_progress(
    client,
    create_test_user,
    cleanup_test_customers,
    cleanup_workflow_executions,
):
    admin = create_test_user(
        email="onboarding-staff-assisted@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)

    customer_response = create_customer_with_data(
        client,
        email="onboarding-staff-assisted-customer@example.com",
    )
    customer_id = customer_response.json()["data"]["id"]

    start = client.post(
        f"/api/v1/customers/{customer_id}/onboarding",
        json={"intake_channel": "STAFF_ASSISTED"},
    )
    assert start.status_code == 200
    assert start.json()["data"]["context"]["intake_channel"] == "STAFF_ASSISTED"

    progress = client.get(f"/api/v1/customers/{customer_id}/onboarding/progress")
    assert progress.status_code == 200
    data = progress.json()["data"]
    assert data["customer"]["id"] == customer_id
    assert data["intake_channel"] == "STAFF_ASSISTED"
    assert data["execution"]["id"] == start.json()["data"]["id"]
    assert data["document_count"] == 0
    assert data["verification_case_count"] == 0


def test_customer_onboarding_can_record_self_service_intake_channel(
    client,
    create_test_user,
    cleanup_test_customers,
    cleanup_workflow_executions,
):
    admin = create_test_user(
        email="onboarding-self-service-mode@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)

    customer_response = create_customer_with_data(
        client,
        email="onboarding-self-service-customer@example.com",
    )
    customer_id = customer_response.json()["data"]["id"]

    response = client.post(
        f"/api/v1/customers/{customer_id}/onboarding",
        json={"intake_channel": "CUSTOMER_SELF_SERVICE"},
    )

    assert response.status_code == 200
    assert response.json()["data"]["context"]["intake_channel"] == (
        "CUSTOMER_SELF_SERVICE"
    )
