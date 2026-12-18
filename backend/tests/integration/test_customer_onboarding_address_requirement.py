from app.utils.enums import UserRole
from tests.helpers import authenticate_client, create_customer_with_data


def test_address_collection_requires_complete_primary_address(
    client,
    create_test_user,
    cleanup_test_customers,
    cleanup_workflow_executions,
):
    admin = create_test_user(
        email="onboarding-address-guard@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)

    customer = create_customer_with_data(
        client,
        email="onboarding-address-guard-customer@example.com",
    )
    customer_id = customer.json()["data"]["id"]

    started = client.post(f"/api/v1/customers/{customer_id}/onboarding")
    assert started.status_code == 200

    # Move from Create Account to Customer Information, then to Address Collection.
    first = client.post(f"/api/v1/customers/{customer_id}/onboarding/advance", json={})
    assert first.status_code == 200
    second = client.post(f"/api/v1/customers/{customer_id}/onboarding/advance", json={})
    assert second.status_code == 200
    assert (
        next(
            step
            for step in second.json()["data"]["step_executions"]
            if step["status"] == "IN_PROGRESS"
        )["step_name"]
        == "Address Collection"
    )

    no_address = client.post(
        f"/api/v1/customers/{customer_id}/onboarding/advance",
        json={},
    )
    assert no_address.status_code == 400
    assert no_address.json()["success"] is False
    assert " address as primary" in no_address.json()["message"].lower()

    non_primary = client.post(
        f"/api/v1/customers/{customer_id}/addresses",
        json={
            "address_line_1": "12 Main Street",
            "city": "Khartoum",
            "country": "SD",
            "address_type": "residential",
            "is_primary": False,
        },
    )
    assert non_primary.status_code == 201

    still_not_ready = client.post(
        f"/api/v1/customers/{customer_id}/onboarding/advance",
        json={},
    )
    assert still_not_ready.status_code == 400

    address_id = non_primary.json()["data"]["id"]
    primary = client.patch(
        f"/api/v1/customers/{customer_id}/addresses/{address_id}/primary"
    )
    assert primary.status_code == 200

    advanced = client.post(
        f"/api/v1/customers/{customer_id}/onboarding/advance",
        json={},
    )
    assert advanced.status_code == 200
    assert (
        next(
            step
            for step in advanced.json()["data"]["step_executions"]
            if step["status"] == "IN_PROGRESS"
        )["step_name"]
        == "Document Upload"
    )
