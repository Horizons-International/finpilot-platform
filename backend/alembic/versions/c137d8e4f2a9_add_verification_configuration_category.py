# mypy: ignore-errors

"""Add tenant verification policy configuration category."""

from typing import Sequence, Union

from alembic import op

revision: str = "c137d8e4f2a9"
down_revision: Union[str, Sequence[str], None] = "a9d0e1f2b3c4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "ALTER TYPE system_configuration_category "
        "ADD VALUE IF NOT EXISTS 'VERIFICATION'"
    )
    op.execute("ALTER TYPE document_status ADD VALUE IF NOT EXISTS 'SUPERSEDED'")


def downgrade() -> None:
    op.execute(
        "DELETE FROM system_configurations "
        "WHERE key = 'verification.single_employee_mode' "
        "AND category = 'VERIFICATION'"
    )
    # PostgreSQL does not provide a safe ALTER TYPE DROP VALUE operation.
    # The enum label remains unused and is compatible with the older app.
