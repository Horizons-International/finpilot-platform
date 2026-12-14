from pydantic import BaseModel, Field


class BranchFastTrackCompleteRequest(BaseModel):
    """Employee attestation accompanying a fast-track onboarding decision."""

    notes: str = Field(min_length=10, max_length=2000)


class BranchFastTrackPolicyResponse(BaseModel):
    enabled: bool
    max_risk_score: int | None = None
    risk_factor_keys: list[str] = Field(default_factory=list)
