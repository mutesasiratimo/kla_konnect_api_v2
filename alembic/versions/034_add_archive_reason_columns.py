"""Add archive_reason to incidents and users.

Revision ID: 034
Revises: 033
Create Date: 2026-07-24
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "034"
down_revision: Union[str, None] = "033"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(sa.text("ALTER TABLE incidents ADD COLUMN IF NOT EXISTS archive_reason TEXT"))
    op.execute(sa.text("ALTER TABLE users ADD COLUMN IF NOT EXISTS archive_reason TEXT"))


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE users DROP COLUMN IF EXISTS archive_reason"))
    op.execute(sa.text("ALTER TABLE incidents DROP COLUMN IF EXISTS archive_reason"))
