from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from pydantic import BaseModel, EmailStr, Field

from app.core.async_dependencies import get_async_customer_service
from app.core.async_security import require_async_roles
from app.core.responses import APIResponse
from app.schemas.customer import (
    CustomerCreate,
    CustomerListResponse,
    CustomerResponse,
    CustomerSortField,
    CustomerStatusUpdate,
    CustomerUpdate,
)
from app.services.async_customer_service import AsyncCustomerService
from app.utils.constants import DEFAULT_PAGE, DEFAULT_PAGE_SIZE
from app.utils.enums import CustomerStatus, UserRole

router = APIRouter(prefix="/api/v1/customers", tags=["Customers"])


class CustomerArchiveRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)


@router.post(
    "",
    response_model=APIResponse[CustomerResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Create customer",
    description="Creates a new customer.",
)
async def create_customer(
    request: Request,
    customer_data: CustomerCreate,
    service: AsyncCustomerService = Depends(get_async_customer_service),
    current_user: dict[str, Any] = Depends(
        require_async_roles(
            UserRole.ADMINISTRATOR,
            UserRole.CUSTOMER_ONBOARDING_OFFICER,
            resource_type="customer",
        )
    ),
) -> APIResponse[CustomerResponse]:
    customer = await service.create_customer(
        customer_data=customer_data,
        created_by=UUID(current_user["sub"]),
        email=current_user["email"],
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    return APIResponse(
        success=True,
        message="Customer created successfully.",
        data=CustomerResponse.model_validate(customer),
    )


@router.put(
    "/{customer_id}",
    response_model=APIResponse[CustomerResponse],
    status_code=status.HTTP_200_OK,
    summary="Update customer",
    description=(
        "Updates customer profile information. Customer Onboarding Officers may "
        "update profile fields while performing staff-assisted onboarding; only "
        "Administrators can change customer lifecycle status."
    ),
)
async def update_customer(
    request: Request,
    customer_id: UUID,
    customer_data: CustomerUpdate,
    service: AsyncCustomerService = Depends(get_async_customer_service),
    current_user: dict[str, Any] = Depends(
        require_async_roles(
            UserRole.ADMINISTRATOR,
            UserRole.CUSTOMER_ONBOARDING_OFFICER,
            resource_type="customer",
        )
    ),
) -> APIResponse[CustomerResponse]:
    customer = await service.update_customer(
        customer_id=customer_id,
        customer_data=customer_data,
        updated_by=UUID(current_user["sub"]),
        email=current_user["email"],
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    return APIResponse(
        success=True,
        message="Customer updated successfully.",
        data=CustomerResponse.model_validate(customer),
    )


@router.patch(
    "/{customer_id}/status",
    response_model=APIResponse[CustomerResponse],
    status_code=status.HTTP_200_OK,
    summary="Change customer status",
    description="Changes the status of an existing customer.",
)
async def update_customer_status(
    request: Request,
    customer_id: UUID,
    status_data: CustomerStatusUpdate,
    service: AsyncCustomerService = Depends(get_async_customer_service),
    current_user: dict[str, Any] = Depends(
        require_async_roles(UserRole.ADMINISTRATOR, resource_type="customer")
    ),
) -> APIResponse[CustomerResponse]:
    customer = await service.update_status(
        customer_id=customer_id,
        new_status=status_data.status,
        changed_by=UUID(current_user["sub"]),
        email=current_user["email"],
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    return APIResponse(
        success=True,
        message="Customer status updated successfully.",
        data=CustomerResponse.model_validate(customer),
    )


@router.post(
    "/{customer_id}/archive",
    response_model=APIResponse[CustomerResponse],
    status_code=status.HTTP_200_OK,
    summary="Archive customer",
    description=(
        "Hides the customer from the default list without deleting evidence. "
        "Blocked while an onboarding workflow is in progress or an open "
        "compliance case exists."
    ),
)
async def archive_customer(
    request: Request,
    customer_id: UUID,
    payload: CustomerArchiveRequest | None = None,
    service: AsyncCustomerService = Depends(get_async_customer_service),
    current_user: dict[str, Any] = Depends(
        require_async_roles(UserRole.ADMINISTRATOR, resource_type="customer")
    ),
) -> APIResponse[CustomerResponse]:
    customer = await service.archive_customer(
        customer_id=customer_id,
        archived_by=UUID(current_user["sub"]),
        email=current_user["email"],
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
        reason=payload.reason if payload else None,
    )
    return APIResponse(
        success=True,
        message="Customer archived successfully.",
        data=CustomerResponse.model_validate(customer),
    )


@router.delete(
    "/{customer_id}",
    response_model=APIResponse[None],
    status_code=status.HTTP_200_OK,
    summary="Delete an empty customer profile",
    description=(
        "Deletes a NEW customer that has no workflow, verification, document, "
        "compliance, risk, or audit records. Returns 400 with the blocking "
        "records otherwise; archive the customer in that case."
    ),
)
async def delete_customer(
    request: Request,
    customer_id: UUID,
    service: AsyncCustomerService = Depends(get_async_customer_service),
    current_user: dict[str, Any] = Depends(
        require_async_roles(UserRole.ADMINISTRATOR, resource_type="customer")
    ),
) -> APIResponse[None]:
    await service.delete_customer(
        customer_id=customer_id,
        deleted_by=UUID(current_user["sub"]),
        email=current_user["email"],
        ip_address=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )
    return APIResponse(
        success=True,
        message="Customer deleted successfully.",
        data=None,
    )


@router.get(
    "",
    response_model=APIResponse[CustomerListResponse],
    status_code=status.HTTP_200_OK,
    summary="Search customers",
    description=(
        "Searches customers by ID, name, phone number, or email with pagination, "
        "filtering, and sorting."
    ),
)
async def search_customers(
    customer_id: UUID | None = Query(
        default=None, description="Filter by customer ID."
    ),
    name: str | None = Query(
        default=None, description="Search by first, middle, or last name."
    ),
    phone_number: str | None = Query(
        default=None, description="Search by phone number."
    ),
    email: EmailStr | None = Query(
        default=None, description="Filter by email address."
    ),
    status: CustomerStatus | None = Query(default=None),
    include_archived: bool = Query(default=False),
    page: int = Query(default=DEFAULT_PAGE),
    page_size: int = Query(default=DEFAULT_PAGE_SIZE),
    sort_by: str = Query(default=CustomerSortField.CREATED_AT),
    sort_order: str = Query(default="desc", pattern="^(asc|desc)$"),
    service: AsyncCustomerService = Depends(get_async_customer_service),
    _: dict[str, Any] = Depends(
        require_async_roles(
            UserRole.ADMINISTRATOR,
            UserRole.COMPLIANCE_OFFICER,
            UserRole.CUSTOMER_ONBOARDING_OFFICER,
            resource_type="customer",
        )
    ),
) -> APIResponse[CustomerListResponse]:
    result = await service.search_customers(
        customer_id=customer_id,
        name=name,
        phone_number=phone_number,
        email=str(email) if email is not None else None,
        status=status,
        include_archived=include_archived,
        page=page,
        page_size=page_size,
        sort_by=sort_by,
        sort_order=sort_order,
    )
    return APIResponse(
        success=True,
        message="Customers retrieved successfully.",
        data=result,
    )


@router.get(
    "/{customer_id}",
    response_model=APIResponse[CustomerResponse],
    status_code=status.HTTP_200_OK,
    summary="Get customer",
    description="Retrieves a customer by ID.",
)
async def get_customer(
    customer_id: UUID,
    service: AsyncCustomerService = Depends(get_async_customer_service),
    _: dict[str, Any] = Depends(
        require_async_roles(
            UserRole.ADMINISTRATOR,
            UserRole.COMPLIANCE_OFFICER,
            UserRole.REVIEWER,
            UserRole.CUSTOMER_ONBOARDING_OFFICER,
            resource_type="customer",
        )
    ),
) -> APIResponse[CustomerResponse]:
    customer = await service.get_customer(customer_id)
    return APIResponse(
        success=True,
        message="Customer retrieved successfully.",
        data=CustomerResponse.model_validate(customer),
    )
