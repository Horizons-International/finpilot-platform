from uuid import uuid4

import pytest

from app.extraction.exceptions import ExtractionProviderError
from app.extraction.providers.template import TemplateExtractionProvider


@pytest.mark.parametrize(
    ("ocr_text", "expected_type", "expected_number"),
    [
        (
            """PASSPORT DETAILS
SURNAME / FAMILY NAME GIVEN NAMES
Hassan Amina Yasir
DOCUMENT NUMBER NATIONALITY
TEST-PAS-0001 Sudanese
DATE OF BIRTH PLACE OF BIRTH
14/03/1992 Omdurman, Sudan
DATE OF ISSUE DATE OF EXPIRY
12/01/2024 11/01/2034
Issuing authority: FICTIONAL TEST AUTHORITY
FICTIONAL SAMPLE - NOT VALID FOR IDENTIFICATION OR PROOF""",
            "passport",
            "TEST-PAS-0001",
        ),
        (
            """NATIONAL ID RECORD
FULL NAME TEST ID NUMBER
Amina Hassan TEST-NID-0001
DATE OF BIRTH NATIONALITY
14/03/1992 Sudanese
GENDER MARKER ISSUE DATE
F 12/01/2024
RESIDENTIAL ADDRESS EXPIRY DATE
12 Demo Avenue, Sample District, 11/01/2034
Khartoum, Sudan
FICTIONAL TEST REGISTRY""",
            "national_id",
            "TEST-NID-0001",
        ),
        (
            """DRIVING LICENSE RECORD
LICENSE HOLDER LICENSE NUMBER
Amina Hassan TEST-DL-0001
DATE OF BIRTH LICENSE CLASS
14/03/1992 CLASS B - TEST ONLY
DATE OF ISSUE DATE OF EXPIRY
12/01/2024 11/01/2029
RESIDENTIAL ADDRESS ISSUING BODY
12 Demo Avenue, Sample District, FICTIONAL TEST AUTHORITY
Khartoum, Sudan""",
            "driving_license",
            "TEST-DL-0001",
        ),
        (
            """DEMO UTILITIES - FICTIONAL PROVIDER
Customer billing statement
ACCOUNT HOLDER ACCOUNT NUMBER
Amina Hassan TEST-ACC-0001
SERVICE ADDRESS STATEMENT DATE
12 Demo Avenue, Sample 30/11/2026
District, Khartoum, Sudan
BILLING SUMMARY
Billing period 01/11/2026 - 30/11/2026
Service type Electricity
Total amount due 1,250.00 SDG
Payment due date 15/12/2026
This is not a real bill and cannot be used to verify residence.""",
            "proof_of_address",
            None,
        ),
    ],
)
def test_extracts_supported_document_layouts(
    ocr_text: str, expected_type: str, expected_number: str | None
) -> None:
    document_id = uuid4()
    provider = TemplateExtractionProvider()

    result = provider.extract(document_id=document_id, ocr_text=ocr_text)

    assert result.detected_document_type == expected_type
    assert result.first_name == "Amina"
    assert result.last_name == "Hassan"
    assert result.additional_fields["is_synthetic_sample"] is True
    assert result.validation_warnings
    if expected_number:
        assert result.document_number == expected_number
    else:
        assert result.additional_fields["account_number"] == "TEST-ACC-0001"
    if expected_type == "proof_of_address":
        assert result.address == "12 Demo Avenue, Sample District, Khartoum, Sudan"
        assert result.additional_fields["statement_date"] == "2026-11-30"
        assert result.additional_fields["total_amount_due_value"] == "1250.00"


def test_passport_preserves_middle_name_and_labelled_dates() -> None:
    provider = TemplateExtractionProvider()
    result = provider.extract(
        document_id=uuid4(),
        ocr_text=(
            "SURNAME / FAMILY NAME GIVEN NAMES\nHassan Amina Yasir\n"
            "DOCUMENT NUMBER NATIONALITY\nTEST-PAS-0001 Sudanese\n"
            "DATE OF BIRTH PLACE OF BIRTH\n14/03/1992 Omdurman, Sudan\n"
            "DATE OF ISSUE DATE OF EXPIRY\n12/01/2024 11/01/2034"
        ),
    )

    assert result.first_name == "Amina"
    assert result.middle_name == "Yasir"
    assert result.last_name == "Hassan"
    assert result.date_of_birth is not None
    assert result.date_of_birth.isoformat() == "1992-03-14"
    assert result.expiry_date is not None
    assert result.expiry_date.isoformat() == "2034-01-11"
    assert result.additional_fields["issue_date"] == "2024-01-12"
    assert result.additional_fields["place_of_birth"] == "Omdurman, Sudan"


def test_national_id_extracts_gender_issue_date_and_address() -> None:
    provider = TemplateExtractionProvider()
    result = provider.extract(
        document_id=uuid4(),
        ocr_text=(
            "NATIONAL ID RECORD\nFULL NAME TEST ID NUMBER\nAmina Hassan TEST-NID-0001\n"
            "DATE OF BIRTH NATIONALITY\n14/03/1992 Sudanese\n"
            "GENDER MARKER ISSUE DATE\nF 12/01/2024\n"
            "RESIDENTIAL ADDRESS EXPIRY DATE\n"
            "12 Demo Avenue, Sample District, 11/01/2034\n"
            "Khartoum, Sudan\nAuthority: FICTIONAL TEST REGISTRY"
        ),
    )

    assert result.additional_fields["gender_marker"] == "F"
    assert result.additional_fields["issue_date"] == "2024-01-12"
    assert result.address == "12 Demo Avenue, Sample District, Khartoum, Sudan"


def test_unknown_document_layout_is_rejected_instead_of_guessed() -> None:
    provider = TemplateExtractionProvider()
    with pytest.raises(ExtractionProviderError, match="does not match"):
        provider.extract(
            document_id=uuid4(),
            ocr_text="A random document without labels",
        )


def test_missing_fields_are_reported_as_warnings() -> None:
    provider = TemplateExtractionProvider()
    result = provider.extract(
        document_id=uuid4(),
        ocr_text=(
            "NATIONAL ID RECORD\nFULL NAME TEST ID NUMBER\nAmina Hassan\n"
            "DATE OF BIRTH NATIONALITY\n14/03/1992 Sudanese"
        ),
    )

    assert any("document_number" in warning for warning in result.validation_warnings)
    assert any("expiry_date" in warning for warning in result.validation_warnings)


def test_mismatch_between_selected_type_and_content_is_reported() -> None:
    provider = TemplateExtractionProvider()
    provider.set_expected_document_type("Passport")

    result = provider.extract(
        document_id=uuid4(),
        ocr_text=(
            "NATIONAL ID RECORD\nFULL NAME TEST ID NUMBER\n"
            "Amina Hassan TEST-NID-0001\nDATE OF BIRTH NATIONALITY\n"
            "14/03/1992 Sudanese"
        ),
    )

    assert result.detected_document_type == "national_id"
    assert any(
        "Document type mismatch" in warning for warning in result.validation_warnings
    )
    assert result.additional_fields["uploaded_document_type"] == "Passport"
