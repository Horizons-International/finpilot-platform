from app.services.risk_scoring_engine import RiskScoringEngine
from app.utils.enums import RiskRuleOperator


def test_missing_value_does_not_match_not_equals() -> None:
    engine = RiskScoringEngine()
    assert not engine._matches(
        factor_value=None,
        operator=RiskRuleOperator.NOT_EQUALS,
        expected_value="US",
    )


def test_missing_value_does_not_match_not_in() -> None:
    engine = RiskScoringEngine()
    assert not engine._matches(
        factor_value=None,
        operator=RiskRuleOperator.NOT_IN,
        expected_value=["US", "GB"],
    )


def test_missing_value_only_matches_not_exists() -> None:
    engine = RiskScoringEngine()
    assert engine._matches(
        factor_value=None,
        operator=RiskRuleOperator.NOT_EXISTS,
        expected_value=None,
    )
    assert not engine._matches(
        factor_value=None,
        operator=RiskRuleOperator.EXISTS,
        expected_value=None,
    )
