"""Async customer-document workflows."""

from uuid import UUID

from fastapi import UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.models.customer import Customer
from app.models.customer_audit_log import CustomerAuditLog
from app.models.document import CustomerDocument
from app.models.document_extraction import DocumentExtraction
from app.models.verification_case import IdentityVerificationCase
from app.models.verification_document_type import VerificationDocumentType
from app.repositories.async_document_repository import AsyncCustomerDocumentRepository
from app.services.async_audit_service import AsyncAuditService
from app.services.async_file_service import AsyncFileService, bind_async_tenant
from app.services.async_tenant_access_audit import deny_tenant_access
from app.services.document_validation import DocumentValidationService
from app.storages.base_storage import BaseStorage
from app.utils.constants import DOCUMENT_ALLOWED_FILE_TYPES
from app.utils.enums import (
    AuditEventType,
    DocumentStatus,
    ExtractionReviewStatus,
    ExtractionStatus,
)
from app.utils.errors import bad_request, not_found


def _enum_value(value: object) -> object:
    return getattr(value, "value", value)


def should_supersede_document(
    document_status: object,
    extraction_status: object | None,
    review_status: object | None,
) -> bool:
    """Return whether a same-type replacement makes an earlier upload obsolete."""
    if _enum_value(document_status) in {
        DocumentStatus.REJECTED.value,
        DocumentStatus.EXPIRED.value,
    }:
        return True
    if extraction_status is None and review_status is None:
        return False
    return (
        _enum_value(extraction_status) == ExtractionStatus.FAILED.value
        or _enum_value(review_status) == ExtractionReviewStatus.REJECTED.value
    )


