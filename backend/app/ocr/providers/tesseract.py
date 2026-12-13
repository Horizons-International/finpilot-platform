"""Local Tesseract OCR provider for images and scanned PDF pages."""

from __future__ import annotations

import io
import math
import re
from typing import Final

import pypdfium2 as pdfium
import pytesseract
from PIL import Image, ImageFilter, ImageOps
from pypdf import PdfReader

from app.core.config import settings
from app.ocr.exceptions import OCRConfigurationError, OCRProviderError
from app.ocr.providers.base import OCRProvider
from app.ocr.schemas.requests import OCRRequest
from app.ocr.schemas.responses import OCRResponse

_SUPPORTED_IMAGE_FORMATS: Final = {"JPEG", "PNG"}
_OUTPUT_SEPARATOR: Final = "\n\n"


class TesseractOCRProvider(OCRProvider):
    """Run the local Tesseract engine over stored image and PDF bytes."""

    def __init__(
        self,
        *,
        languages: str | None = None,
        timeout_seconds: int | None = None,
        render_dpi: int | None = None,
        max_pdf_pages: int | None = None,
        max_image_pixels: int | None = None,
        min_native_text_chars: int | None = None,
        tesseract_cmd: str | None = None,
        max_file_bytes: int | None = None,
    ) -> None:
        self.languages = (languages or settings.OCR_LANGUAGES).strip()
        self.timeout_seconds = timeout_seconds or settings.OCR_TIMEOUT_SECONDS
        self.render_dpi = render_dpi or settings.OCR_RENDER_DPI
        self.max_pdf_pages = max_pdf_pages or settings.OCR_MAX_PDF_PAGES
        self.max_image_pixels = max_image_pixels or settings.OCR_MAX_IMAGE_PIXELS
        self.min_native_text_chars = (
            min_native_text_chars or settings.OCR_PDF_NATIVE_TEXT_MIN_CHARS
        )
        self.max_file_bytes = max_file_bytes or settings.MAX_FILE_SIZE
        self._language_codes = self._parse_languages(self.languages)

        configured_command = (
            tesseract_cmd if tesseract_cmd is not None else settings.OCR_TESSERACT_CMD
        )
        if configured_command.strip():
            # pytesseract reads this module-level executable setting.
            pytesseract.pytesseract.tesseract_cmd = configured_command.strip()

    @staticmethod
    def _parse_languages(value: str) -> tuple[str, ...]:
        parts = tuple(item.strip() for item in value.split("+") if item.strip())
        if not parts or any(
            re.fullmatch(r"[A-Za-z0-9_]+", item) is None for item in parts
        ):
            raise OCRConfigurationError(
                "OCR_LANGUAGES must contain valid Tesseract language codes "
                "separated by '+', for example 'eng+ara'."
            )
        return parts

    def _validate_languages(self) -> None:
        try:
            installed = set(pytesseract.get_languages(config=""))
        except pytesseract.TesseractNotFoundError as exc:
            raise OCRConfigurationError(
                "Tesseract OCR is not installed or is not available on PATH. "
                "Install the Tesseract engine or configure OCR_TESSERACT_CMD."
            ) from exc
        except pytesseract.TesseractError as exc:
            raise OCRConfigurationError(
                "Tesseract could not list its installed language data."
            ) from exc

        missing = sorted(set(self._language_codes) - installed)
        if missing:
            raise OCRConfigurationError(
                "Tesseract language data is missing: "
                + ", ".join(missing)
                + ". Install the matching traineddata files or update OCR_LANGUAGES."
            )

    def _prepare_image(self, image: Image.Image) -> Image.Image:
        oriented = ImageOps.exif_transpose(image)
        if oriented is not image:
            image.close()
        if oriented.width <= 0 or oriented.height <= 0:
            oriented.close()
            raise OCRProviderError("The uploaded image has invalid dimensions.")
        if oriented.width * oriented.height > self.max_image_pixels:
            oriented.close()
            raise OCRProviderError(
                "The uploaded image exceeds the configured OCR pixel limit."
            )
        grayscale = oriented.convert("L")
        oriented.close()
        contrasted = ImageOps.autocontrast(grayscale, cutoff=1)
        grayscale.close()
        prepared = contrasted.filter(
            ImageFilter.UnsharpMask(radius=1.2, percent=125, threshold=3)
        )
        contrasted.close()
        return prepared

    def _recognize_image(self, image: Image.Image) -> str:
        prepared = self._prepare_image(image)
        try:
            recognized = pytesseract.image_to_string(
                prepared,
                lang="+".join(self._language_codes),
                config="--oem 1 --psm 6",
                timeout=self.timeout_seconds,
            )
        except pytesseract.TesseractNotFoundError as exc:
            raise OCRConfigurationError(
                "Tesseract OCR is not installed or is not available on PATH."
            ) from exc
        except RuntimeError as exc:
            raise OCRProviderError(
                f"Tesseract OCR exceeded the {self.timeout_seconds}-second timeout."
            ) from exc
        except pytesseract.TesseractError as exc:
            raise OCRProviderError(
                "Tesseract could not process this document."
            ) from exc
        finally:
            prepared.close()
        return str(recognized.strip())

    def _process_image(self, content: bytes) -> str:
        try:
            with Image.open(io.BytesIO(content)) as source:
                if source.format not in _SUPPORTED_IMAGE_FORMATS:
                    raise OCRProviderError(
                        "Only JPEG and PNG images are supported by Tesseract OCR."
                    )
                if source.width * source.height > self.max_image_pixels:
                    raise OCRProviderError(
                        "The uploaded image exceeds the configured OCR pixel limit."
                    )
                source.load()
                image = source.copy()
        except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
            raise OCRProviderError(
                "The uploaded image dimensions are unsafe for OCR processing."
            ) from exc
        except OCRProviderError:
            raise
        except Exception as exc:
            raise OCRProviderError(
                "The uploaded image is invalid or could not be decoded."
            ) from exc
        try:
            return self._recognize_image(image)
        finally:
            image.close()

    def _process_pdf(self, content: bytes) -> str:
        try:
            reader = PdfReader(io.BytesIO(content), strict=False)
            if reader.is_encrypted:
                raise OCRProviderError(
                    "Password-protected PDFs are not supported for OCR."
                )
            page_count = len(reader.pages)
        except OCRProviderError:
            raise
        except Exception as exc:
            raise OCRProviderError(
                "The uploaded PDF is invalid or unreadable."
            ) from exc

        if page_count < 1:
            raise OCRProviderError("The uploaded PDF does not contain any pages.")
        if page_count > self.max_pdf_pages:
            raise OCRProviderError(
                f"The PDF contains {page_count} pages; the OCR limit is "
                f"{self.max_pdf_pages} pages."
            )

        pdfium_document = None
        languages_validated = False
        page_texts: list[str] = []
        try:
            for index, page in enumerate(reader.pages):
                native_text = (page.extract_text() or "").strip()
                native_char_count = len(re.sub(r"\s+", "", native_text))
                if native_char_count >= self.min_native_text_chars:
                    page_texts.append(native_text)
                    continue

                if not languages_validated:
                    self._validate_languages()
                    languages_validated = True

                if pdfium_document is None:
                    try:
                        pdfium_document = pdfium.PdfDocument(content)
                    except Exception as exc:
                        raise OCRProviderError(
                            "PDFium could not open the uploaded PDF for rendering."
                        ) from exc

                render_page = None
                bitmap = None
                image = None
                try:
                    render_page = pdfium_document[index]
                    width_points, height_points = render_page.get_size()
                    scale = self.render_dpi / 72.0
                    estimated_width = math.ceil(width_points * scale)
                    estimated_height = math.ceil(height_points * scale)
                    if (
                        estimated_width <= 0
                        or estimated_height <= 0
                        or estimated_width * estimated_height > self.max_image_pixels
                    ):
                        raise OCRProviderError(
                            "A PDF page exceeds the configured OCR pixel limit."
                        )
                    bitmap = render_page.render(scale=scale, rotation=0)
                    image = bitmap.to_pil()
                    recognized = self._recognize_image(image)
                except OCRProviderError:
                    raise
                except Exception as exc:
                    raise OCRProviderError(
                        f"PDF page {index + 1} could not be rendered or OCR-processed."
                    ) from exc
                finally:
                    if image is not None:
                        image.close()
                    if bitmap is not None:
                        bitmap.close()
                    if render_page is not None:
                        render_page.close()

                # Keep any native text if the rendered page yields no OCR text.
                page_texts.append(recognized or native_text)
        finally:
            if pdfium_document is not None:
                pdfium_document.close()

        return _OUTPUT_SEPARATOR.join(text for text in page_texts if text).strip()

    def process(self, request: OCRRequest) -> OCRResponse:
        """Recognize text from bytes supplied by the tenant-scoped service."""
        content = request.file_content
        if not content:
            raise OCRProviderError(
                "Document bytes were not supplied to the Tesseract OCR provider."
            )
        if len(content) > self.max_file_bytes:
            raise OCRProviderError(
                "The document exceeds the configured maximum file size."
            )

        file_type = request.file_type.lower().split(";", maxsplit=1)[0].strip()
        if file_type == "application/pdf" or content.startswith(b"%PDF-"):
            if not content.startswith(b"%PDF-"):
                raise OCRProviderError(
                    "The uploaded file is marked as PDF but has no valid PDF header."
                )
            extracted_text = self._process_pdf(content)
        elif file_type in {"image/jpeg", "image/png"}:
            self._validate_languages()
            extracted_text = self._process_image(content)
        else:
            raise OCRProviderError(
                "Tesseract OCR supports PDF, JPEG, and PNG documents only."
            )

        if not extracted_text.strip():
            raise OCRProviderError(
                "No readable text was recognized. Check the document quality "
                "or upload a clearer scan."
            )

        return OCRResponse(
            provider_name="tesseract",
            document_id=request.document_id,
            extracted_text=extracted_text,
            processing_status="completed",
        )
