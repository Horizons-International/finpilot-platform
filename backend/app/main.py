import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.concurrency import run_in_threadpool
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.ai_assistant import router as ai_assistant_router
from app.api.ai_model_metrics import router as ai_model_metrics_router
from app.api.ai_prompts import router as ai_prompts_router
from app.api.ai_risk_recommendations import router as ai_risk_recommendations_router
from app.api.ai_usage import router as ai_usage_router
from app.api.aml_investigation_assistant import (
    router as aml_investigation_assistant_router,
)
from app.api.aml_rules import router as aml_rules_router
from app.api.api_keys import router as api_keys_router
from app.api.audit_events import router as audit_events_router
from app.api.audit_logs import router as audit_logs_router
from app.api.auth import router as auth_router
from app.api.billing import router as billing_router
from app.api.branch_fast_track import router as branch_fast_track_router
from app.api.case_priorities import router as case_priorities_router
from app.api.compliance_analytics import router as compliance_analytics_router
from app.api.compliance_cases import router as compliance_cases_router
from app.api.compliance_documents import router as compliance_documents_router
from app.api.customer_addresses import router as customer_addresses_router
from app.api.customer_analytics import router as customer_analytics_router
from app.api.customer_audit_logs import router as customer_audit_logs_router
from app.api.customer_contacts import router as customer_contacts_router
from app.api.customer_feedback import router as customer_feedback_router
from app.api.customer_onboarding import router as customer_onboarding_router
from app.api.customer_risk_profiles import router as customer_risk_profiles_router
from app.api.customer_success import router as customer_success_router
from app.api.customers import router as customer_router
from app.api.dashboard import router as dashboard_router
from app.api.data_protection import router as data_protection_router
from app.api.developer_portal import router as developer_portal_router
from app.api.document_fraud_analysis import router as document_fraud_analysis_router
from app.api.document_review import router as document_review_router
from app.api.documents import router as documents_router
from app.api.entity_intelligence import router as entity_intelligence_router
from app.api.executive_dashboard import router as executive_dashboard_router
from app.api.extraction import router as extraction_router
from app.api.files import router as files_router
from app.api.health import router as health_router
from app.api.implementation_workspaces import router as implementation_workspaces_router
from app.api.integration_management import router as integration_management_router
from app.api.integrations import router as integrations_router
from app.api.investigation_notes import router as investigation_notes_router
from app.api.knowledge_documents import router as knowledge_documents_router
from app.api.metrics import router as metrics_router
from app.api.notifications import router as notifications_router
from app.api.ocr import router as ocr_router
from app.api.onboarding_verification_approval import (
    router as onboarding_verification_approval_router,
)
from app.api.operations_analytics import router as operations_analytics_router
from app.api.organizations import router as organizations_router
from app.api.partner_onboarding import router as partner_onboarding_router
from app.api.product_usage_analytics import router as product_usage_analytics_router
from app.api.profile import router as profile_router
from app.api.rag import router as rag_router
from app.api.report_exports import router as report_exports_router
from app.api.reports import router as reports_router
from app.api.risk_predictions import router as risk_predictions_router
from app.api.risk_score_thresholds import router as risk_score_thresholds_router
from app.api.risk_scoring import router as risk_scoring_router
from app.api.risk_scoring_rules import router as risk_scoring_rules_router
from app.api.sales_demo import router as sales_demo_router
from app.api.sandbox import router as sandbox_router
from app.api.security import router as security_router
from app.api.subscriptions import router as subscriptions_router
from app.api.support_tickets import router as support_tickets_router
from app.api.system_configurations import router as system_configurations_router
from app.api.task_assignment_rules import router as task_assignment_rules_router
from app.api.tasks import router as tasks_router
from app.api.tenants import router as tenants_router
from app.api.transaction_anomalies import router as transaction_anomalies_router
from app.api.transaction_monitoring import router as transaction_monitoring_router
from app.api.transaction_risk_analysis import router as transaction_risk_analysis_router
from app.api.users import router as users_router
from app.api.verification_case_assignments import (
    router as verification_case_assignments_router,
)
from app.api.verification_cases import router as verification_cases_router
from app.api.verification_cases import verification_router
from app.api.verification_document_types import (
    router as verification_document_type_router,
)
from app.api.verification_reports import router as verification_reports_router
from app.api.verification_reviews import router as verification_reviews_router
from app.api.webhooks import router as webhooks_router
from app.api.workflows import router as workflows_router
from app.core.async_security import get_async_current_user
from app.core.config import settings
from app.core.data_protection_startup import validate_data_protection_environment
from app.core.database import async_engine, engine
from app.core.exceptions import (
    database_exception_handler,
    http_exception_handler,
    integrity_error_handler,
    unexpected_exception_handler,
    validation_exception_handler,
)
from app.core.logger import get_logger, setup_logging
from app.core.responses import APIResponse
from app.core.tenant_filter import install_tenant_filter
from app.frontend import install_frontend
from app.middleware.api_key_usage import APIKeyUsageMiddleware
from app.middleware.audit_access import AuditAccessMiddleware
from app.middleware.request_id import RequestIDMiddleware
from app.middleware.security_monitoring import SecurityMonitoringMiddleware
from app.models.user import User
from app.schemas.auth import MeResponse

validate_data_protection_environment()

setup_logging()
logger = get_logger(__name__)
install_tenant_filter()


