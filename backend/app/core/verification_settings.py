"""Configuration for opt-in verification workflow operating modes.

This small settings object deliberately lives outside the central Settings model
so the feature can be installed without replacing or editing an existing local
`core/config.py` that may contain project-specific settings.
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class VerificationModeSettings(BaseSettings):
    VERIFICATION_SINGLE_EMPLOYEE_MODE: bool = False

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


verification_settings = VerificationModeSettings()
