"""Factory for OCR providers."""

from app.core.config import settings
from app.ocr.exceptions import OCRConfigurationError
from app.ocr.providers.base import OCRProvider
from app.ocr.providers.mock import MockOCRProvider


def get_ocr_provider() -> OCRProvider:
    provider_name = settings.OCR_PROVIDER.lower()
    if provider_name == "mock":
        return MockOCRProvider()

    if provider_name == "tesseract":
        from app.ocr.providers.tesseract import TesseractOCRProvider

        return TesseractOCRProvider(
            languages=settings.OCR_LANGUAGES,
            timeout_seconds=settings.OCR_TIMEOUT_SECONDS,
            render_dpi=settings.OCR_RENDER_DPI,
            max_pdf_pages=settings.OCR_MAX_PDF_PAGES,
            max_image_pixels=settings.OCR_MAX_IMAGE_PIXELS,
            min_native_text_chars=settings.OCR_PDF_NATIVE_TEXT_MIN_CHARS,
            tesseract_cmd=settings.OCR_TESSERACT_CMD,
            max_file_bytes=settings.MAX_FILE_SIZE,
        )

    raise OCRConfigurationError(f"Unsupported OCR provider: {settings.OCR_PROVIDER}")
