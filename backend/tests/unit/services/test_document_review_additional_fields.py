from typing import Any, cast

import pytest
from fastapi import HTTPException

from app.core.document_review_settings import DocumentReviewSettings
from app.services.document_review_helpers import (
    has_document_type_mismatch,
    is_synthetic_sample,
    merge_additional_fields,
    synthetic_approval_enabled,
)


def test_merge_preserves_source_markers_and_updates_editable_fields() -> None:
    existing = {
        "is_synthetic_sample": True,
        "uploaded_document_type": "Passport",
        "place_of_birth": "Omdurman",
    }

    result = merge_additional_fields(
        existing,
        {"place_of_birth": "Khartoum"},
    )

    assert result["place_of_birth"] == "Khartoum"
    assert result["is_synthetic_sample"] is True
    assert result["uploaded_document_type"] == "Passport"


def test_merge_rejects_editing_synthetic_marker() -> None:
    with pytest.raises(HTTPException, match="read-only"):
        merge_additional_fields(
            {"is_synthetic_sample": True},
            {"is_synthetic_sample": False},
        )


def test_merge_rejects_unknown_additional_field() -> None:
    with pytest.raises(HTTPException, match="Unknown additional"):
        merge_additional_fields({"place_of_birth": "Omdurman"}, {"other": "value"})


def test_synthetic_check_requires_explicit_boolean_true() -> None:
    assert is_synthetic_sample({"is_synthetic_sample": True}) is True
    assert is_synthetic_sample({"is_synthetic_sample": "true"}) is False
    assert is_synthetic_sample({"is_synthetic_sample": False}) is False
    assert is_synthetic_sample({}) is False


def test_document_type_mismatch_detection_is_case_insensitive() -> None:
    assert has_document_type_mismatch(["Document type mismatch: passport vs id"])
    assert has_document_type_mismatch(["DOCUMENT TYPE MISMATCH: passport vs id"])
    assert not has_document_type_mismatch(
        ["Required field could not be extracted: name"]
    )


def test_synthetic_approval_requires_explicit_setting() -> None:
    assert not synthetic_approval_enabled("development", False)
    assert not synthetic_approval_enabled("testing", False)


def test_synthetic_approval_is_allowed_only_in_nonproduction_environments() -> None:
    assert synthetic_approval_enabled("development", True)
    assert synthetic_approval_enabled("testing", True)
    assert not synthetic_approval_enabled("staging", True)
    assert not synthetic_approval_enabled("production", True)


def test_synthetic_approval_setting_must_be_boolean_true() -> None:
    assert not synthetic_approval_enabled("development", False)
    assert not synthetic_approval_enabled("development", 1)
    assert not synthetic_approval_enabled("development", "true")


def test_synthetic_approval_setting_defaults_to_disabled() -> None:
    config = cast(Any, DocumentReviewSettings)(_env_file=None)
    assert config.ALLOW_SYNTHETIC_DOCUMENT_APPROVAL is False
