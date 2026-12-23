"""Native-async management for tenant-scoped customer risk-scoring rules."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.risk_scoring_rule import RiskScoringRule
from app.schemas.risk_scoring import RiskScoringRuleCreate, RiskScoringRuleUpdate
from app.services.async_audit_service import AsyncAuditService
from app.services.risk_factor_catalogue import (
    get_risk_factor_definition,
    validate_risk_factor_rule,
)
from app.utils.enums import AuditEventType
from app.utils.errors import bad_request, not_found


class AsyncRiskScoringRuleService:
    def __init__(self, db: AsyncSession, tenant_id: UUID) -> None:
        active = db.info.get("tenant_id")
        if active is not None and active != tenant_id:
            raise ValueError("Risk-scoring rule tenant does not match the session.")
        db.info["tenant_id"] = tenant_id
        self.db = db
        self.tenant_id = tenant_id
        self.audit = AsyncAuditService(db)

    async def _get(self, rule_id: UUID, *, for_update: bool = False) -> RiskScoringRule:
        statement = select(RiskScoringRule).where(
            RiskScoringRule.id == rule_id,
            RiskScoringRule.tenant_id == self.tenant_id,
        )
        if for_update:
            statement = statement.with_for_update()
        rule = await self.db.scalar(statement)
        if rule is None:
            raise not_found("Risk scoring rule")
        return rule

    async def create(
        self,
        *,
        data: RiskScoringRuleCreate,
        user_id: UUID,
        email: str,
        ip_address: str | None,
        user_agent: str | None,
    ) -> RiskScoringRule:
        try:
            validate_risk_factor_rule(
                factor_key=data.factor_key,
                operator=data.operator,
                expected_value=data.expected_value,
            )
        except ValueError as exc:
            raise bad_request(str(exc)) from exc

        rule = RiskScoringRule(
            tenant_id=self.tenant_id,
            factor_key=data.factor_key,
            operator=data.operator,
            expected_value=data.expected_value,
            score_points=data.score_points,
            description=data.description,
            priority=data.priority,
            is_active=data.is_active,
        )
        self.db.add(rule)
        await self.db.flush()
        await self.audit.log_event(
            event_type=AuditEventType.RISK_SCORING_RULE_CREATED,
            user_id=user_id,
            email=email,
            ip_address=ip_address,
            user_agent=user_agent,
            resource_type="risk_scoring_rule",
            resource_id=rule.id,
        )
        await self.db.commit()
        await self.db.refresh(rule)
        return rule

    async def list_all(self) -> list[RiskScoringRule]:
        result = await self.db.scalars(
            select(RiskScoringRule)
            .where(RiskScoringRule.tenant_id == self.tenant_id)
            .order_by(RiskScoringRule.priority.asc(), RiskScoringRule.factor_key.asc())
        )
        return list(result.all())

    async def get_by_id(self, rule_id: UUID) -> RiskScoringRule:
        return await self._get(rule_id)

    async def update(
        self,
        *,
        rule_id: UUID,
        data: RiskScoringRuleUpdate,
        user_id: UUID,
        email: str,
        ip_address: str | None,
        user_agent: str | None,
    ) -> RiskScoringRule:
        rule = await self._get(rule_id, for_update=True)
        update_data = data.model_dump(exclude_unset=True)
        if not update_data:
            raise bad_request("At least one field must be provided for update.")

        current_definition = get_risk_factor_definition(rule.factor_key)
        is_legacy = (
            current_definition is None
            or not current_definition.selectable_for_new_rules
        )
        if is_legacy:
            forbidden_fields = set(update_data) - {
                "description",
                "priority",
                "is_active",
            }
            if forbidden_fields:
                raise bad_request(
                    "This is a legacy or unsupported risk rule. Its scoring "
                    "settings cannot be edited. Deactivate it and create a "
                    "replacement rule using a supported catalogue factor."
                )
            if update_data.get("is_active") is True and not rule.is_active:
                raise bad_request(
                    "A legacy or unsupported risk rule cannot be activated."
                )
        else:
            if (
                "factor_key" in update_data
                and update_data["factor_key"] != rule.factor_key
            ):
                missing = {"operator", "expected_value"} - set(update_data)
                if missing:
                    raise bad_request(
                        "Changing factor_key requires providing operator "
                        "and expected_value together."
                    )
            merged = {
                "factor_key": update_data.get("factor_key", rule.factor_key),
                "operator": update_data.get("operator", rule.operator),
                "expected_value": update_data.get(
                    "expected_value", rule.expected_value
                ),
            }
            try:
                validate_risk_factor_rule(**merged)
            except ValueError as exc:
                raise bad_request(str(exc)) from exc

        for field, value in update_data.items():
            if field not in {"tenant_id", "id"}:
                setattr(rule, field, value)
        await self.db.flush()
        await self.audit.log_event(
            event_type=AuditEventType.RISK_SCORING_RULE_UPDATED,
            user_id=user_id,
            email=email,
            ip_address=ip_address,
            user_agent=user_agent,
            resource_type="risk_scoring_rule",
            resource_id=rule.id,
        )
        await self.db.commit()
        await self.db.refresh(rule)
        return rule

    async def update_status(
        self,
        *,
        rule_id: UUID,
        is_active: bool,
        user_id: UUID,
        email: str,
        ip_address: str | None,
        user_agent: str | None,
    ) -> RiskScoringRule:
        rule = await self._get(rule_id, for_update=True)
        if rule.is_active == is_active:
            raise bad_request("Risk scoring rule is already in this status.")
        definition = get_risk_factor_definition(rule.factor_key)
        if is_active and (
            definition is None or not definition.selectable_for_new_rules
        ):
            raise bad_request(
                "A legacy or unsupported risk rule cannot be reactivated. "
                "Create a replacement rule with a supported catalogue factor."
            )
        rule.is_active = is_active
        await self.db.flush()
        await self.audit.log_event(
            event_type=AuditEventType.RISK_SCORING_RULE_STATUS_CHANGED,
            user_id=user_id,
            email=email,
            ip_address=ip_address,
            user_agent=user_agent,
            resource_type="risk_scoring_rule",
            resource_id=rule.id,
        )
        await self.db.commit()
        await self.db.refresh(rule)
        return rule

    async def delete(
        self,
        *,
        rule_id: UUID,
        user_id: UUID,
        email: str,
        ip_address: str | None,
        user_agent: str | None,
    ) -> None:
        rule = await self._get(rule_id, for_update=True)
        await self.db.delete(rule)
        await self.audit.log_event(
            event_type=AuditEventType.RISK_SCORING_RULE_DELETED,
            user_id=user_id,
            email=email,
            ip_address=ip_address,
            user_agent=user_agent,
            resource_type="risk_scoring_rule",
            resource_id=rule.id,
        )
        await self.db.commit()
