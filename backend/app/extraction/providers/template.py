"""Deterministic field extraction for FinPilot's four sample document layouts.

This provider intentionally supports only the document templates shipped with
FinPilot's synthetic test dataset. It is not a general-purpose identity parser.
"""

from __future__ import annotations

import re
from datetime import date
from uuid import UUID

from app.extraction.exceptions import ExtractionProviderError
from app.extraction.providers.base import ExtractionProvider
from app.extraction.schemas.responses import DocumentExtractionResponse

_DATE_PATTERN = re.compile(r"(?<!\d)(\d{1,2})[/-](\d{1,2})[/-](\d{4})(?!\d)")
_IDENTIFIER_PATTERNS = {
    "passport": re.compile(r"\bTEST\s*[- ]\s*PAS\s*[- ]\s*(\d{4})\b", re.I),
    "national_id": re.compile(r"\bTEST\s*[- ]\s*NID\s*[- ]\s*(\d{4})\b", re.I),
    "driving_license": re.compile(r"\bTEST\s*[- ]\s*DL\s*[- ]\s*(\d{4})\b", re.I),
    "proof_of_address": re.compile(r"\bTEST\s*[- ]\s*ACC\s*[- ]\s*(\d{4})\b", re.I),
}

_EXPECTED_TYPE_ALIASES = {
    "passport": "passport",
    "national id": "national_id",
    "national identity card": "national_id",
    "national id card": "national_id",
    "driving license": "driving_license",
    "driving licence": "driving_license",
    "proof of address": "proof_of_address",
    "address proof": "proof_of_address",
    "utility bill": "proof_of_address",
}


def _as_optional_string(value: object | None) -> str | None:
    """Keep only string values from loosely typed extraction metadata."""
    return value if isinstance(value, str) else None


def _lines(text: str) -> list[str]:
    raw_lines = text.replace("\x0c", "\n").splitlines()
    return [re.sub(r"\s+", " ", line).strip() for line in raw_lines if line.strip()]


def _contains_any(text: str, phrases: tuple[str, ...]) -> bool:
    upper = text.upper()
    return any(phrase in upper for phrase in phrases)


def _detect_document_type(text: str) -> str:
    upper = text.upper()
    if _contains_any(
        upper,
        (
            "PROOF OF ADDRESS",
            "BILLING SUMMARY",
            "ACCOUNT HOLDER",
            "STATEMENT DATE",
        ),
    ):
        return "proof_of_address"
    if _contains_any(
        upper,
        (
            "DRIVING LICENSE RECORD",
            "LICENSE HOLDER",
            "LICENSE CLASS",
            "LICENSE NUMBER",
        ),
    ):
        return "driving_license"
    if _contains_any(
        upper,
        (
            "NATIONAL ID RECORD",
            "TEST ID NUMBER",
            "GENDER MARKER",
            "FICTIONAL TEST REGISTRY",
        ),
    ):
        return "national_id"
    if _contains_any(
        upper,
        (
            "PASSPORT DETAILS",
            "SURNAME / FAMILY NAME",
            "GIVEN NAMES",
            "PLACE OF BIRTH",
        ),
    ):
        return "passport"
    raise ExtractionProviderError(
        "The document does not match a supported FinPilot extraction template."
    )


def _date_values(text: str) -> list[date]:
    values: list[date] = []
    for match in _DATE_PATTERN.finditer(text):
        day, month, year = (int(part) for part in match.groups())
        try:
            values.append(date(year, month, day))
        except ValueError:
            continue
    return values


def _date_iso(value: date | None) -> str | None:
    return value.isoformat() if value is not None else None


def _find_identifier(text: str, document_type: str) -> str | None:
    pattern = _IDENTIFIER_PATTERNS[document_type]
    match = pattern.search(text)
    if match is None:
        return None
    prefix = {
        "passport": "PAS",
        "national_id": "NID",
        "driving_license": "DL",
        "proof_of_address": "ACC",
    }[document_type]
    return f"TEST-{prefix}-{match.group(1)}"


def _find_name_line(lines: list[str], document_type: str) -> str | None:
    markers = {
        "passport": ("SURNAME / FAMILY NAME",),
        "national_id": ("FULL NAME",),
        "driving_license": ("LICENSE HOLDER",),
        "proof_of_address": ("ACCOUNT HOLDER",),
    }[document_type]
    for index, line in enumerate(lines):
        upper = line.upper()
        if any(marker in upper for marker in markers):
            for candidate in lines[index + 1 : index + 4]:
                if not any(
                    marker in candidate.upper()
                    for marker in (
                        "DATE OF BIRTH",
                        "NATIONALITY",
                        "DOCUMENT NUMBER",
                        "TEST ID NUMBER",
                        "LICENSE NUMBER",
                        "ACCOUNT NUMBER",
                    )
                ):
                    return candidate
    return None


