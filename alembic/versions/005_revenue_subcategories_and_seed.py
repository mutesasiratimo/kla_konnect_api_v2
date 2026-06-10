"""Add revenue_subcategories table, subcategory_id on revenue_streams, and seed Transport + subcategories.

Revision ID: 005
Revises: 004
Create Date: 2025-03-08

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "005"
down_revision: Union[str, None] = "004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Fixed UUIDs for seed data (Transport category and its subcategories)
TRANSPORT_CATEGORY_ID = "a0000001-0000-4000-8000-000000000001"
SEED_SUBCATEGORIES = [
    ("boda", "Boda"),
    ("taxi", "Taxi"),
    ("bus", "Bus"),
    ("truck", "Truck"),
]


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "revenue_categories" not in tables or "revenue_streams" not in tables:
        return
    # Create revenue_subcategories table (IF NOT EXISTS: table may already exist from metadata.create_all)
    op.execute(sa.text("""
        CREATE TABLE IF NOT EXISTS revenue_subcategories (
            id VARCHAR NOT NULL PRIMARY KEY,
            category_id VARCHAR NOT NULL REFERENCES revenue_categories(id),
            code VARCHAR NOT NULL,
            name VARCHAR NOT NULL,
            description VARCHAR,
            datecreated TIMESTAMP WITHOUT TIME ZONE NOT NULL,
            createdby VARCHAR,
            dateupdated TIMESTAMP WITHOUT TIME ZONE,
            updatedby VARCHAR,
            datedeleted TIMESTAMP WITHOUT TIME ZONE,
            CONSTRAINT uq_revenue_subcategories_category_code UNIQUE (category_id, code)
        )
    """))

    # Add subcategory_id to revenue_streams
    op.execute(sa.text(
        "ALTER TABLE revenue_streams ADD COLUMN IF NOT EXISTS subcategory_id VARCHAR REFERENCES revenue_subcategories(id)"
    ))

    # Seed: Transport category (if not exists)
    op.execute(sa.text(f"""
        INSERT INTO revenue_categories (id, code, name, description, datecreated, createdby, dateupdated, updatedby, datedeleted)
        SELECT '{TRANSPORT_CATEGORY_ID}', 'TRANSPORT', 'Transport', 'Transport and mobility services', NOW(), 'system', NOW(), 'system', NULL
        WHERE NOT EXISTS (SELECT 1 FROM revenue_categories WHERE code = 'TRANSPORT')
    """))

    # Seed: subcategories under Transport (Boda, Taxi, Bus, Truck)
    for code, name in SEED_SUBCATEGORIES:
        code_upper = code.upper()
        op.execute(sa.text(f"""
            INSERT INTO revenue_subcategories (id, category_id, code, name, description, datecreated, createdby, dateupdated, updatedby, datedeleted)
            SELECT gen_random_uuid()::text, (SELECT id FROM revenue_categories WHERE code = 'TRANSPORT' LIMIT 1), '{code_upper}', '{name}', NULL, NOW(), 'system', NOW(), 'system', NULL
            WHERE EXISTS (SELECT 1 FROM revenue_categories WHERE code = 'TRANSPORT')
            AND NOT EXISTS (
                SELECT 1 FROM revenue_subcategories s
                JOIN revenue_categories c ON c.id = s.category_id AND c.code = 'TRANSPORT'
                WHERE s.code = '{code_upper}'
            )
        """))


def downgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "revenue_streams" in tables:
        op.execute(
            sa.text("ALTER TABLE revenue_streams DROP COLUMN IF EXISTS subcategory_id")
        )
    if "revenue_subcategories" in tables:
        op.execute(sa.text("DROP TABLE IF EXISTS revenue_subcategories"))
    if "revenue_categories" in tables:
        op.execute(sa.text("DELETE FROM revenue_categories WHERE code = 'TRANSPORT'"))
