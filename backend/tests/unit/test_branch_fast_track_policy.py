from types import SimpleNamespace

import pytest

from app.services.async_branch_fast_track_service import (
    BranchFastTrackPolicy,
    parse_branch_fast_track_policy,
)
from app.utils.enums import SystemConfigurationCategory, SystemConfigurationStatus


def make_configuration(
    *,
    value: object,
    status: SystemConfigurationStatus = SystemConfigurationStatus.ACTIVE,
    key: str = "workflow.customer_onboarding",
    category: SystemConfigurationCategory = SystemConfigurationCategory.WORKFLOW,
) -> SimpleNamespace:
    return SimpleNamespace(key=key, category=category, status=status, value=value)


def test_missing_configuration_disables_branch_fast_track() -> None:
    assert parse_branch_fast_track_policy(None) == BranchFastTrackPolicy()


def test_valid_active_configuration_enables_fast_track() -> None:
    configuration = make_configuration(
        value={
            "branch_fast_track_enabled": True,
            "branch_fast_track_max_risk_score": 18,
        }
    )

    policy = parse_branch_fast_track_policy(configuration)

    assert policy.enabled is True
    assert policy.max_risk_score == 18
    assert policy.risk_factor_keys == ()


@pytest.mark.parametrize(
    "value",
    [
        {"branch_fast_track_enabled": False, "branch_fast_track_max_risk_score": 20},
        {"branch_fast_track_enabled": "true", "branch_fast_track_max_risk_score": 20},
        {"branch_fast_track_enabled": 1, "branch_fast_track_max_risk_score": 20},
        {"branch_fast_track_enabled": True, "branch_fast_track_max_risk_score": "20"},
        {"branch_fast_track_enabled": True, "branch_fast_track_max_risk_score": 101},
    ],
)
def test_invalid_or_disabled_configuration_fails_closed(value: object) -> None:
    assert parse_branch_fast_track_policy(make_configuration(value=value)) == (
        BranchFastTrackPolicy()
    )


def test_inactive_configuration_fails_closed() -> None:
    configuration = make_configuration(
        value={
            "branch_fast_track_enabled": True,
            "branch_fast_track_max_risk_score": 20,
        },
        status=SystemConfigurationStatus.INACTIVE,
    )

    assert parse_branch_fast_track_policy(configuration) == BranchFastTrackPolicy()


def test_wrong_key_or_category_fails_closed() -> None:
    value = {
        "branch_fast_track_enabled": True,
        "branch_fast_track_max_risk_score": 20,
    }

    assert (
        parse_branch_fast_track_policy(
            make_configuration(value=value, key="workflow.settings")
        )
        == BranchFastTrackPolicy()
    )
    assert (
        parse_branch_fast_track_policy(
            make_configuration(value=value, category=SystemConfigurationCategory.RISK)
        )
        == BranchFastTrackPolicy()
    )
