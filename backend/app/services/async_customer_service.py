"""Async customer lifecycle service."""

from datetime import datetime, timezone
from typing import Any, NoReturn
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.compliance_case import ComplianceCase
from app.models.customer import Customer
from app.models.customer_audit_log import CustomerAuditLog
from app.models.customer_risk_assessment_history import CustomerRiskAssessmentHistory
from app.models.customer_risk_profile import CustomerRiskProfile
from app.models.customer_status_history import CustomerStatusHistory
from app.models.document import CustomerDocument
from app.models.verification_case import IdentityVerificationCase
from app.models.workflow import (
    Workflow,
    WorkflowExecution,
    WorkflowStepExecution,
)
from app.models.workflow_audit_log import WorkflowAuditLog
from app.repositories.async_customer_repository import AsyncCustomerRepository
from app.schemas.customer import (
    CustomerCreate,
    CustomerListResponse,
    CustomerResponse,
    CustomerUpdate,
)
from app.services.async_audit_service import AsyncAuditService
from app.utils.audit import serialize_audit_value
from app.utils.constants import DEFAULT_PAGE, DEFAULT_PAGE_SIZE
from app.utils.enums import (
    AuditEventType,
    ComplianceCaseStatus,
    CustomerStatus,
    WorkflowAuditAction,
    WorkflowExecutionStatus,
    WorkflowStepExecutionStatus,
)
from app.utils.errors import bad_request, not_found
from app.utils.pagination import validate_pagination

ALLOWED_STATUS_TRANSITIONS = {
    CustomerStatus.NEW: {
        CustomerStatus.PENDING_VERIFICATION,
        CustomerStatus.REJECTED,
        CustomerStatus.ARCHIVED,
    },
    CustomerStatus.PENDING_VERIFICATION: {
        CustomerStatus.VERIFIED,
        CustomerStatus.REJECTED,
        CustomerStatus.ARCHIVED,
    },
    CustomerStatus.VERIFIED: {
        CustomerStatus.SUSPENDED,
        CustomerStatus.ARCHIVED,
    },
    CustomerStatus.SUSPENDED: {
        CustomerStatus.VERIFIED,
        CustomerStatus.REJECTED,
        CustomerStatus.ARCHIVED,
    },
    CustomerStatus.REJECTED: {
        CustomerStatus.ARCHIVED,
    },
    CustomerStatus.ARCHIVED: set(),
}

_OPEN_COMPLIANCE_STATUSES = (
    ComplianceCaseStatus.OPEN,
    ComplianceCaseStatus.ASSIGNED,
    ComplianceCaseStatus.UNDER_REVIEW,
    ComplianceCaseStatus.ESCALATED,
)


