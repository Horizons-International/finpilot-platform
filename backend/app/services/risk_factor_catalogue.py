"""System-owned catalogue for customer risk-scoring factors.

Only factors with a documented, tenant-scoped source are selectable for new rules.
Legacy factor names remain described so existing tenant configuration can be
identified and safely retired without silently deleting data.
"""

from dataclasses import asdict, dataclass
from typing import Any

from app.utils.enums import RiskRuleOperator, VerificationStatus

EXISTENCE_OPERATORS = (
    RiskRuleOperator.EXISTS,
    RiskRuleOperator.NOT_EXISTS,
)
TEXT_OPERATORS = (
    RiskRuleOperator.EQUALS,
    RiskRuleOperator.NOT_EQUALS,
    RiskRuleOperator.IN,
    RiskRuleOperator.NOT_IN,
    *EXISTENCE_OPERATORS,
)
INTEGER_OPERATORS = (
    RiskRuleOperator.EQUALS,
    RiskRuleOperator.NOT_EQUALS,
    RiskRuleOperator.IN,
    RiskRuleOperator.NOT_IN,
    RiskRuleOperator.GREATER_THAN,
    RiskRuleOperator.GREATER_THAN_OR_EQUAL,
    RiskRuleOperator.LESS_THAN,
    RiskRuleOperator.LESS_THAN_OR_EQUAL,
    *EXISTENCE_OPERATORS,
)
BOOLEAN_OPERATORS = (
    RiskRuleOperator.EQUALS,
    RiskRuleOperator.NOT_EQUALS,
    *EXISTENCE_OPERATORS,
)


@dataclass(frozen=True)
class RiskFactorDefinition:
    factor_key: str
    label: str
    data_type: str
    description: str
    source: str
    allowed_operators: tuple[RiskRuleOperator, ...]
    allowed_values: tuple[str, ...] = ()
    selectable_for_new_rules: bool = True
    deprecated: bool = False

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["allowed_operators"] = [
            operator.value for operator in self.allowed_operators
        ]
        result["allowed_values"] = list(self.allowed_values)
        return result


_VERIFICATION_STATUSES = tuple(status.value for status in VerificationStatus)

_FACTOR_DEFINITIONS = (
    RiskFactorDefinition(
        factor_key="nationality",
        label="Nationality",
        data_type="string",
        description="The customer's recorded nationality.",
        source="customers.nationality",
        allowed_operators=TEXT_OPERATORS,
    ),
    RiskFactorDefinition(
        factor_key="country_of_residence",
        label="Country of residence",
        data_type="string",
        description="The customer's recorded country of residence.",
        source="customers.country_of_residence",
        allowed_operators=TEXT_OPERATORS,
    ),
    RiskFactorDefinition(
        factor_key="customer_age",
        label="Customer age",
        data_type="integer",
        description="Completed years calculated from the customer's date of birth.",
        source="customers.date_of_birth (derived as of the assessment date)",
        allowed_operators=INTEGER_OPERATORS,
    ),
    RiskFactorDefinition(
        factor_key="previous_compliance_cases",
        label="Previous compliance cases",
        data_type="integer",
        description="The number of compliance cases recorded for this customer.",
        source="compliance_cases rows for the same tenant and customer",
        allowed_operators=INTEGER_OPERATORS,
    ),
    RiskFactorDefinition(
        factor_key="has_previous_compliance_case",
        label="Has previous compliance case",
        data_type="boolean",
        description="Whether at least one compliance case exists for this customer.",
        source="Derived from compliance_cases rows for the same tenant and customer",
        allowed_operators=BOOLEAN_OPERATORS,
    ),
    RiskFactorDefinition(
        factor_key="verification_status",
        label="Identity verification status",
        data_type="string",
        description="The most recently created identity verification case status.",
        source=(
            "latest identity_verification_cases.status for the same tenant and "
            "customer where verification_type is IDENTITY"
        ),
        allowed_operators=TEXT_OPERATORS,
        allowed_values=_VERIFICATION_STATUSES,
    ),
    RiskFactorDefinition(
        factor_key="country",
        label="Country (legacy)",
        data_type="legacy",
        description=(
            "Legacy client-supplied country value. It has no approved, trusted "
            "system source and must be replaced by country_of_residence."
        ),
        source="Legacy risk_scoring_rules configuration; no trusted source",
        allowed_operators=(),
        selectable_for_new_rules=False,
        deprecated=True,
    ),
    RiskFactorDefinition(
        factor_key="previous_compliance_case",
        label="Previous compliance case (legacy)",
        data_type="legacy",
        description=(
            "Legacy object-shaped client input. Replace it with "
            "has_previous_compliance_case or previous_compliance_cases."
        ),
        source="Legacy risk_scoring_rules configuration; no reliable source",
        allowed_operators=(),
        selectable_for_new_rules=False,
        deprecated=True,
    ),
)

