"""Regression tests for async AI quota ordering and interaction states."""

from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.analytics.services.async_analytics_assistant_data_service import (
    AsyncAnalyticsAssistantDataService,
)
from app.rag.async_retrieval import AsyncRetrievalService
from app.schemas.ai_assistant import AIComplianceRequest
from app.schemas.regulatory_assistant import RegulatoryAssistantRequest
from app.services.async_ai_analytics_assistant_service import (
    AsyncAIAnalyticsAssistantService,
)
from app.services.async_ai_compliance_service import AsyncAIComplianceService
from app.services.async_ai_context_service import AsyncAIContextService
from app.services.async_ai_interaction_store import AsyncAIInteractionStore
from app.services.async_ai_prompt_loader import AsyncAIPromptLoader
from app.services.async_ai_usage_service import AsyncAIUsageService
from app.services.async_compliance_service import AsyncComplianceService
from app.services.async_regulatory_assistant_service import (
    AsyncRegulatoryAssistantService,
)
from app.utils.enums import AIFunction, AIInteractionStatus, AIResourceType


@pytest.mark.anyio
async def test_compliance_assistant_checks_quota_before_provider_call() -> None:
    service = AsyncAIComplianceService.__new__(AsyncAIComplianceService)

    service.db = cast(
        AsyncSession,
        SimpleNamespace(info={}),
    )
    service.tenant_id = uuid4()

    build_context_mock = AsyncMock(return_value=({}, AIResourceType.CUSTOMER, uuid4()))
    service.context_service = cast(
        AsyncAIContextService,
        SimpleNamespace(build_context=build_context_mock),
    )

    retrieve_mock = AsyncMock(return_value=[])
    service.retrieval_service = cast(
        AsyncRetrievalService,
        SimpleNamespace(retrieve=retrieve_mock),
    )

    get_prompt_mock = AsyncMock(
        return_value=SimpleNamespace(
            id=uuid4(),
            prompt_text="System prompt",
        )
    )
    service.prompt_loader = cast(
        AsyncAIPromptLoader,
        SimpleNamespace(get_prompt=get_prompt_mock),
    )

    create_pending_mock = AsyncMock()
    service.interactions = cast(
        AsyncAIInteractionStore,
        SimpleNamespace(create_pending=create_pending_mock),
    )

    record_mock = AsyncMock()
    service.usage = cast(
        AsyncAIUsageService,
        SimpleNamespace(record=record_mock),
    )

    request = AIComplianceRequest(
        ai_function=AIFunction.CUSTOMER_SUMMARY,
        customer_id=uuid4(),
        question="Summarize the customer.",
    )

    quota_error = HTTPException(
        status_code=429,
        detail="AI quota exceeded",
    )

    with (
        patch(
            "app.services.async_ai_compliance_service.record_subscription_usage",
            new=AsyncMock(side_effect=quota_error),
        ) as reserve_quota,
        patch(
            "app.services.async_ai_compliance_service.get_async_ai_provider"
        ) as get_provider,
    ):
        with pytest.raises(HTTPException) as exc_info:
            await service.ask(request, user_id=uuid4())

    assert exc_info.value.status_code == 429

    reserve_quota.assert_awaited_once_with(
        service.db,
        service.tenant_id,
        "ai_requests",
    )

    retrieve_mock.assert_not_awaited()
    create_pending_mock.assert_not_awaited()
    get_provider.assert_not_called()


