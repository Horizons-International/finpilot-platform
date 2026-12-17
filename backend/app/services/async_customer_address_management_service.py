"""Address deletion with tenant scoping, audit history and primary reassignment."""

from uuid import UUID

from sqlalchemy import select

from app.models.customer_address import CustomerAddress
from app.services.async_customer_supporting_service import AsyncCustomerAddressService
from app.utils.errors import not_found


class AsyncCustomerAddressManagementService(AsyncCustomerAddressService):
    """Extend the existing address service with safe address deletion."""

    async def delete_address(
        self,
        customer_id: UUID,
        address_id: UUID,
        deleted_by: UUID,
    ) -> None:
        await self._require_customer(customer_id)

        result = await self.db.scalars(
            select(CustomerAddress)
            .where(
                CustomerAddress.tenant_id == self.tenant_id,
                CustomerAddress.customer_id == customer_id,
            )
            .order_by(CustomerAddress.created_at.asc())
            .with_for_update()
        )
        addresses = list(result.all())
        address = next((item for item in addresses if item.id == address_id), None)
        if address is None:
            raise not_found("Customer address")

        old_value = {
            field: getattr(address, field)
            for field in (
                "address_line_1",
                "address_line_2",
                "city",
                "state",
                "country",
                "postal_code",
                "address_type",
                "is_primary",
            )
        }

        # Keep a primary address whenever another address remains. The oldest
        # remaining address is promoted so deleting the current primary does
        # not leave a customer with addresses but no primary address.
        if address.is_primary:
            replacement = next(
                (item for item in addresses if item.id != address.id),
                None,
            )
            if replacement is not None:
                replacement.is_primary = True
                await self._field_audit(
                    customer_id=customer_id,
                    actor_id=deleted_by,
                    resource_type="address",
                    resource_id=replacement.id,
                    action="SET PRIMARY ADDRESS",
                    old_value=False,
                    new_value=True,
                )

        await self._field_audit(
            customer_id=customer_id,
            actor_id=deleted_by,
            resource_type="address",
            resource_id=address.id,
            action="DELETE ADDRESS",
            old_value=old_value,
            new_value=None,
        )
        await self.db.delete(address)
        await self.db.commit()
