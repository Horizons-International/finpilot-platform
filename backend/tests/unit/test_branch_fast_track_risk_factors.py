import pytest

from app.api.risk_scoring import validate_branch_fast_track_risk_factors


def test_branch_risk_assessment_requires_all_active_factor_keys() -> None:
    with pytest.raises(ValueError, match="missing: has_previous_compliance_case"):
        validate_branch_fast_track_risk_factors(
            {"country_of_residence": "SD"},
            {"country_of_residence", "has_previous_compliance_case"},
        )


def test_branch_risk_assessment_rejects_unconfigured_factor_keys() -> None:
    with pytest.raises(ValueError, match="not configured: user_selected_score"):
        validate_branch_fast_track_risk_factors(
            {
                "country_of_residence": "SD",
                "has_previous_compliance_case": False,
                "user_selected_score": 0,
            },
            {"country_of_residence", "has_previous_compliance_case"},
        )


def test_branch_risk_assessment_rejects_when_tenant_has_no_active_rules() -> None:
    with pytest.raises(ValueError, match="no active customer risk-scoring rules"):
        validate_branch_fast_track_risk_factors({"nationality": "SD"}, set())


def test_branch_risk_assessment_accepts_exact_supported_factor_set() -> None:
    validate_branch_fast_track_risk_factors(
        {
            "country_of_residence": "SD",
            "has_previous_compliance_case": False,
        },
        {"country_of_residence", "has_previous_compliance_case"},
    )


def test_branch_risk_assessment_rejects_legacy_active_factor() -> None:
    with pytest.raises(ValueError, match="deprecated or unsupported"):
        validate_branch_fast_track_risk_factors(
            {"country": "SD"},
            {"country"},
        )


def test_branch_risk_assessment_rejects_unknown_active_factor() -> None:
    with pytest.raises(ValueError, match="deprecated or unsupported"):
        validate_branch_fast_track_risk_factors(
            {"pep_status": False},
            {"pep_status"},
        )
