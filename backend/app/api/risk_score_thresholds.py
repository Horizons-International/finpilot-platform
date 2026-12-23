"""Async endpoints for tenant-scoped risk-level thresholds."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.async_security import require_async_roles
from app.core.database import get_async_db
from app.core.responses import APIResponse
from app.schemas.risk_scoring_thresholds import (
    RiskScoreThresholdCreate,
    RiskScoreThresholdListResponse,
    RiskScoreThresholdResponse,
    RiskScoreThresholdUpdate,
)
from app.services.async_risk_score_threshold_service import (
    AsyncRiskScoreThresholdService,
)
from app.utils.enums import UserRole

router = APIRouter(prefix="/api/v1/risk-scoring", tags=["Risk Scoring Thresholds"])


def _service(db: AsyncSession, user: dict[str, Any]) -> AsyncRiskScoreThresholdService:
    return AsyncRiskScoreThresholdService(db, UUID(user["tenant_id"]))


def _request_metadata(request: Request) -> tuple[str | None, str | None]:
    return (
        request.client.host if request.client else None,
        request.headers.get("user-agent"),
    )


@router.get(
    "/thresholds",
    response_model=APIResponse[RiskScoreThresholdListResponse],
    summary="List risk-level thresholds for the tenant and global defaults",
)
async def list_risk_score_thresholds(
    db: AsyncSession = Depends(get_async_db),
    current_user: dict[str, Any] = Depends(
        require_async_roles(
            UserRole.ADMINISTRATOR,
            UserRole.COMPLIANCE_OFFICER,
            resource_type="risk_score_threshold",
        )
    ),
) -> APIResponse[RiskScoreThresholdListResponse]:
    tenant_rows, global_rows = await _service(db, current_user).list_all()
    return APIResponse(
        success=True,
        message="Risk score thresholds retrieved successfully.",
        data=RiskScoreThresholdListResponse(
            tenant_specific=[
                RiskScoreThresholdResponse.model_validate(row) for row in tenant_rows
            ],
            global_defaults=[
                RiskScoreThresholdResponse.model_validate(row) for row in global_rows
            ],
            using_global_defaults=len(tenant_rows) == 0,
        ),
    )


@router.post(
    "/thresholds",
    response_model=APIResponse[RiskScoreThresholdResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Create a tenant-specific risk-level threshold",
)
async def create_risk_score_threshold(
    payload: RiskScoreThresholdCreate,
    request: Request,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict[str, Any] = Depends(
        require_async_roles(
            UserRole.ADMINISTRATOR, resource_type="risk_score_threshold"
        )
    ),
) -> APIResponse[RiskScoreThresholdResponse]:
    ip_address, user_agent = _request_metadata(request)
    threshold = await _service(db, current_user).create(
        data=payload,
        user_id=UUID(current_user["sub"]),
        email=str(current_user.get("email") or ""),
        ip_address=ip_address,
        user_agent=user_agent,
    )
    return APIResponse(
        success=True,
        message="Risk score threshold created successfully.",
        data=RiskScoreThresholdResponse.model_validate(threshold),
    )


@router.put(
    "/thresholds/{threshold_id}",
    response_model=APIResponse[RiskScoreThresholdResponse],
    summary="Update a tenant-specific risk-level threshold",
)
async def update_risk_score_threshold(
    threshold_id: UUID,
    payload: RiskScoreThresholdUpdate,
    request: Request,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict[str, Any] = Depends(
        require_async_roles(
            UserRole.ADMINISTRATOR, resource_type="risk_score_threshold"
        )
    ),
) -> APIResponse[RiskScoreThresholdResponse]:
    ip_address, user_agent = _request_metadata(request)
    threshold = await _service(db, current_user).update(
        threshold_id=threshold_id,
        data=payload,
        user_id=UUID(current_user["sub"]),
        email=str(current_user.get("email") or ""),
        ip_address=ip_address,
        user_agent=user_agent,
    )
    return APIResponse(
        success=True,
        message="Risk score threshold updated successfully.",
        data=RiskScoreThresholdResponse.model_validate(threshold),
    )


@router.delete(
    "/thresholds/{threshold_id}",
    response_model=APIResponse[None],
    status_code=status.HTTP_200_OK,
    summary="Delete a tenant-specific risk-level threshold",
)
async def delete_risk_score_threshold(
    threshold_id: UUID,
    request: Request,
    db: AsyncSession = Depends(get_async_db),
    current_user: dict[str, Any] = Depends(
        require_async_roles(
            UserRole.ADMINISTRATOR, resource_type="risk_score_threshold"
        )
    ),
) -> APIResponse[None]:
    ip_address, user_agent = _request_metadata(request)
    await _service(db, current_user).delete(
        threshold_id=threshold_id,
        user_id=UUID(current_user["sub"]),
        email=str(current_user.get("email") or ""),
        ip_address=ip_address,
        user_agent=user_agent,
    )
    return APIResponse(
        success=True,
        message="Risk score threshold deleted successfully.",
        data=None,
    )
