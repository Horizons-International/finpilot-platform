from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.risk_factor_catalogue import RiskFactorCatalogueEntryResponse


class BranchFastTrackExceptionType(StrEnum):
    """Controlled exception reasons available to the onboarding officer."""

    IDENTITY_DOCUMENT_MISMATCH = "IDENTITY_DOCUMENT_MISMATCH"
    UNCLEAR_IDENTITY_VERIFICATION = "UNCLEAR_IDENTITY_VERIFICATION"
    SUSPECTED_DOCUMENT_FRAUD = "SUSPECTED_DOCUMENT_FRAUD"
    POSSIBLE_SANCTIONS_MATCH = "POSSIBLE_SANCTIONS_MATCH"
    HIGH_RISK_CUSTOMER = "HIGH_RISK_CUSTOMER"
    UNUSUAL_SOURCE_OF_FUNDS = "UNUSUAL_SOURCE_OF_FUNDS"


class BranchFastTrackCompleteRequest(BaseModel):
    """Employee attestation accompanying an independent completion decision."""

    notes: str = Field(min_length=10, max_length=2000)


class BranchFastTrackPolicyResponse(BaseModel):
    enabled: bool
    max_risk_score: int | None = None
    risk_factor_keys: list[str] = Field(default_factory=list)
    risk_factors: list[RiskFactorCatalogueEntryResponse] = Field(default_factory=list)
    unsupported_factor_keys: list[str] = Field(default_factory=list)
    policy_version: str | None = None


class BranchFastTrackEscalationRequest(BaseModel):
    verification_case_id: UUID
    exception_type: BranchFastTrackExceptionType
    reason: str = Field(min_length=10, max_length=2000)


class BranchFastTrackEscalationResponse(BaseModel):
    destination: Literal["REVIEWER", "REVIEWER_AND_COMPLIANCE"]
    verification_case_id: UUID
    assigned_reviewer_id: UUID
    compliance_case_id: UUID | None = None
    notified_reviewers: int = 1
    notified_compliance_users: int = 0
