from types import SimpleNamespace

from app.services.async_customer_onboarding_service import _DEFAULT_WORKFLOW_STEPS
from app.services.customer_onboarding_workflow_roles import (
    _STANDARD_STEP_ROLES,
    is_standard_customer_onboarding_steps,
)
from app.utils.enums import UserRole


def test_standard_onboarding_steps_have_seven_pages_and_role_owners() -> None:
    names = [name for name, _ in _STANDARD_STEP_ROLES]
    roles = [role for _, role in _STANDARD_STEP_ROLES]

    assert names == [
        "Create Account",
        "Customer Information",
        "Address Collection",
        "Document Upload",
        "Identity Verification",
        "Compliance Review",
        "Approved",
    ]
    assert roles == [
        UserRole.CUSTOMER_ONBOARDING_OFFICER,
        UserRole.CUSTOMER_ONBOARDING_OFFICER,
        UserRole.CUSTOMER_ONBOARDING_OFFICER,
        UserRole.CUSTOMER_ONBOARDING_OFFICER,
        UserRole.CUSTOMER_ONBOARDING_OFFICER,
        UserRole.COMPLIANCE_OFFICER,
        UserRole.COMPLIANCE_OFFICER,
    ]


def test_role_alignment_matches_the_default_workflow_definition() -> None:
    """Prevent default workflow and role-alignment definitions drifting apart."""
    assert _STANDARD_STEP_ROLES == _DEFAULT_WORKFLOW_STEPS


def test_step_definition_match_requires_exact_standard_order() -> None:
    standard = [
        SimpleNamespace(order_number=index, name=name)
        for index, (name, _) in enumerate(_STANDARD_STEP_ROLES, start=1)
    ]
    assert is_standard_customer_onboarding_steps(standard)

    reordered = standard[:]
    reordered[0], reordered[1] = reordered[1], reordered[0]
    assert not is_standard_customer_onboarding_steps(reordered)

    renamed = standard[:]
    renamed[3] = SimpleNamespace(order_number=4, name="Document Processing")
    assert not is_standard_customer_onboarding_steps(renamed)
