"""Unit tests for the local Tesseract provider."""

from __future__ import annotations

import io
from typing import Any, cast
from uuid import uuid4

import pytest
from PIL import Image, ImageDraw
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from app.ocr.exceptions import OCRConfigurationError, OCRProviderError
from app.ocr.providers import tesseract
from app.ocr.providers.tesseract import TesseractOCRProvider
from app.ocr.schemas.requests import OCRRequest


def _request(
    *,
    content: bytes | None,
    content_type: str,
    file_name: str = "test-document",
) -> OCRRequest:
    return OCRRequest(
        document_id=uuid4(),
        file_reference="test-file-reference",
        file_name=file_name,
        file_type=content_type,
        file_content=content,
    )


def _png_bytes() -> bytes:
    image = Image.new("RGB", (480, 160), "white")
    draw = ImageDraw.Draw(image)
    draw.text((20, 45), "FINPILOT TEST DOCUMENT", fill="black")
    output = io.BytesIO()
    image.save(output, format="PNG")
    image.close()
    return output.getvalue()


def _pdf_bytes(*, pages: int = 1, native_text: str | None = None) -> bytes:
    output = io.BytesIO()
    document = canvas.Canvas(output)
    for page_number in range(pages):
        if native_text:
            document.drawString(60, 700, native_text)
        document.showPage()
    document.save()
    return output.getvalue()


def _scanned_pdf_bytes() -> bytes:
    image = Image.new("RGB", (700, 250), "white")
    draw = ImageDraw.Draw(image)
    draw.text((30, 70), "SCANNED ID DOCUMENT", fill="black")
    png_buffer = io.BytesIO()
    image.save(png_buffer, format="PNG")
    image.close()

    output = io.BytesIO()
    document = canvas.Canvas(output, pagesize=(700, 250))
    document.drawImage(ImageReader(io.BytesIO(png_buffer.getvalue())), 0, 0)
    document.showPage()
    document.save()
    return output.getvalue()


def _provider(**overrides: object) -> TesseractOCRProvider:
    values: dict[str, object] = {
        "languages": "eng",
        "timeout_seconds": 5,
        "render_dpi": 150,
        "max_pdf_pages": 5,
        "max_image_pixels": 5_000_000,
        "min_native_text_chars": 20,
        "max_file_bytes": 2_000_000,
    }
    values.update(overrides)
    return TesseractOCRProvider(**cast(Any, values))


def test_image_uses_tesseract_and_returns_ocr_response(monkeypatch: pytest.MonkeyPatch):
    provider = _provider()
    monkeypatch.setattr(
        tesseract.pytesseract, "get_languages", lambda config="": ["eng"]
    )
    captured: dict[str, object] = {}

    def fake_image_to_string(image, **kwargs):
        captured["mode"] = image.mode
        captured["lang"] = kwargs["lang"]
        captured["timeout"] = kwargs["timeout"]
        return "Name: Amina Hassan"

    monkeypatch.setattr(tesseract.pytesseract, "image_to_string", fake_image_to_string)

    request = _request(content=_png_bytes(), content_type="image/png")
    result = provider.process(request)

    assert result.document_id == request.document_id
    assert result.provider_name == "tesseract"
    assert result.processing_status == "completed"
    assert result.extracted_text == "Name: Amina Hassan"
    assert captured == {"mode": "L", "lang": "eng", "timeout": 5}


def test_pdf_with_native_text_skips_ocr(monkeypatch: pytest.MonkeyPatch):
    provider = _provider()
    monkeypatch.setattr(
        tesseract.pytesseract, "get_languages", lambda config="": ["eng"]
    )

    def unexpected_ocr(*args, **kwargs):
        raise AssertionError(
            "A text-bearing PDF page should use its native text layer."
        )

    monkeypatch.setattr(tesseract.pytesseract, "image_to_string", unexpected_ocr)

    result = provider.process(
        _request(
            content=_pdf_bytes(
                native_text="Customer name Amina Hassan and document number 123456789"
            ),
            content_type="application/pdf",
        )
    )

    assert "Amina Hassan" in result.extracted_text
    assert "123456789" in result.extracted_text


def test_scanned_pdf_page_is_rendered_and_sent_to_tesseract(
    monkeypatch: pytest.MonkeyPatch,
):
    provider = _provider()
    monkeypatch.setattr(
        tesseract.pytesseract, "get_languages", lambda config="": ["eng"]
    )
    calls: list[tuple[int, int]] = []

    def fake_image_to_string(image, **kwargs):
        calls.append(image.size)
        return "Scanned national identity document"

    monkeypatch.setattr(tesseract.pytesseract, "image_to_string", fake_image_to_string)

    result = provider.process(
        _request(content=_scanned_pdf_bytes(), content_type="application/pdf")
    )

    assert result.extracted_text == "Scanned national identity document"
    assert len(calls) == 1
    assert calls[0][0] > 0 and calls[0][1] > 0


def test_pdf_page_limit_is_enforced_before_rendering(monkeypatch: pytest.MonkeyPatch):
    provider = _provider(max_pdf_pages=1)
    monkeypatch.setattr(
        tesseract.pytesseract, "get_languages", lambda config="": ["eng"]
    )

    with pytest.raises(OCRProviderError, match="OCR limit is 1 pages"):
        provider.process(
            _request(content=_pdf_bytes(pages=2), content_type="application/pdf")
        )


def test_missing_tesseract_language_is_a_configuration_error(
    monkeypatch: pytest.MonkeyPatch,
):
    provider = _provider(languages="eng+ara")
    monkeypatch.setattr(
        tesseract.pytesseract, "get_languages", lambda config="": ["eng"]
    )

    with pytest.raises(OCRConfigurationError, match="ara"):
        provider.process(_request(content=_png_bytes(), content_type="image/png"))


def test_tesseract_timeout_becomes_provider_error(monkeypatch: pytest.MonkeyPatch):
    provider = _provider()
    monkeypatch.setattr(
        tesseract.pytesseract, "get_languages", lambda config="": ["eng"]
    )

    def timeout(*args, **kwargs):
        raise RuntimeError("Tesseract process timeout")

    monkeypatch.setattr(tesseract.pytesseract, "image_to_string", timeout)

    with pytest.raises(OCRProviderError, match="timeout"):
        provider.process(_request(content=_png_bytes(), content_type="image/png"))


def test_missing_document_bytes_are_rejected():
    provider = _provider()

    with pytest.raises(OCRProviderError, match="bytes were not supplied"):
        provider.process(_request(content=None, content_type="image/png"))


def test_oversized_image_is_rejected(monkeypatch: pytest.MonkeyPatch):
    provider = _provider(max_image_pixels=100)
    monkeypatch.setattr(
        tesseract.pytesseract, "get_languages", lambda config="": ["eng"]
    )

    with pytest.raises(OCRProviderError, match="pixel limit"):
        provider.process(_request(content=_png_bytes(), content_type="image/png"))


def test_unsupported_file_type_is_rejected(monkeypatch: pytest.MonkeyPatch):
    provider = _provider()
    monkeypatch.setattr(
        tesseract.pytesseract, "get_languages", lambda config="": ["eng"]
    )

    with pytest.raises(OCRProviderError, match="supports PDF, JPEG, and PNG"):
        provider.process(
            _request(content=b"arbitrary bytes", content_type="text/plain")
        )
