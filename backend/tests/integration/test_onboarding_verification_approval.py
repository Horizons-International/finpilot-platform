from datetime import date, datetime, timezone
from uuid import uuid4

import pytest

from app.models.customer import Customer
from app.models.customer_risk_profile import CustomerRiskProfile
from app.models.verification_case import IdentityVerificationCase
from app.models.workflow import Workflow, WorkflowExecution
from app.utils.enums import (
    CustomerRiskLevel,
    UserRole,
    VerificationStatus,
    VerificationType,
    WorkflowExecutionStatus,
)
from tests.helpers import authenticate_client


@pytest.fixture
def cleanup_verification_approval(db_session):
    existing_customer_ids = {row.id for row in db_session.query(Customer).all()}
    existing_profile_ids = {
        row.id for row in db_session.query(CustomerRiskProfile).all()
    }
    existing_case_ids = {
        row.id for row in db_session.query(IdentityVerificationCase).all()
    }
    existing_exec_ids = {row.id for row in db_session.query(WorkflowExecution).all()}
    existing_workflow_ids = {row.id for row in db_session.query(Workflow).all()}
    yield
    for row in db_session.query(CustomerRiskProfile).all():
        if row.id not in existing_profile_ids:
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
    for row in db_session.query(Customer).all():
        if row.id not in existing_customer_ids:
            db_session.delete(row)
    db_session.commit()


def _make_customer(db_session, tenant_id):
    customer = Customer(
        tenant_id=tenant_id,
        first_name="Test",
        last_name="Customer",
        date_of_birth=date(1990, 1, 1),
        nationality="SD",
        country_of_residence="SD",
        email=f"customer-{uuid4()}@example.com",
        phone_number=f"+1555{uuid4().int % 10000000:07d}",
    )
    db_session.add(customer)
    db_session.flush()
    return customer


def _make_workflow(db_session, tenant_id, customer, officer, started_at):
    # "Customer Onboarding" is unique per tenant (uq_workflows_tenant_name).
    # Reuse the existing workflow when another test in the same run already
    # created it; only insert a new one if it is missing.
    workflow = (
        db_session.query(Workflow)
        .filter(
            Workflow.tenant_id == tenant_id,
            Workflow.name == "Customer Onboarding",
        )
        .first()
    )
    if workflow is None:
        workflow = Workflow(
            tenant_id=tenant_id,
            name="Customer Onboarding",
        )
        db_session.add(workflow)
        db_session.flush()

    execution = WorkflowExecution(
        tenant_id=tenant_id,
        workflow_id=workflow.id,
        entity_type="customer",
        entity_id=customer.id,
        status=WorkflowExecutionStatus.IN_PROGRESS,
        started_by=officer.id,
        started_at=started_at,
    )
    db_session.add(execution)
    db_session.flush()
    return execution


def _make_case(db_session, tenant_id, customer, status=VerificationStatus.PENDING):
    case = IdentityVerificationCase(
        tenant_id=tenant_id,
        customer_id=customer.id,
        verification_type=VerificationType.IDENTITY,
        status=status,
    )
    db_session.add(case)
    db_session.flush()
    return case


def _make_profile(
    db_session,
    tenant_id,
    customer,
    *,
    risk_level=CustomerRiskLevel.LOW,
    risk_score=15,
    assessed_at=None,
):
    profile = CustomerRiskProfile(
        tenant_id=tenant_id,
        customer_id=customer.id,
        risk_level=risk_level,
        risk_score=risk_score,
        risk_category="CUSTOMER_ONBOARDING",
        assessed_at=assessed_at or datetime.now(timezone.utc),
        assessment_source="BRANCH_FAST_TRACK",
        calculation_details={},
    )
    db_session.add(profile)
    db_session.flush()
    return profile


