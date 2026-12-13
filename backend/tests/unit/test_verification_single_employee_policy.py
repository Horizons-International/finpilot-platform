# mypy: ignore-errors

import pytest
from fastapi import HTTPException

from app.core.verification_settings import VerificationModeSettings
from app.services.verification_single_employee_policy import (
    ensure_single_employee_manager,
)


@pytest.mark.parametrize("role", ["Administrator", "Compliance Officer"])
def test_single_employee_mode_allows_authorized_manager_roles(role: str) -> None:
    ensure_single_employee_manager(role, enabled=True)


def test_single_employee_mode_is_disabled_by_default_policy() -> None:
    with pytest.raises(HTTPException) as exc_info:
        ensure_single_employee_manager("Administrator", enabled=False)

    assert exc_info.value.status_code == 403
    assert "VERIFICATION_SINGLE_EMPLOYEE_MODE" in str(exc_info.value.detail)


def test_single_employee_mode_does_not_expand_to_other_roles() -> None:
    with pytest.raises(HTTPException) as exc_info:
        ensure_single_employee_manager("Reviewer", enabled=True)

    assert exc_info.value.status_code == 403


def test_single_employee_mode_accepts_enum_like_role_values() -> None:
    class Role:
        value = "Compliance Officer"

    ensure_single_employee_manager(Role(), enabled=True)


def test_single_employee_mode_rejects_every_role_when_disabled() -> None:
    for role in (
        "Administrator",
        "Compliance Officer",
        "Reviewer",
        "Customer",
    ):
        with pytest.raises(HTTPException) as exc_info:
            ensure_single_employee_manager(role, enabled=False)
        assert exc_info.value.status_code == 403


def test_verification_single_employee_setting_defaults_to_disabled() -> None:

    config = VerificationModeSettings(_env_file=None)
    assert config.VERIFICATION_SINGLE_EMPLOYEE_MODE is False


def test_verification_single_employee_setting_accepts_explicit_opt_in() -> None:

    config = VerificationModeSettings(
        _env_file=None, VERIFICATION_SINGLE_EMPLOYEE_MODE=True
    )
    assert config.VERIFICATION_SINGLE_EMPLOYEE_MODE is True
