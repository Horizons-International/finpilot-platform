from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

import app.services.async_branch_fast_track_service as fast_track_module
from app.models.verification_review import VerificationReview
from app.services.async_branch_fast_track_service import (
    AsyncBranchFastTrackService,
    BranchFastTrackPolicy,
)
from app.utils.enums import (
    CustomerRiskLevel,
    CustomerStatus,
    ReviewDecision,
    UserRole,
    UserStatus,
    VerificationStatus,
    WorkflowExecutionStatus,
    WorkflowStepExecutionStatus,
)


class _Rows:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def all(self) -> list[Any]:
        return self._rows


class _FakeAsyncSession:
    def __init__(
        self,
        *,
        scalar_results: list[Any],
        row_results: list[list[Any]],
    ) -> None:
        self.info: dict[str, Any] = {}
        self._scalar_results = iter(scalar_results)
        self._row_results = iter(row_results)
        self.added: list[Any] = []
        self.committed = False
        self.rolled_back = False

    async def scalar(self, _statement: Any) -> Any:
        return next(self._scalar_results)

    async def scalars(self, _statement: Any) -> _Rows:
        return _Rows(next(self._row_results))

    def add(self, value: Any) -> None:
        self.added.append(value)

    def add_all(self, values: list[Any]) -> None:
        self.added.extend(values)

    async def commit(self):
        self.committed = True

    async def rollback(self):
        self.rolled_back = True

    async def refresh(self, _value: Any) -> None:
        return None


class _FakeAudit:
    async def log_event(self, **_kwargs: Any) -> None:
        return None


class _FakeNotifications:
    def __init__(self, *_args: Any, **_kwargs: Any) -> None:
        self.created: list[Any] = []

    async def create_notification(self, **kwargs: Any) -> None:
        self.created.append(kwargs)


@dataclass
class _CompletionFixture:
    db: _FakeAsyncSession
    tenant_id: UUID
    actor_id: UUID
    customer: SimpleNamespace
    execution: SimpleNamespace
    steps: list[SimpleNamespace]
    verification_case: SimpleNamespace


def _build_completion_fixture(*, assigned_to: UUID | None = None) -> _CompletionFixture:
    tenant_id = uuid4()
    actor_id = uuid4()
    customer_id = uuid4()
    execution_id = uuid4()
    case_id = uuid4()
    document_id = uuid4()
    now = datetime.now(timezone.utc)

    actor = SimpleNamespace(
        id=actor_id,
        tenant_id=tenant_id,
        role=UserRole.CUSTOMER_ONBOARDING_OFFICER,
        status=UserStatus.ACTIVE,
        is_platform_admin=False,
        is_deleted=False,
    )
    customer = SimpleNamespace(
        id=customer_id,
        tenant_id=tenant_id,
        status=CustomerStatus.NEW,
    )
    execution = SimpleNamespace(
        id=execution_id,
        tenant_id=tenant_id,
        started_by=actor_id,
        started_at=now - timedelta(minutes=10),
        status=WorkflowExecutionStatus.IN_PROGRESS,
        current_step_id=uuid4(),
        completed_at=None,
        due_date=None,
        context={},
        sla_status=None,
    )
    names = (
        "Create Account",
        "Customer Information",
        "Address Collection",
        "Document Upload",
        "Identity Verification",
        "Compliance Review",
        "Approved",
    )

    steps = []
    for index, name in enumerate(names, start=1):
        status = (
            WorkflowStepExecutionStatus.COMPLETED
            if index <= 4
            else (
                WorkflowStepExecutionStatus.IN_PROGRESS
                if index == 5
                else WorkflowStepExecutionStatus.PENDING
            )
        )

        assigned_role = (
            UserRole.CUSTOMER_ONBOARDING_OFFICER
            if index <= 5
            else UserRole.COMPLIANCE_OFFICER
        )

        steps.append(
            SimpleNamespace(
                id=uuid4(),
                step_name=name,
                order_number=index,
                assigned_role=assigned_role.value,
                status=status,
                completed_at=None,
                started_at=None,
                notes=None,
                result=None,
            )
        )
    execution.current_step_id = steps[4].id

    prior_step_audits = [SimpleNamespace(step_name=name) for name in names[:4]]
    verification_case = SimpleNamespace(
        id=case_id,
        status=VerificationStatus.PENDING,
        assigned_to=assigned_to,
        assigned_at=None,
        assigned_by=None,
        completed_at=None,
    )
    document = SimpleNamespace(
        id=document_id,
        verification_case_id=case_id,
    )
    fraud_analysis = SimpleNamespace(
        document_id=document_id,
        status="COMPLETED",
        risk_level="LOW",
        needs_manual_review=False,
        requested_by=actor_id,
        completed_at=now,
    )
    risk_profile = SimpleNamespace(
        id=uuid4(),
        assessed_at=now + timedelta(seconds=1),
        risk_category="CUSTOMER_ONBOARDING",
        assessment_source="BRANCH_FAST_TRACK",
        risk_level=CustomerRiskLevel.LOW,
        risk_score=12,
    )

    db = _FakeAsyncSession(
        scalar_results=[
            actor,
            customer,
            execution,
            risk_profile,
            None,  # No active Compliance case.
            uuid4(),  # Risk-score audit record exists for this officer.
        ],
        row_results=[
            steps,
            prior_step_audits,
            [verification_case],
            [document],
            [fraud_analysis],
        ],
    )
    return _CompletionFixture(
        db=db,
        tenant_id=tenant_id,
        actor_id=actor_id,
        customer=customer,
        execution=execution,
        steps=steps,
        verification_case=verification_case,
    )


