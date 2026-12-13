"""Settings specific to document-review testing controls."""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class DocumentReviewSettings(BaseSettings):
    """Isolated settings for controls that must never weaken production review."""

    ALLOW_SYNTHETIC_DOCUMENT_APPROVAL: bool = Field(default=False)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


document_review_settings = DocumentReviewSettings()
