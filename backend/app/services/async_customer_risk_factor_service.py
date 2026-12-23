"""Build customer risk factors from trusted, tenant-scoped database records."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.compliance_case import ComplianceCase
from app.models.customer import Customer
from app.models.verification_case import IdentityVerificationCase
from app.utils.enums import VerificationType
from app.utils.errors import not_found


class AsyncCustomerRiskFactorService:
    """Read only system-owned customer factors for a risk assessment."""

    def __init__(self, db: AsyncSession, tenant_id: UUID) -> None:
        active_tenant = db.info.get("tenant_id")
        if active_tenant is not None and active_tenant != tenant_id:
            raise ValueError("Risk-factor tenant does not match the active session.")
        db.info["tenant_id"] = tenant_id
        self.db = db
        self.tenant_id = tenant_id

    async def build_factors(self, customer_id: UUID) -> dict[str, Any]:
        customer = await self.db.scalar(
            select(Customer).where(
                Customer.id == customer_id,
                Customer.tenant_id == self.tenant_id,
            )
        )
        if customer is None:
            raise not_found("Customer")

        compliance_case_count = await self.db.scalar(
            select(func.count(ComplianceCase.id)).where(
                ComplianceCase.tenant_id == self.tenant_id,
                ComplianceCase.customer_id == customer_id,
            )
        )
        count = int(compliance_case_count or 0)

        latest_identity_status = await self.db.scalar(
            select(IdentityVerificationCase.status)
            .where(
                IdentityVerificationCase.tenant_id == self.tenant_id,
                IdentityVerificationCase.customer_id == customer_id,
                IdentityVerificationCase.verification_type == VerificationType.IDENTITY,
            )
            .order_by(
                IdentityVerificationCase.created_at.desc(),
                IdentityVerificationCase.id.desc(),
            )
            .limit(1)
        )

        age: int | None = None
        if customer.date_of_birth is not None:
            # Use a timezone-aware "today" so the age boundary is deterministic
            # across deployments regardless of the host's local timezone.
            today = datetime.now(timezone.utc).date()
            if customer.date_of_birth > today:
                raise ValueError(
                    "The customer's date of birth is in the future and cannot be used "
                    "for risk scoring."
                )
            age = today.year - customer.date_of_birth.year
            if (today.month, today.day) < (
                customer.date_of_birth.month,
                customer.date_of_birth.day,
            ):
                age -= 1

        return {
            "nationality": customer.nationality,
            "country_of_residence": customer.country_of_residence,
            "customer_age": age,
            "previous_compliance_cases": count,
            "has_previous_compliance_case": count > 0,
            "verification_status": (
                latest_identity_status.value
                if latest_identity_status is not None
                else None
            ),
        }
