# mypy: ignore-errors

"""add tenant_id to risk_score_thresholds

Revision ID: 4f78b49671ba
Revises: d64f2a7c91e0
Create Date: 2026-12-22 18:26:40.091624

"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "4f78b49671ba"
down_revision: Union[str, Sequence[str], None] = "d64f2a7c91e0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "risk_score_thresholds",
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_risk_score_thresholds_tenant_id",
        "risk_score_thresholds",
        ["tenant_id"],
    )
    op.execute(
        "ALTER TYPE auditeventtype ADD VALUE IF NOT "
        "EXISTS 'RISK_SCORE_THRESHOLD_CREATED'"
    )
    op.execute(
        "ALTER TYPE auditeventtype ADD VALUE IF NOT "
        "EXISTS 'RISK_SCORE_THRESHOLD_UPDATED'"
    )
    op.execute(
        "ALTER TYPE auditeventtype ADD VALUE IF NOT "
        "EXISTS 'RISK_SCORE_THRESHOLD_DELETED'"
    )


def downgrade() -> None:
    op.drop_index(
        "ix_risk_score_thresholds_tenant_id",
        table_name="risk_score_thresholds",
    )
    op.drop_column("risk_score_thresholds", "tenant_id")
