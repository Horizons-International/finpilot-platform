import pytest

from app.api.risk_scoring import validate_branch_fast_track_risk_factors


def test_branch_risk_assessment_requires_all_active_factor_keys() -> None:
    with pytest.raises(ValueError, match="missing: pep_status"):
        validate_branch_fast_track_risk_factors(
            {"country_risk": "LOW"},
            {"country_risk", "pep_status"},
        )


def test_branch_risk_assessment_rejects_unconfigured_factor_keys() -> None:
    with pytest.raises(ValueError, match="not configured: user_selected_score"):
        validate_branch_fast_track_risk_factors(
            {"country_risk": "LOW", "pep_status": False, "user_selected_score": 0},
            {"country_risk", "pep_status"},
        )


def test_branch_risk_assessment_rejects_when_tenant_has_no_active_rules() -> None:
    with pytest.raises(ValueError, match="no active customer risk-scoring rules"):
        validate_branch_fast_track_risk_factors({"risk": "LOW"}, set())


def test_branch_risk_assessment_accepts_exact_configured_factor_set() -> None:
    validate_branch_fast_track_risk_factors(
        {"country_risk": "LOW", "pep_status": False},
        {"country_risk", "pep_status"},
    )
