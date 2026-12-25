from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.customer import CustomerResponse
from app.schemas.workflow import WorkflowExecutionResponse


class CustomerOnboardingIntakeChannel(StrEnum):
    """How a customer enters the shared onboarding process."""

    STAFF_ASSISTED = "STAFF_ASSISTED"
    CUSTOMER_SELF_SERVICE = "CUSTOMER_SELF_SERVICE"


class CustomerOnboardingStartRequest(BaseModel):
    intake_channel: CustomerOnboardingIntakeChannel = (
        CustomerOnboardingIntakeChannel.STAFF_ASSISTED
    )


class CustomerOnboardingAdvanceRequest(BaseModel):
    notes: str | None = Field(
        default=None,
        max_length=2000,
    )

    result: dict[str, Any] | None = None


class CustomerOnboardingFailureRequest(BaseModel):
    notes: str | None = Field(
        default=None,
        max_length=2000,
    )


class CustomerOnboardingResponse(BaseModel):
    execution_id: UUID
    workflow_id: UUID
    customer_id: UUID
    status: str
    current_step_id: UUID | None
    step_executions: list[Any]


class CustomerOnboardingProgressResponse(BaseModel):
    """A compact, tenant-scoped view of the customer's onboarding state."""

    customer: CustomerResponse
    workflow_id: UUID | None
    execution: WorkflowExecutionResponse | None
    intake_channel: CustomerOnboardingIntakeChannel | None
    document_count: int
    document_status_counts: dict[str, int]
    document_category_counts: dict[str, int]
    verification_case_count: int
    verification_status_counts: dict[str, int]
    single_employee_mode_enabled: bool = False
