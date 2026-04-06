"""Remove deprecated file1–file5 from incidents (use incident_attachments).

Revision ID: 014
Revises: 013
Create Date: 2026-03-20
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "014"
down_revision: Union[str, None] = "013"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_LEGACY_FILES = ("file1", "file2", "file3", "file4", "file5")


def upgrade() -> None:
    for col in _LEGACY_FILES:
        op.execute(sa.text(f"ALTER TABLE incidents DROP COLUMN IF EXISTS {col}"))


def downgrade() -> None:
    for col in _LEGACY_FILES:
        op.execute(
            sa.text(f"ALTER TABLE incidents ADD COLUMN IF NOT EXISTS {col} TEXT")
        )
