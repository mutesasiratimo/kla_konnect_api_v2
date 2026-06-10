"""Allow null revenue_subcategory_id for trips.

Revision ID: 032
Revises: 031
Create Date: 2026-04-23
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "032"
down_revision: Union[str, None] = "031"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if "trips" not in set(sa.inspect(bind).get_table_names()):
        return
    op.alter_column("trips", "revenue_subcategory_id", existing_type=sa.String(), nullable=True)


def downgrade() -> None:
    bind = op.get_bind()
    if "trips" not in set(sa.inspect(bind).get_table_names()):
        return
    null_count = bind.execute(
        sa.text("SELECT COUNT(*) FROM trips WHERE revenue_subcategory_id IS NULL")
    ).scalar()
    if null_count and int(null_count) > 0:
        raise RuntimeError(
            "Cannot downgrade: trips.revenue_subcategory_id contains NULL values."
        )

    op.alter_column("trips", "revenue_subcategory_id", existing_type=sa.String(), nullable=False)
