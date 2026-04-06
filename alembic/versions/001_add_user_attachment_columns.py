"""Add user attachment and permit columns (photo, id_attachment, permit_attachment, has_permit, permit_expiry_date, permit_no).

Idempotent on PostgreSQL (IF NOT EXISTS) when the table already matches target schema but alembic_version is behind.

Revision ID: 001
Revises:
Create Date: 2025-03-04

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # PostgreSQL: idempotent adds (DB may already match schema from a dump or partial run).
    op.execute(sa.text("ALTER TABLE users ADD COLUMN IF NOT EXISTS photo VARCHAR"))
    op.execute(sa.text("ALTER TABLE users ADD COLUMN IF NOT EXISTS id_attachment VARCHAR"))
    op.execute(sa.text("ALTER TABLE users ADD COLUMN IF NOT EXISTS permit_attachment VARCHAR"))
    op.execute(sa.text("ALTER TABLE users ADD COLUMN IF NOT EXISTS has_permit VARCHAR"))
    op.execute(sa.text("ALTER TABLE users ADD COLUMN IF NOT EXISTS permit_expiry_date TIMESTAMP"))
    op.execute(sa.text("ALTER TABLE users ADD COLUMN IF NOT EXISTS permit_no VARCHAR"))


def downgrade() -> None:
    op.execute(sa.text("ALTER TABLE users DROP COLUMN IF EXISTS permit_no"))
    op.execute(sa.text("ALTER TABLE users DROP COLUMN IF EXISTS permit_expiry_date"))
    op.execute(sa.text("ALTER TABLE users DROP COLUMN IF EXISTS has_permit"))
    op.execute(sa.text("ALTER TABLE users DROP COLUMN IF EXISTS permit_attachment"))
    op.execute(sa.text("ALTER TABLE users DROP COLUMN IF EXISTS id_attachment"))
    op.execute(sa.text("ALTER TABLE users DROP COLUMN IF EXISTS photo"))
