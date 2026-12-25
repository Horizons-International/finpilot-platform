"""Authoritative server-side checks for the standard customer onboarding flow.

These checks run inside AsyncWorkflowService.advance_execution so neither the
customer-onboarding endpoint nor the generic workflow endpoint can bypass them.
The branch fast-track endpoint intentionally uses its own stricter, atomic
validation path and does not call the ordinary step-advance operation.
"""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_event import AuditEvent
from app.models.compliance_case import ComplianceCase
from app.models.customer import Customer
from app.models.customer_address import CustomerAddress
from app.models.customer_risk_profile import CustomerRiskProfile
from app.models.document import CustomerDocument
from app.models.document_extraction import DocumentExtraction
from app.models.user import User
from app.models.verification_case import IdentityVerificationCase
from app.models.verification_document_type import VerificationDocumentType
from app.models.verification_review import VerificationReview
from app.models.workflow import Workflow, WorkflowExecution, WorkflowStepExecution
from app.utils.enums import (
    AuditEventType,
    ComplianceCaseStatus,
    CustomerRiskLevel,
    CustomerStatus,
    DocumentCategory,
    DocumentStatus,
    ExtractionReviewStatus,
    ExtractionStatus,
    ReviewDecision,
    UserRole,
    UserStatus,
    VerificationStatus,
    VerificationType,
    WorkflowStepExecutionStatus,
)
from app.utils.errors import bad_request, forbidden, not_found

CUSTOMER_ONBOARDING_WORKFLOW_NAME = "Customer Onboarding"
CUSTOMER_ONBOARDING_ENTITY_TYPE = "customer"

STANDARD_ONBOARDING_STEPS: tuple[str, ...] = (
    "Create Account",
    "Customer Information",
    "Address Collection",
    "Document Upload",
    "Identity Verification",
    "Compliance Review",
    "Approved",
)

STANDARD_ONBOARDING_STEP_ROLES: dict[str, str] = {
    "Create Account": UserRole.CUSTOMER_ONBOARDING_OFFICER.value,
    "Customer Information": UserRole.CUSTOMER_ONBOARDING_OFFICER.value,
    "Address Collection": UserRole.CUSTOMER_ONBOARDING_OFFICER.value,
    "Document Upload": UserRole.CUSTOMER_ONBOARDING_OFFICER.value,
    "Identity Verification": UserRole.CUSTOMER_ONBOARDING_OFFICER.value,
    "Compliance Review": UserRole.COMPLIANCE_OFFICER.value,
    "Approved": UserRole.COMPLIANCE_OFFICER.value,
}

_ACTIVE_COMPLIANCE_STATUSES = (
    ComplianceCaseStatus.OPEN,
    ComplianceCaseStatus.ASSIGNED,
    ComplianceCaseStatus.UNDER_REVIEW,
    ComplianceCaseStatus.ESCALATED,
)


def _value(value: Any) -> Any:
    return getattr(value, "value", value)


def validate_standard_step_role_snapshots(
    step_executions: Sequence[WorkflowStepExecution],
) -> None:
    """Reject non-terminal snapshots that do not match the canonical role map.

    Completed and skipped snapshots are intentionally not rewritten or rejected:
    their assignment is historical evidence. Pending, active, or failed steps
    must follow the current policy before they can be executed.
    """
    names = tuple(
        step.step_name
        for step in sorted(step_executions, key=lambda item: item.order_number)
    )
    if names != STANDARD_ONBOARDING_STEPS:
        raise bad_request(
            "The Customer Onboarding workflow must use the approved seven-step "
            "sequence. Customized step sequences must be reviewed by an Administrator."
        )

    terminal_statuses = {
        WorkflowStepExecutionStatus.COMPLETED,
        WorkflowStepExecutionStatus.SKIPPED,
    }
    for step in step_executions:
        if step.status in terminal_statuses:
            continue
        expected_role = STANDARD_ONBOARDING_STEP_ROLES[step.step_name]
        if step.assigned_role != expected_role:
            raise bad_request(
                f"The '{step.step_name}' step is assigned to an outdated role. "
                "Apply the customer-onboarding role-alignment migration before "
                "continuing this execution."
            )


