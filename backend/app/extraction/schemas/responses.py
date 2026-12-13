from datetime import date
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class DocumentExtractionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    first_name: str | None = None
    middle_name: str | None = None
    last_name: str | None = None
    date_of_birth: date | None = None
    nationality: str | None = None
    document_number: str | None = None
    expiry_date: date | None = None
    address: str | None = None
    detected_document_type: str | None = None
    additional_fields: dict[str, Any] = Field(default_factory=dict)
    validation_warnings: list[str] = Field(default_factory=list)