def test_officer_can_approve_low_risk_verification_case(
    client, create_test_user, db_session, cleanup_verification_approval
):
    officer = create_test_user(
        email=f"approve-verification-low-{uuid4()}@example.com",
        role=UserRole.CUSTOMER_ONBOARDING_OFFICER,
    )
    authenticate_client(client, officer)

    now = datetime.now(timezone.utc)
    customer = _make_customer(db_session, officer.tenant_id)
    _make_workflow(db_session, officer.tenant_id, customer, officer, started_at=now)
    case = _make_case(
        db_session, officer.tenant_id, customer, status=VerificationStatus.PENDING
    )
    _make_profile(
        db_session,
        officer.tenant_id,
        customer,
        risk_level=CustomerRiskLevel.LOW,
        risk_score=15,
        assessed_at=now,
    )
    db_session.commit()

    response = client.post(
        f"/api/v1/customers/{customer.id}/onboarding/verification-cases/{case.id}/approve",
        json={"notes": "Low risk confirmed at 15/100."},
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "APPROVED"
    assert data["risk_level"] == "LOW"
    assert data["risk_score"] == 15
    assert data["verification_case_id"] == str(case.id)


def test_officer_cannot_approve_medium_risk_verification_case(
    client, create_test_user, db_session, cleanup_verification_approval
):
    officer = create_test_user(
        email=f"approve-verification-medium-{uuid4()}@example.com",
        role=UserRole.CUSTOMER_ONBOARDING_OFFICER,
    )
    authenticate_client(client, officer)

    now = datetime.now(timezone.utc)
    customer = _make_customer(db_session, officer.tenant_id)
    _make_workflow(db_session, officer.tenant_id, customer, officer, started_at=now)
    case = _make_case(
        db_session, officer.tenant_id, customer, status=VerificationStatus.PENDING
    )
    _make_profile(
        db_session,
        officer.tenant_id,
        customer,
        risk_level=CustomerRiskLevel.MEDIUM,
        risk_score=40,
        assessed_at=now,
    )
    db_session.commit()

    response = client.post(
        f"/api/v1/customers/{customer.id}/onboarding/verification-cases/{case.id}/approve",
        json={"notes": "Attempting approval for medium risk."},
    )
    assert response.status_code == 400
    assert response.json()["success"] is False


def test_officer_cannot_approve_without_risk_assessment(
    client, create_test_user, db_session, cleanup_verification_approval
):
    officer = create_test_user(
        email=f"approve-verification-no-profile-{uuid4()}@example.com",
        role=UserRole.CUSTOMER_ONBOARDING_OFFICER,
    )
    authenticate_client(client, officer)

    now = datetime.now(timezone.utc)
    customer = _make_customer(db_session, officer.tenant_id)
    _make_workflow(db_session, officer.tenant_id, customer, officer, started_at=now)
    case = _make_case(
        db_session, officer.tenant_id, customer, status=VerificationStatus.PENDING
    )
    db_session.commit()

    response = client.post(
        f"/api/v1/customers/{customer.id}/onboarding/verification-cases/{case.id}/approve",
        json={"notes": "Trying to approve without an assessment."},
    )
    assert response.status_code == 400
    assert response.json()["success"] is False


def test_approval_rejects_case_that_is_already_approved(
    client, create_test_user, db_session, cleanup_verification_approval
):
    officer = create_test_user(
        email=f"approve-verification-already-{uuid4()}@example.com",
        role=UserRole.CUSTOMER_ONBOARDING_OFFICER,
    )
    authenticate_client(client, officer)

    now = datetime.now(timezone.utc)
    customer = _make_customer(db_session, officer.tenant_id)
    _make_workflow(db_session, officer.tenant_id, customer, officer, started_at=now)
    case = _make_case(
        db_session, officer.tenant_id, customer, status=VerificationStatus.APPROVED
    )
    _make_profile(
        db_session,
        officer.tenant_id,
        customer,
        risk_level=CustomerRiskLevel.LOW,
        risk_score=10,
        assessed_at=now,
    )
    db_session.commit()

    response = client.post(
        f"/api/v1/customers/{customer.id}/onboarding/verification-cases/{case.id}/approve",
        json={"notes": "Second approval attempt."},
    )
    assert response.status_code == 400
    assert response.json()["success"] is False


def test_reviewer_cannot_call_branch_approval_endpoint(
    client, create_test_user, db_session, cleanup_verification_approval
):
    reviewer = create_test_user(
        email=f"approve-verification-reviewer-{uuid4()}@example.com",
        role=UserRole.REVIEWER,
    )
    authenticate_client(client, reviewer)

    now = datetime.now(timezone.utc)
    customer = _make_customer(db_session, reviewer.tenant_id)
    _make_workflow(db_session, reviewer.tenant_id, customer, reviewer, started_at=now)
    case = _make_case(
        db_session, reviewer.tenant_id, customer, status=VerificationStatus.PENDING
    )
    _make_profile(
        db_session,
        reviewer.tenant_id,
        customer,
        risk_level=CustomerRiskLevel.LOW,
        risk_score=10,
        assessed_at=now,
    )
    db_session.commit()

    response = client.post(
        f"/api/v1/customers/{customer.id}/onboarding/verification-cases/{case.id}/approve",
        json={"notes": "Reviewer should not be able to call this."},
    )
    assert response.status_code == 403


def test_officer_can_approve_not_started_case(
    client, create_test_user, db_session, cleanup_verification_approval
):
    officer = create_test_user(
        email=f"approve-verification-not-started-{uuid4()}@example.com",
        role=UserRole.CUSTOMER_ONBOARDING_OFFICER,
    )
    authenticate_client(client, officer)

    now = datetime.now(timezone.utc)
    customer = _make_customer(db_session, officer.tenant_id)
    _make_workflow(db_session, officer.tenant_id, customer, officer, started_at=now)
    case = _make_case(
        db_session,
        officer.tenant_id,
        customer,
        status=VerificationStatus.NOT_STARTED,
    )
    _make_profile(
        db_session,
        officer.tenant_id,
        customer,
        risk_level=CustomerRiskLevel.LOW,
        risk_score=15,
        assessed_at=now,
    )
    db_session.commit()

    response = client.post(
        f"/api/v1/customers/{customer.id}/onboarding/verification-cases/{case.id}/approve",
        json={"notes": "Branch verification completed and approved."},
    )
    assert response.status_code == 200
    assert response.json()["data"]["status"] == "APPROVED"
