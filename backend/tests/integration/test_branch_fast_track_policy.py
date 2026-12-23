from uuid import uuid4

from app.utils.enums import UserRole
from tests.helpers import authenticate_client


def test_policy_response_includes_policy_version(client, create_test_user) -> None:
    officer = create_test_user(
        email=f"policy-version-{uuid4()}@example.com",
        role=UserRole.CUSTOMER_ONBOARDING_OFFICER,
    )
    authenticate_client(client, officer)

    response = client.get("/api/v1/onboarding/branch-fast-track/policy")
    assert response.status_code == 200
    data = response.json()["data"]
    assert "policy_version" in data
    assert isinstance(data["policy_version"], str)
    assert len(data["policy_version"]) == 64


def test_policy_response_includes_risk_factors_list(client, create_test_user) -> None:
    officer = create_test_user(
        email=f"policy-factors-{uuid4()}@example.com",
        role=UserRole.CUSTOMER_ONBOARDING_OFFICER,
    )
    authenticate_client(client, officer)

    response = client.get("/api/v1/onboarding/branch-fast-track/policy")
    assert response.status_code == 200
    data = response.json()["data"]
    assert isinstance(data["risk_factors"], list)
    assert isinstance(data["unsupported_factor_keys"], list)