def _strip_identifier(value: str, document_type: str) -> str:
    return _IDENTIFIER_PATTERNS[document_type].sub("", value).strip(" |:-")


def _split_name(
    value: str, *, passport_order: bool = False
) -> tuple[str | None, str | None, str | None]:
    cleaned = re.sub(r"[^\w' -]", " ", value, flags=re.UNICODE)
    tokens = [token for token in cleaned.split() if token]
    if len(tokens) < 2:
        return (tokens[0], None, None) if tokens else (None, None, None)
    if passport_order:
        # Passport template presents surname first, followed by given names.
        last_name = tokens[0]
        first_name = tokens[1]
        middle_name = " ".join(tokens[2:]) or None
    else:
        first_name = tokens[0]
        last_name = tokens[-1]
        middle_name = " ".join(tokens[1:-1]) or None
    return first_name, middle_name, last_name


def _find_nationality(lines: list[str]) -> str | None:
    # These samples use Sudanese nationality. Limit the search to the nationality
    # region so that "Sudan" in a residential/place-of-birth address is not used.
    for index, line in enumerate(lines):
        if "NATIONALITY" in line.upper():
            for candidate in lines[index + 1 : index + 5]:
                match = re.search(r"\b(Sudanese)\b", candidate, re.I)
                if match:
                    return match.group(1).capitalize()
    return None


def _find_address(lines: list[str], document_type: str) -> str | None:
    marker = (
        "SERVICE ADDRESS"
        if document_type == "proof_of_address"
        else "RESIDENTIAL ADDRESS"
    )
    stop_phrases = (
        "AUTHORITY:",
        "BILLING SUMMARY",
        "NO VEHICLE ENTITLEMENTS",
        "TEST DATA NOTICE",
        "ISSUING BODY",
    )
    collecting = False
    values: list[str] = []
    for line in lines:
        upper = line.upper()
        if not collecting:
            if marker in upper:
                collecting = True
            continue
        if "FICTIONAL TEST AUTHORITY" in upper:
            # Some templates place the issuing body after the address on the
            # same line; keep that address fragment and continue to the city.
            value = re.split(r"FICTIONAL TEST AUTHORITY", line, flags=re.I)[0].strip(
                " |:-"
            )
            if value:
                values.append(value)
            continue
        if any(phrase in upper for phrase in stop_phrases):
            break
        if upper.startswith(("DATE OF ", "EXPIRY DATE", "ISSUE DATE")):
            break
        value = _DATE_PATTERN.sub("", line).strip(" |:-")
        if value:
            values.append(value)
        if document_type == "proof_of_address" and upper.startswith("BILLING"):
            break
    joined = re.sub(r"\s+", " ", " ".join(values)).strip(" ,|:-")
    return joined or None


def _line_value(lines: list[str], marker: str) -> str | None:
    for index, line in enumerate(lines):
        if marker in line.upper():
            for candidate in lines[index + 1 : index + 4]:
                if candidate and candidate.upper() != marker:
                    return candidate
    return None


