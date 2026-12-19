"""Tenant-scoped, risk-gated completion for branch customer onboarding."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog
from app.models.compliance_case import ComplianceCase
from app.models.customer import Customer
from app.models.customer_risk_profile import CustomerRiskProfile
from app.models.customer_status_history import CustomerStatusHistory
from app.models.document import CustomerDocument
from app.models.document_fraud_analysis import DocumentFraudAnalysis
from app.models.risk_scoring_rule import RiskScoringRule
from app.models.system_configuration import SystemConfiguration
from app.models.user import User
from app.models.verification_case import IdentityVerificationCase
from app.models.verification_case_assignment_history import (
    VerificationCaseAssignmentHistory,
)
from app.models.verification_review import VerificationReview
from app.models.workflow import Workflow, WorkflowExecution, WorkflowStepExecution
from app.models.workflow_audit_log import WorkflowAuditLog
from app.services.async_audit_service import AsyncAuditService
from app.services.async_notification_service import AsyncNotificationService
from app.services.sla_service import SLAService
from app.services.verification_case_evidence import require_case_documents_approved
from app.utils.date_time import utc_now
from app.utils.enums import (
    AuditEventType,
    ComplianceCaseStatus,
    CustomerRiskLevel,
    CustomerStatus,
    DocumentStatus,
    NotificationChannel,
    NotificationEventType,
    ReviewDecision,
    SystemConfigurationCategory,
    SystemConfigurationStatus,
    UserRole,
    UserStatus,
    VerificationStatus,
    WorkflowAuditAction,
    WorkflowExecutionStatus,
    WorkflowStepExecutionStatus,
)
from app.utils.errors import bad_request, forbidden, not_found

CUSTOMER_ONBOARDING_WORKFLOW_NAME = "Customer Onboarding"
CUSTOMER_ONBOARDING_ENTITY_TYPE = "customer"
BRANCH_FAST_TRACK_CONFIG_KEY = "workflow.customer_onboarding"
_EXPECTED_WORKFLOW_SEQUENCE = (
    "Create Account",
    "Customer Information",
    "Address Collection",
    "Document Upload",
    "Identity Verification",
    "Compliance Review",
    "Approved",
)
_REQUIRED_COMPLETED_STEPS = _EXPECTED_WORKFLOW_SEQUENCE[:4]
_ACTIVE_COMPLIANCE_STATUSES = (
    ComplianceCaseStatus.OPEN,
    ComplianceCaseStatus.ASSIGNED,
    ComplianceCaseStatus.UNDER_REVIEW,
    ComplianceCaseStatus.ESCALATED,
)


@dataclass(frozen=True)
class BranchFastTrackPolicy:
    enabled: bool = False
    max_risk_score: int | None = None
    risk_factor_keys: tuple[str, ...] = ()


def parse_branch_fast_track_policy(
    configuration: object | None,
) -> BranchFastTrackPolicy:
    """Parse a tenant configuration without accepting truthy/coerced values."""
    if configuration is None:
        return BranchFastTrackPolicy()
    key = getattr(configuration, "key", None)
    category = getattr(configuration, "category", None)
    status = getattr(configuration, "status", None)
    value = getattr(configuration, "value", None)
    if (
        key != BRANCH_FAST_TRACK_CONFIG_KEY
        or category != SystemConfigurationCategory.WORKFLOW
        or status != SystemConfigurationStatus.ACTIVE
        or not isinstance(value, dict)
    ):
        return BranchFastTrackPolicy()
    enabled = value.get("branch_fast_track_enabled")
    max_risk_score = value.get("branch_fast_track_max_risk_score")
    if type(enabled) is not bool or enabled is not True:
        return BranchFastTrackPolicy()
    if type(max_risk_score) is not int or not 0 <= max_risk_score <= 100:
        return BranchFastTrackPolicy()
    return BranchFastTrackPolicy(enabled=True, max_risk_score=max_risk_score)


class AsyncBranchFastTrackService:
    """Complete an eligible low-risk branch onboarding in one transaction.

    The acting Customer Onboarding Officer must have started the onboarding and
    completed its first four steps. The current step must be Identity Verification.
    The service approves pending verification cases only after checking approved
    document extractions, a current LOW risk profile, and the absence of open
    compliance cases. It then skips Compliance Review with an explicit workflow
    audit record and completes the Approved step.
    """

    def __init__(self, db: AsyncSession, tenant_id: UUID) -> None:
        active_tenant_id = db.info.get("tenant_id")
        if active_tenant_id is not None and active_tenant_id != tenant_id:
            raise ValueError(
                "Branch fast-track tenant does not match the active session tenant."
            )
        db.info["tenant_id"] = tenant_id
        self.db = db
        self.tenant_id = tenant_id
        self.audit = AsyncAuditService(db)

    async def get_policy(self) -> BranchFastTrackPolicy:
        """Read the tenant setting and the active factor names used by its rules.

        Missing/invalid/inactive settings or missing risk-scoring rules mean the
        fast-track policy is unavailable. The factor list is informational; the
        risk-scoring endpoint independently verifies it before calculating.
        """
        configuration = await self.db.scalar(
            select(SystemConfiguration).where(
                SystemConfiguration.tenant_id == self.tenant_id,
                SystemConfiguration.key == BRANCH_FAST_TRACK_CONFIG_KEY,
                SystemConfiguration.category == SystemConfigurationCategory.WORKFLOW,
                SystemConfiguration.status == SystemConfigurationStatus.ACTIVE,
            )
        )
        parsed = parse_branch_fast_track_policy(configuration)
        if not parsed.enabled:
            return parsed

        factor_result = await self.db.scalars(
            select(RiskScoringRule.factor_key)
            .where(
                RiskScoringRule.tenant_id == self.tenant_id,
                RiskScoringRule.is_active.is_(True),
            )
            .distinct()
            .order_by(RiskScoringRule.factor_key.asc())
        )
        factor_keys = tuple(factor_result.all())
        if not factor_keys:
            return BranchFastTrackPolicy()
        return BranchFastTrackPolicy(
            enabled=True,
            max_risk_score=parsed.max_risk_score,
            risk_factor_keys=factor_keys,
        )

    async def complete(
        self,
        *,
        customer_id: UUID,
        actor_id: UUID,
        actor_role: UserRole,
        email: str,
        notes: str,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> WorkflowExecution:
        if actor_role != UserRole.CUSTOMER_ONBOARDING_OFFICER:
            raise forbidden(
                "Only a Customer Onboarding Officer can complete "
                "branch fast-track onboarding."
            )

        if len(notes.strip()) < 10:
            raise bad_request(
                "Fast-track decision notes must contain at least 10 characters."
            )

        policy = await self.get_policy()
        if (
            not policy.enabled
            or policy.max_risk_score is None
            or not policy.risk_factor_keys
        ):
            raise forbidden(
                "Branch fast-track onboarding is not enabled for this tenant."
            )

        actor = await self.db.scalar(
            select(User).where(
                User.id == actor_id,
                User.tenant_id == self.tenant_id,
                User.is_platform_admin.is_(False),
                User.is_deleted.is_(False),
            )
        )
        if actor is None or actor.role != UserRole.CUSTOMER_ONBOARDING_OFFICER:
            raise forbidden(
                "The authenticated account is not a branch onboarding officer."
            )
        if actor.status != UserStatus.ACTIVE:
            raise forbidden("The branch onboarding officer account is not active.")

        customer = await self.db.scalar(
            select(Customer)
            .where(
                Customer.id == customer_id,
                Customer.tenant_id == self.tenant_id,
            )
            .with_for_update()
        )
        if customer is None:
            raise not_found("Customer")
        if customer.status not in {
            CustomerStatus.NEW,
            CustomerStatus.PENDING_VERIFICATION,
        }:
            raise bad_request(
                "Only a new or pending-verification customer can be fast-tracked."
            )

        execution = await self.db.scalar(
            select(WorkflowExecution)
            .join(Workflow, Workflow.id == WorkflowExecution.workflow_id)
            .where(
                WorkflowExecution.tenant_id == self.tenant_id,
                WorkflowExecution.entity_type == CUSTOMER_ONBOARDING_ENTITY_TYPE,
                WorkflowExecution.entity_id == customer_id,
                WorkflowExecution.status == WorkflowExecutionStatus.IN_PROGRESS,
                Workflow.name == CUSTOMER_ONBOARDING_WORKFLOW_NAME,
                Workflow.tenant_id == self.tenant_id,
            )
            .with_for_update()
        )
        if execution is None:
            raise bad_request(
                "There is no active Customer Onboarding workflow for this customer."
            )
        if execution.started_by != actor_id:
            raise forbidden(
                "Only the employee who started this onboarding can fast-track it."
            )

        step_result = await self.db.scalars(
            select(WorkflowStepExecution)
            .where(
                WorkflowStepExecution.tenant_id == self.tenant_id,
                WorkflowStepExecution.workflow_execution_id == execution.id,
            )
            .order_by(WorkflowStepExecution.order_number.asc())
            .with_for_update()
        )
        steps = list(step_result.all())
        by_name = {step.step_name: step for step in steps}
        if len(by_name) != len(steps):
            raise bad_request(
                "The onboarding workflow contains duplicate step names "
                "and cannot be fast-tracked."
            )
        actual_sequence = tuple(step.step_name for step in steps)
        if actual_sequence != _EXPECTED_WORKFLOW_SEQUENCE:
            raise bad_request(
                "This workflow has been customized. Branch fast-track is only "
                "available for the approved seven-step Customer Onboarding flow."
            )
        expected_step_roles = {
            "Create Account": UserRole.CUSTOMER_ONBOARDING_OFFICER.value,
            "Customer Information": UserRole.CUSTOMER_ONBOARDING_OFFICER.value,
            "Address Collection": UserRole.CUSTOMER_ONBOARDING_OFFICER.value,
            "Document Upload": UserRole.CUSTOMER_ONBOARDING_OFFICER.value,
            "Identity Verification": UserRole.CUSTOMER_ONBOARDING_OFFICER.value,
            "Compliance Review": UserRole.COMPLIANCE_OFFICER.value,
            "Approved": UserRole.COMPLIANCE_OFFICER.value,
        }
        terminal_statuses = {
            WorkflowStepExecutionStatus.COMPLETED,
            WorkflowStepExecutionStatus.SKIPPED,
        }
        if any(
            step.status not in terminal_statuses
            and step.assigned_role != expected_step_roles[step.step_name]
            for step in steps
        ):
            raise bad_request(
                "The onboarding execution does not use the approved role "
                "assignments for branch fast-track. Apply the role-alignment "
                "migration and start a new execution if this execution is stale."
            )
        for step_name in _REQUIRED_COMPLETED_STEPS:
            step = by_name.get(step_name)
            if step is None or step.status != WorkflowStepExecutionStatus.COMPLETED:
                raise bad_request(
                    f"The '{step_name}' onboarding step must be completed first."
                )

        identity_step = by_name.get("Identity Verification")
        compliance_step = by_name.get("Compliance Review")
        approved_step = by_name.get("Approved")
        if (
            identity_step is None
            or identity_step.status != WorkflowStepExecutionStatus.IN_PROGRESS
            or compliance_step is None
            or compliance_step.status != WorkflowStepExecutionStatus.PENDING
            or approved_step is None
            or approved_step.status != WorkflowStepExecutionStatus.PENDING
        ):
            raise bad_request(
                "Fast-track completion is only available while Identity "
                "Verification is the active step."
            )

        # Prove the same officer performed the earlier operational steps.
        completed_audits_result = await self.db.scalars(
            select(WorkflowAuditLog).where(
                WorkflowAuditLog.tenant_id == self.tenant_id,
                WorkflowAuditLog.workflow_execution_id == execution.id,
                WorkflowAuditLog.action == WorkflowAuditAction.STEP_COMPLETED.value,
                WorkflowAuditLog.user_id == actor_id,
            )
        )
        completed_by_actor = {item.step_name for item in completed_audits_result.all()}
        missing_actor_steps = set(_REQUIRED_COMPLETED_STEPS) - completed_by_actor
        if missing_actor_steps:
            raise forbidden(
                "Fast-track requires the same employee to complete "
                "every prior onboarding step."
            )

        risk_profile = await self.db.scalar(
            select(CustomerRiskProfile).where(
                CustomerRiskProfile.tenant_id == self.tenant_id,
                CustomerRiskProfile.customer_id == customer_id,
            )
        )
        if risk_profile is None:
            raise bad_request(
                "A current customer risk assessment is required before "
                "fast-track completion."
            )
        if (
            risk_profile.assessed_at < execution.started_at
            or risk_profile.risk_category != "CUSTOMER_ONBOARDING"
            or risk_profile.assessment_source != "BRANCH_FAST_TRACK"
        ):
            raise bad_request(
                "A branch fast-track risk assessment must be completed during "
                "the current onboarding workflow."
            )
        if (
            risk_profile.risk_level != CustomerRiskLevel.LOW
            or risk_profile.risk_score > policy.max_risk_score
        ):
            raise bad_request(
                "This customer does not meet the tenant's low-risk "
                "fast-track threshold. Route the application to Compliance."
            )

        open_compliance_case = await self.db.scalar(
            select(ComplianceCase.id)
            .where(
                ComplianceCase.tenant_id == self.tenant_id,
                ComplianceCase.customer_id == customer_id,
                ComplianceCase.status.in_(_ACTIVE_COMPLIANCE_STATUSES),
            )
            .limit(1)
        )
        if open_compliance_case is not None:
            raise bad_request(
                "This customer has an unresolved compliance case and must "
                "be reviewed by Compliance."
            )

        cases_result = await self.db.scalars(
            select(IdentityVerificationCase)
            .where(
                IdentityVerificationCase.tenant_id == self.tenant_id,
                IdentityVerificationCase.customer_id == customer_id,
            )
            .order_by(IdentityVerificationCase.created_at.asc())
            .with_for_update()
        )
        verification_cases = list(cases_result.all())
        if not verification_cases:
            raise bad_request(
                "At least one verification case is required before "
                "fast-track completion."
            )

        verification_case_ids = {case.id for case in verification_cases}

        # Validate every case before writing anything. A failing later case must
        # not leave earlier cases partially assigned or approved in this session.
        for case in verification_cases:
            if case.status == VerificationStatus.PENDING and case.assigned_to not in {
                None,
                actor_id,
            }:
                raise forbidden(
                    "A verification case assigned to another employee cannot "
                    "be fast-tracked by this account."
                )
            if case.status not in {
                VerificationStatus.PENDING,
                VerificationStatus.APPROVED,
            }:
                raise bad_request(
                    "Every verification case must be pending or already approved. "
                    "Incomplete or rejected cases require Compliance review."
                )
            await require_case_documents_approved(
                self.db,
                tenant_id=self.tenant_id,
                customer_id=customer_id,
                verification_case_id=case.id,
                require_pending=case.status == VerificationStatus.PENDING,
            )

        document_result = await self.db.scalars(
            select(CustomerDocument).where(
                CustomerDocument.tenant_id == self.tenant_id,
                CustomerDocument.customer_id == customer_id,
                CustomerDocument.status != DocumentStatus.SUPERSEDED,
            )
        )
        documents = list(document_result.all())
        if not documents:
            raise bad_request("The customer has no documents to screen.")
        unattached_documents = [
            document
            for document in documents
            if document.verification_case_id not in verification_case_ids
        ]
        if unattached_documents:
            raise bad_request(
                "Every customer document must be attached to a verification case "
                "before branch fast-track can be completed."
            )
        document_ids = [document.id for document in documents]
        fraud_result = await self.db.scalars(
            select(DocumentFraudAnalysis)
            .where(
                DocumentFraudAnalysis.tenant_id == self.tenant_id,
                DocumentFraudAnalysis.document_id.in_(document_ids),
            )
            .order_by(
                DocumentFraudAnalysis.document_id.asc(),
                DocumentFraudAnalysis.created_at.desc(),
                DocumentFraudAnalysis.id.desc(),
            )
        )
        latest_fraud_by_document: dict[UUID, DocumentFraudAnalysis] = {}
        for fraud_analysis in fraud_result.all():
            latest_fraud_by_document.setdefault(
                fraud_analysis.document_id, fraud_analysis
            )
        latest_screening_times = []
        for document in documents:
            analysis = latest_fraud_by_document.get(document.id)
            if analysis is None:
                raise bad_request(
                    "Run document authenticity checks for every uploaded document "
                    "before using branch fast-track."
                )
            if (
                analysis.status != "COMPLETED"
                or analysis.risk_level != "LOW"
                or analysis.needs_manual_review
                or analysis.requested_by != actor_id
            ):
                raise bad_request(
                    "Every document must have a completed, low-risk authenticity "
                    "analysis run by the current branch officer. Flagged or "
                    "incomplete results require Compliance review."
                )
            if analysis.completed_at is None:
                raise bad_request(
                    "A document authenticity analysis is missing its completion time."
                )
            latest_screening_times.append(analysis.completed_at)

        latest_screening_time = max(latest_screening_times)
        if risk_profile.assessed_at < latest_screening_time:
            raise bad_request(
                "Run the customer risk assessment after document authenticity "
                "checks have completed."
            )

        risk_audit_id = await self.db.scalar(
            select(AuditLog.id)
            .where(
                AuditLog.tenant_id == self.tenant_id,
                AuditLog.user_id == actor_id,
                AuditLog.event_type == AuditEventType.CUSTOMER_RISK_SCORE_CALCULATED,
                AuditLog.resource_type == "customer_risk_profile",
                AuditLog.resource_id == risk_profile.id,
            )
            .order_by(AuditLog.timestamp.desc())
            .limit(1)
        )
        if risk_audit_id is None:
            raise bad_request(
                "The branch risk assessment must be recorded under the current "
                "employee's account."
            )

        now = utc_now()
        approved_case_ids: list[str] = []
        try:
            for case in verification_cases:
                if case.status == VerificationStatus.PENDING:
                    if case.assigned_to is None:
                        case.assigned_to = actor_id
                        case.assigned_at = now
                        case.assigned_by = actor_id
                        self.db.add(
                            VerificationCaseAssignmentHistory(
                                tenant_id=self.tenant_id,
                                verification_case_id=case.id,
                                assigned_to=actor_id,
                                previous_reviewer=None,
                                assigned_by=actor_id,
                                assigned_at=now,
                            )
                        )
                        await self.audit.log_event(
                            event_type=AuditEventType.VERIFICATION_CASE_ASSIGNED,
                            user_id=actor_id,
                            email=email,
                            ip_address=ip_address,
                            user_agent=user_agent,
                            resource_type="verification_case",
                            resource_id=case.id,
                        )

                    self.db.add(
                        VerificationReview(
                            tenant_id=self.tenant_id,
                            verification_case_id=case.id,
                            reviewer_id=actor_id,
                            decision=ReviewDecision.APPROVE,
                            notes=notes.strip(),
                        )
                    )
                    case.status = VerificationStatus.APPROVED
                    case.completed_at = now
                    await self.audit.log_event(
                        event_type=AuditEventType.VERIFICATION_CASE_STATUS_CHANGED,
                        user_id=actor_id,
                        email=email,
                        ip_address=ip_address,
                        user_agent=user_agent,
                        resource_type="verification_case",
                        resource_id=case.id,
                    )
                    await AsyncNotificationService(
                        self.db, self.tenant_id
                    ).create_notification(
                        user_id=actor_id,
                        title="Verification completed",
                        message=(
                            f"Verification case {case.id} was approved through "
                            "branch fast-track onboarding."
                        ),
                        event_type=NotificationEventType.VERIFICATION_COMPLETED,
                        resource_type="verification_case",
                        resource_id=case.id,
                        channels=(NotificationChannel.IN_APP,),
                    )
                approved_case_ids.append(str(case.id))

            # Mark evidence review complete, explicitly skip Compliance Review,
            # and complete the Approved step. All three transitions are recorded.
            identity_step.status = WorkflowStepExecutionStatus.COMPLETED
            identity_step.completed_at = now
            identity_step.notes = notes.strip()
            identity_step.result = {
                "decision": "APPROVE",
                "decision_mode": "BRANCH_FAST_TRACK",
                "risk_level": risk_profile.risk_level.value,
                "risk_score": risk_profile.risk_score,
                "verification_case_ids": approved_case_ids,
            }
            compliance_step.status = WorkflowStepExecutionStatus.SKIPPED
            compliance_step.completed_at = now
            compliance_step.notes = (
                "Skipped because the tenant's branch fast-track policy "
                "was satisfied. This does not waive mandatory screening "
                "or regulatory checks."
            )
            compliance_step.result = {
                "skipped": True,
                "reason": "BRANCH_FAST_TRACK_ELIGIBILITY_CONFIRMED",
            }
            approved_step.status = WorkflowStepExecutionStatus.COMPLETED
            approved_step.started_at = approved_step.started_at or now
            approved_step.completed_at = now
            approved_step.notes = notes.strip()
            approved_step.result = {
                "approval_mode": "BRANCH_FAST_TRACK",
                "approved_by": str(actor_id),
            }

            self.db.add_all(
                [
                    WorkflowAuditLog(
                        tenant_id=self.tenant_id,
                        workflow_execution_id=execution.id,
                        step_name=identity_step.step_name,
                        action=WorkflowAuditAction.STEP_COMPLETED.value,
                        old_status=WorkflowStepExecutionStatus.IN_PROGRESS.value,
                        new_status=WorkflowStepExecutionStatus.COMPLETED.value,
                        user_id=actor_id,
                        comments=notes.strip(),
                    ),
                    WorkflowAuditLog(
                        tenant_id=self.tenant_id,
                        workflow_execution_id=execution.id,
                        step_name=compliance_step.step_name,
                        action=WorkflowAuditAction.STEP_SKIPPED.value,
                        old_status=WorkflowStepExecutionStatus.PENDING.value,
                        new_status=WorkflowStepExecutionStatus.SKIPPED.value,
                        user_id=actor_id,
                        comments=compliance_step.notes,
                    ),
                    WorkflowAuditLog(
                        tenant_id=self.tenant_id,
                        workflow_execution_id=execution.id,
                        step_name=approved_step.step_name,
                        action=WorkflowAuditAction.STEP_STARTED.value,
                        old_status=WorkflowStepExecutionStatus.PENDING.value,
                        new_status=WorkflowStepExecutionStatus.IN_PROGRESS.value,
                        user_id=actor_id,
                        comments=(
                            "Final onboarding approval started under branch fast-track."
                        ),
                    ),
                    WorkflowAuditLog(
                        tenant_id=self.tenant_id,
                        workflow_execution_id=execution.id,
                        step_name=approved_step.step_name,
                        action=WorkflowAuditAction.STEP_COMPLETED.value,
                        old_status=WorkflowStepExecutionStatus.IN_PROGRESS.value,
                        new_status=WorkflowStepExecutionStatus.COMPLETED.value,
                        user_id=actor_id,
                        comments=notes.strip(),
                    ),
                    WorkflowAuditLog(
                        tenant_id=self.tenant_id,
                        workflow_execution_id=execution.id,
                        step_name=approved_step.step_name,
                        action=WorkflowAuditAction.WORKFLOW_COMPLETED.value,
                        old_status=WorkflowExecutionStatus.IN_PROGRESS.value,
                        new_status=WorkflowExecutionStatus.COMPLETED.value,
                        user_id=actor_id,
                        comments=(
                            "Customer onboarding completed through branch fast-track."
                        ),
                    ),
                ]
            )

            old_customer_status = customer.status
            if customer.status == CustomerStatus.NEW:
                customer.status = CustomerStatus.PENDING_VERIFICATION
                self.db.add(
                    CustomerStatusHistory(
                        tenant_id=self.tenant_id,
                        customer_id=customer.id,
                        old_status=CustomerStatus.NEW,
                        new_status=CustomerStatus.PENDING_VERIFICATION,
                        changed_by=actor_id,
                        changed_at=now,
                    )
                )
            customer.status = CustomerStatus.VERIFIED
            self.db.add(
                CustomerStatusHistory(
                    tenant_id=self.tenant_id,
                    customer_id=customer.id,
                    old_status=(
                        CustomerStatus.PENDING_VERIFICATION
                        if old_customer_status == CustomerStatus.NEW
                        else old_customer_status
                    ),
                    new_status=CustomerStatus.VERIFIED,
                    changed_by=actor_id,
                    changed_at=now,
                )
            )
            execution.status = WorkflowExecutionStatus.COMPLETED
            execution.current_step_id = None
            execution.completed_at = now
            execution.context = {
                **(execution.context or {}),
                "branch_fast_track": {
                    "enabled": True,
                    "risk_level": risk_profile.risk_level.value,
                    "risk_score": risk_profile.risk_score,
                    "max_allowed_risk_score": policy.max_risk_score,
                    "completed_by": str(actor_id),
                    "completed_at": now.isoformat(),
                },
            }
            execution.sla_status = SLAService.calculate_status(
                created_at=execution.started_at,
                due_date=execution.due_date,
                completed_at=now,
                now=now,
            )

            await self.audit.log_event(
                event_type=AuditEventType.CUSTOMER_STATUS_CHANGED,
                user_id=actor_id,
                email=email,
                ip_address=ip_address,
                user_agent=user_agent,
                resource_type="customer",
                resource_id=customer.id,
            )
            await self.audit.log_event(
                event_type=AuditEventType.WORKFLOW_STEP_COMPLETED,
                user_id=actor_id,
                email=email,
                ip_address=ip_address,
                user_agent=user_agent,
                resource_type="workflow_step_execution",
                resource_id=identity_step.id,
            )
            await self.audit.log_event(
                event_type=AuditEventType.WORKFLOW_STEP_COMPLETED,
                user_id=actor_id,
                email=email,
                ip_address=ip_address,
                user_agent=user_agent,
                resource_type="workflow_step_execution",
                resource_id=approved_step.id,
            )
            await self.audit.log_event(
                event_type=AuditEventType.WORKFLOW_EXECUTION_COMPLETED,
                user_id=actor_id,
                email=email,
                ip_address=ip_address,
                user_agent=user_agent,
                resource_type="workflow_execution",
                resource_id=execution.id,
            )
            await self.db.commit()
            await self.db.refresh(execution)
            return execution
        except Exception:
            await self.db.rollback()
            raise
