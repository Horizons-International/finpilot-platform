import pytest
from pydantic import ValidationError

from app.utils.enums import SystemConfigurationCategory
from app.utils.validators.system_configuration import validate_configuration


def test_branch_fast_track_configuration_accepts_tenant_threshold() -> None:
    result = validate_configuration(
        key="workflow.customer_onboarding",
        category=SystemConfigurationCategory.WORKFLOW,
        value={
            "branch_fast_track_enabled": True,
            "branch_fast_track_max_risk_score": 20,
        },
    )

    assert result == {
        "branch_fast_track_enabled": True,
        "branch_fast_track_max_risk_score": 20,
    }


def test_branch_fast_track_requires_risk_threshold_when_enabled() -> None:
    with pytest.raises(ValidationError):
        validate_configuration(
            key="workflow.customer_onboarding",
            category=SystemConfigurationCategory.WORKFLOW,
            value={"branch_fast_track_enabled": True},
        )


def test_branch_fast_track_boolean_is_strict() -> None:
    with pytest.raises(ValidationError):
        validate_configuration(
            key="workflow.customer_onboarding",
            category=SystemConfigurationCategory.WORKFLOW,
            value={
                "branch_fast_track_enabled": "true",
                "branch_fast_track_max_risk_score": 20,
            },
        )


def test_branch_fast_track_threshold_must_be_between_zero_and_one_hundred() -> None:
    with pytest.raises(ValidationError):
        validate_configuration(
            key="workflow.customer_onboarding",
            category=SystemConfigurationCategory.WORKFLOW,
            value={
                "branch_fast_track_enabled": True,
                "branch_fast_track_max_risk_score": 101,
            },
        )


def test_branch_fast_track_fields_cannot_be_added_to_another_workflow_key() -> None:
    with pytest.raises(ValueError, match="workflow.customer_onboarding"):
        validate_configuration(
            key="workflow.settings",
            category=SystemConfigurationCategory.WORKFLOW,
            value={
                "branch_fast_track_enabled": True,
                "branch_fast_track_max_risk_score": 20,
            },
        )


def test_existing_workflow_configuration_remains_valid() -> None:
    result = validate_configuration(
        key="workflow.settings",
        category=SystemConfigurationCategory.WORKFLOW,
        value={"enabled": True, "auto_start": False},
    )

    assert result == {"enabled": True, "auto_start": False}
