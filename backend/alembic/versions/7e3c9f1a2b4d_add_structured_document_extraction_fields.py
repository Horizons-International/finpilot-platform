# mypy: ignore-errors

"""Add template-specific structured extraction fields.

Revision ID: 7e3c9f1a2b4d
Revises: c5d78a0e41b2
Create Date: 2026-12-10 00:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "7e3c9f1a2b4d"
down_revision: Union[str, Sequence[str], None] = "c5d78a0e41b2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "document_extractions",
        sa.Column("detected_document_type", sa.String(length=100), nullable=True),
    )
    op.add_column(
        "document_extractions",
        sa.Column(
            "additional_fields",
            sa.Text(),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
    )
    op.add_column(
        "document_extractions",
        sa.Column(
            "validation_warnings",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("document_extractions", "validation_warnings")
    op.drop_column("document_extractions", "additional_fields")
    op.drop_column("document_extractions", "detected_document_type")
