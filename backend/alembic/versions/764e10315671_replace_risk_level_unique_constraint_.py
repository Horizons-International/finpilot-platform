# mypy: ignore-errors

"""replace risk_level unique constraint with partial unique indexes

Revision ID: 764e10315671
Revises: 4f78b49671ba
Create Date: 2026-12-23 04:22:11.504243

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "764e10315671"
down_revision: Union[str, Sequence[str], None] = "4f78b49671ba"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint(
        "uq_risk_score_thresholds_risk_level",
        "risk_score_thresholds",
        type_="unique",
    )
    op.create_index(
        "uq_risk_score_thresholds_global_level",
        "risk_score_thresholds",
        ["risk_level"],
        unique=True,
        postgresql_where="tenant_id IS NULL",
    )
    op.create_index(
        "uq_risk_score_thresholds_tenant_level",
        "risk_score_thresholds",
        ["tenant_id", "risk_level"],
        unique=True,
        postgresql_where="tenant_id IS NOT NULL",
    )
    op.execute(
        "ALTER TYPE auditeventtype ADD VALUE IF NOT "
        "EXISTS 'VERIFICATION_CASE_APPROVED_BY_BRANCH_OFFICER'"
    )


def downgrade() -> None:
    op.drop_index(
        "uq_risk_score_thresholds_tenant_level",
        table_name="risk_score_thresholds",
    )
    op.drop_index(
        "uq_risk_score_thresholds_global_level",
        table_name="risk_score_thresholds",
    )
    op.create_unique_constraint(
        "uq_risk_score_thresholds_risk_level",
        "risk_score_thresholds",
        ["risk_level"],
    )
