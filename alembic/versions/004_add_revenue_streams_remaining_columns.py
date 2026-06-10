"""Add all remaining revenue_streams columns to match the model.

Revision ID: 004
Revises: 003
Create Date: 2025-03-08

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "004"
down_revision: Union[str, None] = "003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if "revenue_streams" not in set(sa.inspect(bind).get_table_names()):
        return
    # PostgreSQL: ADD COLUMN IF NOT EXISTS (idempotent)
    for col_sql in [
        "ADD COLUMN IF NOT EXISTS category_subtype_id VARCHAR",
        "ADD COLUMN IF NOT EXISTS tariff_frequency VARCHAR",
        "ADD COLUMN IF NOT EXISTS tariff_amount FLOAT",
        "ADD COLUMN IF NOT EXISTS last_payment_date TIMESTAMP",
        "ADD COLUMN IF NOT EXISTS last_renewal_date TIMESTAMP",
        "ADD COLUMN IF NOT EXISTS next_renewal_date TIMESTAMP",
        "ADD COLUMN IF NOT EXISTS revenue_activity VARCHAR",
        "ADD COLUMN IF NOT EXISTS vessel_type VARCHAR",
        "ADD COLUMN IF NOT EXISTS vessel_storage VARCHAR",
        "ADD COLUMN IF NOT EXISTS vessel_material VARCHAR",
        "ADD COLUMN IF NOT EXISTS vessel_safety_equip VARCHAR",
        "ADD COLUMN IF NOT EXISTS vessel_length FLOAT",
        "ADD COLUMN IF NOT EXISTS vessel_propulsion VARCHAR",
        "ADD COLUMN IF NOT EXISTS daily_active_hours FLOAT",
        "ADD COLUMN IF NOT EXISTS company_type VARCHAR",
        "ADD COLUMN IF NOT EXISTS business_type VARCHAR",
        "ADD COLUMN IF NOT EXISTS reg_no VARCHAR",
        "ADD COLUMN IF NOT EXISTS vin VARCHAR",
        "ADD COLUMN IF NOT EXISTS tin VARCHAR",
        "ADD COLUMN IF NOT EXISTS brn VARCHAR",
        "ADD COLUMN IF NOT EXISTS business_name VARCHAR",
        "ADD COLUMN IF NOT EXISTS trading_name VARCHAR",
        "ADD COLUMN IF NOT EXISTS establishment_type VARCHAR",
        "ADD COLUMN IF NOT EXISTS staff_count_male INTEGER",
        "ADD COLUMN IF NOT EXISTS staff_count_female INTEGER",
        "ADD COLUMN IF NOT EXISTS bed_count INTEGER",
        "ADD COLUMN IF NOT EXISTS room_count INTEGER",
        "ADD COLUMN IF NOT EXISTS has_restaurant BOOLEAN",
        "ADD COLUMN IF NOT EXISTS has_bar BOOLEAN",
        "ADD COLUMN IF NOT EXISTS has_gym BOOLEAN",
        "ADD COLUMN IF NOT EXISTS has_health_club BOOLEAN",
        "ADD COLUMN IF NOT EXISTS has_conference BOOLEAN",
        "ADD COLUMN IF NOT EXISTS has_pool BOOLEAN",
        "ADD COLUMN IF NOT EXISTS permit_no VARCHAR",
        "ADD COLUMN IF NOT EXISTS color VARCHAR",
        "ADD COLUMN IF NOT EXISTS logbook_no VARCHAR",
        "ADD COLUMN IF NOT EXISTS engine_hp FLOAT",
        "ADD COLUMN IF NOT EXISTS engine_no VARCHAR",
        "ADD COLUMN IF NOT EXISTS model VARCHAR",
        "ADD COLUMN IF NOT EXISTS address_lat FLOAT",
        "ADD COLUMN IF NOT EXISTS address_long FLOAT",
        "ADD COLUMN IF NOT EXISTS division_id VARCHAR",
        "ADD COLUMN IF NOT EXISTS stage_id VARCHAR",
        "ADD COLUMN IF NOT EXISTS purpose VARCHAR",
        "ADD COLUMN IF NOT EXISTS type VARCHAR",
    ]:
        op.execute(sa.text(f"ALTER TABLE revenue_streams {col_sql}"))


def downgrade() -> None:
    bind = op.get_bind()
    if "revenue_streams" not in set(sa.inspect(bind).get_table_names()):
        return
    for col in (
        "type", "purpose", "stage_id", "division_id", "address_long", "address_lat",
        "model", "engine_no", "engine_hp", "logbook_no", "color", "permit_no",
        "has_pool", "has_conference", "has_health_club", "has_gym", "has_bar", "has_restaurant",
        "room_count", "bed_count", "staff_count_female", "staff_count_male",
        "establishment_type", "trading_name", "business_name", "brn", "tin", "vin", "reg_no",
        "business_type", "company_type", "daily_active_hours", "vessel_propulsion", "vessel_length",
        "vessel_safety_equip", "vessel_material", "vessel_storage", "vessel_type",
        "revenue_activity", "next_renewal_date", "last_renewal_date", "last_payment_date",
        "tariff_amount", "tariff_frequency", "category_subtype_id",
    ):
        op.execute(
            sa.text(f"ALTER TABLE revenue_streams DROP COLUMN IF EXISTS {col}")
        )
