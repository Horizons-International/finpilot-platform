from app.utils.enums import UserRole
from tests.helpers import authenticate_client, create_customer_with_data


def _add_address(client, customer_id, *, line, primary=False):
    return client.post(
        f"/api/v1/customers/{customer_id}/addresses",
        json={
            "address_line_1": line,
            "city": "Khartoum",
            "country": "SD",
            "address_type": "residential",
            "is_primary": primary,
        },
    )


def test_delete_customer_address(client, create_test_user, cleanup_test_customers):
    admin = create_test_user(
        email="address-delete@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)

    customer = create_customer_with_data(
        client, email="address-delete-customer@example.com"
    )
    customer_id = customer.json()["data"]["id"]
    created = _add_address(client, customer_id, line="100 Delete Street", primary=True)
    assert created.status_code == 201
    address_id = created.json()["data"]["id"]

    deleted = client.delete(f"/api/v1/customers/{customer_id}/addresses/{address_id}")

    assert deleted.status_code == 200
    assert deleted.json()["success"] is True
    assert deleted.json()["data"] is None

    listed = client.get(f"/api/v1/customers/{customer_id}/addresses")
    assert listed.status_code == 200
    assert listed.json()["data"] == []


def test_deleting_primary_promotes_oldest_remaining_address(
    client,
    create_test_user,
    cleanup_test_customers,
):
    admin = create_test_user(
        email="address-delete-primary@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)

    customer = create_customer_with_data(
        client,
        email="address-delete-primary-customer@example.com",
    )
    customer_id = customer.json()["data"]["id"]

    primary = _add_address(client, customer_id, line="10 Primary Street", primary=True)
    secondary = _add_address(client, customer_id, line="20 Secondary Street")
    assert primary.status_code == 201
    assert secondary.status_code == 201
    primary_id = primary.json()["data"]["id"]
    secondary_id = secondary.json()["data"]["id"]

    deleted = client.delete(f"/api/v1/customers/{customer_id}/addresses/{primary_id}")
    assert deleted.status_code == 200

    listed = client.get(f"/api/v1/customers/{customer_id}/addresses")
    assert listed.status_code == 200
    remaining = listed.json()["data"]
    assert len(remaining) == 1
    assert remaining[0]["id"] == secondary_id
    assert remaining[0]["is_primary"] is True


def test_cannot_delete_another_customers_address(
    client,
    create_test_user,
    cleanup_test_customers,
):
    admin = create_test_user(
        email="address-delete-scope@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)

    first = create_customer_with_data(client, email="address-delete-first@example.com")
    second = create_customer_with_data(
        client, email="address-delete-second@example.com"
    )
    first_id = first.json()["data"]["id"]
    second_id = second.json()["data"]["id"]
    address = _add_address(client, second_id, line="30 Other Customer Road")
    assert address.status_code == 201
    address_id = address.json()["data"]["id"]

    response = client.delete(f"/api/v1/customers/{first_id}/addresses/{address_id}")

    assert response.status_code == 404


def test_delete_customer_address_requires_operator_role(
    client,
    create_test_user,
    cleanup_test_customers,
):
    admin = create_test_user(
        email="address-delete-auth-admin@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)
    customer = create_customer_with_data(
        client,
        email="address-delete-auth-customer@example.com",
    )
    customer_id = customer.json()["data"]["id"]
    address = _add_address(client, customer_id, line="40 Restricted Road")
    assert address.status_code == 201
    address_id = address.json()["data"]["id"]

    client.headers.clear()
    auditor = create_test_user(
        email="address-delete-auditor@example.com",
        role=UserRole.AUDITOR,
    )
    authenticate_client(client, auditor)

    response = client.delete(f"/api/v1/customers/{customer_id}/addresses/{address_id}")

    assert response.status_code == 403
