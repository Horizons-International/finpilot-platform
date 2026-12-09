"""Regression tests for tenant-scoped idle-session security events."""

from collections.abc import AsyncGenerator, Iterator
from contextlib import contextmanager
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_async_db
from app.main import app
from app.models.security_event import SecurityEvent
from app.models.user_session import UserSession
from app.utils.date_time import utc_now
from app.utils.enums import UserRole
from tests.conftest import TestAsyncSessionLocal, TestSessionLocal


@contextmanager
def _strict_async_db_override() -> Iterator[None]:
    """Remove the fixture-only unscoped-session escape hatch for one request."""
    previous_override = app.dependency_overrides.get(get_async_db)

    async def override_async_db() -> AsyncGenerator[AsyncSession, None]:
        async with TestAsyncSessionLocal() as db:
            db.info.pop("allow_unscoped_tenant_operations", None)
            yield db

    app.dependency_overrides[get_async_db] = override_async_db
    try:
        yield
    finally:
        if previous_override is None:
            app.dependency_overrides.pop(get_async_db, None)
        else:
            app.dependency_overrides[get_async_db] = previous_override


def _mark_user_session_idle(user_id):
    db = TestSessionLocal()
    try:
        user_session = (
            db.query(UserSession)
            .filter(UserSession.user_id == user_id)
            .order_by(UserSession.created_at.desc())
            .first()
        )
        assert user_session is not None
        user_session.last_seen_at = utc_now() - timedelta(
            minutes=settings.SESSION_IDLE_TIMEOUT_MINUTES + 1
        )
        db.commit()
        return user_session.id
    finally:
        db.close()


def _assert_idle_session_was_revoked_and_logged(user_id, session_id, path: str):
    db = TestSessionLocal()
    try:
        user_session = db.query(UserSession).filter_by(id=session_id).one()
        assert user_session.revoked_at is not None
        assert user_session.revoked_reason == "idle_timeout"

        event = (
            db.query(SecurityEvent)
            .filter(
                SecurityEvent.user_id == user_id,
                SecurityEvent.event_type == "SESSION_IDLE_TIMEOUT",
                SecurityEvent.request_path == path,
            )
            .one()
        )
        assert event.tenant_id is not None
    finally:
        db.close()


def test_refresh_idle_timeout_records_event_with_strict_tenant_context(
    client, create_test_user
):
    user = create_test_user(
        role=UserRole.AUDITOR,
        email="strict-idle-refresh@example.com",
    )
    login = client.post(
        "/api/v1/auth/login",
        json={"email": user.email, "password": "Password123!"},
    )
    assert login.status_code == 200, login.text
    refresh_token = login.json()["data"]["refresh_token"]
    session_id = _mark_user_session_idle(user.id)

    with _strict_async_db_override():
        response = client.post(
            "/api/v1/auth/refresh",
            json={"refresh_token": refresh_token},
        )

    assert response.status_code == 401, response.text
    _assert_idle_session_was_revoked_and_logged(
        user.id, session_id, "/api/v1/auth/refresh"
    )


def test_protected_request_idle_timeout_records_event_with_strict_tenant_context(
    client, create_test_user
):
    user = create_test_user(
        role=UserRole.AUDITOR,
        email="strict-idle-access@example.com",
    )
    login = client.post(
        "/api/v1/auth/login",
        json={"email": user.email, "password": "Password123!"},
    )
    assert login.status_code == 200, login.text
    access_token = login.json()["data"]["access_token"]
    session_id = _mark_user_session_idle(user.id)

    with _strict_async_db_override():
        response = client.get(
            "/api/v1/me",
            headers={"Authorization": f"Bearer {access_token}"},
        )

    assert response.status_code == 401, response.text
    _assert_idle_session_was_revoked_and_logged(user.id, session_id, "/api/v1/me")
