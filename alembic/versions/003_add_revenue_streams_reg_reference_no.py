"""Add reg_reference_no to revenue_streams.

Revision ID: 003
Revises: 002
Create Date: 2025-03-08

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        sa.text(
            "ALTER TABLE revenue_streams ADD COLUMN IF NOT EXISTS reg_reference_no VARCHAR"
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text("ALTER TABLE revenue_streams DROP COLUMN IF EXISTS reg_reference_no")
    )
