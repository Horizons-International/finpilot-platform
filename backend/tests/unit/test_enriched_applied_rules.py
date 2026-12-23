from types import SimpleNamespace
from uuid import uuid4

from app.services.risk_scoring_engine import RiskScoringEngine
from app.utils.enums import CustomerRiskLevel, RiskRuleOperator


def _rule(
    *,
    factor_key: str = "country_of_residence",
    operator: RiskRuleOperator = RiskRuleOperator.EQUALS,
    expected_value="XX",
    score_points: int = 20,
    description: str | None = "Test rule",
):
    return SimpleNamespace(
        id=uuid4(),
        factor_key=factor_key,
        operator=operator,
        expected_value=expected_value,
        score_points=score_points,
        description=description,
    )


def _threshold(risk_level=CustomerRiskLevel.LOW):
    return SimpleNamespace(
        risk_level=risk_level,
        min_score=0,
        max_score=1000,
    )


def test_enriched_applied_rules_include_catalogue_label_and_operator() -> None:
    engine = RiskScoringEngine()
    rule = _rule(
        factor_key="country_of_residence",
        operator=RiskRuleOperator.EQUALS,
        expected_value="XX",
    )
    result = engine.calculate(
        factors={"country_of_residence": "XX"},
        rules=[rule],
        thresholds=[_threshold()],
    )
    assert len(result.applied_rules) == 1
    applied = result.applied_rules[0]
    assert applied.factor_key == "country_of_residence"
    assert applied.score_points == 20
    assert applied.label == "Country of residence"
    assert applied.operator == "EQUALS"
    assert applied.expected_value == "XX"
    assert applied.description == "Test rule"


def test_unknown_factor_still_produces_applied_rule_without_label() -> None:
    engine = RiskScoringEngine()
    rule = _rule(
        factor_key="not_in_catalogue",
        operator=RiskRuleOperator.EQUALS,
        expected_value="X",
    )
    result = engine.calculate(
        factors={"not_in_catalogue": "X"},
        rules=[rule],
        thresholds=[_threshold()],
    )
    assert len(result.applied_rules) == 1
    applied = result.applied_rules[0]
    assert applied.factor_key == "not_in_catalogue"
    assert applied.label is None
    assert applied.operator == "EQUALS"
