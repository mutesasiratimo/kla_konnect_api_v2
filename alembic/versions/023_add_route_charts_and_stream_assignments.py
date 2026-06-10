"""Add route charts and revenue stream route chart assignments.

Revision ID: 023
Revises: 022
Create Date: 2026-03-31
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "023"
down_revision: Union[str, None] = "022"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    can_route_charts = "revenue_subcategories" in tables
    can_stream_route_links = can_route_charts and "revenue_streams" in tables

    if can_route_charts and "route_charts" not in tables:
        op.create_table(
            "route_charts",
            sa.Column("id", sa.String(), nullable=False),
            sa.Column("name", sa.String(), nullable=False),
            sa.Column("start_address", sa.String(), nullable=False),
            sa.Column("start_lat", sa.Float(), nullable=False),
            sa.Column("start_long", sa.Float(), nullable=False),
            sa.Column("end_address", sa.String(), nullable=False),
            sa.Column("end_lat", sa.Float(), nullable=False),
            sa.Column("end_long", sa.Float(), nullable=False),
            sa.Column("length", sa.Float(), nullable=False),
            sa.Column("revenue_subcategory_id", sa.String(), nullable=False),
            sa.Column("datecreated", sa.DateTime(), nullable=False),
            sa.Column("createdby", sa.String(), nullable=True),
            sa.Column("dateupdated", sa.DateTime(), nullable=True),
            sa.Column("updatedby", sa.String(), nullable=True),
            sa.Column("datedeleted", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["revenue_subcategory_id"], ["revenue_subcategories.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
    if can_route_charts and "route_charts" in set(sa.inspect(bind).get_table_names()):
        op.execute(
            sa.text(
                "CREATE INDEX IF NOT EXISTS ix_route_charts_revenue_subcategory_id ON route_charts (revenue_subcategory_id)"
            )
        )

    if can_stream_route_links and "revenue_stream_route_charts" not in tables:
        op.create_table(
            "revenue_stream_route_charts",
            sa.Column("id", sa.String(), nullable=False),
            sa.Column("revenue_stream_id", sa.String(), nullable=False),
            sa.Column("route_chart_id", sa.String(), nullable=False),
            sa.Column("datecreated", sa.DateTime(), nullable=False),
            sa.Column("createdby", sa.String(), nullable=True),
            sa.Column("dateupdated", sa.DateTime(), nullable=True),
            sa.Column("updatedby", sa.String(), nullable=True),
            sa.Column("datedeleted", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["revenue_stream_id"], ["revenue_streams.id"]),
            sa.ForeignKeyConstraint(["route_chart_id"], ["route_charts.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("revenue_stream_id", "route_chart_id", name="uq_revenue_stream_route_chart"),
        )
    if can_stream_route_links and "revenue_stream_route_charts" in set(
        sa.inspect(bind).get_table_names()
    ):
        op.execute(
            sa.text(
                "CREATE INDEX IF NOT EXISTS ix_revenue_stream_route_charts_revenue_stream_id "
                "ON revenue_stream_route_charts (revenue_stream_id)"
            )
        )
        op.execute(
            sa.text(
                "CREATE INDEX IF NOT EXISTS ix_revenue_stream_route_charts_route_chart_id "
                "ON revenue_stream_route_charts (route_chart_id)"
            )
        )


def downgrade() -> None:
    op.execute(sa.text("DROP INDEX IF EXISTS ix_revenue_stream_route_charts_route_chart_id"))
    op.execute(sa.text("DROP INDEX IF EXISTS ix_revenue_stream_route_charts_revenue_stream_id"))
    op.execute(sa.text("DROP TABLE IF EXISTS revenue_stream_route_charts"))

    op.execute(sa.text("DROP INDEX IF EXISTS ix_route_charts_revenue_subcategory_id"))
    op.execute(sa.text("DROP TABLE IF EXISTS route_charts"))
