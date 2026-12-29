"""Integration tests for customer archive and hard-delete endpoints."""

from datetime import date, datetime, timezone
from uuid import uuid4

import pytest

from app.models.compliance_case import ComplianceCase
from app.models.customer import Customer
from app.models.customer_audit_log import CustomerAuditLog
from app.models.customer_risk_assessment_history import CustomerRiskAssessmentHistory
from app.models.customer_risk_profile import CustomerRiskProfile
from app.models.customer_status_history import CustomerStatusHistory
from app.models.verification_case import IdentityVerificationCase
from app.models.workflow import Workflow, WorkflowExecution
from app.utils.enums import (
    ComplianceCasePriority,
    ComplianceCaseStatus,
    ComplianceCaseType,
    CustomerRiskLevel,
    CustomerStatus,
    UserRole,
    VerificationStatus,
    VerificationType,
    WorkflowExecutionStatus,
)
from tests.helpers import authenticate_client


@pytest.fixture
def cleanup_archive_delete(db_session):
    """Snapshot related IDs before the test, delete only new rows afterwards."""
    existing_customer_ids = {row.id for row in db_session.query(Customer).all()}
    existing_audit_ids = {row.id for row in db_session.query(CustomerAuditLog).all()}
    existing_history_ids = {
        row.id for row in db_session.query(CustomerStatusHistory).all()
    }
    existing_profile_ids = {
        row.id for row in db_session.query(CustomerRiskProfile).all()
    }
    existing_risk_history_ids = {
        row.id for row in db_session.query(CustomerRiskAssessmentHistory).all()
    }
    existing_case_ids = {
        row.id for row in db_session.query(IdentityVerificationCase).all()
    }
    existing_compliance_ids = {row.id for row in db_session.query(ComplianceCase).all()}
    existing_exec_ids = {row.id for row in db_session.query(WorkflowExecution).all()}
    existing_workflow_ids = {row.id for row in db_session.query(Workflow).all()}
    yield
    # Delete in FK-safe order: children before parents.
    for row in db_session.query(CustomerRiskAssessmentHistory).all():
        if row.id not in existing_risk_history_ids:
            db_session.delete(row)
    for row in db_session.query(CustomerRiskProfile).all():
        if row.id not in existing_profile_ids:
            db_session.delete(row)
    for row in db_session.query(ComplianceCase).all():
        if row.id not in existing_compliance_ids:
            db_session.delete(row)
    for row in db_session.query(IdentityVerificationCase).all():
        if row.id not in existing_case_ids:
            db_session.delete(row)
    for row in db_session.query(WorkflowExecution).all():
        if row.id not in existing_exec_ids:
            db_session.delete(row)
    for row in db_session.query(Workflow).all():
        if row.id not in existing_workflow_ids:
            db_session.delete(row)
    for row in db_session.query(CustomerAuditLog).all():
        if row.id not in existing_audit_ids:
            db_session.delete(row)
    for row in db_session.query(CustomerStatusHistory).all():
        if row.id not in existing_history_ids:
            db_session.delete(row)
    for row in db_session.query(Customer).all():
        if row.id not in existing_customer_ids:
            db_session.delete(row)
    db_session.commit()


def _make_customer(db_session, tenant_id, *, status=CustomerStatus.NEW):
    customer = Customer(
        tenant_id=tenant_id,
        first_name="Test",
        last_name="Customer",
        date_of_birth=date(1990, 1, 1),
        nationality="SD",
        country_of_residence="SD",
        email=f"customer-{uuid4()}@example.com",
        phone_number=f"+1555{uuid4().int % 10000000:07d}",
        status=status,
    )
    db_session.add(customer)
    db_session.flush()
    return customer


def _get_or_create_workflow(db_session, tenant_id):
    workflow = (
        db_session.query(Workflow)
        .filter(
            Workflow.tenant_id == tenant_id,
            Workflow.name == "Customer Onboarding",
        )
        .first()
    )
    if workflow is None:
        workflow = Workflow(tenant_id=tenant_id, name="Customer Onboarding")
        db_session.add(workflow)
        db_session.flush()
    return workflow


def _make_execution(db_session, tenant_id, customer, officer, *, status):
    workflow = _get_or_create_workflow(db_session, tenant_id)
    execution = WorkflowExecution(
        tenant_id=tenant_id,
        workflow_id=workflow.id,
        entity_type="customer",
        entity_id=customer.id,
        status=status,
        started_by=officer.id,
        started_at=datetime.now(timezone.utc),
    )
    db_session.add(execution)
    db_session.flush()
    return execution


