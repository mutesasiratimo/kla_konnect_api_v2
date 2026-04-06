"""Add user firstname, lastothernames, id_type, id_number.

Revision ID: 002
Revises: 001
Create Date: 2025-03-08

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(sa.text("ALTER TABLE users ADD COLUMN IF NOT EXISTS firstname VARCHAR"))
    op.execute(sa.text("ALTER TABLE users ADD COLUMN IF NOT EXISTS lastothernames VARCHAR"))
    op.execute(sa.text("ALTER TABLE users ADD COLUMN IF NOT EXISTS id_type VARCHAR"))
    op.execute(sa.text("ALTER TABLE users ADD COLUMN IF NOT EXISTS id_number VARCHAR"))
    op.execute(sa.text("ALTER TABLE users ADD COLUMN IF NOT EXISTS fcm_token VARCHAR"))
    op.execute(
        sa.text("CREATE INDEX IF NOT EXISTS ix_users_id_number ON users (id_number)")
    )


def downgrade() -> None:
    op.execute(sa.text("DROP INDEX IF EXISTS ix_users_id_number"))
    op.execute(sa.text("ALTER TABLE users DROP COLUMN IF EXISTS fcm_token"))
    op.execute(sa.text("ALTER TABLE users DROP COLUMN IF EXISTS id_number"))
    op.execute(sa.text("ALTER TABLE users DROP COLUMN IF EXISTS id_type"))
    op.execute(sa.text("ALTER TABLE users DROP COLUMN IF EXISTS lastothernames"))
    op.execute(sa.text("ALTER TABLE users DROP COLUMN IF EXISTS firstname"))
