"""Add attachment_type (image | video | audio) to incident_attachments.

Revision ID: 013
Revises: 012
Create Date: 2026-03-20
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "013"
down_revision: Union[str, None] = "012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            ALTER TABLE incident_attachments
            ADD COLUMN IF NOT EXISTS attachment_type VARCHAR NOT NULL DEFAULT 'image'
            """
        )
    )


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE incident_attachments DROP COLUMN IF EXISTS attachment_type"))
