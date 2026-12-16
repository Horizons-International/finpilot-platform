"""Policy helpers for optional single-employee verification decisions."""

from fastapi import HTTPException, status


def _role_value(actor_role: object) -> str:
    value = getattr(actor_role, "value", actor_role)
    return " ".join(str(value).strip().casefold().replace("_", " ").split())


def ensure_single_employee_manager(
    actor_role: object,
    *,
    enabled: bool,
) -> None:
    """Allow a manager to review their own assigned case only when enabled."""
    if not enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Single-employee verification is not enabled for this tenant. "
                "Assign this case to a Reviewer or ask a tenant Administrator "
                "to enable the tenant verification setting."
            ),
        )

    if _role_value(actor_role) not in {"administrator", "compliance officer"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Only Administrators and Compliance Officers can use "
                "single-employee verification mode."
            ),
        )
