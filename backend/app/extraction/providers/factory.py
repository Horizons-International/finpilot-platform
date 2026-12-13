"""Factory for document extraction providers."""

from app.core.config import settings
from app.extraction.exceptions import ExtractionConfigurationError
from app.extraction.providers.base import ExtractionProvider
from app.extraction.providers.mock import MockExtractionProvider
from app.extraction.providers.template import TemplateExtractionProvider
from app.extraction.schemas.responses import DocumentExtractionResponse


def get_extraction_provider() -> ExtractionProvider:
    """Return the configured document extraction provider."""

    provider_name = settings.EXTRACTION_PROVIDER.lower()

    if provider_name == "mock":
        if settings.ENVIRONMENT not in {"development", "testing"}:
            raise ExtractionConfigurationError(
                "Mock extraction provider is only allowed "
                "in development and testing environments."
            )

        # Explicit synthetic response for development and performance tests.
        # This does not perform actual document data extraction.
        response = DocumentExtractionResponse(
            first_name="Performance",
            last_name="Test",
            nationality="TEST",
            document_number="MOCK-EXTRACTION-0001",
        )
        return MockExtractionProvider(response=response)

    if provider_name == "template":
        if settings.ENVIRONMENT not in {"development", "testing"}:
            raise ExtractionConfigurationError(
                "Template extraction is limited to development and testing. "
                "It only supports FinPilot's synthetic sample layouts."
            )
        return TemplateExtractionProvider()

    raise ExtractionConfigurationError(
        f"Unsupported extraction provider: {settings.EXTRACTION_PROVIDER}"
    )