class AsyncDocumentService:
    """Customer-document service backed by one tenant-bound AsyncSession."""

    def __init__(
        self,
        db: AsyncSession,
        storage: BaseStorage,
        *,
        tenant_id: UUID,
        actor_user_id: UUID | None = None,
        actor_email: str | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> None:
        bind_async_tenant(
            db,
            tenant_id,
            user_id=actor_user_id,
            email=actor_email,
            ip_address=ip_address,
            user_agent=user_agent,
        )
        self.db = db
        self.tenant_id = tenant_id
        self.actor_user_id = actor_user_id
        self.actor_email = actor_email
        self.ip_address = ip_address
        self.user_agent = user_agent
        self.repository = AsyncCustomerDocumentRepository(db, tenant_id)
        self.audit_service = AsyncAuditService(db)
        self.file_service = AsyncFileService(
            db,
            storage,
            tenant_id=tenant_id,
            actor_user_id=actor_user_id,
            actor_email=actor_email,
            ip_address=ip_address,
            user_agent=user_agent,
        )
        self.storage = storage

    async def upload_document(
        self,
        customer_id: UUID,
        verification_case_id: UUID,
        document_type_id: UUID,
        file: UploadFile,
        user_id: UUID,
        email: str,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> CustomerDocument:
        customer = await self.db.scalar(
            select(Customer).where(
                Customer.id == customer_id,
                Customer.tenant_id == self.tenant_id,
            )
        )
        if customer is None:
            await deny_tenant_access(
                self.db,
                user_id=self.actor_user_id,
                email=email,
                ip_address=ip_address,
                user_agent=user_agent,
                resource_type="customer",
                resource_id=customer_id,
                resource_name="Customer",
            )

        verification_case = await self.db.scalar(
            select(IdentityVerificationCase).where(
                IdentityVerificationCase.id == verification_case_id,
                IdentityVerificationCase.customer_id == customer_id,
                IdentityVerificationCase.tenant_id == self.tenant_id,
            )
        )
        if verification_case is None:
            await deny_tenant_access(
                self.db,
                user_id=self.actor_user_id,
                email=email,
                ip_address=ip_address,
                user_agent=user_agent,
                resource_type="verification_case",
                resource_id=verification_case_id,
                resource_name="Verification case",
            )

        document_type = await self.db.scalar(
            select(VerificationDocumentType).where(
                VerificationDocumentType.id == document_type_id
            )
        )
        if document_type is None:
            raise not_found("Verification document type")
        if not document_type.is_active:
            raise bad_request("Verification document type is inactive.")

        DocumentValidationService.validate_document_type(document_type_id)
        file_record = await self.file_service.upload_file(
            file=file,
            uploaded_by=user_id,
            email=email,
            module="verification",
            folder=str(customer_id),
            commit=False,
            allowed_file_types=DOCUMENT_ALLOWED_FILE_TYPES,
            ip_address=ip_address,
            user_agent=user_agent,
        )
        storage_path = file_record.storage_path

        try:
            document = CustomerDocument(
                customer_id=customer_id,
                tenant_id=self.tenant_id,
                verification_case_id=verification_case_id,
                document_type_id=document_type_id,
                file_reference=str(file_record.id),
                file_name=file_record.original_filename,
                file_type=file_record.content_type,
                file_size=file_record.file_size,
                status=DocumentStatus.UPLOADED,
                uploaded_by=user_id,
            )
            document = await self.repository.create(document)
            await self.db.flush()

            # Replace only failed/rejected evidence of the same type in the same
            # verification case. Historical rows and stored files are retained.
            prior_result = await self.db.scalars(
                select(CustomerDocument)
                .where(
                    CustomerDocument.tenant_id == self.tenant_id,
                    CustomerDocument.customer_id == customer_id,
                    CustomerDocument.verification_case_id == verification_case_id,
                    CustomerDocument.document_type_id == document_type_id,
                    CustomerDocument.id != document.id,
                    CustomerDocument.status != DocumentStatus.SUPERSEDED,
                )
                .order_by(
                    CustomerDocument.created_at.desc(),
                    CustomerDocument.id.desc(),
                )
                .with_for_update()
            )
            prior_documents = list(prior_result.all())
            if prior_documents:
                prior_ids = [item.id for item in prior_documents]
                extraction_result = await self.db.scalars(
                    select(DocumentExtraction)
                    .where(
                        DocumentExtraction.tenant_id == self.tenant_id,
                        DocumentExtraction.document_id.in_(prior_ids),
                    )
                    .order_by(
                        DocumentExtraction.document_id.asc(),
                        DocumentExtraction.created_at.desc(),
                        DocumentExtraction.id.desc(),
                    )
                )
                latest: dict[UUID, DocumentExtraction] = {}
                for extraction_re in extraction_result.all():
                    latest.setdefault(extraction_re.document_id, extraction_re)

                for old_document in prior_documents:
                    extraction = latest.get(old_document.id)
                    if not should_supersede_document(
                        old_document.status,
                        extraction.status if extraction else None,
                        extraction.review_status if extraction else None,
                    ):
                        continue
                    old_status = _enum_value(old_document.status)
                    old_document.status = DocumentStatus.SUPERSEDED
                    self.db.add(
                        CustomerAuditLog(
                            tenant_id=self.tenant_id,
                            customer_id=customer_id,
                            user_id=user_id,
                            resource_type="customer_document",
                            resource_id=old_document.id,
                            action="SUPERSEDE DOCUMENT",
                            old_value={"status": str(old_status)},
                            new_value={
                                "status": DocumentStatus.SUPERSEDED.value,
                                "replaced_by_document_id": str(document.id),
                            },
                        )
                    )

            self.db.add(
                CustomerAuditLog(
                    tenant_id=self.tenant_id,
                    customer_id=customer_id,
                    user_id=user_id,
                    resource_type="customer_document",
                    resource_id=document.id,
                    action="UPLOAD DOCUMENT",
                    old_value=None,
                    new_value={
                        "verification_case_id": str(verification_case_id),
                        "document_type_id": str(document_type_id),
                        "file_reference": str(file_record.id),
                        "file_name": file_record.original_filename,
                        "file_type": file_record.content_type,
                        "file_size": file_record.file_size,
                        "status": document.status.value,
                    },
                )
            )
            await self.db.flush()
            await self.audit_service.log_event(
                event_type=AuditEventType.CUSTOMER_DOCUMENT_CREATED,
                user_id=user_id,
                email=email,
                ip_address=ip_address,
                user_agent=user_agent,
                resource_type="customer_document",
                resource_id=document.id,
            )
            await self.db.commit()
            await self.db.refresh(document)
            return document
        except Exception:
            await self.db.rollback()
            try:
                exists = await run_in_threadpool(self.storage.exists, storage_path)
                if exists:
                    await run_in_threadpool(self.storage.delete, storage_path)
            except Exception:
                pass
            raise

    async def get_documents_by_customer(
        self,
        customer_id: UUID,
    ) -> list[CustomerDocument]:
        customer = await self.db.scalar(
            select(Customer).where(
                Customer.id == customer_id,
                Customer.tenant_id == self.tenant_id,
            )
        )
        if customer is None:
            await deny_tenant_access(
                self.db,
                user_id=self.actor_user_id,
                email=self.actor_email,
                ip_address=self.ip_address,
                user_agent=self.user_agent,
                resource_type="customer",
                resource_id=customer_id,
                resource_name="Customer",
            )
        return await self.repository.get_by_customer_id(customer_id)

    async def get_documents_by_case(
        self,
        customer_id: UUID,
        verification_case_id: UUID,
    ) -> list[CustomerDocument]:
        verification_case = await self.db.scalar(
            select(IdentityVerificationCase).where(
                IdentityVerificationCase.id == verification_case_id,
                IdentityVerificationCase.customer_id == customer_id,
                IdentityVerificationCase.tenant_id == self.tenant_id,
            )
        )
        if verification_case is None:
            await deny_tenant_access(
                self.db,
                user_id=self.actor_user_id,
                email=self.actor_email,
                ip_address=self.ip_address,
                user_agent=self.user_agent,
                resource_type="verification_case",
                resource_id=verification_case_id,
                resource_name="Verification case",
            )
        return await self.repository.get_by_verification_case_id(verification_case_id)

    async def get_document(
        self,
        customer_id: UUID,
        verification_case_id: UUID,
        document_id: UUID,
    ) -> CustomerDocument:
        document = await self.repository.get_by_id_and_case(
            document_id=document_id,
            customer_id=customer_id,
            verification_case_id=verification_case_id,
        )
        if document is None:
            await deny_tenant_access(
                self.db,
                user_id=self.actor_user_id,
                email=self.actor_email,
                ip_address=self.ip_address,
                user_agent=self.user_agent,
                resource_type="customer_document",
                resource_id=document_id,
                resource_name="Customer Document",
            )
        return document
