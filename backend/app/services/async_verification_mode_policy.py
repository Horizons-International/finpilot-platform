"""Tenant-scoped policy lookup for single-employee verification."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.verification_settings import verification_settings
from app.models.system_configuration import SystemConfiguration
from app.utils.enums import (
    SystemConfigurationCategory,
    SystemConfigurationStatus,
)

SINGLE_EMPLOYEE_MODE_KEY = "verification.single_employee_mode"


async def is_single_employee_mode_enabled(
    db: AsyncSession,
    tenant_id: UUID,
) -> bool:
    """Return whether this tenant has explicitly enabled single-employee mode.

    Missing, inactive, malformed, or false configuration is treated as disabled.
    The emergency environment switch can only disable the feature globally.
    """
    if verification_settings.VERIFICATION_SINGLE_EMPLOYEE_MODE_EMERGENCY_DISABLED:
        return False

    active_tenant_id = db.info.get("tenant_id")
    if active_tenant_id is not None and active_tenant_id != tenant_id:
        raise ValueError(
            "Verification policy tenant does not match the active session tenant."
        )
    db.info["tenant_id"] = tenant_id

    value = await db.scalar(
        select(SystemConfiguration.value).where(
            SystemConfiguration.tenant_id == tenant_id,
            SystemConfiguration.key == SINGLE_EMPLOYEE_MODE_KEY,
            SystemConfiguration.category == (SystemConfigurationCategory.VERIFICATION),
            SystemConfiguration.status == SystemConfigurationStatus.ACTIVE,
        )
    )

    return (
        isinstance(value, dict)
        and set(value) == {"enabled"}
        and value.get("enabled") is True
    )