def _extract_proof_of_address_fields(text: str, lines: list[str]) -> dict[str, object]:
    fields: dict[str, object] = {}
    statement_date_value: str | None = None
    statement_date_match = re.search(
        r"STATEMENT DATE[^\n]*?(\d{1,2}[/-]\d{1,2}[/-]\d{4})",
        text,
        re.I,
    )
    if statement_date_match is not None:
        statement_date_value = statement_date_match.group(1)
    else:
        # OCR places the value on the same line as the address, after the label.
        for index, line in enumerate(lines):
            if "SERVICE ADDRESS" in line.upper():
                for candidate in lines[index + 1 : index + 3]:
                    match = _DATE_PATTERN.search(candidate)
                    if match:
                        statement_date_value = match.group(0)
                        break
                if statement_date_value:
                    break
    if statement_date_value:
        parsed = _date_values(statement_date_value)
        if parsed:
            fields["statement_date"] = _date_iso(parsed[0])

    billing_period = re.search(
        (
            r"BILLING PERIOD\s+(\d{1,2}[/-]\d{1,2}[/-]\d{4})"
            r"\s*[-–]\s*(\d{1,2}[/-]\d{1,2}[/-]\d{4})"
        ),
        text,
        re.I,
    )
    if billing_period:
        parsed = _date_values(" ".join(billing_period.groups()))
        if len(parsed) == 2:
            fields["billing_period_start"] = _date_iso(parsed[0])
            fields["billing_period_end"] = _date_iso(parsed[1])

    for label, key in (
        ("SERVICE TYPE", "service_type"),
        ("PREVIOUS BALANCE", "previous_balance"),
        ("CURRENT CHARGES", "current_charges"),
        ("TOTAL AMOUNT DUE", "total_amount_due"),
        ("PAYMENT DUE DATE", "payment_due_date"),
    ):
        match = re.search(
            rf"{re.escape(label)}\s*[:]?\s*([^\n]+)",
            text,
            re.I,
        )
        if match:
            raw_value = match.group(1).strip()
            if key == "payment_due_date":
                parsed = _date_values(raw_value)
                if parsed:
                    fields[key] = _date_iso(parsed[0])
            else:
                fields[key] = raw_value

    amount = re.search(
        r"TOTAL AMOUNT DUE\s*[:]?\s*([\d,]+\.\d{2})\s*([A-Z]{3})?",
        text,
        re.I,
    )
    if amount:
        fields["total_amount_due_value"] = amount.group(1).replace(",", "")
        if amount.group(2):
            fields["currency"] = amount.group(2).upper()

    service_provider = re.search(
        r"([A-Z][A-Z0-9 &.-]+)\s*-\s*FICTIONAL PROVIDER", text, re.I
    )
    if service_provider:
        fields["service_provider"] = service_provider.group(1).strip()

    account_number = _find_identifier(text, "proof_of_address")
    if account_number:
        fields["account_number"] = account_number
    fields["is_synthetic_sample"] = _is_synthetic_sample(text)
    return fields


def _is_synthetic_sample(text: str) -> bool:
    return _contains_any(
        text,
        (
            "FICTIONAL SAMPLE",
            "NOT VALID FOR IDENTIFICATION",
            "NOT A GOVERNMENT-ISSUED",
            "FICTIONAL TEST AUTHORITY",
            "FICTIONAL TEST REGISTRY",
            "TEST DATASET",
            "NOT A REAL BILL",
            "TEST DATA ONLY",
            "NO LEGAL EFFECT",
        ),
    )


def _normalise_expected_type(value: str | None) -> str | None:
    if not value:
        return None
    return _EXPECTED_TYPE_ALIASES.get(re.sub(r"\s+", " ", value.strip().lower()))


