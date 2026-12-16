# mypy: ignore-errors
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.core.verification_settings import verification_settings
from app.services.async_verification_mode_policy import (
    SINGLE_EMPLOYEE_MODE_KEY,
    is_single_employee_mode_enabled,
)


def make_db(value):
    return SimpleNamespace(info={}, scalar=AsyncMock(return_value=value))


@pytest.mark.anyio
async def test_enabled_setting_is_read_for_the_requested_tenant() -> None:
    tenant_id = uuid4()
    db = make_db({"enabled": True})

    enabled = await is_single_employee_mode_enabled(db, tenant_id)

    assert enabled is True
    assert db.info["tenant_id"] == tenant_id
    db.scalar.assert_awaited_once()
    statement = db.scalar.await_args.args[0]
    sql = str(statement)
    assert "system_configurations.tenant_id" in sql
    assert "system_configurations.key" in sql
    assert "system_configurations.category" in sql
    assert "system_configurations.status" in sql
    assert SINGLE_EMPLOYEE_MODE_KEY in statement.compile().params.values()
    assert tenant_id in statement.compile().params.values()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "value",
    [
        None,
        {},
        {"enabled": False},
        {"enabled": "true"},
        {"enabled": 1},
        {"enabled": True, "unexpected": True},
    ],
)
async def test_missing_or_invalid_configuration_fails_closed(value: object) -> None:
    db = make_db(value)

    assert await is_single_employee_mode_enabled(db, uuid4()) is False


@pytest.mark.anyio
async def test_emergency_disable_prevents_feature_without_database_lookup(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        verification_settings,
        "VERIFICATION_SINGLE_EMPLOYEE_MODE_EMERGENCY_DISABLED",
        True,
    )
    db = make_db({"enabled": True})

    assert await is_single_employee_mode_enabled(db, uuid4()) is False
    db.scalar.assert_not_awaited()


@pytest.mark.anyio
async def test_conflicting_session_tenant_is_rejected() -> None:
    db = make_db({"enabled": True})
    db.info["tenant_id"] = uuid4()

    with pytest.raises(ValueError, match="does not match"):
        await is_single_employee_mode_enabled(db, uuid4())

    db.scalar.assert_not_awaited()


@pytest.mark.anyio
async def test_database_lookup_failure_does_not_authorize_mode() -> None:
    db = make_db({"enabled": True})
    db.scalar.side_effect = RuntimeError("database unavailable")

    with pytest.raises(RuntimeError, match="database unavailable"):
        await is_single_employee_mode_enabled(db, uuid4())
