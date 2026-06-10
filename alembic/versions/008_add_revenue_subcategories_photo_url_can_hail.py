"""Add photo_url and can_hail to revenue_subcategories.

Revision ID: 008
Revises: 007
Create Date: 2026-03-20
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "008"
down_revision: Union[str, None] = "007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if "revenue_subcategories" not in set(sa.inspect(bind).get_table_names()):
        return
    op.execute(sa.text("ALTER TABLE revenue_subcategories ADD COLUMN IF NOT EXISTS photo_url VARCHAR"))
    op.execute(
        sa.text("ALTER TABLE revenue_subcategories ADD COLUMN IF NOT EXISTS can_hail BOOLEAN NOT NULL DEFAULT false")
    )


def downgrade() -> None:
    bind = op.get_bind()
    if "revenue_subcategories" not in set(sa.inspect(bind).get_table_names()):
        return
    op.execute(
        sa.text("ALTER TABLE revenue_subcategories DROP COLUMN IF EXISTS can_hail")
    )
    op.execute(
        sa.text("ALTER TABLE revenue_subcategories DROP COLUMN IF EXISTS photo_url")
    )

