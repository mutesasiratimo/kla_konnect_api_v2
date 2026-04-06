"""Merge incidents.expiry into enddate; drop expiry column.

Listing visibility uses enddate (NULL = no time limit, else must be in the future).

Revision ID: 015
Revises: 014
Create Date: 2026-03-20
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "015"
down_revision: Union[str, None] = "014"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Prefer existing enddate; fall back to legacy expiry where enddate was null.
    op.execute(sa.text("UPDATE incidents SET enddate = COALESCE(enddate, expiry)"))
    op.execute(sa.text("DROP INDEX IF EXISTS idx_incidents_expiry_active"))
    op.execute(sa.text("ALTER TABLE incidents DROP COLUMN IF EXISTS expiry"))
    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS idx_incidents_enddate_active ON incidents(enddate) WHERE enddate IS NOT NULL"
        )
    )


def downgrade() -> None:
    op.execute(sa.text("DROP INDEX IF EXISTS idx_incidents_enddate_active"))
    op.execute(
        sa.text(
            "ALTER TABLE incidents ADD COLUMN IF NOT EXISTS expiry TIMESTAMP WITHOUT TIME ZONE"
        )
    )
    op.execute(sa.text("UPDATE incidents SET expiry = enddate"))
    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS idx_incidents_expiry_active ON incidents(expiry) WHERE expiry IS NOT NULL"
        )
    )