class RequestLoggingMiddleware:
    """Log HTTP requests without wrapping or consuming response streams."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
    ) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start_time = time.perf_counter()
        status_code: int | None = None

        method = scope.get("method", "UNKNOWN")
        path = scope.get("path", "UNKNOWN")

        async def logging_send(message: Message) -> None:
            nonlocal status_code

            if message["type"] == "http.response.start":
                status_code = int(message["status"])

            # Forward the original ASGI message unchanged.
            # This preserves normal bodies, streaming responses,
            # file responses and http.response.pathsend.
            await send(message)

        try:
            await self.app(scope, receive, logging_send)

        except Exception:
            elapsed_time = (time.perf_counter() - start_time) * 1000

            state = scope.get("state", {})
            request_id = state.get("request_id", "unknown")

            logger.exception(
                ("Request ID=%s | %s %s | unexpected error | %.2fms"),
                request_id,
                method,
                path,
                elapsed_time,
            )
            raise

        elapsed_time = (time.perf_counter() - start_time) * 1000

        state = scope.get("state", {})
        request_id = state.get("request_id", "unknown")

        logger.info(
            "Request ID=%s | %s %s | %s | %.2fms",
            request_id,
            method,
            path,
            status_code if status_code is not None else "unknown",
            elapsed_time,
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("FinPilot API starting")
    try:
        yield
    finally:
        logger.info("FinPilot API shutting down")
        try:
            await async_engine.dispose()
        finally:
            await run_in_threadpool(engine.dispose)


app = FastAPI(
    title=settings.APP_NAME,
    lifespan=lifespan,
    description=(
        """FinPilot Platform API for user management, authentication, 
        profiles, and administration, AML, compliance cases, risk scoring,
         verification, RAG, AI, transaction monitoring, reporting, etc."""
    ),  # fmt: skip
    version=settings.APP_VERSION,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)

app.add_middleware(RequestIDMiddleware)
app.add_middleware(APIKeyUsageMiddleware)
app.add_middleware(SecurityMonitoringMiddleware)
app.add_middleware(AuditAccessMiddleware)

app.include_router(auth_router)
app.include_router(api_keys_router)
app.include_router(subscriptions_router)
app.include_router(webhooks_router)
app.include_router(integrations_router)
app.include_router(health_router)
app.include_router(audit_events_router)
app.include_router(audit_logs_router)
app.include_router(profile_router)
app.include_router(users_router)
app.include_router(tenants_router)
app.include_router(organizations_router)
app.include_router(system_configurations_router)
app.include_router(billing_router)
app.include_router(dashboard_router)
app.include_router(executive_dashboard_router)
app.include_router(metrics_router)
app.include_router(reports_router)
app.include_router(report_exports_router)
app.include_router(product_usage_analytics_router)
app.include_router(customer_analytics_router)
app.include_router(compliance_analytics_router)
app.include_router(operations_analytics_router)
app.include_router(compliance_cases_router)
app.include_router(files_router)
app.include_router(tasks_router)
app.include_router(task_assignment_rules_router)
app.include_router(workflows_router)
app.include_router(notifications_router)
app.include_router(customer_router)
app.include_router(customer_contacts_router)
app.include_router(customer_addresses_router)
app.include_router(customer_risk_profiles_router)
app.include_router(customer_audit_logs_router)
app.include_router(customer_onboarding_router)
app.include_router(customer_success_router)
app.include_router(customer_feedback_router)
app.include_router(branch_fast_track_router)
app.include_router(developer_portal_router)
app.include_router(risk_scoring_router)
app.include_router(risk_predictions_router)
app.include_router(risk_scoring_rules_router)
app.include_router(risk_score_thresholds_router)
app.include_router(aml_rules_router)
app.include_router(transaction_monitoring_router)
app.include_router(transaction_risk_analysis_router)
app.include_router(transaction_anomalies_router)
app.include_router(entity_intelligence_router)
app.include_router(verification_router)
app.include_router(verification_cases_router)
app.include_router(verification_case_assignments_router)
app.include_router(verification_reviews_router)
app.include_router(verification_document_type_router)
app.include_router(onboarding_verification_approval_router)
app.include_router(ai_prompts_router)
app.include_router(ai_assistant_router)
app.include_router(ai_risk_recommendations_router)
app.include_router(ai_model_metrics_router)
app.include_router(case_priorities_router)
app.include_router(document_fraud_analysis_router)
app.include_router(aml_investigation_assistant_router)
app.include_router(ai_usage_router)
app.include_router(documents_router)
app.include_router(knowledge_documents_router)
app.include_router(verification_reports_router)
app.include_router(ocr_router)
app.include_router(extraction_router)
app.include_router(document_review_router)
app.include_router(investigation_notes_router)
app.include_router(rag_router)
app.include_router(integration_management_router)
app.include_router(partner_onboarding_router)
app.include_router(compliance_documents_router)
app.include_router(implementation_workspaces_router)
app.include_router(security_router)
app.include_router(data_protection_router)
app.include_router(support_tickets_router)
app.include_router(sandbox_router)
app.include_router(sales_demo_router)

app.add_exception_handler(HTTPException, http_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(IntegrityError, integrity_error_handler)
app.add_exception_handler(SQLAlchemyError, database_exception_handler)
app.add_exception_handler(Exception, unexpected_exception_handler)


@app.get(
    "/api/v1/me",
    response_model=APIResponse[MeResponse],
    tags=["Users"],
    summary="Get current user",
    description="Returns the profile information of the currently authenticated user.",
)
async def get_me(
    current_user: User = Depends(get_async_current_user),
) -> APIResponse[MeResponse]:
    return APIResponse(
        success=True,
        message="User profile retrieved successfully.",
        data=MeResponse(
            id=str(current_user.id),
            first_name=current_user.first_name,
            last_name=current_user.last_name,
            email=current_user.email,
            role=current_user.role,
        ),
    )


app.add_middleware(RequestLoggingMiddleware)


install_frontend(app)
