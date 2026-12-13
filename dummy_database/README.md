# FinPilot synthetic document dataset

This archive contains **20 fictional document samples**: five for each of the four document types currently seeded by FinPilot, in both PNG and PDF formats (**40 files total**).

## Included document types

| Document type | Verification category | Samples | PNG | PDF |
|---|---|---:|---:|---:|
| Passport | IDENTITY | 5 | 5 | 5 |
| National ID | IDENTITY | 5 | 5 | 5 |
| Driving License | IDENTITY | 5 | 5 | 5 |
| Proof of Address | ADDRESS | 5 | 5 | 5 |

## Folder structure

Each document type has `png/` and `pdf/` subfolders. Each PNG has a matching PDF with the same visual content. The PDFs are image-based, scanned-page style files, to exercise OCR rather than only native PDF text extraction.

## Test-data safeguards

- All people, numbers, providers, account references, and addresses are fictional.
- Every document is visibly marked **FICTIONAL SAMPLE - NOT VALID**.
- The identity samples are mock information sheets, not replicas of government-issued documents.
- No official emblems, seals, barcodes, QR codes, or machine-readable passport zones are included.
- `support@example.invalid` uses the reserved `.invalid` domain.

## Suggested FinPilot use

1. Ensure the four document types are active in **Verification Document Types**.
2. Create or select a test customer and verification case.
3. Upload one file from the matching document-type folder.
4. Run OCR and compare the captured text against `manifest.csv` and the visible fields.
5. Repeat with the corresponding PDF to check the scanned-PDF path.

The `manifest.csv` maps each sample to its person, type, category, and matching PNG/PDF paths. These are test fixtures only and should not be used as real customer evidence or in production workflows.
