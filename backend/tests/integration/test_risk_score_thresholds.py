from uuid import uuid4

import pytest

from app.models.risk_score_threshold import RiskScoreThreshold
from app.utils.enums import UserRole
from tests.helpers import authenticate_client


@pytest.fixture
def cleanup_thresholds(db_session):
    existing_ids = {row.id for row in db_session.query(RiskScoreThreshold).all()}
    yield
    for row in db_session.query(RiskScoreThreshold).all():
        if row.id not in existing_ids:
            db_session.delete(row)
    db_session.commit()


def _create_threshold(
    client,
    *,
    risk_level: str = "LOW",
    min_score: int = 0,
    max_score: int = 30,
    is_active: bool = True,
):
    return client.post(
        "/api/v1/risk-scoring/thresholds",
        json={
            "risk_level": risk_level,
            "min_score": min_score,
            "max_score": max_score,
            "is_active": is_active,
        },
    )


def test_admin_can_create_and_list_tenant_thresholds(
    client, create_test_user, cleanup_thresholds
) -> None:
    admin = create_test_user(
        email=f"threshold-create-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)

    response = _create_threshold(client)
    assert response.status_code == 201
    created = response.json()["data"]
    assert created["risk_level"] == "LOW"
    assert created["tenant_id"] == str(admin.tenant_id)

    listed = client.get("/api/v1/risk-scoring/thresholds")
    assert listed.status_code == 200
    data = listed.json()["data"]
    assert len(data["tenant_specific"]) == 1
    assert data["using_global_defaults"] is False


def test_using_global_defaults_flag_true_when_no_tenant_rows(
    client, create_test_user, cleanup_thresholds
) -> None:
    admin = create_test_user(
        email=f"threshold-empty-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)

    listed = client.get("/api/v1/risk-scoring/thresholds")
    assert listed.status_code == 200
    data = listed.json()["data"]
    assert data["tenant_specific"] == []
    assert data["using_global_defaults"] is True


def test_admin_can_update_and_delete_tenant_threshold(
    client, create_test_user, cleanup_thresholds
) -> None:
    admin = create_test_user(
        email=f"threshold-update-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)

    created = _create_threshold(client)
    assert created.status_code == 201
    threshold_id = created.json()["data"]["id"]

    updated = client.put(
        f"/api/v1/risk-scoring/thresholds/{threshold_id}",
        json={"max_score": 40},
    )
    assert updated.status_code == 200
    assert updated.json()["data"]["max_score"] == 40

    deleted = client.delete(f"/api/v1/risk-scoring/thresholds/{threshold_id}")
    assert deleted.status_code == 200

    listed = client.get("/api/v1/risk-scoring/thresholds")
    assert listed.json()["data"]["tenant_specific"] == []


def test_duplicate_active_risk_level_is_rejected(
    client, create_test_user, cleanup_thresholds
) -> None:
    admin = create_test_user(
        email=f"threshold-dup-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)

    first = _create_threshold(client)
    assert first.status_code == 201

    second = _create_threshold(client)
    assert second.status_code == 400
    assert second.json()["success"] is False


def test_min_score_greater_than_max_score_is_rejected(
    client, create_test_user, cleanup_thresholds
) -> None:
    admin = create_test_user(
        email=f"threshold-range-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)

    response = _create_threshold(client, min_score=50, max_score=20)
    assert response.status_code == 400
    assert response.json()["success"] is False


def test_compliance_officer_can_list_but_cannot_create(
    client, create_test_user, cleanup_thresholds
) -> None:
    officer = create_test_user(
        email=f"threshold-compliance-{uuid4()}@example.com",
        role=UserRole.COMPLIANCE_OFFICER,
    )
    authenticate_client(client, officer)

    assert client.get("/api/v1/risk-scoring/thresholds").status_code == 200
    assert _create_threshold(client).status_code == 403


def test_reviewer_cannot_access_thresholds(client, create_test_user) -> None:
    reviewer = create_test_user(
        email=f"threshold-reviewer-{uuid4()}@example.com",
        role=UserRole.REVIEWER,
    )
    authenticate_client(client, reviewer)

    assert client.get("/api/v1/risk-scoring/thresholds").status_code == 403
    assert _create_threshold(client).status_code == 403
