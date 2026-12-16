import pytest

from app.api.customer_onboarding import _resolve_onboarding_operator_role
from app.utils.enums import UserRole


@pytest.mark.parametrize(
    "stored_role",
    [
        "Customer Onboarding Officer",
        "CUSTOMER_ONBOARDING_OFFICER",
        "customer_onboarding_officer",
        UserRole.CUSTOMER_ONBOARDING_OFFICER,
    ],
)
def test_customer_onboarding_officer_role_is_resolved(stored_role: object) -> None:
    assert (
        _resolve_onboarding_operator_role(stored_role)
        == UserRole.CUSTOMER_ONBOARDING_OFFICER
    )


def test_unrelated_role_is_not_an_onboarding_operator() -> None:
    assert _resolve_onboarding_operator_role("Support Agent") is None


def test_standard_customer_onboarding_step_layout_is_recognized() -> None:
    from types import SimpleNamespace

    from app.services.customer_onboarding_workflow_roles import (
        is_standard_customer_onboarding_steps,
    )

    names = [
        "Create Account",
        "Customer Information",
        "Address Collection",
        "Document Upload",
        "Identity Verification",
        "Compliance Review",
        "Approved",
    ]
    steps = [
        SimpleNamespace(order_number=index, name=name)
        for index, name in enumerate(names, start=1)
    ]

    assert is_standard_customer_onboarding_steps(steps)


def test_custom_or_reordered_workflow_is_not_auto_activated() -> None:
    from types import SimpleNamespace

    from app.services.customer_onboarding_workflow_roles import (
        is_standard_customer_onboarding_steps,
    )

    steps = [
        SimpleNamespace(order_number=1, name="Collect documents"),
        SimpleNamespace(order_number=2, name="Customer Information"),
        SimpleNamespace(order_number=3, name="Address Collection"),
        SimpleNamespace(order_number=4, name="Document Upload"),
        SimpleNamespace(order_number=5, name="Identity Verification"),
        SimpleNamespace(order_number=6, name="Compliance Review"),
        SimpleNamespace(order_number=7, name="Approved"),
    ]

    assert not is_standard_customer_onboarding_steps(steps)