def _make_compliance_case(db_session, tenant_id, customer, *, status):
    case = ComplianceCase(
        tenant_id=tenant_id,
        customer_id=customer.id,
        case_type=list(ComplianceCaseType)[0],
        priority=ComplianceCasePriority.HIGH,
        status=status,
    )
    db_session.add(case)
    db_session.flush()
    return case


def _make_verification_case(db_session, tenant_id, customer, *, status):
    case = IdentityVerificationCase(
        tenant_id=tenant_id,
        customer_id=customer.id,
        verification_type=VerificationType.IDENTITY,
        status=status,
    )
    db_session.add(case)
    db_session.flush()
    return case


def _make_risk_profile(db_session, tenant_id, customer):
    profile = CustomerRiskProfile(
        tenant_id=tenant_id,
        customer_id=customer.id,
        risk_level=CustomerRiskLevel.LOW,
        risk_score=15,
        risk_category="CUSTOMER_ONBOARDING",
        assessed_at=datetime.now(timezone.utc),
        assessment_source="BRANCH_FAST_TRACK",
        calculation_details={},
    )
    db_session.add(profile)
    db_session.flush()
    return profile


def _make_risk_history(db_session, tenant_id, customer):
    history = CustomerRiskAssessmentHistory(
        tenant_id=tenant_id,
        customer_id=customer.id,
        risk_level=CustomerRiskLevel.LOW,
        risk_score=15,
        risk_category="CUSTOMER_ONBOARDING",
        assessed_at=datetime.now(timezone.utc),
        assessment_source="BRANCH_FAST_TRACK",
        calculation_details={},
    )
    db_session.add(history)
    db_session.flush()
    return history


# ---------------------------------------------------------------------------
# Archive endpoint
# ---------------------------------------------------------------------------


