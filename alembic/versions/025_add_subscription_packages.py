"""Add subscription packages table.

Revision ID: 025
Revises: 024
Create Date: 2026-03-31
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "025"
down_revision: Union[str, None] = "024"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "revenue_subcategories" not in tables:
        return

    if "subscription_packages" not in tables:
        op.create_table(
            "subscription_packages",
            sa.Column("id", sa.String(), nullable=False),
            sa.Column("name", sa.String(), nullable=False),
            sa.Column("cost", sa.Float(), nullable=False),
            sa.Column("revenue_subcategory_id", sa.String(), nullable=False),
            sa.Column("duration", sa.String(), nullable=False),
            sa.Column("features", sa.JSON(), nullable=True),
            sa.Column("datecreated", sa.DateTime(), nullable=False),
            sa.Column("createdby", sa.String(), nullable=True),
            sa.Column("dateupdated", sa.DateTime(), nullable=True),
            sa.Column("updatedby", sa.String(), nullable=True),
            sa.Column("datedeleted", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["revenue_subcategory_id"], ["revenue_subcategories.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
    if "subscription_packages" in set(sa.inspect(bind).get_table_names()):
        op.execute(
            sa.text(
                "CREATE INDEX IF NOT EXISTS ix_subscription_packages_revenue_subcategory_id "
                "ON subscription_packages (revenue_subcategory_id)"
            )
        )


def downgrade() -> None:
    op.execute(sa.text("DROP INDEX IF EXISTS ix_subscription_packages_revenue_subcategory_id"))
    op.execute(sa.text("DROP TABLE IF EXISTS subscription_packages"))
