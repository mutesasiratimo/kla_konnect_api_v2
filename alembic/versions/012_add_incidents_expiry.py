"""Add incidents.expiry (valid-until datetime) for visibility filtering.

Revision ID: 012
Revises: 011
Create Date: 2026-03-20
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "012"
down_revision: Union[str, None] = "011"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(sa.text("ALTER TABLE incidents ADD COLUMN IF NOT EXISTS expiry TIMESTAMP WITHOUT TIME ZONE"))
    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS idx_incidents_expiry_active ON incidents(expiry) WHERE expiry IS NOT NULL"
        )
    )


def downgrade() -> None:
    op.execute(sa.text("DROP INDEX IF EXISTS idx_incidents_expiry_active"))
    op.execute(sa.text("ALTER TABLE incidents DROP COLUMN IF EXISTS expiry"))
