"""Small, deterministic safeguards for reviewing extracted document fields."""

from fastapi import HTTPException

IMMUTABLE_ADDITIONAL_FIELDS = frozenset(
    {"is_synthetic_sample", "uploaded_document_type"}
)


def merge_additional_fields(
    existing: dict[str, object] | None,
    updates: dict[str, str | bool | int | float | None],
) -> dict[str, object]:
    """Merge editable template values while preserving immutable metadata."""
    current = dict(existing or {})
    merged = dict(current)
    for key, value in updates.items():
        if key in IMMUTABLE_ADDITIONAL_FIELDS:
            raise HTTPException(
                status_code=400,
                detail=f"The additional field '{key}' is read-only.",
            )
        if key not in current:
            raise HTTPException(
                status_code=400,
                detail=f"Unknown additional extraction field: {key}.",
            )
        merged[key] = value
    return merged


def is_synthetic_sample(additional_fields: dict[str, object] | None) -> bool:
    """Return true only for the explicit boolean marker emitted by the parser."""
    return bool(
        additional_fields and additional_fields.get("is_synthetic_sample") is True
    )


def has_document_type_mismatch(warnings: list[str] | None) -> bool:
    """Detect parser warnings that indicate upload type and OCR type disagree."""
    return any(
        warning.casefold().startswith("document type mismatch:")
        for warning in (warnings or [])
    )


def synthetic_approval_enabled(environment: str, setting_enabled: object) -> bool:
    """Allow fictional samples only with an explicit non-production opt-in."""
    return setting_enabled is True and environment.strip().casefold() in {
        "development",
        "testing",
    }