async def _require_customer(
    db: AsyncSession, tenant_id: UUID, customer_id: UUID
) -> Customer:
    customer = await db.scalar(
        select(Customer).where(
            Customer.id == customer_id,
            Customer.tenant_id == tenant_id,
        )
    )
    if customer is None:
        raise not_found("Customer")
    if customer.status not in {
        CustomerStatus.NEW,
        CustomerStatus.PENDING_VERIFICATION,
    }:
        raise bad_request(
            "Only a new or pending-verification customer can continue onboarding."
        )
    return customer


def _require_decision_notes(notes: str | None, step_name: str) -> None:
    if notes is None or len(notes.strip()) < 10:
        raise bad_request(
            f"Record at least 10 characters of decision notes before completing "
            f"the '{step_name}' step."
        )


async def _customer_has_any_compliance_case(
    db: AsyncSession, tenant_id: UUID, customer_id: UUID
) -> bool:
    """Return True when any compliance case exists for this customer.

    We deliberately treat any case - open, under review, resolved, or closed -
    as "there is something Compliance looked at." The resolution reason on a
    closed case captures why it was closed, but the onboarding officer's
    disposition note is still the record of why the customer is approved now.
    """
    case_id = await db.scalar(
        select(ComplianceCase.id)
        .where(
            ComplianceCase.tenant_id == tenant_id,
            ComplianceCase.customer_id == customer_id,
        )
        .limit(1)
    )
    return case_id is not None


async def _customer_risk_is_low(
    db: AsyncSession, tenant_id: UUID, customer_id: UUID
) -> bool:
    """Return True when the customer's current risk assessment is LOW.

    A customer with no risk profile yet is treated as not-LOW so the decision
    note is still required on the first pass.
    """
    risk_level = await db.scalar(
        select(CustomerRiskProfile.risk_level).where(
            CustomerRiskProfile.tenant_id == tenant_id,
            CustomerRiskProfile.customer_id == customer_id,
        )
    )
    return risk_level == CustomerRiskLevel.LOW


async def _notes_required_for_compliance_decision(
    db: AsyncSession, tenant_id: UUID, customer_id: UUID
) -> bool:
    """Return True when the Compliance Review / Approved decision needs a note.

    Notes are optional only for the routine case: no compliance cases exist
    for this customer and the current risk assessment is LOW. Any compliance
    history, or any non-LOW risk level, requires a recorded decision note.
    """
    if await _customer_has_any_compliance_case(db, tenant_id, customer_id):
        return True
    return not await _customer_risk_is_low(db, tenant_id, customer_id)


async def _require_primary_address(
    db: AsyncSession, tenant_id: UUID, customer_id: UUID
) -> None:
    address = await db.scalar(
        select(CustomerAddress)
        .where(
            CustomerAddress.tenant_id == tenant_id,
            CustomerAddress.customer_id == customer_id,
            CustomerAddress.is_primary.is_(True),
        )
        .limit(1)
    )
    if (
        address is None
        or not address.address_line_1.strip()
        or not address.city.strip()
        or not address.country.strip()
    ):
        raise bad_request(
            "Add a complete customer address and mark one address as primary "
            "before advancing the Address Collection step."
        )


