"""Ensure revenue_streams has capacity and reserved_buffer (idempotent).

Safe if migration 016 was skipped or the DB predates commute capacity columns.

Revision ID: 020
Revises: 019
Create Date: 2026-03-27
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "020"
down_revision: Union[str, None] = "019"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if "revenue_streams" not in set(sa.inspect(bind).get_table_names()):
        return
    op.execute(sa.text("ALTER TABLE revenue_streams ADD COLUMN IF NOT EXISTS capacity INTEGER"))
    op.execute(
        sa.text(
            "ALTER TABLE revenue_streams ADD COLUMN IF NOT EXISTS reserved_buffer INTEGER DEFAULT 0"
        )
    )


def downgrade() -> None:
    bind = op.get_bind()
    if "revenue_streams" not in set(sa.inspect(bind).get_table_names()):
        return
    op.execute(sa.text("ALTER TABLE revenue_streams DROP COLUMN IF EXISTS reserved_buffer"))
    op.execute(sa.text("ALTER TABLE revenue_streams DROP COLUMN IF EXISTS capacity"))