@pytest.mark.anyio
async def test_analytics_assistant_checks_quota_before_provider_call() -> None:
    service = AsyncAIAnalyticsAssistantService.__new__(AsyncAIAnalyticsAssistantService)

    service.db = cast(
        AsyncSession,
        SimpleNamespace(info={}),
    )
    service.tenant_id = uuid4()

    get_data_mock = AsyncMock(
        return_value=SimpleNamespace(
            context={},
            supporting_data=[],
        )
    )
    service.data_service = cast(
        AsyncAnalyticsAssistantDataService,
        SimpleNamespace(get_data=get_data_mock),
    )

    retrieve_mock = AsyncMock(return_value=[])
    service.retrieval_service = cast(
        AsyncRetrievalService,
        SimpleNamespace(retrieve=retrieve_mock),
    )

    get_prompt_mock = AsyncMock(
        return_value=SimpleNamespace(
            id=uuid4(),
            prompt_text="System prompt",
        )
    )
    service.prompt_loader = cast(
        AsyncAIPromptLoader,
        SimpleNamespace(get_prompt=get_prompt_mock),
    )

    create_pending_mock = AsyncMock()
    service.interactions = cast(
        AsyncAIInteractionStore,
        SimpleNamespace(create_pending=create_pending_mock),
    )

    record_mock = AsyncMock()
    service.usage = cast(
        AsyncAIUsageService,
        SimpleNamespace(record=record_mock),
    )

    quota_error = HTTPException(
        status_code=429,
        detail="AI quota exceeded",
    )

    with (
        patch(
            (
                "app.services.async_ai_analytics_assistant_service."
                "record_subscription_usage"
            ),
            new=AsyncMock(side_effect=quota_error),
        ) as reserve_quota,
        patch(
            "app.services.async_ai_analytics_assistant_service.get_async_ai_provider"
        ) as get_provider,
    ):
        with pytest.raises(HTTPException) as exc_info:
            await service.ask(
                question="How many customers are pending verification this month?",
                user_id=uuid4(),
            )

    assert exc_info.value.status_code == 429

    reserve_quota.assert_awaited_once_with(
        service.db,
        service.tenant_id,
        "ai_requests",
    )

    retrieve_mock.assert_not_awaited()
    create_pending_mock.assert_not_awaited()
    get_provider.assert_not_called()


@pytest.mark.anyio
async def test_regulatory_assistant_checks_quota_before_retrieval_or_provider() -> None:
    service = AsyncRegulatoryAssistantService.__new__(AsyncRegulatoryAssistantService)

    service.db = cast(
        AsyncSession,
        SimpleNamespace(info={}),
    )
    service.tenant_id = uuid4()
    service.user_id = uuid4()

    retrieve_mock = AsyncMock(return_value=[])
    service.retrieval_service = cast(
        AsyncRetrievalService,
        SimpleNamespace(retrieve=retrieve_mock),
    )

    service.prompt_loader = cast(
        AsyncAIPromptLoader,
        SimpleNamespace(),
    )

    usage_record_mock = AsyncMock()
    service.usage = cast(
        AsyncAIUsageService,
        SimpleNamespace(record=usage_record_mock),
    )

    quota_error = HTTPException(
        status_code=429,
        detail="AI quota exceeded",
    )

    with (
        patch(
            "app.services.async_regulatory_assistant_service.record_subscription_usage",
            new=AsyncMock(side_effect=quota_error),
        ) as reserve_quota,
        patch(
            "app.services.async_regulatory_assistant_service.get_async_ai_provider"
        ) as get_provider,
    ):
        with pytest.raises(HTTPException) as exc_info:
            await service.ask(
                RegulatoryAssistantRequest(question="What is our KYC policy?")
            )

    assert exc_info.value.status_code == 429

    reserve_quota.assert_awaited_once_with(
        service.db,
        service.tenant_id,
        "ai_requests",
    )

    retrieve_mock.assert_not_awaited()
    get_provider.assert_not_called()


@pytest.mark.anyio
async def test_regulatory_no_source_abstention_is_metered_once() -> None:
    service = AsyncRegulatoryAssistantService.__new__(AsyncRegulatoryAssistantService)

    service.db = cast(
        AsyncSession,
        SimpleNamespace(info={}),
    )
    service.tenant_id = uuid4()
    service.user_id = uuid4()

    retrieve_mock = AsyncMock(return_value=[])
    service.retrieval_service = cast(
        AsyncRetrievalService,
        SimpleNamespace(retrieve=retrieve_mock),
    )

    service.prompt_loader = cast(
        AsyncAIPromptLoader,
        SimpleNamespace(),
    )

    usage_record_mock = AsyncMock()
    service.usage = cast(
        AsyncAIUsageService,
        SimpleNamespace(record=usage_record_mock),
    )

    with (
        patch(
            "app.services.async_regulatory_assistant_service.record_subscription_usage",
            new=AsyncMock(),
        ) as reserve_quota,
        patch(
            "app.services.async_regulatory_assistant_service.get_async_ai_provider"
        ) as get_provider,
    ):
        response = await service.ask(
            RegulatoryAssistantRequest(question="What is our KYC policy?")
        )

    assert response.source_count == 0

    reserve_quota.assert_awaited_once()

    usage_record_mock.assert_awaited_once()

    usage_call = usage_record_mock.await_args
    assert usage_call is not None
    assert usage_call.kwargs["meter_subscription"] is False

    get_provider.assert_not_called()


