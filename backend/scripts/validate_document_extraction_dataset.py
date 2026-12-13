"""Run Tesseract + template extraction over the local dummy_database dataset.

Run from the backend directory after installing Stage 1 and setting
OCR_PROVIDER=tesseract in the environment:
    uv run python scripts/validate_document_extraction_dataset.py
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path
from uuid import uuid4

from app.extraction.providers.template import TemplateExtractionProvider
from app.ocr.providers.factory import get_ocr_provider
from app.ocr.schemas.requests import OCRRequest

TYPE_PREFIXES = {
    "passport": "PAS",
    "national id": "NID",
    "driving license": "DL",
    "proof of address": "ACC",
}
TYPE_SLUGS = {
    "passport": "passport",
    "national id": "national_id",
    "driving license": "driving_license",
    "proof of address": "proof_of_address",
}


def resolve_dataset_dir(requested: Path) -> Path:
    candidates = (
        requested,
        requested / "finpilot_dummy_document_dataset",
        requested / "dummy_database",
        requested / "dummy_database" / "finpilot_dummy_document_dataset",
    )
    for candidate in candidates:
        if (candidate / "manifest.csv").is_file():
            return candidate
    raise FileNotFoundError(
        "Could not find manifest.csv. Expected it in the supplied dataset folder "
        "or in a finpilot_dummy_document_dataset subfolder."
    )


def parse_args() -> argparse.Namespace:
    repo_root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset-dir",
        type=Path,
        default=repo_root / "dummy_database",
        help=(
            "Folder containing manifest.csv (default: repository-root/dummy_database)."
        ),
    )
    parser.add_argument(
        "--format",
        choices=("both", "png", "pdf"),
        default="both",
        help="Which representation to validate.",
    )
    return parser.parse_args()


def validate() -> int:
    args = parse_args()
    dataset_dir = resolve_dataset_dir(args.dataset_dir.resolve())
    ocr_provider = get_ocr_provider()
    if ocr_provider.__class__.__name__ != "TesseractOCRProvider":
        raise RuntimeError(
            "Set OCR_PROVIDER=tesseract before running this dataset validator."
        )
    extraction_provider = TemplateExtractionProvider()
    formats = ("png", "pdf") if args.format == "both" else (args.format,)
    failures: list[str] = []
    successes = 0
    total = 0

    manifest_path = dataset_dir / "manifest.csv"
    with manifest_path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))

    for row in rows:
        document_type = row["document_type"].strip().lower()
        type_key = TYPE_SLUGS.get(document_type)
        prefix = TYPE_PREFIXES.get(document_type)
        if not type_key or not prefix:
            failures.append(f"Unknown manifest document type: {document_type}")
            continue

        sample_number = int(row["sample_number"])
        suffix = f"{sample_number:04d}"
        synthetic_person = row["synthetic_person"].strip()
        expected_first, expected_last = synthetic_person.split(maxsplit=1)
        expected_identifier = f"TEST-{prefix}-{suffix}"
        extraction_provider.set_expected_document_type(row["document_type"])

        for output_format in formats:
            total += 1
            relative_path = row[f"{output_format}_file"]
            file_path = dataset_dir / relative_path
            if not file_path.is_file():
                failures.append(f"Missing file: {file_path}")
                continue
            file_content = file_path.read_bytes()
            mime_type = "image/png" if output_format == "png" else "application/pdf"
            document_id = uuid4()
            try:
                ocr_response = ocr_provider.process(
                    OCRRequest(
                        document_id=document_id,
                        file_reference=f"dataset:{relative_path}",
                        file_name=file_path.name,
                        file_type=mime_type,
                        file_content=file_content,
                    )
                )
                extraction = extraction_provider.extract(
                    document_id=document_id,
                    ocr_text=ocr_response.extracted_text,
                )
            except Exception as exc:  # Report all files in one pass.
                failures.append(f"{relative_path}: {type(exc).__name__}: {exc}")
                continue

            issues: list[str] = []
            if extraction.detected_document_type != type_key:
                issues.append(
                    f"type={extraction.detected_document_type!r}, expected={type_key!r}"
                )
            if any(
                "Document type mismatch" in item
                for item in extraction.validation_warnings
            ):
                issues.append("uploaded document type does not match OCR content")
            if extraction.first_name != expected_first:
                issues.append(
                    f"first_name={extraction.first_name!r}, expected={expected_first!r}"
                )
            if extraction.last_name != expected_last:
                issues.append(
                    f"last_name={extraction.last_name!r}, expected={expected_last!r}"
                )
            if type_key == "proof_of_address":
                actual_identifier = extraction.additional_fields.get("account_number")
                actual_address = extraction.address
                if actual_identifier != expected_identifier:
                    issues.append(
                        "account_number="
                        f"{actual_identifier!r}, expected={expected_identifier!r}"
                    )
                if not actual_address:
                    issues.append("address was not extracted")
                if not extraction.additional_fields.get("statement_date"):
                    issues.append("statement_date was not extracted")
            else:
                if extraction.document_number != expected_identifier:
                    issues.append(
                        f"document_number={extraction.document_number!r}, "
                        f"expected={expected_identifier!r}"
                    )
                if not extraction.date_of_birth:
                    issues.append("date_of_birth was not extracted")
            if extraction.additional_fields.get("is_synthetic_sample") is not True:
                issues.append("fictional sample marker was not detected")

            if issues:
                failures.append(f"{relative_path}: " + "; ".join(issues))
            else:
                successes += 1
                print(f"PASS {relative_path}")

    print(f"\nDataset: {dataset_dir}")
    print(f"Results: {successes}/{total} passed")
    if failures:
        print(f"Failures: {len(failures)}")
        for failure in failures:
            print(f"- {failure}")
        return 1
    print("All selected dataset files passed extraction validation.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(validate())
    except (FileNotFoundError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(2) from exc
