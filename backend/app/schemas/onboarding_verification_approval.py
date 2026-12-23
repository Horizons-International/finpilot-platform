"""Schemas for branch-officer verification approval."""

from uuid import UUID

from pydantic import BaseModel, Field

from app.utils.enums import VerificationStatus


class BranchVerificationApprovalRequest(BaseModel):
    """Optional officer notes recorded with the approval."""

    notes: str | None = Field(default=None, max_length=2000)


class BranchVerificationApprovalResponse(BaseModel):
    verification_case_id: UUID
    customer_id: UUID
    status: VerificationStatus
    risk_level: str
    risk_score: int
    approved_by_user_id: UUID
