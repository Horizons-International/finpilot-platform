"""Controlled Reviewer/Compliance routing for branch onboarding exceptions."""

from collections.abc import Sequence
from typing import Literal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.compliance_case import ComplianceCase
from app.models.customer import Customer
from app.models.user import User
from app.models.verification_case import IdentityVerificationCase
from app.models.verification_case_assignment_history import (
    VerificationCaseAssignmentHistory,
)
from app.models.workflow import Workflow, WorkflowExecution, WorkflowStepExecution
from app.models.workflow_audit_log import WorkflowAuditLog
from app.schemas.branch_fast_track import (
    BranchFastTrackEscalationRequest,
    BranchFastTrackEscalationResponse,
    BranchFastTrackExceptionType,
)
from app.services.async_audit_service import AsyncAuditService
from app.services.async_notification_service import AsyncNotificationService
from app.services.verification_case_evidence import require_case_documents_approved
from app.utils.date_time import utc_now
from app.utils.enums import (
    AuditEventType,
    ComplianceCasePriority,
    ComplianceCaseStatus,
    ComplianceCaseType,
    CustomerStatus,
    NotificationChannel,
    NotificationEventType,
    UserRole,
    UserStatus,
    VerificationStatus,
    VerificationType,
    WorkflowExecutionStatus,
    WorkflowStepExecutionStatus,
)
from app.utils.errors import bad_request, forbidden, not_found

_CANONICAL_STEPS: tuple[str, ...] = (
    "Create Account",
    "Customer Information",
    "Address Collection",
    "Document Upload",
    "Identity Verification",
    "Compliance Review",
    "Approved",
)
_ACTIVE_CASE_STATUSES = (
    ComplianceCaseStatus.OPEN,
    ComplianceCaseStatus.ASSIGNED,
    ComplianceCaseStatus.UNDER_REVIEW,
    ComplianceCaseStatus.ESCALATED,
)
_COMPLIANCE_EXCEPTION_TYPES: dict[
    BranchFastTrackExceptionType, tuple[ComplianceCaseType, ComplianceCasePriority]
] = {
    BranchFastTrackExceptionType.SUSPECTED_DOCUMENT_FRAUD: (
        ComplianceCaseType.MANUAL_INVESTIGATION,
        ComplianceCasePriority.CRITICAL,
    ),
    BranchFastTrackExceptionType.POSSIBLE_SANCTIONS_MATCH: (
        ComplianceCaseType.AML_ALERT,
        ComplianceCasePriority.CRITICAL,
    ),
    BranchFastTrackExceptionType.HIGH_RISK_CUSTOMER: (
        ComplianceCaseType.CUSTOMER_REVIEW,
        ComplianceCasePriority.HIGH,
    ),
    BranchFastTrackExceptionType.UNUSUAL_SOURCE_OF_FUNDS: (
        ComplianceCaseType.AML_ALERT,
        ComplianceCasePriority.HIGH,
    ),
}


def exception_destination(
    exception_type: BranchFastTrackExceptionType,
) -> Literal["REVIEWER", "REVIEWER_AND_COMPLIANCE"]:
    """Resolve the destination from the controlled category, never user input."""
    return (
        "REVIEWER_AND_COMPLIANCE"
        if exception_type in _COMPLIANCE_EXCEPTION_TYPES
        else "REVIEWER"
    )


