# mypy: ignore-errors
"""Assign Identity Verification to the Customer Onboarding Officer.

Revision ID: d64f2a7c91e0
Revises: c137d8e4f2a9
Create Date: 2026-12-17 00:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "d64f2a7c91e0"
down_revision: Union[str, Sequence[str], None] = "c137d8e4f2a9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_CANONICAL_WORKFLOW_GUARD = """
AND (SELECT COUNT(*) FROM workflow_steps AS all_steps
     WHERE all_steps.workflow_id = workflow.id) = 7
AND (SELECT COUNT(*) FROM workflow_steps AS canonical_steps
     WHERE canonical_steps.workflow_id = workflow.id
     AND (canonical_steps.order_number, canonical_steps.name) IN (
         (1, 'Create Account'),
         (2, 'Customer Information'),
         (3, 'Address Collection'),
         (4, 'Document Upload'),
         (5, 'Identity Verification'),
         (6, 'Compliance Review'),
         (7, 'Approved')
     )) = 7
"""


def _align_identity_role(*, role: str) -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "UPDATE workflow_steps AS step "
            "SET assigned_role = :role "
            "FROM workflows AS workflow "
            "WHERE step.workflow_id = workflow.id "
            "AND workflow.name = :workflow_name "
            "AND step.order_number = 5 "
            "AND step.name = 'Identity Verification' "
            "AND step.assigned_role <> :role " + _CANONICAL_WORKFLOW_GUARD
        ),
        {"role": role, "workflow_name": "Customer Onboarding"},
    )
    bind.execute(
        sa.text(
            "UPDATE workflow_step_executions AS step_execution "
            "SET assigned_role = :role "
            "FROM workflow_executions AS execution, workflows AS workflow "
            "WHERE step_execution.workflow_execution_id = execution.id "
            "AND execution.workflow_id = workflow.id "
            "AND workflow.name = :workflow_name "
            "AND step_execution.order_number = 5 "
            "AND step_execution.step_name = 'Identity Verification' "
            "AND step_execution.status IN ('PENDING', 'IN_PROGRESS', 'FAILED') "
            "AND step_execution.assigned_role <> :role " + _CANONICAL_WORKFLOW_GUARD
        ),
        {"role": role, "workflow_name": "Customer Onboarding"},
    )


def upgrade() -> None:
    # Correct only the canonical seven-step workflow. Historical COMPLETED and
    # SKIPPED execution snapshots are deliberately retained unchanged.
    _align_identity_role(role="Customer Onboarding Officer")


def downgrade() -> None:
    # Restore the previous independent-Reviewer policy for non-terminal records.
    _align_identity_role(role="Reviewer")
