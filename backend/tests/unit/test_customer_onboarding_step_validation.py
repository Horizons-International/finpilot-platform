from dataclasses import dataclass
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException

from app.services.customer_onboarding_step_validation import (
    STANDARD_ONBOARDING_STEP_ROLES,
    STANDARD_ONBOARDING_STEPS,
    _require_identity_workflow_owner,
    validate_branch_fast_track_foundation,
    validate_standard_step_role_snapshots,
)
from app.utils.enums import (
    DocumentStatus,
    UserRole,
    VerificationType,
    WorkflowStepExecutionStatus,
)


@dataclass(frozen=True)
class WorkflowExecutionStub:
    started_by: UUID | None


def _steps(*, identity_role: str | None = None, completed_identity: bool = False):
    result = []
    for index, name in enumerate(STANDARD_ONBOARDING_STEPS, start=1):
        status = (
            WorkflowStepExecutionStatus.COMPLETED
            if index == 1 or (index == 5 and completed_identity)
            else (
                WorkflowStepExecutionStatus.IN_PROGRESS
                if index == 2
                else WorkflowStepExecutionStatus.PENDING
            )
        )
        result.append(
            SimpleNamespace(
                step_name=name,
                order_number=index,
                assigned_role=(
                    identity_role
                    if index == 5 and identity_role is not None
                    else STANDARD_ONBOARDING_STEP_ROLES[name]
                ),
                status=status,
            )
        )
    return result


def test_standard_onboarding_assigns_identity_verification_to_officer() -> None:
    assert (
        STANDARD_ONBOARDING_STEP_ROLES["Identity Verification"]
        == UserRole.CUSTOMER_ONBOARDING_OFFICER.value
    )
    validate_standard_step_role_snapshots(_steps())


def test_active_identity_step_rejects_old_reviewer_assignment() -> None:
    steps = _steps(identity_role=UserRole.REVIEWER.value)

    with pytest.raises(HTTPException) as exc_info:
        validate_standard_step_role_snapshots(steps)

    assert exc_info.value.status_code == 400
    assert "Identity Verification" in str(exc_info.value.detail)


def test_completed_identity_snapshot_is_preserved_as_history() -> None:
    steps = _steps(
        identity_role=UserRole.REVIEWER.value,
        completed_identity=True,
    )

    # Completed and skipped snapshots remain historical evidence.
    validate_standard_step_role_snapshots(steps)


def test_noncanonical_step_sequence_is_rejected() -> None:
    steps = _steps()
    steps[2].step_name = "Custom Address Step"

    with pytest.raises(HTTPException) as exc_info:
        validate_standard_step_role_snapshots(steps)

    assert exc_info.value.status_code == 400
    assert "seven-step sequence" in str(exc_info.value.detail)


def test_identity_step_can_only_be_resumed_by_workflow_owner() -> None:
    from uuid import uuid4

    owner_id = uuid4()
    other_officer_id = uuid4()

    execution = WorkflowExecutionStub(started_by=owner_id)

    _require_identity_workflow_owner(
        execution=execution,
        actor_id=owner_id,
    )

    with pytest.raises(HTTPException) as exc_info:
        _require_identity_workflow_owner(
            execution=execution,
            actor_id=other_officer_id,
        )

    assert exc_info.value.status_code == 403
    assert "who started this workflow" in str(exc_info.value.detail)


class _Rows:
    def __init__(self, values):
        self.values = values

    def all(self):
        return self.values


class _FoundationDb:
    def __init__(self, *, primary_address, category_rows=()):
        self.primary_address = primary_address
        self.category_rows = list(category_rows)

    async def scalar(self, _statement):
        return self.primary_address

    async def execute(self, _statement):
        return _Rows(self.category_rows)


def _foundation_records():
    identity_case_id = uuid4()
    address_case_id = uuid4()
    identity_document_id = uuid4()
    address_document_id = uuid4()
    customer = SimpleNamespace(
        first_name="Ada",
        last_name="Lovelace",
        date_of_birth="1815-12-10",
        nationality="GB",
        country_of_residence="GB",
        email="ada@example.test",
        phone_number="+441234567890",
    )
    verification_cases = [
        SimpleNamespace(
            id=identity_case_id,
            verification_type=VerificationType.IDENTITY,
        ),
        SimpleNamespace(
            id=address_case_id,
            verification_type=VerificationType.ADDRESS,
        ),
    ]
    documents = [
        SimpleNamespace(
            id=identity_document_id,
            verification_case_id=identity_case_id,
            status=DocumentStatus.UPLOADED,
        ),
        SimpleNamespace(
            id=address_document_id,
            verification_case_id=address_case_id,
            status=DocumentStatus.UPLOADED,
        ),
    ]
    category_rows = [
        (identity_document_id, "IDENTITY"),
        (address_document_id, "ADDRESS"),
    ]
    return customer, verification_cases, documents, category_rows


@pytest.mark.anyio
async def test_branch_fast_track_foundation_accepts_complete_intake():
    customer, cases, documents, category_rows = _foundation_records()
    db = _FoundationDb(
        primary_address=SimpleNamespace(
            address_line_1="12 Main Street",
            city="London",
            country="GB",
        ),
        category_rows=category_rows,
    )

    await validate_branch_fast_track_foundation(
        db,
        tenant_id=uuid4(),
        customer=customer,
        customer_id=uuid4(),
        verification_cases=cases,
        documents=documents,
    )


@pytest.mark.anyio
async def test_branch_fast_track_foundation_rejects_missing_primary_address():
    customer, cases, documents, category_rows = _foundation_records()
    db = _FoundationDb(primary_address=None, category_rows=category_rows)

    with pytest.raises(HTTPException) as exc_info:
        await validate_branch_fast_track_foundation(
            db,
            tenant_id=uuid4(),
            customer=customer,
            customer_id=uuid4(),
            verification_cases=cases,
            documents=documents,
        )

    assert exc_info.value.status_code == 400
    assert "primary" in str(exc_info.value.detail).lower()


@pytest.mark.anyio
async def test_branch_fast_track_foundation_rejects_missing_address_evidence():
    customer, cases, documents, category_rows = _foundation_records()

    db = _FoundationDb(
        primary_address=SimpleNamespace(
            address_line_1="12 Main Street",
            city="London",
            country="GB",
        ),
        category_rows=category_rows[:1],
    )

    with pytest.raises(HTTPException) as exc_info:
        await validate_branch_fast_track_foundation(
            db,
            tenant_id=uuid4(),
            customer=customer,
            customer_id=uuid4(),
            verification_cases=cases,
            documents=documents[:1],
        )

    assert exc_info.value.status_code == 400
    assert "address" in str(exc_info.value.detail).lower()
    assert "identity" in str(exc_info.value.detail).lower()
