from datetime import date, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.utils.enums import ExtractionReviewStatus


class ExtractionReviewData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    first_name: str | None = Field(default=None, max_length=100)
    middle_name: str | None = Field(default=None, max_length=100)
    last_name: str | None = Field(default=None, max_length=100)
    date_of_birth: date | None = None
    nationality: str | None = Field(default=None, max_length=100)
    document_number: str | None = Field(default=None, max_length=100)
    expiry_date: date | None = None
    address: str | None = Field(default=None, max_length=2000)


class ExtractionReviewUpdate(ExtractionReviewData):
    additional_fields: dict[str, str | bool | int | float | None] | None = Field(
        default=None,
        max_length=50,
    )

    @field_validator("additional_fields")
    @classmethod
    def validate_additional_fields(
        cls, value: dict[str, str | bool | int | float | None] | None
    ) -> dict[str, str | bool | int | float | None] | None:
        if value is None:
            return None
        for key, item in value.items():
            if not key.strip() or len(key) > 80:
                raise ValueError("Additional field names must contain 1-80 characters.")
            if isinstance(item, str) and len(item) > 2000:
                raise ValueError(
                    "Additional field values cannot exceed 2,000 characters."
                )
        return value


class ExtractionReviewReject(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


class ExtractionReviewResponse(ExtractionReviewData):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    document_id: UUID
    ocr_result_id: UUID
    provider_name: str
    extraction_status: str = Field(validation_alias="status")
    review_status: ExtractionReviewStatus
    detected_document_type: str | None = None
    additional_fields: dict[str, Any] = Field(default_factory=dict)
    validation_warnings: list[str] = Field(default_factory=list)
    reviewed_by: UUID | None
    reviewed_at: datetime | None
    rejection_reason: str | None
    created_at: datetime
    updated_at: datetime
