"""Add recurrence columns for incidents.

Revision ID: 033
Revises: 032
Create Date: 2026-04-23
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "033"
down_revision: Union[str, None] = "032"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(sa.text("ALTER TABLE incidents ADD COLUMN IF NOT EXISTS series_id VARCHAR"))
    op.execute(
        sa.text(
            "ALTER TABLE incidents ADD COLUMN IF NOT EXISTS is_series_master BOOLEAN DEFAULT false"
        )
    )
    op.execute(
        sa.text("ALTER TABLE incidents ADD COLUMN IF NOT EXISTS recurrence_frequency VARCHAR")
    )
    op.execute(
        sa.text("ALTER TABLE incidents ADD COLUMN IF NOT EXISTS recurrence_interval INTEGER")
    )
    op.execute(
        sa.text("ALTER TABLE incidents ADD COLUMN IF NOT EXISTS recurrence_days_of_week JSON")
    )
    op.execute(
        sa.text("ALTER TABLE incidents ADD COLUMN IF NOT EXISTS recurrence_timezone VARCHAR")
    )
    op.execute(
        sa.text("ALTER TABLE incidents ADD COLUMN IF NOT EXISTS recurrence_start_date DATE")
    )
    op.execute(
        sa.text("ALTER TABLE incidents ADD COLUMN IF NOT EXISTS recurrence_end_date DATE")
    )
    op.execute(
        sa.text("ALTER TABLE incidents ADD COLUMN IF NOT EXISTS recurrence_window_start TIME")
    )
    op.execute(
        sa.text("ALTER TABLE incidents ADD COLUMN IF NOT EXISTS recurrence_window_end TIME")
    )
    op.execute(
        sa.text("CREATE INDEX IF NOT EXISTS ix_incidents_series_id ON incidents (series_id)")
    )


def downgrade() -> None:
    op.execute(sa.text("DROP INDEX IF EXISTS ix_incidents_series_id"))
    op.execute(sa.text("ALTER TABLE incidents DROP COLUMN IF EXISTS recurrence_window_end"))
    op.execute(sa.text("ALTER TABLE incidents DROP COLUMN IF EXISTS recurrence_window_start"))
    op.execute(sa.text("ALTER TABLE incidents DROP COLUMN IF EXISTS recurrence_end_date"))
    op.execute(sa.text("ALTER TABLE incidents DROP COLUMN IF EXISTS recurrence_start_date"))
    op.execute(sa.text("ALTER TABLE incidents DROP COLUMN IF EXISTS recurrence_timezone"))
    op.execute(sa.text("ALTER TABLE incidents DROP COLUMN IF EXISTS recurrence_days_of_week"))
    op.execute(sa.text("ALTER TABLE incidents DROP COLUMN IF EXISTS recurrence_interval"))
    op.execute(sa.text("ALTER TABLE incidents DROP COLUMN IF EXISTS recurrence_frequency"))
    op.execute(sa.text("ALTER TABLE incidents DROP COLUMN IF EXISTS is_series_master"))
    op.execute(sa.text("ALTER TABLE incidents DROP COLUMN IF EXISTS series_id"))