_FACTOR_BY_KEY = {
    definition.factor_key: definition for definition in _FACTOR_DEFINITIONS
}


def get_risk_factor_catalogue() -> list[RiskFactorDefinition]:
    """Return the catalogue in a stable, presentation-friendly order."""
    return list(_FACTOR_DEFINITIONS)


def get_risk_factor_definition(factor_key: str) -> RiskFactorDefinition | None:
    return _FACTOR_BY_KEY.get(factor_key)


def get_unsupported_factor_keys(
    factor_keys: set[str] | tuple[str, ...] | list[str],
) -> list[str]:
    """Return unknown or deprecated keys that cannot support branch fast-track."""
    unsupported = []
    for key in factor_keys:
        definition = get_risk_factor_definition(key)
        if definition is None or not definition.selectable_for_new_rules:
            unsupported.append(key)
    return sorted(set(unsupported))


def _value_has_type(value: Any, data_type: str) -> bool:
    if data_type == "string":
        return isinstance(value, str) and bool(value.strip())
    if data_type == "integer":
        return type(value) is int
    if data_type == "boolean":
        return type(value) is bool
    return False


def validate_risk_factor_rule(
    *,
    factor_key: str,
    operator: RiskRuleOperator,
    expected_value: Any,
) -> None:
    """Validate a new or updated rule against the catalogue's types and operators."""
    definition = get_risk_factor_definition(factor_key)
    if definition is None:
        raise ValueError(
            f"Unknown risk factor '{factor_key}'. "
            "Select a factor from the system catalogue."
        )
    if definition.deprecated or not definition.selectable_for_new_rules:
        raise ValueError(
            f"Risk factor '{factor_key}' is deprecated and "
            "cannot be used for new rules. Deactivate the "
            "legacy rule and replace it with a supported "
            "catalogue factor."
        )
    if operator not in definition.allowed_operators:
        supported = ", ".join(item.value for item in definition.allowed_operators)
        raise ValueError(
            f"Operator '{operator.value}' is not supported for '{factor_key}'. "
            f"Supported operators: {supported}."
        )

    if operator in EXISTENCE_OPERATORS:
        if expected_value is not None:
            raise ValueError(
                f"Operator '{operator.value}' requires expected_value to be null."
            )
        return

    if expected_value is None:
        raise ValueError(
            f"Operator '{operator.value}' requires "
            f"an expected_value for '{factor_key}'."
        )

    if operator in {RiskRuleOperator.IN, RiskRuleOperator.NOT_IN}:
        if not isinstance(expected_value, list) or not expected_value:
            raise ValueError(
                f"Operator '{operator.value}' requires a non-empty list expected_value."
            )
        values = expected_value
    else:
        values = [expected_value]

    for value in values:
        if not _value_has_type(value, definition.data_type):
            expected_type = {
                "string": "a non-empty string",
                "integer": "an integer (not a boolean)",
                "boolean": "a boolean",
            }[definition.data_type]
            raise ValueError(
                f"Risk factor '{factor_key}' requires {expected_type} values."
            )
        if definition.allowed_values and value not in definition.allowed_values:
            allowed = ", ".join(definition.allowed_values)
            raise ValueError(
                f"Value '{value}' is not valid for "
                f"'{factor_key}'. Allowed values: {allowed}."
            )
