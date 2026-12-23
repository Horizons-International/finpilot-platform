"""Native-async management for tenant-scoped risk-level thresholds."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.risk_score_threshold import RiskScoreThreshold
from app.schemas.risk_scoring_thresholds import (
    RiskScoreThresholdCreate,
    RiskScoreThresholdUpdate,
)
from app.services.async_audit_service import AsyncAuditService
from app.utils.enums import AuditEventType, CustomerRiskLevel
from app.utils.errors import bad_request, not_found


class AsyncRiskScoreThresholdService:
    def __init__(self, db: AsyncSession, tenant_id: UUID) -> None:
        active = db.info.get("tenant_id")
        if active is not None and active != tenant_id:
            raise ValueError("Risk-score threshold tenant does not match the session.")
        db.info["tenant_id"] = tenant_id
        self.db = db
        self.tenant_id = tenant_id
        self.audit = AsyncAuditService(db)

    async def _get_tenant_threshold(
        self, threshold_id: UUID, *, for_update: bool = False
    ) -> RiskScoreThreshold:
        statement = select(RiskScoreThreshold).where(
            RiskScoreThreshold.id == threshold_id,
            RiskScoreThreshold.tenant_id == self.tenant_id,
        )
        if for_update:
            statement = statement.with_for_update()
        threshold = await self.db.scalar(statement)
        if threshold is None:
            raise not_found("Risk score threshold")
        return threshold

    async def list_all(
        self,
    ) -> tuple[list[RiskScoreThreshold], list[RiskScoreThreshold]]:
        tenant_rows = list(
            (
                await self.db.scalars(
                    select(RiskScoreThreshold)
                    .where(RiskScoreThreshold.tenant_id == self.tenant_id)
                    .order_by(
                        RiskScoreThreshold.min_score.asc(),
                        RiskScoreThreshold.risk_level.asc(),
                    )
                )
            ).all()
        )
        global_rows = list(
            (
                await self.db.scalars(
                    select(RiskScoreThreshold)
                    .where(RiskScoreThreshold.tenant_id.is_(None))
                    .order_by(
                        RiskScoreThreshold.min_score.asc(),
                        RiskScoreThreshold.risk_level.asc(),
                    )
                )
            ).all()
        )
        return tenant_rows, global_rows

    async def _assert_no_duplicate_level(
        self,
        risk_level: CustomerRiskLevel,
        *,
        exclude_id: UUID | None = None,
    ) -> None:
        statement = select(RiskScoreThreshold.id).where(
            RiskScoreThreshold.tenant_id == self.tenant_id,
            RiskScoreThreshold.risk_level == risk_level,
            RiskScoreThreshold.is_active.is_(True),
        )
        if exclude_id is not None:
            statement = statement.where(RiskScoreThreshold.id != exclude_id)
        existing = await self.db.scalar(statement)
        if existing is not None:
            raise bad_request(
                f"A tenant threshold for '{risk_level.value}' already exists. "
                "Update or delete it instead of creating another."
            )

    async def create(
        self,
        *,
        data: RiskScoreThresholdCreate,
        user_id: UUID,
        email: str,
        ip_address: str | None,
        user_agent: str | None,
    ) -> RiskScoreThreshold:
        if data.min_score > data.max_score:
            raise bad_request("min_score cannot be greater than max_score.")
        if data.is_active:
            await self._assert_no_duplicate_level(data.risk_level)

        threshold = RiskScoreThreshold(
            tenant_id=self.tenant_id,
            risk_level=data.risk_level,
            min_score=data.min_score,
            max_score=data.max_score,
            is_active=data.is_active,
        )
        self.db.add(threshold)
        await self.db.flush()
        await self.audit.log_event(
            event_type=AuditEventType.RISK_SCORE_THRESHOLD_CREATED,
            user_id=user_id,
            email=email,
            ip_address=ip_address,
            user_agent=user_agent,
            resource_type="risk_score_threshold",
            resource_id=threshold.id,
        )
        await self.db.commit()
        await self.db.refresh(threshold)
        return threshold

    async def update(
        self,
        *,
        threshold_id: UUID,
        data: RiskScoreThresholdUpdate,
        user_id: UUID,
        email: str,
        ip_address: str | None,
        user_agent: str | None,
    ) -> RiskScoreThreshold:
        threshold = await self._get_tenant_threshold(threshold_id, for_update=True)
        update_data = data.model_dump(exclude_unset=True)
        if not update_data:
            raise bad_request("At least one field must be provided for update.")

        new_min = update_data.get("min_score", threshold.min_score)
        new_max = update_data.get("max_score", threshold.max_score)
        if new_min > new_max:
            raise bad_request("min_score cannot be greater than max_score.")

        new_level = update_data.get("risk_level", threshold.risk_level)
        new_active = update_data.get("is_active", threshold.is_active)
        if new_active and (
            new_level != threshold.risk_level or not threshold.is_active
        ):
            await self._assert_no_duplicate_level(new_level, exclude_id=threshold.id)

        for field, value in update_data.items():
            if field not in {"tenant_id", "id"}:
                setattr(threshold, field, value)
        await self.db.flush()
        await self.audit.log_event(
            event_type=AuditEventType.RISK_SCORE_THRESHOLD_UPDATED,
            user_id=user_id,
            email=email,
            ip_address=ip_address,
            user_agent=user_agent,
            resource_type="risk_score_threshold",
            resource_id=threshold.id,
        )
        await self.db.commit()
        await self.db.refresh(threshold)
        return threshold

    async def delete(
        self,
        *,
        threshold_id: UUID,
        user_id: UUID,
        email: str,
        ip_address: str | None,
        user_agent: str | None,
    ) -> None:
        threshold = await self._get_tenant_threshold(threshold_id, for_update=True)
        await self.db.delete(threshold)
        await self.audit.log_event(
            event_type=AuditEventType.RISK_SCORE_THRESHOLD_DELETED,
            user_id=user_id,
            email=email,
            ip_address=ip_address,
            user_agent=user_agent,
            resource_type="risk_score_threshold",
            resource_id=threshold.id,
        )
        await self.db.commit()
