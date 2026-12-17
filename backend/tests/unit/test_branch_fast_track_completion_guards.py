from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_event import AuditEvent
from app.services.async_audit_service import AsyncAuditService
from app.services.branch_fast_track_validation import (
    get_assessment_id_for_actor,
    has_current_identity_verification_step,
    has_usable_primary_address,
)
from app.utils.enums import AuditEventType, WorkflowStepExecutionStatus


def test_primary_address_requires_exactly_one_usable_primary_address() -> None:
    complete = SimpleNamespace(
        address_line_1="12 Main Street",
        city="Khartoum",
        country="Sudan",
    )
    assert has_usable_primary_address([complete]) is True
    assert has_usable_primary_address([]) is False
    assert has_usable_primary_address([complete, complete]) is False


def test_primary_address_rejects_blank_required_fields() -> None:
    missing_city = SimpleNamespace(
        address_line_1="12 Main Street",
        city="  ",
        country="Sudan",
    )
    assert has_usable_primary_address([missing_city]) is False


def test_identity_verification_must_be_the_only_active_step_and_match_pointer() -> None:
    workflow_step_id = uuid4()
    identity_snapshot_id = uuid4()
    identity = SimpleNamespace(
        id=identity_snapshot_id,
        workflow_step_id=workflow_step_id,
        step_name="Identity Verification",
        status=WorkflowStepExecutionStatus.IN_PROGRESS,
    )
    execution = SimpleNamespace(current_step_id=workflow_step_id)

    assert has_current_identity_verification_step(execution, [identity]) is True

    wrong_pointer = SimpleNamespace(current_step_id=uuid4())
    assert has_current_identity_verification_step(wrong_pointer, [identity]) is False

    other_active = SimpleNamespace(
        id=uuid4(),
        workflow_step_id=uuid4(),
        step_name="Compliance Review",
        status=WorkflowStepExecutionStatus.IN_PROGRESS,
    )
    assert (
        has_current_identity_verification_step(execution, [identity, other_active])
        is False
    )


def test_assessment_id_is_returned_only_for_the_assessing_employee() -> None:
    actor_id = uuid4()
    details = {
        "assessment_id": "assessment-123",
        "assessed_by": str(actor_id),
    }

    assert get_assessment_id_for_actor(details, actor_id) == "assessment-123"
    assert get_assessment_id_for_actor(details, uuid4()) is None
    assert get_assessment_id_for_actor({"assessed_by": str(actor_id)}, actor_id) is None
    assert get_assessment_id_for_actor(None, actor_id) is None


@pytest.mark.anyio
async def test_audit_service_nests_correlation_metadata_without_committing() -> None:
    tenant_id = uuid4()
    actor_id = uuid4()
    profile_id = uuid4()
    assessment_id = "assessment-123"
    add_mock = Mock()
    flush_mock = AsyncMock()

    db_mock = SimpleNamespace(
        info={"tenant_id": tenant_id},
        add=add_mock,
        flush=flush_mock,
    )

    db = cast(AsyncSession, db_mock)

    await AsyncAuditService(db).log_event(
        event_type=AuditEventType.CUSTOMER_RISK_SCORE_CALCULATED,
        user_id=actor_id,
        resource_type="customer_risk_profile",
        resource_id=profile_id,
        extra_metadata={"assessment_id": assessment_id},
    )

    added_objects = [call.args[0] for call in add_mock.call_args_list]

    audit_event = next(item for item in added_objects if isinstance(item, AuditEvent))

    assert audit_event.user_id == actor_id
    assert audit_event.entity_id == profile_id
    assert audit_event.event_metadata["extra_metadata"]["assessment_id"] == (
        assessment_id
    )

    flush_mock.assert_awaited_once()
