"""Add location hierarchy (district, county, subcounty, parish, village) to users and revenue_streams.

Revision ID: 007
Revises: 006
Create Date: 2025-03-08

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "007"
down_revision: Union[str, None] = "006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

LOCATION_COLS = ["district", "county", "subcounty", "parish", "village"]


def upgrade() -> None:
    for col in LOCATION_COLS:
        op.execute(sa.text(f"ALTER TABLE users ADD COLUMN IF NOT EXISTS {col} VARCHAR"))
    bind = op.get_bind()
    if "revenue_streams" in set(sa.inspect(bind).get_table_names()):
        for col in LOCATION_COLS:
            op.execute(sa.text(f"ALTER TABLE revenue_streams ADD COLUMN IF NOT EXISTS {col} VARCHAR"))


def downgrade() -> None:
    bind = op.get_bind()
    if "revenue_streams" in set(sa.inspect(bind).get_table_names()):
        for col in reversed(LOCATION_COLS):
            op.execute(
                sa.text(f"ALTER TABLE revenue_streams DROP COLUMN IF EXISTS {col}")
            )
    for col in reversed(LOCATION_COLS):
        op.execute(sa.text(f"ALTER TABLE users DROP COLUMN IF EXISTS {col}"))