async def _require_approved_document_evidence(
    db: AsyncSession, tenant_id: UUID, customer_id: UUID
) -> None:
    rows = await db.execute(
        select(CustomerDocument, VerificationDocumentType.category)
        .join(
            VerificationDocumentType,
            VerificationDocumentType.id == CustomerDocument.document_type_id,
        )
        .where(
            CustomerDocument.tenant_id == tenant_id,
            CustomerDocument.customer_id == customer_id,
            CustomerDocument.status != DocumentStatus.SUPERSEDED,
        )
        .order_by(CustomerDocument.created_at.asc())
    )
    documents = list(rows.all())
    if not documents:
        raise bad_request(
            "Upload at least one identity document and one proof-of-address "
            "document before advancing."
        )

    invalid_documents = [
        document
        for document, _ in documents
        if _value(document.status)
        in {
            DocumentStatus.REJECTED.value,
            DocumentStatus.EXPIRED.value,
        }
    ]
    if invalid_documents:
        raise bad_request(
            "Rejected or expired documents cannot satisfy onboarding evidence "
            "requirements. Replace those documents and complete extraction review."
        )

    categories = {_value(category) for _, category in documents}
    required_categories = {
        DocumentCategory.IDENTITY.value,
        DocumentCategory.ADDRESS.value,
    }
    missing_categories = required_categories - categories
    if missing_categories:
        missing_label = " and ".join(sorted(missing_categories))
        raise bad_request(
            "Upload the required identity and address evidence. Missing category: "
            f"{missing_label}."
        )

    document_ids = [document.id for document, _ in documents]
    case_ids = {document.verification_case_id for document, _ in documents}
    case_result = await db.scalars(
        select(IdentityVerificationCase).where(
            IdentityVerificationCase.tenant_id == tenant_id,
            IdentityVerificationCase.customer_id == customer_id,
            IdentityVerificationCase.id.in_(case_ids),
        )
    )
    cases_by_id = {case.id: case for case in case_result.all()}
    if len(cases_by_id) != len(case_ids):
        raise bad_request(
            "Every uploaded document must be attached to a verification case "
            "belonging to this customer."
        )

    for document, category in documents:
        case = cases_by_id[document.verification_case_id]
        if _value(case.verification_type) != _value(category):
            raise bad_request(
                "Each uploaded document must be attached to a verification case "
                "of the matching identity or address type."
            )

    extraction_result = await db.scalars(
        select(DocumentExtraction)
        .where(
            DocumentExtraction.tenant_id == tenant_id,
            DocumentExtraction.document_id.in_(document_ids),
        )
        .order_by(
            DocumentExtraction.document_id.asc(),
            DocumentExtraction.created_at.desc(),
            DocumentExtraction.id.desc(),
        )
    )
    latest_extractions: dict[UUID, DocumentExtraction] = {}
    for extraction_r in extraction_result.all():
        latest_extractions.setdefault(extraction_r.document_id, extraction_r)

    not_ready = 0
    for document_id in document_ids:
        extraction = latest_extractions.get(document_id)
        if (
            extraction is None
            or extraction.status != ExtractionStatus.COMPLETED
            or extraction.review_status != ExtractionReviewStatus.APPROVED
        ):
            not_ready += 1

    if not_ready:
        raise bad_request(
            f"{not_ready} document(s) still require completed OCR/extraction and "
            "human approval. Review every latest extraction before advancing."
        )


async def _require_branch_low_risk_approval(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    identity_case_id: UUID,
    execution: WorkflowExecution,
) -> bool:
    """Return True when the case was validly approved by the branch low-risk flow.

    The branch approval endpoint sets the case to APPROVED directly (no
    VerificationReview row) and writes an audit event
    ``VERIFICATION_CASE_APPROVED_BY_BRANCH_OFFICER`` whose metadata records the
    risk level and score. We accept that audit record as evidence only when:

    * it was recorded after this onboarding execution started;
    * its metadata says ``risk_level == LOW``;
    * the approving user is an active Customer Onboarding Officer or
      Administrator in the same tenant.
    """
    if execution.started_at is None:
        return False

    branch_approved = await db.scalar(
        select(AuditEvent.id)
        .join(User, User.id == AuditEvent.user_id)
        .where(
            AuditEvent.tenant_id == tenant_id,
            AuditEvent.action
            == AuditEventType.VERIFICATION_CASE_APPROVED_BY_BRANCH_OFFICER.value,
            AuditEvent.entity_type == "verification_case",
            AuditEvent.entity_id == identity_case_id,
            AuditEvent.timestamp >= execution.started_at,
            AuditEvent.event_metadata["extra_metadata"]["risk_level"].astext
            == CustomerRiskLevel.LOW.value,
            User.tenant_id == tenant_id,
            User.role.in_(
                (
                    UserRole.CUSTOMER_ONBOARDING_OFFICER.value,
                    UserRole.ADMINISTRATOR.value,
                )
            ),
            User.status == UserStatus.ACTIVE,
            User.is_deleted.is_(False),
        )
        .limit(1)
    )
    return branch_approved is not None