def test_admin_can_archive_new_customer(
    client, create_test_user, db_session, cleanup_archive_delete
):
    admin = create_test_user(
        email=f"archive-new-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)
    customer = _make_customer(db_session, admin.tenant_id)
    db_session.commit()

    response = client.post(
        f"/api/v1/customers/{customer.id}/archive",
        json={"reason": "Duplicate profile"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["status"].lower() == "archived"

    db_session.expire_all()
    refreshed = db_session.query(Customer).filter(Customer.id == customer.id).first()
    assert refreshed is not None
    assert refreshed.status == CustomerStatus.ARCHIVED

    history = (
        db_session.query(CustomerStatusHistory)
        .filter(CustomerStatusHistory.customer_id == customer.id)
        .all()
    )
    assert len(history) == 1
    assert history[0].new_status == CustomerStatus.ARCHIVED

    audit_rows = (
        db_session.query(CustomerAuditLog)
        .filter(
            CustomerAuditLog.customer_id == customer.id,
            CustomerAuditLog.action == "ARCHIVE CUSTOMER",
        )
        .all()
    )
    assert len(audit_rows) == 1


def test_admin_can_archive_pending_verification_customer(
    client, create_test_user, db_session, cleanup_archive_delete
):
    admin = create_test_user(
        email=f"archive-pending-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)
    customer = _make_customer(
        db_session, admin.tenant_id, status=CustomerStatus.PENDING_VERIFICATION
    )
    db_session.commit()

    response = client.post(f"/api/v1/customers/{customer.id}/archive")
    assert response.status_code == 200, response.text
    assert response.json()["data"]["status"].lower() == "archived"


def test_archive_is_idempotent(
    client, create_test_user, db_session, cleanup_archive_delete
):
    admin = create_test_user(
        email=f"archive-idem-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)
    customer = _make_customer(db_session, admin.tenant_id)
    db_session.commit()

    first = client.post(f"/api/v1/customers/{customer.id}/archive")
    second = client.post(f"/api/v1/customers/{customer.id}/archive")
    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["data"]["status"].lower() == "archived"


def test_archive_cancels_in_progress_workflow(
    client, create_test_user, db_session, cleanup_archive_delete
):
    admin = create_test_user(
        email=f"archive-cancels-wf-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)
    customer = _make_customer(db_session, admin.tenant_id)
    execution = _make_execution(
        db_session,
        admin.tenant_id,
        customer,
        admin,
        status=WorkflowExecutionStatus.IN_PROGRESS,
    )
    execution_id = execution.id
    db_session.commit()

    response = client.post(f"/api/v1/customers/{customer.id}/archive")
    assert response.status_code == 200, response.text
    assert response.json()["data"]["status"].lower() == "archived"

    db_session.expire_all()
    refreshed = (
        db_session.query(WorkflowExecution)
        .filter(WorkflowExecution.id == execution_id)
        .first()
    )
    assert refreshed is not None
    assert refreshed.status == WorkflowExecutionStatus.CANCELLED


def test_can_archive_with_completed_workflow(
    client, create_test_user, db_session, cleanup_archive_delete
):
    admin = create_test_user(
        email=f"archive-completed-wf-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)
    customer = _make_customer(db_session, admin.tenant_id)
    _make_execution(
        db_session,
        admin.tenant_id,
        customer,
        admin,
        status=WorkflowExecutionStatus.COMPLETED,
    )
    db_session.commit()

    response = client.post(f"/api/v1/customers/{customer.id}/archive")
    assert response.status_code == 200, response.text


@pytest.mark.parametrize(
    "compliance_status",
    [
        ComplianceCaseStatus.OPEN,
        ComplianceCaseStatus.ASSIGNED,
        ComplianceCaseStatus.UNDER_REVIEW,
        ComplianceCaseStatus.ESCALATED,
    ],
)
def test_cannot_archive_with_open_compliance_case(
    client, create_test_user, db_session, cleanup_archive_delete, compliance_status
):
    admin = create_test_user(
        email=f"archive-compliance-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)
    customer = _make_customer(db_session, admin.tenant_id)
    _make_compliance_case(
        db_session, admin.tenant_id, customer, status=compliance_status
    )
    db_session.commit()

    response = client.post(f"/api/v1/customers/{customer.id}/archive")
    assert response.status_code == 400, response.text
    assert "compliance case" in response.json()["message"].lower()


@pytest.mark.parametrize(
    "compliance_status",
    [ComplianceCaseStatus.RESOLVED, ComplianceCaseStatus.CLOSED],
)
def test_can_archive_with_resolved_or_closed_compliance_case(
    client, create_test_user, db_session, cleanup_archive_delete, compliance_status
):
    admin = create_test_user(
        email=f"archive-compliance-ok-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)
    customer = _make_customer(db_session, admin.tenant_id)
    _make_compliance_case(
        db_session, admin.tenant_id, customer, status=compliance_status
    )
    db_session.commit()

    response = client.post(f"/api/v1/customers/{customer.id}/archive")
    assert response.status_code == 200, response.text


def test_compliance_officer_cannot_archive(
    client, create_test_user, db_session, cleanup_archive_delete
):
    officer = create_test_user(
        email=f"archive-co-{uuid4()}@example.com",
        role=UserRole.COMPLIANCE_OFFICER,
    )
    authenticate_client(client, officer)
    customer = _make_customer(db_session, officer.tenant_id)
    db_session.commit()

    response = client.post(f"/api/v1/customers/{customer.id}/archive")
    assert response.status_code == 403, response.text


def test_onboarding_officer_cannot_archive(
    client, create_test_user, db_session, cleanup_archive_delete
):
    officer = create_test_user(
        email=f"archive-oo-{uuid4()}@example.com",
        role=UserRole.CUSTOMER_ONBOARDING_OFFICER,
    )
    authenticate_client(client, officer)
    customer = _make_customer(db_session, officer.tenant_id)
    db_session.commit()

    response = client.post(f"/api/v1/customers/{customer.id}/archive")
    assert response.status_code == 403, response.text


def test_archived_customer_cannot_be_updated(
    client, create_test_user, db_session, cleanup_archive_delete
):
    admin = create_test_user(
        email=f"archive-immutable-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)
    customer = _make_customer(
        db_session, admin.tenant_id, status=CustomerStatus.ARCHIVED
    )
    db_session.commit()

    response = client.put(
        f"/api/v1/customers/{customer.id}",
        json={"first_name": "Changed"},
    )
    assert response.status_code == 400, response.text
    assert "archived" in response.json()["message"].lower()


# ---------------------------------------------------------------------------
# Delete endpoint
# ---------------------------------------------------------------------------


def test_admin_can_delete_empty_new_customer(
    client, create_test_user, db_session, cleanup_archive_delete
):
    admin = create_test_user(
        email=f"delete-new-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)
    customer = _make_customer(db_session, admin.tenant_id)
    db_session.commit()
    customer_id = customer.id

    response = client.delete(f"/api/v1/customers/{customer_id}")
    assert response.status_code == 200, response.text
    assert response.json()["data"] is None

    db_session.expire_all()
    assert db_session.query(Customer).filter(Customer.id == customer_id).first() is None


@pytest.mark.parametrize(
    "customer_status",
    [
        CustomerStatus.PENDING_VERIFICATION,
        CustomerStatus.VERIFIED,
        CustomerStatus.SUSPENDED,
        CustomerStatus.REJECTED,
        CustomerStatus.ARCHIVED,
    ],
)
def test_cannot_delete_non_new_customer(
    client, create_test_user, db_session, cleanup_archive_delete, customer_status
):
    admin = create_test_user(
        email=f"delete-non-new-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)
    customer = _make_customer(db_session, admin.tenant_id, status=customer_status)
    db_session.commit()

    response = client.delete(f"/api/v1/customers/{customer.id}")
    assert response.status_code == 400, response.text
    assert "archive" in response.json()["message"].lower()


def test_cannot_delete_with_completed_workflow_execution(
    client, create_test_user, db_session, cleanup_archive_delete
):
    admin = create_test_user(
        email=f"delete-completed-wf-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)
    customer = _make_customer(db_session, admin.tenant_id)
    _make_execution(
        db_session,
        admin.tenant_id,
        customer,
        admin,
        status=WorkflowExecutionStatus.COMPLETED,
    )
    db_session.commit()

    response = client.delete(f"/api/v1/customers/{customer.id}")
    assert response.status_code == 400, response.text
    assert "completed onboarding workflow executions" in response.json()["message"]


def test_cannot_delete_with_verification_case(
    client, create_test_user, db_session, cleanup_archive_delete
):
    admin = create_test_user(
        email=f"delete-vc-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)
    customer = _make_customer(db_session, admin.tenant_id)
    _make_verification_case(
        db_session, admin.tenant_id, customer, status=VerificationStatus.PENDING
    )
    db_session.commit()

    response = client.delete(f"/api/v1/customers/{customer.id}")
    assert response.status_code == 400, response.text
    assert "verification cases" in response.json()["message"]


def test_cannot_delete_with_compliance_case(
    client, create_test_user, db_session, cleanup_archive_delete
):
    admin = create_test_user(
        email=f"delete-cc-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)
    customer = _make_customer(db_session, admin.tenant_id)
    _make_compliance_case(
        db_session,
        admin.tenant_id,
        customer,
        status=ComplianceCaseStatus.RESOLVED,
    )
    db_session.commit()

    response = client.delete(f"/api/v1/customers/{customer.id}")
    assert response.status_code == 400, response.text
    assert "compliance cases" in response.json()["message"]


def test_cannot_delete_with_risk_profile(
    client, create_test_user, db_session, cleanup_archive_delete
):
    admin = create_test_user(
        email=f"delete-rp-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)
    customer = _make_customer(db_session, admin.tenant_id)
    _make_risk_profile(db_session, admin.tenant_id, customer)
    db_session.commit()

    response = client.delete(f"/api/v1/customers/{customer.id}")
    assert response.status_code == 400, response.text
    assert "risk assessments" in response.json()["message"]


def test_cannot_delete_with_risk_assessment_history(
    client, create_test_user, db_session, cleanup_archive_delete
):
    admin = create_test_user(
        email=f"delete-rh-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)
    customer = _make_customer(db_session, admin.tenant_id)
    _make_risk_history(db_session, admin.tenant_id, customer)
    db_session.commit()

    response = client.delete(f"/api/v1/customers/{customer.id}")
    assert response.status_code == 400, response.text
    assert "risk assessment history" in response.json()["message"]


def test_cannot_delete_with_extra_audit_rows(
    client, create_test_user, db_session, cleanup_archive_delete
):
    admin = create_test_user(
        email=f"delete-audit-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)
    customer = _make_customer(db_session, admin.tenant_id)
    db_session.add(
        CustomerAuditLog(
            tenant_id=admin.tenant_id,
            customer_id=customer.id,
            user_id=admin.id,
            resource_type="customer",
            resource_id=customer.id,
            action="UPDATE FIRST NAME",
            old_value=None,
            new_value={"first_name": "Changed"},
        )
    )
    db_session.commit()

    response = client.delete(f"/api/v1/customers/{customer.id}")
    assert response.status_code == 400, response.text
    assert "audit history" in response.json()["message"]


def test_compliance_officer_cannot_delete(
    client, create_test_user, db_session, cleanup_archive_delete
):
    officer = create_test_user(
        email=f"delete-co-{uuid4()}@example.com",
        role=UserRole.COMPLIANCE_OFFICER,
    )
    authenticate_client(client, officer)
    customer = _make_customer(db_session, officer.tenant_id)
    db_session.commit()

    response = client.delete(f"/api/v1/customers/{customer.id}")
    assert response.status_code == 403, response.text


def test_onboarding_officer_cannot_delete(
    client, create_test_user, db_session, cleanup_archive_delete
):
    officer = create_test_user(
        email=f"delete-oo-{uuid4()}@example.com",
        role=UserRole.CUSTOMER_ONBOARDING_OFFICER,
    )
    authenticate_client(client, officer)
    customer = _make_customer(db_session, officer.tenant_id)
    db_session.commit()

    response = client.delete(f"/api/v1/customers/{customer.id}")
    assert response.status_code == 403, response.text


# ---------------------------------------------------------------------------
# List filtering
# ---------------------------------------------------------------------------


def test_archived_customers_excluded_from_default_list(
    client, create_test_user, db_session, cleanup_archive_delete
):
    admin = create_test_user(
        email=f"list-default-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)
    active = _make_customer(db_session, admin.tenant_id)
    archived = _make_customer(
        db_session, admin.tenant_id, status=CustomerStatus.ARCHIVED
    )
    db_session.commit()

    response = client.get("/api/v1/customers")
    assert response.status_code == 200, response.text
    ids = {row["id"] for row in response.json()["data"]["customers"]}
    assert str(active.id) in ids
    assert str(archived.id) not in ids


def test_include_archived_flag_returns_archived_customers(
    client, create_test_user, db_session, cleanup_archive_delete
):
    admin = create_test_user(
        email=f"list-include-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)
    active = _make_customer(db_session, admin.tenant_id)
    archived = _make_customer(
        db_session, admin.tenant_id, status=CustomerStatus.ARCHIVED
    )
    db_session.commit()

    response = client.get("/api/v1/customers", params={"include_archived": "true"})
    assert response.status_code == 200, response.text
    ids = {row["id"] for row in response.json()["data"]["customers"]}
    assert str(active.id) in ids
    assert str(archived.id) in ids


def test_delete_cancels_in_progress_workflow_and_deletes_customer(
    client, create_test_user, db_session, cleanup_archive_delete
):
    admin = create_test_user(
        email=f"delete-cancels-wf-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)
    customer = _make_customer(db_session, admin.tenant_id)
    execution = _make_execution(
        db_session,
        admin.tenant_id,
        customer,
        admin,
        status=WorkflowExecutionStatus.IN_PROGRESS,
    )
    execution_id = execution.id
    customer_id = customer.id
    db_session.commit()

    response = client.delete(f"/api/v1/customers/{customer_id}")
    assert response.status_code == 200, response.text

    db_session.expire_all()
    assert db_session.query(Customer).filter(Customer.id == customer_id).first() is None
    assert (
        db_session.query(WorkflowExecution)
        .filter(WorkflowExecution.id == execution_id)
        .first()
        is None
    )


def test_delete_removes_previously_cancelled_workflow(
    client, create_test_user, db_session, cleanup_archive_delete
):
    admin = create_test_user(
        email=f"delete-previous-cancel-{uuid4()}@example.com",
        role=UserRole.ADMINISTRATOR,
    )
    authenticate_client(client, admin)
    customer = _make_customer(db_session, admin.tenant_id)
    _make_execution(
        db_session,
        admin.tenant_id,
        customer,
        admin,
        status=WorkflowExecutionStatus.CANCELLED,
    )
    customer_id = customer.id
    db_session.commit()

    response = client.delete(f"/api/v1/customers/{customer_id}")
    assert response.status_code == 200, response.text
    db_session.expire_all()
    assert db_session.query(Customer).filter(Customer.id == customer_id).first() is None
