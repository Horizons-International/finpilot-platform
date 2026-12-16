"""Async self-assignment for the optional single-employee verification mode."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.models.verification_case_assignment_history import (
    VerificationCaseAssignmentHistory,
)
from app.services.async_notification_service import AsyncNotificationService
from app.services.async_verification_mode_policy import (
    is_single_employee_mode_enabled,
)
from app.services.async_verification_supporting_service import (
    _AsyncVerificationService,
)
from app.services.verification_single_employee_policy import (
    ensure_single_employee_manager,
)
from app.utils.enums import (
    AuditEventType,
    NotificationChannel,
    NotificationEventType,
    UserRole,
    UserStatus,
    VerificationStatus,
)
from app.utils.errors import bad_request, not_found


class AsyncSingleEmployeeVerificationService(_AsyncVerificationService):
    """Assign a PENDING case to the acting Administrator/Compliance Officer."""

    def __init__(self, db: AsyncSession, tenant_id: UUID) -> None:
        super().__init__(db, tenant_id)

    async def assign_case_to_self(
        self,
        *,
        customer_id: UUID,
        verification_case_id: UUID,
        actor_id: UUID,
        actor_role: UserRole,
        actor_email: str,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> VerificationCaseAssignmentHistory:
        enabled = await is_single_employee_mode_enabled(self.db, self.tenant_id)
        ensure_single_employee_manager(actor_role, enabled=enabled)

        case = await self._require_case(
            customer_id,
            verification_case_id,
            for_update=True,
        )
        if case.status != VerificationStatus.PENDING:
            raise bad_request(
                "Only a PENDING verification case with approved documents can "
                "be assigned to the current employee."
            )

        actor = await self.db.scalar(
            select(User).where(
                User.id == actor_id,
                User.tenant_id == self.tenant_id,
                User.is_platform_admin.is_(False),
                User.is_deleted.is_(False),
            )
        )
        if actor is None:
            raise not_found("Employee")
        if actor.role != actor_role or actor.role not in {
            UserRole.ADMINISTRATOR,
            UserRole.COMPLIANCE_OFFICER,
        }:
            raise bad_request(
                "The current account is not authorized for "
                "single-employee verification."
            )
        if actor.status != UserStatus.ACTIVE:
            raise bad_request("The current employee account is not active.")
        if case.assigned_to == actor_id:
            raise bad_request("This verification case is already assigned to you.")

        previous_reviewer = case.assigned_to
        assigned_at = datetime.now(timezone.utc)
        case.assigned_to = actor_id
        case.assigned_at = assigned_at
        case.assigned_by = actor_id

        history = VerificationCaseAssignmentHistory(
            tenant_id=self.tenant_id,
            verification_case_id=case.id,
            assigned_to=actor_id,
            previous_reviewer=previous_reviewer,
            assigned_by=actor_id,
            assigned_at=assigned_at,
        )
        self.db.add(history)

        await self.audit.log_event(
            event_type=AuditEventType.VERIFICATION_CASE_ASSIGNED,
            user_id=actor_id,
            email=actor_email,
            ip_address=ip_address,
            user_agent=user_agent,
            resource_type="verification_case",
            resource_id=case.id,
        )
        await AsyncNotificationService(self.db, self.tenant_id).create_notification(
            user_id=actor_id,
            title="Verification case assigned to you",
            message=(
                f"Verification case {case.id} is assigned to you for "
                "single-employee review."
            ),
            event_type=NotificationEventType.VERIFICATION_CASE_ASSIGNED,
            resource_type="verification_case",
            resource_id=case.id,
            channels=(NotificationChannel.IN_APP,),
        )

        await self.db.commit()
        await self.db.refresh(history)
        return history