async def _require_independently_approved_verification_cases(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    customer_id: UUID,
    execution: WorkflowExecution,
) -> None:
    """Require the latest identity case to be approved by an independent Reviewer
    or by a valid low-risk branch approval.

    Address evidence is validated through the approved document-extraction gate
    and the Address Collection step. The independent Reviewer decision is for
    identity verification, which is the exception hand-off controlled here. The
    branch low-risk path bypasses the Reviewer decision when the case was
    approved via the dedicated onboarding approval endpoint and recorded in the
    audit trail.
    """
    identity_case = await db.scalar(
        select(IdentityVerificationCase)
        .where(
            IdentityVerificationCase.tenant_id == tenant_id,
            IdentityVerificationCase.customer_id == customer_id,
            IdentityVerificationCase.verification_type == VerificationType.IDENTITY,
        )
        .order_by(
            IdentityVerificationCase.created_at.desc(),
            IdentityVerificationCase.id.desc(),
        )
    )
    if identity_case is None:
        raise bad_request(
            "An identity verification case must be created before this step "
            "can continue."
        )
    if identity_case.status != VerificationStatus.APPROVED:
        raise bad_request(
            "The latest identity verification case must be APPROVED by a Reviewer "
            "before the standard workflow can advance. Eligible low-risk customers "
            "should use Independent Onboarding Completion instead."
        )

    independently_approved = await db.scalar(
        select(VerificationReview.id)
        .join(User, User.id == VerificationReview.reviewer_id)
        .where(
            VerificationReview.tenant_id == tenant_id,
            VerificationReview.verification_case_id == identity_case.id,
            VerificationReview.decision == ReviewDecision.APPROVE,
            VerificationReview.reviewer_id != execution.started_by,
            VerificationReview.reviewer_id == identity_case.assigned_to,
            User.tenant_id == tenant_id,
            User.role == UserRole.REVIEWER.value,
            User.status == UserStatus.ACTIVE,
            User.is_platform_admin.is_(False),
            User.is_deleted.is_(False),
        )
        .limit(1)
    )
    if independently_approved is not None:
        return

    if await _require_branch_low_risk_approval(
        db,
        tenant_id=tenant_id,
        identity_case_id=identity_case.id,
        execution=execution,
    ):
        return

    raise bad_request(
        "The latest identity verification case needs an APPROVE decision from "
        "an active Reviewer who is not the employee who started onboarding, or "
        "a valid low-risk branch approval recorded in the audit trail."
    )


async def _require_no_open_compliance_cases(
    db: AsyncSession, tenant_id: UUID, customer_id: UUID
) -> None:
    open_case_id = await db.scalar(
        select(ComplianceCase.id)
        .where(
            ComplianceCase.tenant_id == tenant_id,
            ComplianceCase.customer_id == customer_id,
            ComplianceCase.status.in_(_ACTIVE_COMPLIANCE_STATUSES),
        )
        .limit(1)
    )
    if open_case_id is not None:
        raise bad_request(
            "This customer has an unresolved compliance case. Compliance must "
            "resolve or close it before onboarding can advance."
        )