@pytest.mark.anyio
async def test_compliance_interaction_stays_completed_when_usage_log_fails() -> None:
    service = AsyncAIComplianceService.__new__(AsyncAIComplianceService)

    service.db = cast(AsyncSession, SimpleNamespace(info={}))
    service.tenant_id = uuid4()

    build_context_mock = AsyncMock(return_value=({}, AIResourceType.CUSTOMER, uuid4()))
    service.context_service = cast(
        AsyncAIContextService,
        SimpleNamespace(build_context=build_context_mock),
    )

    retrieve_mock = AsyncMock(return_value=[])
    service.retrieval_service = cast(
        AsyncRetrievalService,
        SimpleNamespace(retrieve=retrieve_mock),
    )

    prompt_id = uuid4()
    get_prompt_mock = AsyncMock(
        return_value=SimpleNamespace(
            id=prompt_id,
            prompt_text="System prompt",
        )
    )
    service.prompt_loader = cast(
        AsyncAIPromptLoader,
        SimpleNamespace(get_prompt=get_prompt_mock),
    )

    interaction = SimpleNamespace(
        id=uuid4(),
        ai_function=AIFunction.CUSTOMER_SUMMARY,
        prompt_id=prompt_id,
        status=AIInteractionStatus.PENDING,
    )

    async def mark_completed(item: Any, **_kwargs: Any) -> Any:
        item.status = AIInteractionStatus.COMPLETED
        return item

    create_pending_mock = AsyncMock(return_value=interaction)
    mark_completed_mock = AsyncMock(side_effect=mark_completed)
    mark_failed_mock = AsyncMock()

    service.interactions = cast(
        AsyncAIInteractionStore,
        SimpleNamespace(
            create_pending=create_pending_mock,
            mark_completed=mark_completed_mock,
            mark_failed=mark_failed_mock,
        ),
    )

    usage_record_mock = AsyncMock(side_effect=RuntimeError("usage log unavailable"))
    service.usage = cast(
        AsyncAIUsageService,
        SimpleNamespace(record=usage_record_mock),
    )

    ai_response = SimpleNamespace(
        structured_data={
            "summary": "Customer summary",
            "customer_status": "verified",
            "missing_documents": [],
            "findings": [],
            "recommendation": "Continue routine monitoring.",
            "confidence": 0.9,
        },
        content="Customer summary",
        provider_name="mock",
        request_id=None,
        input_tokens=10,
        output_tokens=20,
    )

    class FakeAI:
        async def generate(self, _request: Any) -> Any:
            return ai_response

    class FakeAIContext:
        async def __aenter__(self) -> Any:
            return FakeAI()

        async def __aexit__(self, *_args: Any) -> None:
            return None

    request = AIComplianceRequest(
        ai_function=AIFunction.CUSTOMER_SUMMARY,
        question="Summarize the customer.",
        customer_id=uuid4(),
    )

    with (
        patch(
            "app.services.async_ai_compliance_service.record_subscription_usage",
            new=AsyncMock(),
        ),
        patch(
            "app.services.async_ai_compliance_service.get_async_ai_provider",
            return_value=object(),
        ),
        patch(
            "app.services.async_ai_compliance_service.AsyncAIService",
            return_value=FakeAIContext(),
        ),
    ):
        response = await service.ask(request, user_id=uuid4())

    assert response.status == AIInteractionStatus.COMPLETED
    assert interaction.status == AIInteractionStatus.COMPLETED

    mark_completed_mock.assert_awaited_once()
    mark_failed_mock.assert_not_awaited()

    usage_call = usage_record_mock.await_args
    assert usage_call is not None
    usage_kwargs = usage_call.kwargs

    assert usage_kwargs["meter_subscription"] is False


