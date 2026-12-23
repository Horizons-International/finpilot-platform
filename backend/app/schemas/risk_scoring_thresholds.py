"""Schemas for tenant-scoped risk-level thresholds."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.utils.enums import CustomerRiskLevel


class RiskScoreThresholdCreate(BaseModel):
    risk_level: CustomerRiskLevel
    min_score: int = Field(ge=0)
    max_score: int = Field(ge=0)
    is_active: bool = True


class RiskScoreThresholdUpdate(BaseModel):
    risk_level: CustomerRiskLevel | None = None
    min_score: int | None = Field(default=None, ge=0)
    max_score: int | None = Field(default=None, ge=0)
    is_active: bool | None = None


class RiskScoreThresholdResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID | None
    risk_level: CustomerRiskLevel
    min_score: int
    max_score: int
    is_active: bool


class RiskScoreThresholdListResponse(BaseModel):
    tenant_specific: list[RiskScoreThresholdResponse]
    global_defaults: list[RiskScoreThresholdResponse]
    using_global_defaults: bool
