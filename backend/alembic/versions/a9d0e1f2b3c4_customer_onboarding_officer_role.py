# mypy: ignore-errors
"""Assign baseline customer onboarding intake steps to the new operational role.

Revision ID: a9d0e1f2b3c4
Revises: 7e3c9f1a2b4d
Create Date: 2026-12-13 00:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "a9d0e1f2b3c4"
down_revision: Union[str, Sequence[str], None] = "7e3c9f1a2b4d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    # Update definitions for every tenant, without changing the Compliance
    # Review / Approved steps or any other workflow.
    bind.execute(
        sa.text(
            "UPDATE workflow_steps AS step "
            "SET assigned_role = :new_role "
            "FROM workflows AS workflow "
            "WHERE step.workflow_id = workflow.id "
            "AND workflow.name = :workflow_name "
            "AND step.name IN ('Create Account', 'Customer Information', "
            "'Address Collection', 'Document Upload', 'Identity Verification') "
            "AND step.assigned_role = :old_role"
        ),
        {
            "new_role": "Customer Onboarding Officer",
            "old_role": "Reviewer",
            "workflow_name": "Customer Onboarding",
        },
    )

    # Existing running/failed executions use role snapshots. Bring only
    # non-terminal intake steps forward so an operator can continue them.
    bind.execute(
        sa.text(
            "UPDATE workflow_step_executions AS step_execution "
            "SET assigned_role = :new_role "
            "FROM workflow_executions AS execution, workflows AS workflow "
            "WHERE step_execution.workflow_execution_id = execution.id "
            "AND execution.workflow_id = workflow.id "
            "AND workflow.name = :workflow_name "
            "AND step_execution.step_name IN ('Create Account', "
            "'Customer Information', 'Address Collection', "
            "'Document Upload', 'Identity Verification') "
            "AND step_execution.status IN ('PENDING', 'IN_PROGRESS', 'FAILED') "
            "AND step_execution.assigned_role = :old_role"
        ),
        {
            "new_role": "Customer Onboarding Officer",
            "old_role": "Reviewer",
            "workflow_name": "Customer Onboarding",
        },
    )


def downgrade() -> None:
    bind = op.get_bind()
    assigned_user_count = bind.execute(
        sa.text("SELECT COUNT(*) FROM users WHERE role = :role"),
        {"role": "Customer Onboarding Officer"},
    ).scalar_one()
    if assigned_user_count:
        raise RuntimeError(
            "Cannot downgrade while tenant users still have the Customer Onboarding "
            "Officer role. Reassign those users first, then retry the downgrade."
        )

    bind.execute(
        sa.text(
            "UPDATE workflow_steps AS step "
            "SET assigned_role = :old_role "
            "FROM workflows AS workflow "
            "WHERE step.workflow_id = workflow.id "
            "AND workflow.name = :workflow_name "
            "AND step.name IN ('Create Account', 'Customer Information', "
            "'Address Collection', 'Document Upload', 'Identity Verification') "
            "AND step.assigned_role = :new_role"
        ),
        {
            "new_role": "Customer Onboarding Officer",
            "old_role": "Reviewer",
            "workflow_name": "Customer Onboarding",
        },
    )
    bind.execute(
        sa.text(
            "UPDATE workflow_step_executions AS step_execution "
            "SET assigned_role = :old_role "
            "FROM workflow_executions AS execution, workflows AS workflow "
            "WHERE step_execution.workflow_execution_id = execution.id "
            "AND execution.workflow_id = workflow.id "
            "AND workflow.name = :workflow_name "
            "AND step_execution.step_name IN ('Create Account', "
            "'Customer Information', 'Address Collection', "
            "'Document Upload', 'Identity Verification') "
            "AND step_execution.status IN ('PENDING', 'IN_PROGRESS', 'FAILED') "
            "AND step_execution.assigned_role = :new_role"
        ),
        {
            "new_role": "Customer Onboarding Officer",
            "old_role": "Reviewer",
            "workflow_name": "Customer Onboarding",
        },
    )