async def validate_customer_onboarding_step_advance(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    execution: WorkflowExecution,
    current_step: WorkflowStepExecution,
    step_executions: Sequence[WorkflowStepExecution],
    actor_id: UUID,
    actor_role: UserRole,
    notes: str | None,
) -> None:
    """Validate standard onboarding data and decisions before a step completes.

    The validator is intentionally attached to the shared workflow engine. This
    prevents callers from bypassing the onboarding API by advancing the same
    execution through the generic workflow endpoint.
    """
    workflow = await db.scalar(
        select(Workflow).where(
            Workflow.id == execution.workflow_id,
            Workflow.tenant_id == tenant_id,
        )
    )
    if (
        workflow is None
        or workflow.name != CUSTOMER_ONBOARDING_WORKFLOW_NAME
        or execution.entity_type != CUSTOMER_ONBOARDING_ENTITY_TYPE
    ):
        return

    validate_standard_step_role_snapshots(step_executions)
    customer_id = execution.entity_id
    customer = await _require_customer(db, tenant_id, customer_id)
    step_name = current_step.step_name

    if step_name == "Create Account":
        # Customer existence and tenant ownership are established above.
        return

    if step_name == "Customer Information":
        required_fields = {
            "first name": customer.first_name,
            "last name": customer.last_name,
            "date of birth": customer.date_of_birth,
            "nationality": customer.nationality,
            "country of residence": customer.country_of_residence,
            "email address": customer.email,
            "phone number": customer.phone_number,
        }
        missing = [
            label
            for label, value in required_fields.items()
            if value is None or (isinstance(value, str) and not value.strip())
        ]
        if missing:
            raise bad_request(
                "Complete the customer information before advancing. Missing: "
                + ", ".join(missing)
                + "."
            )
        return

    if step_name == "Address Collection":
        await _require_primary_address(db, tenant_id, customer_id)
        return

    if step_name == "Document Upload":
        await _require_primary_address(db, tenant_id, customer_id)
        await _require_approved_document_evidence(db, tenant_id, customer_id)
        return

    if step_name == "Identity Verification":
        # Any Customer Onboarding Officer (or Administrator) in the tenant may
        # complete Identity Verification while the onboarding execution is
        # active. The previous "only the starter" guard blocked officers who
        # took over a workflow started by another user.
        if actor_role not in {
            UserRole.CUSTOMER_ONBOARDING_OFFICER,
            UserRole.ADMINISTRATOR,
        }:
            raise forbidden(
                "Identity Verification is owned by the Customer Onboarding Officer. "
                "Reviewers make exception decisions on the assigned verification case; "
                "the onboarding officer resumes the workflow after that decision."
            )
        await _require_primary_address(db, tenant_id, customer_id)
        await _require_approved_document_evidence(db, tenant_id, customer_id)
        await _require_independently_approved_verification_cases(
            db,
            tenant_id=tenant_id,
            customer_id=customer_id,
            execution=execution,
        )
        return

    if step_name == "Compliance Review":
        # Notes are optional only for the routine case: no compliance cases and
        # a LOW risk assessment. Any compliance history or non-LOW risk keeps
        # the note requirement.
        if await _notes_required_for_compliance_decision(db, tenant_id, customer_id):
            _require_decision_notes(notes, step_name)
        await _require_primary_address(db, tenant_id, customer_id)
        await _require_approved_document_evidence(db, tenant_id, customer_id)
        await _require_independently_approved_verification_cases(
            db,
            tenant_id=tenant_id,
            customer_id=customer_id,
            execution=execution,
        )
        await _require_no_open_compliance_cases(db, tenant_id, customer_id)
        return

    if step_name == "Approved":
        if await _notes_required_for_compliance_decision(db, tenant_id, customer_id):
            _require_decision_notes(notes, step_name)
        completed_steps = {
            step.step_name
            for step in step_executions
            if step.status == WorkflowStepExecutionStatus.COMPLETED
        }
        required_prior_steps = set(STANDARD_ONBOARDING_STEPS[:-1])
        missing_steps = required_prior_steps - completed_steps
        if missing_steps:
            raise bad_request(
                "Final approval requires every previous onboarding step to be "
                "completed. Missing: " + ", ".join(sorted(missing_steps)) + "."
            )
        await _require_primary_address(db, tenant_id, customer_id)
        await _require_approved_document_evidence(db, tenant_id, customer_id)
        await _require_independently_approved_verification_cases(
            db,
            tenant_id=tenant_id,
            customer_id=customer_id,
            execution=execution,
        )
        await _require_no_open_compliance_cases(db, tenant_id, customer_id)
        if customer.status not in {
            CustomerStatus.NEW,
            CustomerStatus.PENDING_VERIFICATION,
        }:
            raise bad_request(
                "Only a new or pending-verification customer can receive "
                "final approval."
            )
        return

    # The canonical workflow validator rejects unknown step names before this
    # point. This guard is retained in case a future template adds a step.
    raise bad_request(
        f"No server-side completion policy is configured for '{step_name}'."
    )


