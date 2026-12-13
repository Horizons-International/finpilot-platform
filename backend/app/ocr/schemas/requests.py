from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class OCRRequest:
    document_id: UUID
    file_reference: str
    file_name: str
    file_type: str
    # Loaded through the tenant-scoped async file service; never a caller path.
    file_content: bytes | None = None