@pytest.mark.anyio
async def test_analytics_interaction_stays_completed_when_usage_log_fails() -> None:
    service = AsyncAIAnalyticsAssistantService.__new__(AsyncAIAnalyticsAssistantService)

    service.db = cast(AsyncSession, SimpleNamespace(info={}))
    service.tenant_id = uuid4()

    get_data_mock = AsyncMock(
        return_value=SimpleNamespace(
            context={},
            supporting_data=[],
        )
    )
    service.data_service = cast(
        AsyncAnalyticsAssistantDataService,
        SimpleNamespace(get_data=get_data_mock),
    )

    service.retrieval_service = None

    prompt_id = uuid4()
    get_prompt_mock = AsyncMock(
        return_value=SimpleNamespace(
            id=prompt_id,
            prompt_text="System prompt",
        )
    )
    service.prompt_loader = cast(
        AsyncAIPromptLoader,
        SimpleNamespace(get_prompt=get_prompt_mock),
    )

    interaction = SimpleNamespace(
        id=uuid4(),
        ai_function=AIFunction.ANALYTICS_ASSISTANT,
        prompt_id=prompt_id,
        status=AIInteractionStatus.PENDING,
    )

    async def mark_completed(item: Any, **_kwargs: Any) -> Any:
        item.status = AIInteractionStatus.COMPLETED
        return item

    create_pending_mock = AsyncMock(return_value=interaction)
    mark_completed_mock = AsyncMock(side_effect=mark_completed)
    mark_failed_mock = AsyncMock()

    service.interactions = cast(
        AsyncAIInteractionStore,
        SimpleNamespace(
            create_pending=create_pending_mock,
            mark_completed=mark_completed_mock,
            mark_failed=mark_failed_mock,
        ),
    )

    usage_record_mock = AsyncMock(side_effect=RuntimeError("usage log unavailable"))
    service.usage = cast(
        AsyncAIUsageService,
        SimpleNamespace(record=usage_record_mock),
    )

    ai_response = SimpleNamespace(
        structured_data={
            "summary": "Verification volume increased.",
            "suggested_insights": ["Review the increased pending queue."],
            "confidence": 0.9,
        },
        content="Verification volume increased.",
        provider_name="mock",
        request_id=None,
        input_tokens=10,
        output_tokens=20,
    )

    class FakeAI:
        async def generate(self, _request: Any) -> Any:
            return ai_response

    class FakeAIContext:
        async def __aenter__(self) -> Any:
            return FakeAI()

        async def __aexit__(self, *_args: Any) -> None:
            return None

    with (
        patch(
            (
                "app.services.async_ai_analytics_assistant_service."
                "record_subscription_usage"
            ),
            new=AsyncMock(),
        ),
        patch(
            "app.services.async_ai_analytics_assistant_service.get_async_ai_provider",
            return_value=object(),
        ),
        patch(
            "app.services.async_ai_analytics_assistant_service.AsyncAIService",
            return_value=FakeAIContext(),
        ),
    ):
        response = await service.ask(
            question="How many customers are pending verification this month?",
            user_id=uuid4(),
        )

    assert response.status == AIInteractionStatus.COMPLETED
    assert interaction.status == AIInteractionStatus.COMPLETED

    mark_completed_mock.assert_awaited_once()
    mark_failed_mock.assert_not_awaited()

    usage_call = usage_record_mock.await_args
    assert usage_call is not None
    usage_kwargs = usage_call.kwargs

    assert usage_kwargs["meter_subscription"] is False


def test_async_compliance_service_rejects_conflicting_session_tenant() -> None:
    active_tenant_id = uuid4()
    requested_tenant_id = uuid4()
    db = cast(
        AsyncSession,
        SimpleNamespace(info={"tenant_id": active_tenant_id}),
    )

    with pytest.raises(ValueError, match="does not match the active session tenant"):
        AsyncComplianceService(db, requested_tenant_id)
