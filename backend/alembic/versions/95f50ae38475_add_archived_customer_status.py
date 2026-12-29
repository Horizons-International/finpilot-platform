# mypy: ignore-errors

"""add archived customer status

Revision ID: 95f50ae38475
Revises: 764e10315671
Create Date: 2026-12-29 10:31:42.864716

"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "95f50ae38475"
down_revision: Union[str, Sequence[str], None] = "764e10315671"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TYPE customer_status ADD VALUE IF NOT EXISTS 'ARCHIVED'")
    op.execute("ALTER TYPE auditeventtype ADD VALUE IF NOT EXISTS 'CUSTOMER_DELETED'")
    op.execute("ALTER TYPE auditeventtype ADD VALUE IF NOT EXISTS 'CUSTOMER_ARCHIVED'")


def downgrade() -> None:
    # PostgreSQL does not support removing a value from an enum type.
    # The safest downgrade is to leave the value in place.
    pass