@pytest.mark.anyio
async def test_eligible_customer_is_completed_by_onboarding_officer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = _build_completion_fixture()
    db = data.db
    monkeypatch.setattr(
        fast_track_module,
        "require_case_documents_approved",
        lambda *_args, **_kwargs: _noop_async(),
    )
    monkeypatch.setattr(
        fast_track_module,
        "validate_branch_fast_track_foundation",
        lambda *_args, **_kwargs: _noop_async(),
        raising=False,
    )
    monkeypatch.setattr(
        fast_track_module,
        "AsyncNotificationService",
        _FakeNotifications,
    )
    service = AsyncBranchFastTrackService(cast(AsyncSession, db), data.tenant_id)
    monkeypatch.setattr(service, "audit", _FakeAudit())
    monkeypatch.setattr(
        service,
        "get_policy",
        AsyncMock(
            return_value=BranchFastTrackPolicy(
                enabled=True,
                max_risk_score=20,
                risk_factor_keys=("country_risk",),
            )
        ),
    )

    result = await service.complete(
        customer_id=data.customer.id,
        actor_id=data.actor_id,
        actor_role=UserRole.CUSTOMER_ONBOARDING_OFFICER,
        email="officer@example.test",
        notes="All required checks passed and evidence was verified.",
    )

    approvals = [item for item in db.added if isinstance(item, VerificationReview)]
    assert len(approvals) == 1
    assert approvals[0].reviewer_id == data.actor_id
    assert approvals[0].decision == ReviewDecision.APPROVE
    assert data.verification_case.status == VerificationStatus.APPROVED
    assert data.steps[4].status == WorkflowStepExecutionStatus.COMPLETED
    assert data.steps[5].status == WorkflowStepExecutionStatus.SKIPPED
    assert data.steps[6].status == WorkflowStepExecutionStatus.COMPLETED
    assert data.customer.status == CustomerStatus.VERIFIED
    assert result.status == WorkflowExecutionStatus.COMPLETED
    assert db.committed is True


@pytest.mark.anyio
async def test_fast_track_cannot_bypass_case_already_assigned_to_reviewer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reviewer_id = uuid4()
    data = _build_completion_fixture(assigned_to=reviewer_id)
    db = data.db
    monkeypatch.setattr(
        fast_track_module,
        "require_case_documents_approved",
        lambda *_args, **_kwargs: _noop_async(),
    )
    monkeypatch.setattr(
        fast_track_module,
        "validate_branch_fast_track_foundation",
        lambda *_args, **_kwargs: _noop_async(),
        raising=False,
    )
    service = AsyncBranchFastTrackService(cast(AsyncSession, db), data.tenant_id)
    monkeypatch.setattr(service, "audit", _FakeAudit())
    monkeypatch.setattr(
        service,
        "get_policy",
        AsyncMock(
            return_value=BranchFastTrackPolicy(
                enabled=True,
                max_risk_score=20,
                risk_factor_keys=("country_risk",),
            )
        ),
    )

    with pytest.raises(HTTPException) as exc_info:
        await service.complete(
            customer_id=data.customer.id,
            actor_id=data.actor_id,
            actor_role=UserRole.CUSTOMER_ONBOARDING_OFFICER,
            email="officer@example.test",
            notes="Attempted completion despite reviewer assignment.",
        )

    assert exc_info.value.status_code == 403
    assert "assigned to another employee" in str(exc_info.value.detail)
    assert db.committed is False


async def _noop_async():
    return None
