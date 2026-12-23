"""Response schemas for the system-owned risk factor catalogue."""

from pydantic import BaseModel, ConfigDict


class RiskFactorCatalogueEntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    factor_key: str
    label: str
    data_type: str
    description: str
    source: str
    allowed_operators: list[str]
    allowed_values: list[str]
    selectable_for_new_rules: bool
    deprecated: bool
