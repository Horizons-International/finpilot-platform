from app.api import document_review as document_review_api
from app.schemas.document_review import DocumentReviewResponse


def test_document_review_response_defaults_synthetic_approval_to_disabled() -> None:
    default = DocumentReviewResponse.model_fields["synthetic_approval_enabled"].default
    assert default is False


def test_review_api_reports_synthetic_approval_only_when_nonproduction_opt_in_is_set(
    monkeypatch,
) -> None:
    monkeypatch.setattr(document_review_api.settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(
        document_review_api.document_review_settings,
        "ALLOW_SYNTHETIC_DOCUMENT_APPROVAL",
        True,
    )

    assert document_review_api._synthetic_approval_enabled() is True

    monkeypatch.setattr(document_review_api.settings, "ENVIRONMENT", "production")
    assert document_review_api._synthetic_approval_enabled() is False


def test_review_api_keeps_synthetic_approval_disabled_without_explicit_opt_in(
    monkeypatch,
) -> None:
    monkeypatch.setattr(document_review_api.settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(
        document_review_api.document_review_settings,
        "ALLOW_SYNTHETIC_DOCUMENT_APPROVAL",
        False,
    )

    assert document_review_api._synthetic_approval_enabled() is False
