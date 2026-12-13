"""Focused tests for password-reset input and token storage safeguards."""

import pytest

from app.core.password_reset import hash_reset_token
from app.models.password_reset_token import PasswordResetToken
from app.schemas.auth import PasswordResetConfirmRequest, PasswordResetRequest


def test_password_reset_request_normalizes_email() -> None:
    request = PasswordResetRequest(email="  Person@Example.COM  ")

    assert request.email == "person@example.com"


def test_password_reset_confirmation_rejects_short_password() -> None:
    with pytest.raises(ValueError):
        PasswordResetConfirmRequest(token="x" * 40, new_password="short")


def test_reset_token_digest_is_fixed_length_and_does_not_expose_token() -> None:
    raw_token = "opaque-random-reset-token-value"
    digest = hash_reset_token(raw_token)

    assert len(digest) == 64
    assert digest != raw_token
    assert digest == hash_reset_token(raw_token)


def test_password_reset_model_has_only_digest_column() -> None:
    columns = PasswordResetToken.__table__.columns

    assert "token_hash" in columns
    assert getattr(columns["token_hash"].type, "length", None) == 64
    assert "raw_token" not in columns
    assert {"used_at", "revoked_at", "expires_at"}.issubset(columns.keys())


def test_unknown_email_uses_generic_flow_without_sending_email(monkeypatch) -> None:
    import asyncio
    from unittest.mock import AsyncMock, Mock

    from app.models.security_event import SecurityEvent
    from app.services.async_password_reset_service import AsyncPasswordResetService

    db = Mock()
    db.info = {}
    db.scalar = AsyncMock(side_effect=[0, 0, None])
    db.add = Mock()
    db.commit = AsyncMock()
    db.execute = AsyncMock()
    monkeypatch.setattr(
        "app.services.async_password_reset_service.get_email_provider",
        lambda: (_ for _ in ()).throw(AssertionError("Email must not be sent")),
    )

    asyncio.run(
        AsyncPasswordResetService(db).request_reset(
            email="missing@example.test",
            ip_address="192.0.2.10",
            user_agent="password-reset-test",
        )
    )

    event = db.add.call_args.args[0]
    assert isinstance(event, SecurityEvent)
    assert event.event_type == "PASSWORD_RESET_REQUEST"
    assert event.user_id is None
    db.commit.assert_awaited_once()
