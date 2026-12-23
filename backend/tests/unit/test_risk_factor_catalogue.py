import pytest

from app.services.risk_factor_catalogue import (
    get_risk_factor_catalogue,
    get_risk_factor_definition,
    get_unsupported_factor_keys,
    validate_risk_factor_rule,
)
from app.utils.enums import RiskRuleOperator


def test_catalogue_exposes_supported_customer_factors() -> None:
    keys = {
        item.factor_key
        for item in get_risk_factor_catalogue()
        if item.selectable_for_new_rules
    }
    assert keys == {
        "nationality",
        "country_of_residence",
        "customer_age",
        "previous_compliance_cases",
        "has_previous_compliance_case",
        "verification_status",
    }


def test_catalogue_describes_legacy_keys_without_allowing_new_rules() -> None:
    country = get_risk_factor_definition("country")
    previous = get_risk_factor_definition("previous_compliance_case")

    assert country is not None and country.deprecated
    assert previous is not None and previous.deprecated
    assert country.selectable_for_new_rules is False
    assert previous.selectable_for_new_rules is False
    assert get_unsupported_factor_keys({"nationality", "country"}) == ["country"]


def test_unknown_key_is_reported_as_unsupported() -> None:
    assert get_unsupported_factor_keys({"nationality", "pep_status"}) == ["pep_status"]


@pytest.mark.parametrize(
    ("factor_key", "operator", "expected"),
    [
        ("nationality", RiskRuleOperator.EQUALS, "SD"),
        ("customer_age", RiskRuleOperator.GREATER_THAN_OR_EQUAL, 18),
        ("has_previous_compliance_case", RiskRuleOperator.EQUALS, True),
        ("verification_status", RiskRuleOperator.EQUALS, "PENDING"),
        ("previous_compliance_cases", RiskRuleOperator.IN, [1, 2]),
        ("country_of_residence", RiskRuleOperator.NOT_EQUALS, "US"),
    ],
)
def test_supported_factor_rules_accept_correct_types(
    factor_key: str,
    operator: RiskRuleOperator,
    expected: object,
) -> None:
    validate_risk_factor_rule(
        factor_key=factor_key,
        operator=operator,
        expected_value=expected,
    )


def test_integer_factor_rejects_boolean_value() -> None:
    with pytest.raises(ValueError, match="integer"):
        validate_risk_factor_rule(
            factor_key="customer_age",
            operator=RiskRuleOperator.EQUALS,
            expected_value=True,
        )


def test_verification_status_rejects_unknown_enum_value() -> None:
    with pytest.raises(ValueError, match="Allowed values"):
        validate_risk_factor_rule(
            factor_key="verification_status",
            operator=RiskRuleOperator.EQUALS,
            expected_value="CLEARED",
        )


def test_in_operator_requires_non_empty_list() -> None:
    with pytest.raises(ValueError, match="non-empty list"):
        validate_risk_factor_rule(
            factor_key="nationality",
            operator=RiskRuleOperator.IN,
            expected_value=[],
        )


def test_existence_operator_requires_null_expected_value() -> None:
    with pytest.raises(ValueError, match="requires expected_value to be null"):
        validate_risk_factor_rule(
            factor_key="nationality",
            operator=RiskRuleOperator.EXISTS,
            expected_value="YES",
        )


def test_legacy_factor_cannot_be_created_as_new_rule() -> None:
    with pytest.raises(ValueError, match="deprecated"):
        validate_risk_factor_rule(
            factor_key="country",
            operator=RiskRuleOperator.EQUALS,
            expected_value="SD",
        )


def test_unknown_factor_cannot_be_created_as_new_rule() -> None:
    with pytest.raises(ValueError, match="Unknown risk factor"):
        validate_risk_factor_rule(
            factor_key="free_text_factor",
            operator=RiskRuleOperator.EQUALS,
            expected_value="LOW",
        )