class AsyncBranchFastTrackEscalationService:
    """Escalate only the active onboarding officer's identity-verification case."""

    def __init__(self, db: AsyncSession, tenant_id: UUID) -> None:
        active_tenant = db.info.get("tenant_id")
        if active_tenant is not None and active_tenant != tenant_id:
            raise ValueError(
                "Branch onboarding escalation tenant does not match the session."
            )
        db.info["tenant_id"] = tenant_id
        self.db = db
        self.tenant_id = tenant_id
        self.audit = AsyncAuditService(db)
        self.notifications = AsyncNotificationService(db, tenant_id)

    async def _require_owned_active_execution(
        self, *, customer_id: UUID, actor_id: UUID
    ) -> tuple[WorkflowExecution, list[WorkflowStepExecution]]:
        execution = await self.db.scalar(
            select(WorkflowExecution)
            .join(Workflow, Workflow.id == WorkflowExecution.workflow_id)
            .where(
                WorkflowExecution.tenant_id == self.tenant_id,
                WorkflowExecution.entity_type == "customer",
                WorkflowExecution.entity_id == customer_id,
                WorkflowExecution.status == WorkflowExecutionStatus.IN_PROGRESS,
                WorkflowExecution.started_by == actor_id,
                Workflow.name == "Customer Onboarding",
                Workflow.tenant_id == self.tenant_id,
            )
            .with_for_update()
        )
        if execution is None:
            other_execution = await self.db.scalar(
                select(WorkflowExecution.id)
                .join(Workflow, Workflow.id == WorkflowExecution.workflow_id)
                .where(
                    WorkflowExecution.tenant_id == self.tenant_id,
                    WorkflowExecution.entity_type == "customer",
                    WorkflowExecution.entity_id == customer_id,
                    WorkflowExecution.status == WorkflowExecutionStatus.IN_PROGRESS,
                    Workflow.name == "Customer Onboarding",
                    Workflow.tenant_id == self.tenant_id,
                )
                .limit(1)
            )
            if other_execution is not None:
                raise forbidden(
                    "Only the Customer Onboarding Officer who started this active "
                    "workflow can submit its exception hand-off."
                )
            raise bad_request(
                "There is no active Customer Onboarding workflow for this customer."
            )

        result = await self.db.scalars(
            select(WorkflowStepExecution)
            .where(
                WorkflowStepExecution.tenant_id == self.tenant_id,
                WorkflowStepExecution.workflow_execution_id == execution.id,
            )
            .order_by(WorkflowStepExecution.order_number.asc())
            .with_for_update()
        )
        steps = list(result.all())
        if tuple(step.step_name for step in steps) != _CANONICAL_STEPS:
            raise bad_request(
                "Exception routing is available only for the standard seven-step "
                "Customer Onboarding workflow."
            )
        if any(
            step.assigned_role != UserRole.CUSTOMER_ONBOARDING_OFFICER.value
            for step in steps[:5]
        ):
            raise bad_request(
                "The first five onboarding steps must be assigned to the Customer "
                "Onboarding Officer. Apply the identity-role alignment migration."
            )
        if any(
            step.status != WorkflowStepExecutionStatus.COMPLETED for step in steps[:4]
        ):
            raise bad_request(
                "Complete the first four onboarding steps before escalating identity "
                "verification."
            )
        if steps[4].status != WorkflowStepExecutionStatus.IN_PROGRESS:
            raise bad_request(
                "The Identity Verification step must be active before submitting "
                "an exception."
            )
        return execution, steps

    async def _select_least_loaded_reviewer(self) -> User:
        result = await self.db.scalars(
            select(User)
            .where(
                User.tenant_id == self.tenant_id,
                User.role == UserRole.REVIEWER.value,
                User.status == UserStatus.ACTIVE,
                User.is_platform_admin.is_(False),
                User.is_deleted.is_(False),
            )
            .order_by(User.created_at.asc(), User.id.asc())
        )
        reviewers = list(result.all())
        if not reviewers:
            raise bad_request(
                "No active Reviewer is available in this tenant. The exception "
                "was not submitted and the customer remains unverified."
            )

        reviewer_ids = [reviewer.id for reviewer in reviewers]
        load_rows = await self.db.execute(
            select(
                IdentityVerificationCase.assigned_to,
                func.count(IdentityVerificationCase.id),
            )
            .where(
                IdentityVerificationCase.tenant_id == self.tenant_id,
                IdentityVerificationCase.assigned_to.in_(reviewer_ids),
                IdentityVerificationCase.status.in_(
                    {VerificationStatus.PENDING, VerificationStatus.UNDER_REVIEW}
                ),
            )
            .group_by(IdentityVerificationCase.assigned_to)
        )
        loads = {reviewer_id: int(count) for reviewer_id, count in load_rows.all()}
        return min(
            reviewers,
            key=lambda item: (loads.get(item.id, 0), item.created_at, str(item.id)),
        )

    async def _active_compliance_officers(self) -> list[User]:
        result = await self.db.scalars(
            select(User)
            .where(
                User.tenant_id == self.tenant_id,
                User.role == UserRole.COMPLIANCE_OFFICER.value,
                User.status == UserStatus.ACTIVE,
                User.is_platform_admin.is_(False),
                User.is_deleted.is_(False),
            )
            .order_by(User.created_at.asc(), User.id.asc())
        )
        return list(result.all())

    async def escalate(
        self,
        *,
        customer_id: UUID,
        actor_id: UUID,
        actor_email: str,
        request: BranchFastTrackEscalationRequest,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> BranchFastTrackEscalationResponse:
        reason = request.reason.strip()
        if len(reason) < 10:
            raise bad_request("Enter at least 10 characters explaining the exception.")

        try:
            actor = await self.db.scalar(
                select(User).where(
                    User.id == actor_id,
                    User.tenant_id == self.tenant_id,
                    User.role == UserRole.CUSTOMER_ONBOARDING_OFFICER.value,
                    User.status == UserStatus.ACTIVE,
                    User.is_platform_admin.is_(False),
                    User.is_deleted.is_(False),
                )
            )
            if actor is None:
                raise forbidden(
                    "An active Customer Onboarding Officer account is required."
                )
            customer = await self.db.scalar(
                select(Customer).where(
                    Customer.id == customer_id,
                    Customer.tenant_id == self.tenant_id,
                )
            )
            if customer is None:
                raise not_found("Customer")
            if customer.status not in {
                CustomerStatus.NEW,
                CustomerStatus.PENDING_VERIFICATION,
            }:
                raise bad_request(
                    "Only a new or pending-verification customer can be escalated."
                )

            execution, _steps = await self._require_owned_active_execution(
                customer_id=customer_id,
                actor_id=actor_id,
            )
            identity_case = await self.db.scalar(
                select(IdentityVerificationCase)
                .where(
                    IdentityVerificationCase.tenant_id == self.tenant_id,
                    IdentityVerificationCase.customer_id == customer_id,
                    IdentityVerificationCase.verification_type
                    == VerificationType.IDENTITY,
                )
                .order_by(
                    IdentityVerificationCase.created_at.desc(),
                    IdentityVerificationCase.id.desc(),
                )
                .with_for_update()
            )
            if identity_case is None:
                raise bad_request(
                    "Create the customer's identity verification case and attach its "
                    "documents before submitting an exception."
                )
            if identity_case.id != request.verification_case_id:
                raise bad_request(
                    "Open the customer's latest Identity verification case before "
                    "submitting this exception. Address or historical cases cannot "
                    "be escalated through this operation."
                )
            if identity_case.status != VerificationStatus.PENDING:
                raise bad_request(
                    "The latest identity verification case must be PENDING before "
                    "it can be sent to a Reviewer."
                )
            if identity_case.assigned_to is not None:
                raise bad_request(
                    "This identity case is already assigned. It cannot be reassigned "
                    "through the onboarding exception operation."
                )
            await require_case_documents_approved(
                self.db,
                tenant_id=self.tenant_id,
                customer_id=customer_id,
                verification_case_id=identity_case.id,
                require_pending=True,
            )

            reviewer = await self._select_least_loaded_reviewer()
            compliance_metadata = _COMPLIANCE_EXCEPTION_TYPES.get(
                request.exception_type
            )
            compliance_officers: Sequence[User] = ()
            existing_compliance_case_id: UUID | None = None
            if compliance_metadata is not None:
                compliance_officers = await self._active_compliance_officers()
                if not compliance_officers:
                    raise bad_request(
                        "No active Compliance Officer is available in this tenant. "
                        "The exception was not submitted and the customer remains "
                        "unverified."
                    )
                existing_compliance_case_id = await self.db.scalar(
                    select(ComplianceCase.id)
                    .where(
                        ComplianceCase.tenant_id == self.tenant_id,
                        ComplianceCase.customer_id == customer_id,
                        ComplianceCase.status.in_(_ACTIVE_CASE_STATUSES),
                    )
                    .limit(1)
                )
                if existing_compliance_case_id is not None:
                    raise bad_request(
                        "This customer already has an active Compliance case. "
                        "Resolve or update that case before creating another one."
                    )

            now = utc_now()
            previous_assignee = identity_case.assigned_to
            identity_case.assigned_to = reviewer.id
            identity_case.assigned_at = now
            identity_case.assigned_by = actor_id
            self.db.add(
                VerificationCaseAssignmentHistory(
                    tenant_id=self.tenant_id,
                    verification_case_id=identity_case.id,
                    assigned_to=reviewer.id,
                    previous_reviewer=previous_assignee,
                    assigned_by=actor_id,
                    assigned_at=now,
                )
            )
            await self.audit.log_event(
                event_type=AuditEventType.VERIFICATION_CASE_ASSIGNED,
                user_id=actor_id,
                email=actor_email,
                ip_address=ip_address,
                user_agent=user_agent,
                resource_type="verification_case",
                resource_id=identity_case.id,
            )
            await self.notifications.create_notification(
                user_id=reviewer.id,
                title="Onboarding exception requires identity review",
                message=(
                    f"Customer {customer_id} has an onboarding exception "
                    f"({request.exception_type.value}). Reason: {reason} "
                    f"Verification case: {identity_case.id}."
                ),
                event_type=NotificationEventType.VERIFICATION_CASE_ASSIGNED,
                resource_type="verification_case",
                resource_id=identity_case.id,
                channels=(NotificationChannel.IN_APP,),
            )

            compliance_case_id: UUID | None = None
            if compliance_metadata is not None:
                compliance_case_type, priority = compliance_metadata
                compliance_description = (
                    "Customer onboarding exception escalation.\n"
                    f"Workflow execution: {execution.id}\n"
                    f"Raised by: {actor_email}\n"
                    f"Exception: {request.exception_type.value}\n"
                    f"Reason: {reason}"
                )
                compliance_case = ComplianceCase(
                    tenant_id=self.tenant_id,
                    customer_id=customer_id,
                    case_type=compliance_case_type,
                    priority=priority,
                    status=ComplianceCaseStatus.OPEN,
                    assigned_to=None,
                    description=compliance_description,
                )
                self.db.add(compliance_case)
                await self.db.flush()
                compliance_case_id = compliance_case.id
                await self.audit.log_event(
                    event_type=AuditEventType.COMPLIANCE_CASE_CREATED,
                    user_id=actor_id,
                    email=actor_email,
                    ip_address=ip_address,
                    user_agent=user_agent,
                    resource_type="compliance_case",
                    resource_id=compliance_case.id,
                )
                for compliance_officer in compliance_officers:
                    await self.notifications.create_notification(
                        user_id=compliance_officer.id,
                        title="Customer onboarding compliance exception",
                        message=(
                            f"Customer {customer_id} requires Compliance review "
                            f"for {request.exception_type.value} "
                            f"(case {compliance_case.id})."
                        ),
                        event_type=NotificationEventType.COMPLIANCE_CASE_CREATED,
                        resource_type="compliance_case",
                        resource_id=compliance_case.id,
                        channels=(NotificationChannel.IN_APP,),
                    )

            destination = exception_destination(request.exception_type)
            self.db.add(
                WorkflowAuditLog(
                    tenant_id=self.tenant_id,
                    workflow_execution_id=execution.id,
                    step_name="Identity Verification",
                    action="STEP_ESCALATED",
                    old_status=WorkflowStepExecutionStatus.IN_PROGRESS.value,
                    new_status=WorkflowStepExecutionStatus.IN_PROGRESS.value,
                    user_id=actor_id,
                    comments=(
                        f"{request.exception_type.value}; destination={destination}; "
                        f"verification_case_id={identity_case.id}; "
                        f"compliance_case_id={compliance_case_id or 'none'}"
                    ),
                )
            )
            context = dict(execution.context or {})
            existing_exceptions = list(context.get("branch_fast_track_exceptions", []))
            existing_exceptions.append(
                {
                    "exception_type": request.exception_type.value,
                    "destination": destination,
                    "verification_case_id": str(identity_case.id),
                    "assigned_reviewer_id": str(reviewer.id),
                    "compliance_case_id": (
                        str(compliance_case_id) if compliance_case_id else None
                    ),
                    "submitted_by": str(actor_id),
                    "submitted_at": now.isoformat(),
                }
            )
            context["branch_fast_track_exceptions"] = existing_exceptions
            execution.context = context
            await self.db.commit()

            return BranchFastTrackEscalationResponse(
                destination=destination,
                verification_case_id=identity_case.id,
                assigned_reviewer_id=reviewer.id,
                compliance_case_id=compliance_case_id,
                notified_reviewers=1,
                notified_compliance_users=len(compliance_officers),
            )
        except Exception:
            await self.db.rollback()
            raise