async def validate_branch_fast_track_foundation(
    db: AsyncSession,
    *,
    tenant_id: UUID,
    customer: Customer,
    customer_id: UUID,
    verification_cases: Sequence[IdentityVerificationCase],
    documents: Sequence[CustomerDocument],
) -> None:
    """Re-check the first-line intake evidence on the separate fast-track path.

    Fast-track does not call the ordinary stepper transition, so it repeats the
    essential profile, address and identity/address evidence checks here. The
    caller remains responsible for the stricter approved-extraction, document
    authenticity, risk and unresolved-compliance checks.
    """
    documents = [
        document
        for document in documents
        if _value(document.status) != DocumentStatus.SUPERSEDED.value
    ]
    required_fields = {
        "first name": customer.first_name,
        "last name": customer.last_name,
        "date of birth": customer.date_of_birth,
        "nationality": customer.nationality,
        "country of residence": customer.country_of_residence,
        "email address": customer.email,
        "phone number": customer.phone_number,
    }
    missing = [
        label
        for label, value in required_fields.items()
        if value is None or (isinstance(value, str) and not value.strip())
    ]
    if missing:
        raise bad_request(
            "Complete the customer information before branch fast-track. Missing: "
            + ", ".join(missing)
            + "."
        )

    await _require_primary_address(db, tenant_id, customer_id)

    required_types = {"IDENTITY", "ADDRESS"}
    case_types = {_value(case.verification_type) for case in verification_cases}
    if not required_types.issubset(case_types):
        raise bad_request(
            "Branch fast-track requires both identity and address verification cases."
        )

    if not documents:
        raise bad_request("Upload identity and address documents before fast-track.")
    if any(
        _value(document.status)
        in {DocumentStatus.REJECTED.value, DocumentStatus.EXPIRED.value}
        for document in documents
    ):
        raise bad_request(
            "Rejected or expired documents must be replaced before branch fast-track."
        )

    document_ids = [document.id for document in documents]
    category_result = await db.execute(
        select(CustomerDocument.id, VerificationDocumentType.category)
        .join(
            VerificationDocumentType,
            VerificationDocumentType.id == CustomerDocument.document_type_id,
        )
        .where(
            CustomerDocument.tenant_id == tenant_id,
            CustomerDocument.customer_id == customer_id,
            CustomerDocument.id.in_(document_ids),
        )
    )
    category_by_document = {
        document_id: _value(category) for document_id, category in category_result.all()
    }
    if len(category_by_document) != len(set(document_ids)):
        raise bad_request(
            "A customer document has no valid verification document type."
        )

    case_by_id = {case.id: case for case in verification_cases}
    categories: set[str] = set()
    for document in documents:
        category = category_by_document[document.id]
        categories.add(category)
        case = case_by_id.get(document.verification_case_id)
        if case is None or _value(case.verification_type) != category:
            raise bad_request(
                "Every customer document must be attached to a matching identity "
                "or address verification case."
            )
    if not required_types.issubset(categories):
        raise bad_request(
            "Branch fast-track requires at least one identity document and one "
            "proof-of-address document."
        )
