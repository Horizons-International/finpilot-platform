"""Native-async customer onboarding orchestration over AsyncWorkflowService."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.customer import Customer
from app.models.document import CustomerDocument
from app.models.verification_case import IdentityVerificationCase
from app.models.verification_document_type import VerificationDocumentType
from app.models.workflow import Workflow, WorkflowExecution, WorkflowStep
from app.schemas.customer import CustomerResponse
from app.schemas.customer_onboarding import (
    CustomerOnboardingIntakeChannel,
    CustomerOnboardingProgressResponse,
)
from app.schemas.workflow import (
    WorkflowAdvanceRequest,
    WorkflowExecutionCreate,
    WorkflowExecutionResponse,
)
from app.services.async_verification_mode_policy import is_single_employee_mode_enabled
from app.services.async_workflow_service import AsyncWorkflowService
from app.services.customer_onboarding_workflow_roles import (
    align_standard_customer_onboarding_roles,
)
from app.utils.enums import (
    AuditEventType,
    DocumentStatus,
    UserRole,
    WorkflowExecutionStatus,
    WorkflowStatus,
)
from app.utils.errors import bad_request, not_found

CUSTOMER_ONBOARDING_WORKFLOW_NAME = "Customer Onboarding"
CUSTOMER_ONBOARDING_ENTITY_TYPE = "customer"
_ACTIVE_EXECUTION_STATUSES = {
    WorkflowExecutionStatus.IN_PROGRESS,
    WorkflowExecutionStatus.FAILED,
}

# Keep this aligned with the original customer-onboarding workflow migration.
# New tenants receive the same baseline workflow, initially in DRAFT so an
# administrator can review it before activating it through /api/v1/workflows.
_DEFAULT_WORKFLOW_STEPS: tuple[tuple[str, UserRole], ...] = (
    ("Create Account", UserRole.CUSTOMER_ONBOARDING_OFFICER),
    ("Customer Information", UserRole.CUSTOMER_ONBOARDING_OFFICER),
    ("Address Collection", UserRole.CUSTOMER_ONBOARDING_OFFICER),
    ("Document Upload", UserRole.CUSTOMER_ONBOARDING_OFFICER),
    ("Identity Verification", UserRole.CUSTOMER_ONBOARDING_OFFICER),
    ("Compliance Review", UserRole.COMPLIANCE_OFFICER),
    ("Approved", UserRole.COMPLIANCE_OFFICER),
)


class AsyncCustomerOnboardingService:
    def __init__(self, db: AsyncSession, tenant_id: UUID) -> None:
        active = db.info.get("tenant_id")
        if active is not None and active != tenant_id:
            raise ValueError("Onboarding service tenant does not match session tenant.")
        db.info["tenant_id"] = tenant_id
        self.db = db
        self.tenant_id = tenant_id
        self.workflow_service = AsyncWorkflowService(db, tenant_id)

    async def _require_customer(self, customer_id: UUID) -> Customer:
        customer = await self.db.scalar(
            select(Customer).where(
                Customer.id == customer_id,
                Customer.tenant_id == self.tenant_id,
            )
        )
        if customer is None:
            raise not_found("Customer")
        return customer

    async def _find_workflow(self) -> Workflow | None:
        return await self.db.scalar(
            select(Workflow).where(
                Workflow.tenant_id == self.tenant_id,
                Workflow.name == CUSTOMER_ONBOARDING_WORKFLOW_NAME,
            )
        )

    async def _workflow(self) -> Workflow:
        workflow = await self._find_workflow()
        if workflow is None:
            raise not_found("Customer onboarding workflow")
        if workflow.status != WorkflowStatus.ACTIVE:
            raise bad_request(
                "Customer onboarding workflow is not active. "
                "An administrator must activate it before onboarding can start."
            )
        return workflow

    async def ensure_default_workflow(
        self,
        *,
        user_id: UUID,
        email: str,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> Workflow:
        """Create the standard workflow for this tenant if it does not exist.

        The operation is idempotent. A newly created workflow is left in DRAFT
        so an administrator can review or customize its steps before activation.
        Existing active workflows are returned unchanged.
        """
        workflow = await self._find_workflow()
        created = workflow is None

        if workflow is None:
            workflow = Workflow(
                tenant_id=self.tenant_id,
                name=CUSTOMER_ONBOARDING_WORKFLOW_NAME,
                description=(
                    "Standard customer onboarding from account creation "
                    "through document collection, verification and approval."
                ),
                status=WorkflowStatus.DRAFT,
            )
            self.db.add(workflow)
            await self.db.flush()

        steps_result = await self.db.scalars(
            select(WorkflowStep)
            .where(
                WorkflowStep.tenant_id == self.tenant_id,
                WorkflowStep.workflow_id == workflow.id,
            )
            .order_by(WorkflowStep.order_number.asc())
        )
        existing_steps = list(steps_result.all())

        if not existing_steps:
            if workflow.status == WorkflowStatus.ACTIVE:
                raise bad_request(
                    "The customer onboarding workflow is active but has no steps. "
                    "Deactivate it before repairing the workflow definition."
                )
            has_executions = await self.db.scalar(
                select(WorkflowExecution.id)
                .where(
                    WorkflowExecution.tenant_id == self.tenant_id,
                    WorkflowExecution.workflow_id == workflow.id,
                )
                .limit(1)
            )
            if has_executions is not None:
                raise bad_request(
                    "The customer onboarding workflow has execution history but "
                    "no workflow steps. It must be repaired by an administrator."
                )
            self.db.add_all(
                [
                    WorkflowStep(
                        tenant_id=self.tenant_id,
                        workflow_id=workflow.id,
                        name=name,
                        order_number=index,
                        assigned_role=role.value,
                    )
                    for index, (name, role) in enumerate(
                        _DEFAULT_WORKFLOW_STEPS, start=1
                    )
                ]
            )

        if created:
            await self.workflow_service.audit.log_event(
                event_type=AuditEventType.WORKFLOW_CREATED,
                user_id=user_id,
                email=email,
                ip_address=ip_address,
                user_agent=user_agent,
                resource_type="workflow",
                resource_id=workflow.id,
            )

        try:
            await self.db.commit()
        except IntegrityError:
            # A second administrator may initialize the same tenant's workflow
            # concurrently. Roll back and return the winner's committed record.
            await self.db.rollback()
            workflow = await self._find_workflow()
            if workflow is None:
                raise
            steps_result = await self.db.scalars(
                select(WorkflowStep).where(
                    WorkflowStep.tenant_id == self.tenant_id,
                    WorkflowStep.workflow_id == workflow.id,
                )
            )
            if not list(steps_result.all()):
                raise

        return await self.workflow_service.get_workflow(workflow.id)

    async def _execution(
        self, customer_id: UUID, *, active_only: bool
    ) -> WorkflowExecution | None:
        workflow = await self._workflow()
        statement = select(WorkflowExecution).where(
            WorkflowExecution.tenant_id == self.tenant_id,
            WorkflowExecution.workflow_id == workflow.id,
            WorkflowExecution.entity_type == CUSTOMER_ONBOARDING_ENTITY_TYPE,
            WorkflowExecution.entity_id == customer_id,
        )
        if active_only:
            statement = statement.where(
                WorkflowExecution.status.in_(_ACTIVE_EXECUTION_STATUSES)
            )
        statement = statement.order_by(WorkflowExecution.created_at.desc())
        return await self.db.scalar(statement)

    async def start(
        self,
        *,
        customer_id: UUID,
        user_id: UUID,
        email: str,
        actor_role: UserRole,
        intake_channel: CustomerOnboardingIntakeChannel = (
            CustomerOnboardingIntakeChannel.STAFF_ASSISTED
        ),
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> WorkflowExecution:
        await self._require_customer(customer_id)
        workflow = await self._workflow()

        # Keep direct service callers in sync with the canonical onboarding
        # role assignments before WorkflowStepExecution snapshots are created.
        workflow = await align_standard_customer_onboarding_roles(
            self.db,
            tenant_id=self.tenant_id,
            workflow_id=workflow.id,
            user_id=user_id,
            email=email,
            ip_address=ip_address,
            user_agent=user_agent,
        )

        current = await self._execution(customer_id, active_only=True)
        if current is not None:
            if current.status == WorkflowExecutionStatus.FAILED:
                raise bad_request(
                    "Customer onboarding has failed. Retry the "
                    "existing onboarding process."
                )
            raise bad_request("Customer onboarding is already in progress.")
        return await self.workflow_service.start_execution(
            workflow.id,
            WorkflowExecutionCreate(
                entity_type=CUSTOMER_ONBOARDING_ENTITY_TYPE,
                entity_id=customer_id,
                context={
                    "customer_id": str(customer_id),
                    "workflow": CUSTOMER_ONBOARDING_WORKFLOW_NAME,
                    "intake_channel": intake_channel.value,
                },
            ),
            user_id=user_id,
            email=email,
            actor_role=actor_role,
            ip_address=ip_address,
            user_agent=user_agent,
        )

    async def get(self, *, customer_id: UUID) -> WorkflowExecution:
        await self._require_customer(customer_id)
        execution = await self._execution(customer_id, active_only=False)
        if execution is None:
            raise not_found("Customer onboarding process")
        return await self.workflow_service.get_execution(execution.id)

    async def get_progress(
        self, *, customer_id: UUID
    ) -> CustomerOnboardingProgressResponse:
        customer = await self._require_customer(customer_id)
        workflow = await self._find_workflow()
        execution: WorkflowExecution | None = None

        if workflow is not None:
            execution = await self.db.scalar(
                select(WorkflowExecution)
                .where(
                    WorkflowExecution.tenant_id == self.tenant_id,
                    WorkflowExecution.workflow_id == workflow.id,
                    WorkflowExecution.entity_type == CUSTOMER_ONBOARDING_ENTITY_TYPE,
                    WorkflowExecution.entity_id == customer_id,
                )
                .order_by(WorkflowExecution.created_at.desc())
            )
            if execution is not None:
                execution = await self.workflow_service.get_execution(execution.id)

        document_status_rows = await self.db.execute(
            select(CustomerDocument.status, func.count(CustomerDocument.id))
            .where(
                CustomerDocument.tenant_id == self.tenant_id,
                CustomerDocument.customer_id == customer_id,
                CustomerDocument.status != DocumentStatus.SUPERSEDED,
            )
            .group_by(CustomerDocument.status)
        )
        document_status_counts = {
            status.value: int(count) for status, count in document_status_rows.all()
        }

        document_category_rows = await self.db.execute(
            select(
                VerificationDocumentType.category,
                func.count(CustomerDocument.id),
            )
            .join(
                VerificationDocumentType,
                VerificationDocumentType.id == CustomerDocument.document_type_id,
            )
            .where(
                CustomerDocument.tenant_id == self.tenant_id,
                CustomerDocument.customer_id == customer_id,
                CustomerDocument.status != DocumentStatus.SUPERSEDED,
            )
            .group_by(VerificationDocumentType.category)
        )
        document_category_counts = {
            category.value: int(count)
            for category, count in document_category_rows.all()
        }

        verification_status_rows = await self.db.execute(
            select(
                IdentityVerificationCase.status,
                func.count(IdentityVerificationCase.id),
            )
            .where(
                IdentityVerificationCase.tenant_id == self.tenant_id,
                IdentityVerificationCase.customer_id == customer_id,
            )
            .group_by(IdentityVerificationCase.status)
        )
        verification_status_counts = {
            status.value: int(count) for status, count in verification_status_rows.all()
        }

        context = execution.context if execution and execution.context else {}
        raw_channel = context.get("intake_channel")

        single_employee_mode_enabled = await is_single_employee_mode_enabled(
            self.db, self.tenant_id
        )
        try:
            intake_channel = (
                CustomerOnboardingIntakeChannel(raw_channel) if raw_channel else None
            )
        except ValueError:
            # Keep old execution records readable if their context predates the
            # explicit intake-channel field or contains an unknown legacy value.
            intake_channel = None

        return CustomerOnboardingProgressResponse(
            customer=CustomerResponse.model_validate(customer),
            workflow_id=workflow.id if workflow is not None else None,
            execution=(
                WorkflowExecutionResponse.model_validate(execution)
                if execution is not None
                else None
            ),
            intake_channel=intake_channel,
            document_count=sum(document_status_counts.values()),
            document_status_counts=document_status_counts,
            document_category_counts=document_category_counts,
            verification_case_count=sum(verification_status_counts.values()),
            verification_status_counts=verification_status_counts,
            single_employee_mode_enabled=single_employee_mode_enabled,
        )

    async def _get_in_progress(self, customer_id: UUID) -> WorkflowExecution:
        await self._require_customer(customer_id)
        execution = await self._execution(customer_id, active_only=True)
        if execution is None or execution.status != WorkflowExecutionStatus.IN_PROGRESS:
            raise bad_request("There is no in-progress onboarding process to update.")
        return execution

    async def advance(
        self,
        *,
        customer_id: UUID,
        user_id: UUID,
        email: str,
        actor_role: UserRole,
        notes: str | None = None,
        result: dict | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> WorkflowExecution:
        execution = await self._get_in_progress(customer_id)
        return await self.workflow_service.advance_execution(
            execution.id,
            WorkflowAdvanceRequest(notes=notes, result=result),
            user_id=user_id,
            email=email,
            actor_role=actor_role,
            ip_address=ip_address,
            user_agent=user_agent,
        )

    async def fail(
        self,
        *,
        customer_id: UUID,
        user_id: UUID,
        email: str,
        actor_role: UserRole,
        notes: str | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> WorkflowExecution:
        execution = await self._get_in_progress(customer_id)
        return await self.workflow_service.fail_execution(
            execution.id,
            user_id=user_id,
            email=email,
            actor_role=actor_role,
            notes=notes,
            ip_address=ip_address,
            user_agent=user_agent,
        )

    async def retry(
        self,
        *,
        customer_id: UUID,
        user_id: UUID,
        email: str,
        actor_role: UserRole,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> WorkflowExecution:
        await self._require_customer(customer_id)
        execution = await self._execution(customer_id, active_only=True)
        if execution is None:
            raise not_found("Customer onboarding process")
        if execution.status != WorkflowExecutionStatus.FAILED:
            raise bad_request("Customer onboarding is not in a failed state.")
        return await self.workflow_service.retry_failed_execution(
            execution.id,
            user_id=user_id,
            email=email,
            actor_role=actor_role,
            ip_address=ip_address,
            user_agent=user_agent,
        )
