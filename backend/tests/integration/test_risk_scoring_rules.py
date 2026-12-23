from uuid import uuid4

import pytest

from app.models.risk_scoring_rule import RiskScoringRule
from app.utils.enums import RiskRuleOperator, UserRole
from tests.helpers import authenticate_client


@pytest.fixture
def cleanup_risk_scoring_rules(db_session):
    existing_rule_ids = {rule.id for rule in db_session.query(RiskScoringRule).all()}
    yield
    for rule in db_session.query(RiskScoringRule).all():
        if rule.id not in existing_rule_ids:
            db_session.delete(rule)
    db_session.commit()


def _create_rule(
    client,
    factor_key: str = "country_of_residence",
    operator: str = "EQUALS",
    expected_value: object = "SD",
):
    return client.post(
        "/api/v1/risk-scoring/rules",
        json={
            "factor_key": factor_key,
            "operator": operator,
            "expected_value": expected_value,
            "score_points": 20,
            "description": "Catalogue integration test",
            "priority": 10,
            "is_active": True,
        },
    )


def test_catalogue_endpoint_returns_system_factors(
    client,
    create_test_user,
):
    admin = create_test_user(
        email=f"catalogue-admin-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)

    response = client.get("/api/v1/risk-scoring/factors/catalogue")
    assert response.status_code == 200
    rows = response.json()["data"]
    keys = {row["factor_key"] for row in rows}
    assert "country_of_residence" in keys
    assert "customer_age" in keys
    assert "previous_compliance_cases" in keys
    assert "country" in keys
    legacy = next(row for row in rows if row["factor_key"] == "country")
    assert legacy["deprecated"] is True
    assert legacy["selectable_for_new_rules"] is False


def test_admin_can_create_rule_from_catalogue(
    client,
    create_test_user,
    cleanup_risk_scoring_rules,
):
    admin = create_test_user(
        email=f"risk-catalogue-create-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)

    response = _create_rule(client)
    assert response.status_code == 201
    assert response.json()["data"]["factor_key"] == "country_of_residence"


@pytest.mark.parametrize(
    ("factor_key", "operator", "expected_value"),
    [
        ("not_a_factor", "EQUALS", "SD"),
        ("country", "EQUALS", "SD"),
        ("customer_age", "EQUALS", True),
        ("verification_status", "EQUALS", "CLEARED"),
        ("nationality", "GREATER_THAN", 18),
        ("nationality", "IN", []),
    ],
)
def test_invalid_catalogue_rule_is_rejected(
    client,
    create_test_user,
    cleanup_risk_scoring_rules,
    factor_key: str,
    operator: str,
    expected_value: object,
):
    admin = create_test_user(
        email=f"risk-catalogue-invalid-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)

    response = _create_rule(client, factor_key, operator, expected_value)
    assert response.status_code == 400
    assert response.json()["success"] is False


def test_existing_legacy_rule_remains_visible_and_can_be_deactivated(
    client,
    create_test_user,
    cleanup_risk_scoring_rules,
    db_session,
):
    admin = create_test_user(
        email=f"risk-catalogue-legacy-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    legacy = RiskScoringRule(
        tenant_id=admin.tenant_id,
        factor_key="country",
        operator=RiskRuleOperator.EQUALS,
        expected_value="SD",
        score_points=20,
        description="Preserved legacy rule",
        priority=10,
        is_active=True,
    )
    db_session.add(legacy)
    db_session.commit()
    authenticate_client(client, admin)

    listed = client.get("/api/v1/risk-scoring/rules")
    assert listed.status_code == 200
    assert any(row["id"] == str(legacy.id) for row in listed.json()["data"])

    disabled = client.patch(
        f"/api/v1/risk-scoring/rules/{legacy.id}/status",
        json={"is_active": False},
    )
    assert disabled.status_code == 200
    assert disabled.json()["data"]["is_active"] is False


def test_legacy_rule_cannot_be_reactivated(
    client,
    create_test_user,
    cleanup_risk_scoring_rules,
    db_session,
):
    admin = create_test_user(
        email=f"risk-catalogue-legacy-reactivate-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    legacy = RiskScoringRule(
        tenant_id=admin.tenant_id,
        factor_key="country",
        operator=RiskRuleOperator.EQUALS,
        expected_value="SD",
        score_points=20,
        description="Preserved legacy rule",
        priority=10,
        is_active=False,
    )
    db_session.add(legacy)
    db_session.commit()
    authenticate_client(client, admin)

    response = client.patch(
        f"/api/v1/risk-scoring/rules/{legacy.id}/status",
        json={"is_active": True},
    )
    assert response.status_code == 400


def test_active_legacy_rule_description_can_be_updated(
    client,
    create_test_user,
    cleanup_risk_scoring_rules,
    db_session,
):
    admin = create_test_user(
        email=f"risk-catalogue-legacy-active-update-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    legacy = RiskScoringRule(
        tenant_id=admin.tenant_id,
        factor_key="country",
        operator=RiskRuleOperator.EQUALS,
        expected_value="SD",
        score_points=20,
        description="Original description",
        priority=10,
        is_active=True,
    )
    db_session.add(legacy)
    db_session.commit()
    authenticate_client(client, admin)

    # Submitting is_active=True alongside a description change is the normal
    # payload for an already-active rule and must not be rejected.
    response = client.put(
        f"/api/v1/risk-scoring/rules/{legacy.id}",
        json={
            "description": "Updated description",
            "priority": 15,
            "is_active": True,
        },
    )
    assert response.status_code == 200
    body = response.json()["data"]
    assert body["description"] == "Updated description"
    assert body["priority"] == 15
    assert body["is_active"] is True


def test_legacy_rule_scoring_fields_cannot_be_edited(
    client,
    create_test_user,
    cleanup_risk_scoring_rules,
    db_session,
):
    admin = create_test_user(
        email=f"risk-catalogue-legacy-scoring-edit-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    legacy = RiskScoringRule(
        tenant_id=admin.tenant_id,
        factor_key="country",
        operator=RiskRuleOperator.EQUALS,
        expected_value="SD",
        score_points=20,
        description="Legacy",
        priority=10,
        is_active=True,
    )
    db_session.add(legacy)
    db_session.commit()
    authenticate_client(client, admin)

    response = client.put(
        f"/api/v1/risk-scoring/rules/{legacy.id}",
        json={"operator": "NOT_EQUALS"},
    )
    assert response.status_code == 400
    assert response.json()["success"] is False


def test_changing_factor_key_requires_operator_and_expected_value(
    client,
    create_test_user,
    cleanup_risk_scoring_rules,
):
    admin = create_test_user(
        email=f"risk-catalogue-factor-change-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)

    created = _create_rule(
        client,
        factor_key="nationality",
        operator="EQUALS",
        expected_value="SD",
    )
    assert created.status_code == 201
    rule_id = created.json()["data"]["id"]

    # Changing factor_key without also supplying operator and expected_value
    # must be rejected: the old values would otherwise be silently merged
    # against a factor that uses a different type or allowed-value set.
    response = client.put(
        f"/api/v1/risk-scoring/rules/{rule_id}",
        json={"factor_key": "customer_age"},
    )
    assert response.status_code == 400
    assert response.json()["success"] is False

    # Supplying all three together succeeds.
    response = client.put(
        f"/api/v1/risk-scoring/rules/{rule_id}",
        json={
            "factor_key": "customer_age",
            "operator": "GREATER_THAN_OR_EQUAL",
            "expected_value": 18,
        },
    )
    assert response.status_code == 200
    body = response.json()["data"]
    assert body["factor_key"] == "customer_age"
    assert body["operator"] == "GREATER_THAN_OR_EQUAL"
    assert body["expected_value"] == 18


def test_compliance_officer_can_list_rules_but_cannot_create_them(
    client,
    create_test_user,
):
    officer = create_test_user(
        email=f"risk-catalogue-compliance-{uuid4()}@example.com",
        role=UserRole.COMPLIANCE_OFFICER,
    )
    authenticate_client(client, officer)

    assert client.get("/api/v1/risk-scoring/rules").status_code == 200
    assert (
        client.post(
            "/api/v1/risk-scoring/rules",
            json={
                "factor_key": "nationality",
                "operator": "EQUALS",
                "expected_value": "SD",
                "score_points": 10,
            },
        ).status_code
        == 403
    )


def test_reviewer_cannot_list_rules_or_catalogue(
    client,
    create_test_user,
):
    reviewer = create_test_user(
        email=f"risk-catalogue-reviewer-{uuid4()}@example.com",
        role=UserRole.REVIEWER,
    )
    authenticate_client(client, reviewer)

    assert client.get("/api/v1/risk-scoring/rules").status_code == 403
    assert client.get("/api/v1/risk-scoring/factors/catalogue").status_code == 403