class TemplateExtractionProvider(ExtractionProvider):
    """Extract fields from the four deterministic FinPilot dummy-document layouts."""

    def __init__(self) -> None:
        self._results: dict[UUID, DocumentExtractionResponse] = {}
        self.expected_document_type: str | None = None
        self.expected_document_type_key: str | None = None

    def set_expected_document_type(self, value: str | None) -> None:
        """Set the upload's selected document type for content cross-checking."""
        self.expected_document_type = value
        self.expected_document_type_key = _normalise_expected_type(value)

    def result_for(self, document_id: UUID) -> DocumentExtractionResponse | None:
        """Return the full response so the async service can persist template fields."""
        return self._results.get(document_id)

    def extract(
        self,
        *,
        document_id: UUID,
        ocr_text: str,
    ) -> DocumentExtractionResponse:
        cleaned_text = (ocr_text or "").strip()
        if not cleaned_text:
            raise ExtractionProviderError("OCR text is empty.")

        document_type = _detect_document_type(cleaned_text)
        lines = _lines(cleaned_text)
        identifier = _find_identifier(cleaned_text, document_type)
        name_line = _find_name_line(lines, document_type)
        if name_line:
            name_line = _strip_identifier(name_line, document_type)
        first_name, middle_name, last_name = _split_name(
            name_line or "", passport_order=document_type == "passport"
        )

        dates = _date_values(cleaned_text)
        identity_document = document_type != "proof_of_address"
        date_of_birth = dates[0] if identity_document and dates else None
        issue_date = dates[1] if identity_document and len(dates) > 1 else None
        expiry_date = dates[2] if identity_document and len(dates) > 2 else None

        additional: dict[str, object] = {
            "is_synthetic_sample": _is_synthetic_sample(cleaned_text),
        }
        if self.expected_document_type:
            additional["uploaded_document_type"] = self.expected_document_type
        if document_type == "passport":
            dob_line = None
            for index, line in enumerate(lines):
                if "DATE OF BIRTH" in line.upper():
                    dob_line = lines[index + 1] if index + 1 < len(lines) else None
                    break
            if dob_line:
                dob_match = _DATE_PATTERN.search(dob_line)
                if dob_match:
                    place = dob_line[dob_match.end() :].strip(" ,|:-")
                    if place:
                        additional["place_of_birth"] = place
            authority = re.search(
                r"ISSUING AUTHORITY\s*:\s*([^\n]+)", cleaned_text, re.I
            )
            if authority:
                additional["issuing_authority"] = authority.group(1).strip()
            if issue_date:
                additional["issue_date"] = _date_iso(issue_date)
        elif document_type == "national_id":
            gender_line = _line_value(lines, "GENDER MARKER")
            if gender_line:
                gender_match = re.search(r"\b([FMX])\b", gender_line, re.I)
                if gender_match:
                    additional["gender_marker"] = gender_match.group(1).upper()
            if issue_date:
                additional["issue_date"] = _date_iso(issue_date)
            if "FICTIONAL TEST REGISTRY" in cleaned_text.upper():
                additional["issuing_authority"] = "FICTIONAL TEST REGISTRY"
        elif document_type == "driving_license":
            if issue_date:
                additional["issue_date"] = _date_iso(issue_date)
            license_class = re.search(
                r"\b(CLASS\s+[A-Z0-9]+(?:\s*-\s*TEST ONLY)?)",
                cleaned_text,
                re.I,
            )
            if license_class:
                additional["license_class"] = license_class.group(1).upper()
            issuing_body = re.search(r"FICTIONAL TEST AUTHORITY", cleaned_text, re.I)
            if issuing_body:
                additional["issuing_body"] = issuing_body.group(0)
        elif document_type == "proof_of_address":
            additional.update(_extract_proof_of_address_fields(cleaned_text, lines))

        nationality = _find_nationality(lines)
        address = (
            _find_address(lines, document_type)
            if document_type in {"national_id", "driving_license", "proof_of_address"}
            else None
        )
        warnings: list[str] = []
        if self.expected_document_type and self.expected_document_type_key is None:
            warnings.append(
                "The selected verification document type is not supported by "
                "this template extractor; verify the document manually."
            )
        elif (
            self.expected_document_type_key
            and self.expected_document_type_key != document_type
        ):
            warnings.append(
                "Document type mismatch: the uploaded document is classified as "
                f"{self.expected_document_type!r}, but its OCR content looks like "
                f"{document_type.replace('_', ' ')}. Verify the upload before review."
            )
        if _is_synthetic_sample(cleaned_text):
            warnings.append(
                "Fictional test sample detected. This document is not valid "
                "identity or address evidence."
            )

        required_fields = {
            "passport": (
                "first_name",
                "last_name",
                "date_of_birth",
                "nationality",
                "document_number",
                "expiry_date",
            ),
            "national_id": (
                "first_name",
                "last_name",
                "date_of_birth",
                "nationality",
                "document_number",
                "expiry_date",
                "address",
            ),
            "driving_license": (
                "first_name",
                "last_name",
                "date_of_birth",
                "document_number",
                "expiry_date",
                "address",
            ),
            "proof_of_address": ("first_name", "last_name", "address"),
        }[document_type]
        values: dict[str, object | None] = {
            "first_name": first_name,
            "last_name": last_name,
            "date_of_birth": date_of_birth,
            "nationality": nationality,
            "document_number": (
                identifier if document_type != "proof_of_address" else None
            ),
            "expiry_date": expiry_date,
            "address": address,
        }
        for field in required_fields:
            if values.get(field) in (None, ""):
                warnings.append(f"Required field could not be extracted: {field}.")

        additional = {
            key: value for key, value in additional.items() if value is not None
        }
        response = DocumentExtractionResponse(
            first_name=first_name,
            middle_name=middle_name,
            last_name=last_name,
            date_of_birth=date_of_birth,
            nationality=nationality,
            document_number=_as_optional_string(values["document_number"]),
            expiry_date=expiry_date,
            address=address,
            detected_document_type=document_type,
            additional_fields=additional,
            validation_warnings=warnings,
        )
        self._results[document_id] = response
        return response