class AsyncCustomerService:
    def __init__(self, db: AsyncSession, tenant_id: UUID) -> None:
        self.db = db
        self.tenant_id = tenant_id
        self.db.info["tenant_id"] = tenant_id
        self.repository = AsyncCustomerRepository(db, tenant_id)
        self.audit_service = AsyncAuditService(db)

    async def _deny_access(self, customer_id: UUID) -> NoReturn:
        await self.audit_service.log_access_denied(
            resource_type="customer",
            resource_id=customer_id,
            user_id=self.db.info.get("tenant_user_id"),
            email=self.db.info.get("tenant_user_email"),
            ip_address=self.db.info.get("tenant_ip_address"),
            user_agent=self.db.info.get("tenant_user_agent"),
        )
        raise not_found("Customer")

    async def _field_audit(
        self,
        *,
        customer_id: UUID,
        user_id: UUID,
        action: str,
        old_value: object | None,
        new_value: object | None,
        resource_type: str = "customer",
        resource_id: UUID | None = None,
    ) -> None:
        self.db.add(
            CustomerAuditLog(
                tenant_id=self.tenant_id,
                customer_id=customer_id,
                user_id=user_id,
                resource_type=resource_type,
                resource_id=resource_id or customer_id,
                action=action,
                old_value=serialize_audit_value(old_value),
                new_value=serialize_audit_value(new_value),
            )
        )
        await self.db.flush()

    async def _enqueue_webhook(self, event_type: str, data: dict[str, Any]) -> None:
        from app.webhooks.async_events import enqueue_webhook_event_async

        await enqueue_webhook_event_async(
            self.db,
            tenant_id=self.tenant_id,
            event_type=event_type,
            data=data,
        )

    async def _cancel_customer_workflows(
        self,
        customer_id: UUID,
        cancelled_by: UUID,
        *,
        reason: str,
    ) -> list[UUID]:
        """Cancel any in-progress onboarding workflow executions for a customer.

        Each active execution is transitioned to CANCELLED; its current step
        (if any) is marked SKIPPED; WorkflowAuditLog rows record the action.
        Returns the execution IDs that were cancelled.
        """
        active_executions = list(
            (
                await self.db.scalars(
                    select(WorkflowExecution)
                    .join(Workflow, Workflow.id == WorkflowExecution.workflow_id)
                    .where(
                        WorkflowExecution.tenant_id == self.tenant_id,
                        WorkflowExecution.entity_type == "customer",
                        WorkflowExecution.entity_id == customer_id,
                        WorkflowExecution.status == WorkflowExecutionStatus.IN_PROGRESS,
                        Workflow.name == "Customer Onboarding",
                        Workflow.tenant_id == self.tenant_id,
                    )
                    .with_for_update()
                )
            ).all()
        )
        if not active_executions:
            return []

        now = datetime.now(timezone.utc)
        cancelled_ids: list[UUID] = []
        for execution in active_executions:
            step = await self.db.scalar(
                select(WorkflowStepExecution)
                .where(
                    WorkflowStepExecution.tenant_id == self.tenant_id,
                    WorkflowStepExecution.workflow_execution_id == execution.id,
                    WorkflowStepExecution.status
                    == WorkflowStepExecutionStatus.IN_PROGRESS,
                )
                .with_for_update()
            )
            step_name = step.step_name if step is not None else None
            if step is not None:
                step.status = WorkflowStepExecutionStatus.SKIPPED
                step.completed_at = now
                step.notes = reason
                self.db.add(
                    WorkflowAuditLog(
                        tenant_id=self.tenant_id,
                        workflow_execution_id=execution.id,
                        step_name=step.step_name,
                        action=WorkflowAuditAction.STEP_SKIPPED.value,
                        old_status=WorkflowStepExecutionStatus.IN_PROGRESS.value,
                        new_status=WorkflowStepExecutionStatus.SKIPPED.value,
                        user_id=cancelled_by,
                        comments=reason,
                    )
                )
            execution.status = WorkflowExecutionStatus.CANCELLED
            execution.current_step_id = None
            execution.completed_at = now
            self.db.add(
                WorkflowAuditLog(
                    tenant_id=self.tenant_id,
                    workflow_execution_id=execution.id,
                    step_name=step_name,
                    action=WorkflowAuditAction.WORKFLOW_CANCELLED.value,
                    old_status=WorkflowExecutionStatus.IN_PROGRESS.value,
                    new_status=WorkflowExecutionStatus.CANCELLED.value,
                    user_id=cancelled_by,
                    comments=reason,
                )
            )
            cancelled_ids.append(execution.id)
        await self.db.flush()
        return cancelled_ids

    async def create_customer(
        self,
        customer_data: CustomerCreate,
        created_by: UUID,
        email: str | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> Customer:
        existing = await self.repository.get_by_email(str(customer_data.email))
        if existing is not None:
            raise bad_request("Email is already registered.")
        customer = Customer(
            tenant_id=self.tenant_id,
            first_name=customer_data.first_name,
            middle_name=customer_data.middle_name,
            last_name=customer_data.last_name,
            date_of_birth=customer_data.date_of_birth,
            nationality=customer_data.nationality,
            country_of_residence=customer_data.country_of_residence,
            email=str(customer_data.email),
            phone_number=customer_data.phone_number,
            status=CustomerStatus.NEW,
        )
        customer = await self.repository.create(customer)
        await self.audit_service.log_event(
            event_type=AuditEventType.CUSTOMER_CREATED,
            user_id=created_by,
            email=email,
            ip_address=ip_address,
            user_agent=user_agent,
            resource_type="customer",
            resource_id=customer.id,
        )
        await self._field_audit(
            customer_id=customer.id,
            user_id=created_by,
            action="CREATE CUSTOMER",
            old_value=None,
            new_value={
                "first_name": serialize_audit_value(customer.first_name),
                "middle_name": serialize_audit_value(customer.middle_name),
                "last_name": serialize_audit_value(customer.last_name),
                "date_of_birth": serialize_audit_value(customer.date_of_birth),
                "nationality": serialize_audit_value(customer.nationality),
                "country_of_residence": serialize_audit_value(
                    customer.country_of_residence
                ),
                "email": serialize_audit_value(customer.email),
                "phone_number": serialize_audit_value(customer.phone_number),
                "status": serialize_audit_value(customer.status),
            },
        )
        await self._enqueue_webhook(
            "customer.created",
            {"customer_id": str(customer.id), "status": customer.status.value},
        )
        await self.db.commit()
        await self.db.refresh(customer)
        return customer

    async def get_customer(self, customer_id: UUID) -> Customer:
        customer = await self.repository.get_by_id(customer_id)
        if customer is None:
            await self._deny_access(customer_id)
        return customer

    async def update_customer(
        self,
        customer_id: UUID,
        customer_data: CustomerUpdate,
        updated_by: UUID,
        *,
        email: str | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
        commit: bool = True,
    ) -> Customer:
        customer = await self.get_customer(customer_id)
        if customer.status == CustomerStatus.ARCHIVED:
            raise bad_request("Archived customers cannot be modified.")
        update_data = customer_data.model_dump(exclude_unset=True)
        if not update_data:
            raise bad_request("No customer fields were provided for update.")
        changed_fields: list[tuple[str, object | None, object | None]] = []
        for field, new_value in update_data.items():
            old_value = getattr(customer, field)
            if old_value != new_value:
                changed_fields.append((field, old_value, new_value))
        if not changed_fields:
            raise bad_request("No customer fields were changed.")
        changed_field_names = {field for field, _, _ in changed_fields}
        if "email" in changed_field_names:
            new_email = update_data["email"]
            existing = await self.repository.get_by_email(
                str(new_email) if new_email else None
            )
            if existing is not None and existing.id != customer_id:
                raise bad_request("Email is already registered.")
        for field, _, new_value in changed_fields:
            setattr(customer, field, new_value)
        customer = await self.repository.update(customer)
        for field, old_value, new_value in changed_fields:
            await self._field_audit(
                customer_id=customer.id,
                user_id=updated_by,
                action=f"UPDATE {field.replace('_', ' ').upper()}",
                old_value=old_value,
                new_value=new_value,
            )
        await self.audit_service.log_event(
            event_type=AuditEventType.CUSTOMER_UPDATED,
            user_id=updated_by,
            email=email,
            ip_address=ip_address,
            user_agent=user_agent,
            resource_type="customer",
            resource_id=customer.id,
        )
        await self._enqueue_webhook(
            "customer.updated",
            {
                "customer_id": str(customer.id),
                "status": customer.status.value,
                "changed_fields": sorted(changed_field_names),
            },
        )
        if commit:
            await self.db.commit()
        await self.db.refresh(customer)
        return customer

    async def update_status(
        self,
        customer_id: UUID,
        new_status: CustomerStatus,
        changed_by: UUID,
        email: str | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> Customer:
        customer = await self.get_customer(customer_id)
        old_status = customer.status
        if old_status == new_status:
            raise bad_request("Customer already has this status.")
        if new_status not in ALLOWED_STATUS_TRANSITIONS[old_status]:
            raise bad_request(
                f"Invalid status transition: {old_status.value} -> {new_status.value}"
            )
        customer.status = new_status
        customer = await self.repository.update(customer)
        self.db.add(
            CustomerStatusHistory(
                tenant_id=self.tenant_id,
                customer_id=customer.id,
                old_status=old_status,
                new_status=new_status,
                changed_by=changed_by,
                changed_at=datetime.now(timezone.utc),
            )
        )
        await self.audit_service.log_event(
            event_type=AuditEventType.CUSTOMER_STATUS_CHANGED,
            user_id=changed_by,
            email=email,
            ip_address=ip_address,
            user_agent=user_agent,
            resource_type="customer",
            resource_id=customer.id,
        )
        await self._field_audit(
            customer_id=customer.id,
            user_id=changed_by,
            action="UPDATE STATUS",
            old_value={"status": old_status.value},
            new_value={"status": new_status.value},
        )
        await self._enqueue_webhook(
            "customer.updated",
            {
                "customer_id": str(customer.id),
                "status": customer.status.value,
                "changed_fields": ["status"],
            },
        )
        await self.db.commit()
        await self.db.refresh(customer)
        return customer

    async def archive_customer(
        self,
        customer_id: UUID,
        archived_by: UUID,
        *,
        email: str | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
        reason: str | None = None,
    ) -> Customer:
        """Hide a customer from the default list without deleting evidence.

        Any in-progress onboarding workflow is cancelled automatically. Open
        compliance cases still block the archive. The record and every related
        row are retained for audit; only the status changes.
        """
        customer = await self.get_customer(customer_id)
        if customer.status == CustomerStatus.ARCHIVED:
            return customer

        await self._cancel_customer_workflows(
            customer_id,
            archived_by,
            reason=reason or "Customer archived",
        )

        open_compliance_case = await self.db.scalar(
            select(ComplianceCase.id)
            .where(
                ComplianceCase.tenant_id == self.tenant_id,
                ComplianceCase.customer_id == customer_id,
                ComplianceCase.status.in_(_OPEN_COMPLIANCE_STATUSES),
            )
            .limit(1)
        )
        if open_compliance_case is not None:
            raise bad_request(
                "Resolve or close the open compliance case "
                "before archiving this customer."
            )

        old_status = customer.status
        customer.status = CustomerStatus.ARCHIVED
        customer = await self.repository.update(customer)
        self.db.add(
            CustomerStatusHistory(
                tenant_id=self.tenant_id,
                customer_id=customer.id,
                old_status=old_status,
                new_status=CustomerStatus.ARCHIVED,
                changed_by=archived_by,
                changed_at=datetime.now(timezone.utc),
            )
        )
        await self.audit_service.log_event(
            event_type=AuditEventType.CUSTOMER_ARCHIVED,
            user_id=archived_by,
            email=email,
            ip_address=ip_address,
            user_agent=user_agent,
            resource_type="customer",
            resource_id=customer.id,
            extra_metadata={"reason": reason or "", "old_status": old_status.value},
        )
        await self._field_audit(
            customer_id=customer.id,
            user_id=archived_by,
            action="ARCHIVE CUSTOMER",
            old_value={"status": old_status.value},
            new_value={"status": CustomerStatus.ARCHIVED.value, "reason": reason or ""},
        )
        await self._enqueue_webhook(
            "customer.updated",
            {
                "customer_id": str(customer.id),
                "status": customer.status.value,
                "changed_fields": ["status"],
            },
        )
        await self.db.commit()
        await self.db.refresh(customer)
        return customer

    async def delete_customer(
        self,
        customer_id: UUID,
        deleted_by: UUID,
        *,
        email: str | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> None:
        """Hard-delete a customer that has no operational records.

        Any in-progress onboarding workflow is cancelled automatically and any
        cancelled/failed executions are cascade-deleted. A completed onboarding
        workflow, verification case, document, compliance case, risk profile,
        risk history, or non-creation audit row still blocks the delete — those
        require Archive instead.
        """
        customer = await self.get_customer(customer_id)
        if customer.status != CustomerStatus.NEW:
            raise bad_request(
                "Only a NEW customer with no onboarding records can be deleted. "
                "Archive this customer instead."
            )

        await self._cancel_customer_workflows(
            customer_id,
            deleted_by,
            reason="Customer deleted",
        )

        blockers: list[str] = []
        if (
            await self.db.scalar(
                select(WorkflowExecution.id)
                .where(
                    WorkflowExecution.tenant_id == self.tenant_id,
                    WorkflowExecution.entity_type == "customer",
                    WorkflowExecution.entity_id == customer_id,
                    WorkflowExecution.status == WorkflowExecutionStatus.COMPLETED,
                )
                .limit(1)
            )
            is not None
        ):
            blockers.append("completed onboarding workflow executions")
        if (
            await self.db.scalar(
                select(IdentityVerificationCase.id)
                .where(
                    IdentityVerificationCase.tenant_id == self.tenant_id,
                    IdentityVerificationCase.customer_id == customer_id,
                )
                .limit(1)
            )
            is not None
        ):
            blockers.append("verification cases")
        if (
            await self.db.scalar(
                select(CustomerDocument.id)
                .where(
                    CustomerDocument.tenant_id == self.tenant_id,
                    CustomerDocument.customer_id == customer_id,
                )
                .limit(1)
            )
            is not None
        ):
            blockers.append("uploaded documents")
        if (
            await self.db.scalar(
                select(ComplianceCase.id)
                .where(
                    ComplianceCase.tenant_id == self.tenant_id,
                    ComplianceCase.customer_id == customer_id,
                )
                .limit(1)
            )
            is not None
        ):
            blockers.append("compliance cases")
        if (
            await self.db.scalar(
                select(CustomerRiskProfile.id)
                .where(
                    CustomerRiskProfile.tenant_id == self.tenant_id,
                    CustomerRiskProfile.customer_id == customer_id,
                )
                .limit(1)
            )
            is not None
        ):
            blockers.append("risk assessments")
        if (
            await self.db.scalar(
                select(CustomerRiskAssessmentHistory.id)
                .where(
                    CustomerRiskAssessmentHistory.tenant_id == self.tenant_id,
                    CustomerRiskAssessmentHistory.customer_id == customer_id,
                )
                .limit(1)
            )
            is not None
        ):
            blockers.append("risk assessment history")
        extra_audit_rows = await self.db.scalar(
            select(func.count(CustomerAuditLog.id)).where(
                CustomerAuditLog.tenant_id == self.tenant_id,
                CustomerAuditLog.customer_id == customer_id,
                CustomerAuditLog.action != "CREATE CUSTOMER",
            )
        )
        if int(extra_audit_rows or 0) > 0:
            blockers.append("customer audit history")

        if blockers:
            raise bad_request(
                "Customer has " + ", ".join(blockers) + " and cannot be deleted. "
                "Archive it instead."
            )

        await self.audit_service.log_event(
            event_type=AuditEventType.CUSTOMER_DELETED,
            user_id=deleted_by,
            email=email,
            ip_address=ip_address,
            user_agent=user_agent,
            resource_type="customer",
            resource_id=customer_id,
            extra_metadata={
                "first_name": customer.first_name,
                "last_name": customer.last_name,
                "email": customer.email,
            },
        )

        execution_ids = list(
            (
                await self.db.scalars(
                    select(WorkflowExecution.id).where(
                        WorkflowExecution.tenant_id == self.tenant_id,
                        WorkflowExecution.entity_type == "customer",
                        WorkflowExecution.entity_id == customer_id,
                    )
                )
            ).all()
        )
        if execution_ids:
            await self.db.execute(
                delete(WorkflowAuditLog).where(
                    WorkflowAuditLog.tenant_id == self.tenant_id,
                    WorkflowAuditLog.workflow_execution_id.in_(execution_ids),
                )
            )
            await self.db.execute(
                delete(WorkflowStepExecution).where(
                    WorkflowStepExecution.tenant_id == self.tenant_id,
                    WorkflowStepExecution.workflow_execution_id.in_(execution_ids),
                )
            )
            await self.db.execute(
                delete(WorkflowExecution).where(
                    WorkflowExecution.tenant_id == self.tenant_id,
                    WorkflowExecution.id.in_(execution_ids),
                )
            )

        await self.db.execute(
            delete(CustomerAuditLog).where(
                CustomerAuditLog.tenant_id == self.tenant_id,
                CustomerAuditLog.customer_id == customer_id,
            )
        )
        await self.db.execute(
            delete(CustomerStatusHistory).where(
                CustomerStatusHistory.tenant_id == self.tenant_id,
                CustomerStatusHistory.customer_id == customer_id,
            )
        )
        await self.db.delete(customer)
        await self.db.commit()

    async def search_customers(
        self,
        customer_id: UUID | None = None,
        name: str | None = None,
        phone_number: str | None = None,
        email: str | None = None,
        status: CustomerStatus | None = None,
        include_archived: bool = False,
        page: int = DEFAULT_PAGE,
        page_size: int = DEFAULT_PAGE_SIZE,
        sort_by: str = "created_at",
        sort_order: str = "desc",
    ) -> CustomerListResponse:
        validate_pagination(page, page_size)
        try:
            customers, total = await self.repository.search(
                customer_id=customer_id,
                name=name,
                phone_number=phone_number,
                email=email,
                status=status,
                include_archived=include_archived,
                page=page,
                page_size=page_size,
                sort_by=sort_by,
                sort_order=sort_order,
            )
        except ValueError as exc:
            raise bad_request(str(exc)) from exc
        pages = (total + page_size - 1) // page_size if total > 0 else 0
        return CustomerListResponse(
            customers=[CustomerResponse.model_validate(item) for item in customers],
            total=total,
            page=page,
            page_size=page_size,
            total_pages=pages,
        )
