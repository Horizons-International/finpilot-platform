"""Tenant-aware, one-time password-reset workflows using AsyncSession."""

import secrets
from datetime import datetime, timedelta
from urllib.parse import quote

from fastapi import HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.communication.exceptions import (
    CommunicationConfigurationError,
    CommunicationProviderError,
)
from app.communication.providers.factory import get_email_provider
from app.communication.schemas import EmailMessage
from app.core.config import settings
from app.core.logger import get_logger
from app.core.password_reset import hash_reset_token
from app.core.security import hash_password, validate_password
from app.models.audit_event import AuditEvent
from app.models.password_reset_token import PasswordResetToken
from app.models.security_event import SecurityEvent
from app.models.tenant import Tenant
from app.models.user import User
from app.models.user_session import UserSession
from app.schemas.auth import PasswordResetConfirmRequest
from app.utils.date_time import utc_now
from app.utils.enums import CommunicationStatus, TenantStatus, UserStatus
from app.utils.errors import bad_request

logger = get_logger(__name__)
GENERIC_RESET_MESSAGE = (
    "If an active account matches that email address, password reset instructions "
    "will be sent shortly."
)
INVALID_RESET_TOKEN_MESSAGE = "The password reset link is invalid or has expired."


class AsyncPasswordResetService:
    """Request and consume short-lived password-reset credentials."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _request_count(
        self,
        *,
        cutoff: datetime,
        email: str | None = None,
        ip_address: str | None = None,
    ) -> int:
        statement = select(func.count(SecurityEvent.id)).where(
            SecurityEvent.event_type == "PASSWORD_RESET_REQUEST",
            SecurityEvent.timestamp >= cutoff,
        )
        if email is not None:
            statement = statement.where(SecurityEvent.email == email)
        if ip_address is not None:
            statement = statement.where(SecurityEvent.ip_address == ip_address)
        statement = statement.execution_options(
            skip_tenant_filter=True,
            tenant_scope_reason=(
                "throttle unauthenticated password reset requests globally"
            ),
        )
        return int(await self.db.scalar(statement) or 0)

    def _record_request_event(
        self,
        *,
        email: str,
        ip_address: str | None,
        user_agent: str | None,
        user: User | None,
        rate_limited: bool,
    ) -> None:
        self.db.add(
            SecurityEvent(
                tenant_id=user.tenant_id if user is not None else None,
                user_id=user.id if user is not None else None,
                email=email[:255],
                event_type="PASSWORD_RESET_REQUEST",
                ip_address=ip_address[:45] if ip_address else None,
                user_agent=user_agent[:500] if user_agent else None,
                request_path="/api/v1/auth/password-reset/request",
                details={"rate_limited": rate_limited},
            )
        )

    async def request_reset(
        self,
        *,
        email: str,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> None:
        """Create and email a reset token without revealing account existence."""
        normalized_email = email.strip().lower()
        now = utc_now()
        cutoff = now - timedelta(minutes=settings.PASSWORD_RESET_WINDOW_MINUTES)
        email_count = await self._request_count(
            cutoff=cutoff,
            email=normalized_email,
        )
        ip_count = 0
        if ip_address:
            ip_count = await self._request_count(cutoff=cutoff, ip_address=ip_address)

        rate_limited = (
            email_count >= settings.PASSWORD_RESET_REQUEST_LIMIT_PER_EMAIL
            or ip_count >= settings.PASSWORD_RESET_REQUEST_LIMIT_PER_IP
        )
        user: User | None = None
        if not rate_limited:
            user = await self.db.scalar(
                select(User)
                .where(
                    User.email == normalized_email,
                    User.is_deleted.is_(False),
                )
                .with_for_update()
                .execution_options(
                    skip_tenant_filter=True,
                    tenant_scope_reason=(
                        "resolve account for an unauthenticated password reset"
                    ),
                )
            )

        if user is not None:
            active_tenant_id = self.db.info.get("tenant_id")
            if active_tenant_id not in (None, user.tenant_id):
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Password reset could not be processed.",
                )
            self.db.info["tenant_id"] = user.tenant_id

        self._record_request_event(
            email=normalized_email,
            ip_address=ip_address,
            user_agent=user_agent,
            user=user,
            rate_limited=rate_limited,
        )

        if (
            rate_limited
            or user is None
            or user.status != UserStatus.ACTIVE
            or user.is_deleted
        ):
            await self.db.commit()
            return

        tenant = await self.db.scalar(select(Tenant).where(Tenant.id == user.tenant_id))
        if tenant is None or tenant.status != TenantStatus.ACTIVE:
            await self.db.commit()
            return

        # A newly issued link invalidates every previously issued unused link.
        await self.db.execute(
            update(PasswordResetToken)
            .where(
                PasswordResetToken.tenant_id == user.tenant_id,
                PasswordResetToken.user_id == user.id,
                PasswordResetToken.used_at.is_(None),
                PasswordResetToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
            .execution_options(synchronize_session=False)
        )

        raw_token = secrets.token_urlsafe(32)
        token_record = PasswordResetToken(
            tenant_id=user.tenant_id,
            user_id=user.id,
            token_hash=hash_reset_token(raw_token),
            expires_at=now
            + timedelta(minutes=settings.PASSWORD_RESET_TOKEN_EXPIRE_MINUTES),
        )
        self.db.add(token_record)
        await self.db.commit()

        base_url = settings.PUBLIC_BASE_URL.strip().rstrip("/")
        if not base_url:
            if settings.ENVIRONMENT in {"production", "staging"}:
                delivery_error = ValueError(
                    "PUBLIC_BASE_URL must be set before sending password reset links."
                )
                await self._revoke_after_delivery_failure(
                    token_record=token_record,
                    user=user,
                    ip_address=ip_address,
                    user_agent=user_agent,
                )
                logger.error("Password reset email delivery failed: %s", delivery_error)
                return
            base_url = "http://localhost:8000"

        reset_url = f"{base_url}/reset-password#token={quote(raw_token, safe='')}"
        email_message = EmailMessage(
            recipient=user.email,
            subject="Reset your FinPilot password",
            body=(
                "A password reset was requested for your FinPilot account.\n\n"
                f"Use this link within {settings.PASSWORD_RESET_TOKEN_EXPIRE_MINUTES} "
                f"minutes to choose a new password:\n{reset_url}\n\n"
                "If you did not request this change, you can ignore this email. "
                "Your password will not change unless the link is used."
            ),
        )
        try:
            if (
                settings.ENVIRONMENT in {"production", "staging"}
                and settings.EMAIL_PROVIDER.lower() == "mock"
            ):
                raise CommunicationConfigurationError(
                    "A real email provider must be configured outside development."
                )
            result = await run_in_threadpool(
                get_email_provider().send,
                email_message,
            )
            if result.status != CommunicationStatus.SENT:
                raise CommunicationProviderError(
                    "The email provider did not accept the reset message."
                )
        except Exception:
            await self._revoke_after_delivery_failure(
                token_record=token_record,
                user=user,
                ip_address=ip_address,
                user_agent=user_agent,
            )
            # Do not log the email body, reset URL, or raw token.
            logger.exception("Password reset email delivery failed.")

    async def _revoke_after_delivery_failure(
        self,
        *,
        token_record: PasswordResetToken,
        user: User,
        ip_address: str | None,
        user_agent: str | None,
    ) -> None:
        token_record.revoked_at = utc_now()
        self.db.add(
            SecurityEvent(
                tenant_id=user.tenant_id,
                user_id=user.id,
                email=user.email,
                event_type="PASSWORD_RESET_DELIVERY_FAILED",
                ip_address=ip_address[:45] if ip_address else None,
                user_agent=user_agent[:500] if user_agent else None,
                request_path="/api/v1/auth/password-reset/request",
                details={"reason": "email_provider_failure"},
            )
        )
        await self.db.commit()

    async def confirm_reset(
        self,
        *,
        payload: PasswordResetConfirmRequest,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> None:
        """Validate a token once, replace the password, and revoke sessions."""
        now = utc_now()
        token_record = await self.db.scalar(
            select(PasswordResetToken)
            .where(PasswordResetToken.token_hash == hash_reset_token(payload.token))
            .with_for_update()
            .execution_options(
                skip_tenant_filter=True,
                tenant_scope_reason=(
                    "validate opaque password reset token before tenant binding"
                ),
            )
        )
        if (
            token_record is None
            or token_record.used_at is not None
            or token_record.revoked_at is not None
            or token_record.expires_at <= now
        ):
            raise bad_request(INVALID_RESET_TOKEN_MESSAGE)

        active_tenant_id = self.db.info.get("tenant_id")
        if active_tenant_id not in (None, token_record.tenant_id):
            raise bad_request(INVALID_RESET_TOKEN_MESSAGE)
        self.db.info["tenant_id"] = token_record.tenant_id

        user = await self.db.scalar(
            select(User)
            .where(
                User.id == token_record.user_id,
                User.tenant_id == token_record.tenant_id,
                User.is_deleted.is_(False),
            )
            .with_for_update()
        )
        if user is None or user.status != UserStatus.ACTIVE:
            raise bad_request(INVALID_RESET_TOKEN_MESSAGE)

        try:
            validate_password(payload.new_password)
        except ValueError as exc:
            raise bad_request(str(exc)) from exc

        user.password_hash = await run_in_threadpool(
            hash_password,
            payload.new_password,
        )
        token_record.used_at = now

        # Invalidate any other live reset links and every authenticated session.
        await self.db.execute(
            update(PasswordResetToken)
            .where(
                PasswordResetToken.tenant_id == user.tenant_id,
                PasswordResetToken.user_id == user.id,
                PasswordResetToken.id != token_record.id,
                PasswordResetToken.used_at.is_(None),
                PasswordResetToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
            .execution_options(synchronize_session=False)
        )
        await self.db.execute(
            update(UserSession)
            .where(
                UserSession.tenant_id == user.tenant_id,
                UserSession.user_id == user.id,
                UserSession.revoked_at.is_(None),
            )
            .values(revoked_at=now, revoked_reason="password_reset")
            .execution_options(synchronize_session=False)
        )

        self.db.add(
            SecurityEvent(
                tenant_id=user.tenant_id,
                user_id=user.id,
                email=user.email,
                event_type="PASSWORD_RESET_COMPLETED",
                ip_address=ip_address[:45] if ip_address else None,
                user_agent=user_agent[:500] if user_agent else None,
                request_path="/api/v1/auth/password-reset/confirm",
                details={"sessions_revoked": True},
            )
        )
        self.db.add(
            AuditEvent(
                tenant_id=user.tenant_id,
                user_id=user.id,
                action="PASSWORD_RESET",
                entity_type="user",
                entity_id=user.id,
                event_metadata={"ip_address": ip_address},
            )
        )
        await self.db.commit()
