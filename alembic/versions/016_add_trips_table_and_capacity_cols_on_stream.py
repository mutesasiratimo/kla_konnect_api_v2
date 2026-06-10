"""add commute module - trips, trip_seats; add capacity to revenue_streams

Revision ID: a3f7c1d84e02
Revises: 015
Create Date: 2026-03-22 10:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# ── Revision identifiers ──────────────────────────────────────────────────────
revision: str = "a3f7c1d84e02"
down_revision: Union[str, None] = "015"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tables(bind) -> set[str]:
    return set(sa.inspect(bind).get_table_names())


# ── Upgrade ───────────────────────────────────────────────────────────────────


def upgrade() -> None:
    bind = op.get_bind()
    tables = _tables(bind)

    mobility_fks = "revenue_streams" in tables and "revenue_subcategories" in tables

    if "revenue_streams" in tables:
        op.execute(
            sa.text("ALTER TABLE revenue_streams ADD COLUMN IF NOT EXISTS capacity INTEGER")
        )
        op.execute(
            sa.text(
                "ALTER TABLE revenue_streams ADD COLUMN IF NOT EXISTS reserved_buffer INTEGER DEFAULT 0"
            )
        )

    if "trips" not in tables:
        if mobility_fks:
            op.create_table(
                "trips",
                sa.Column("id", sa.String(), nullable=False),
                sa.Column("user_id", sa.String(), nullable=False),
                sa.Column("start_address", sa.String(), nullable=True),
                sa.Column("start_lat", sa.Numeric(precision=10, scale=7), nullable=True),
                sa.Column("start_long", sa.Numeric(precision=10, scale=7), nullable=True),
                sa.Column("start_station", sa.String(), nullable=True),
                sa.Column("end_address", sa.String(), nullable=True),
                sa.Column("end_lat", sa.Numeric(precision=10, scale=7), nullable=True),
                sa.Column("end_long", sa.Numeric(precision=10, scale=7), nullable=True),
                sa.Column("end_station", sa.String(), nullable=True),
                sa.Column("starttime", sa.DateTime(), nullable=False),
                sa.Column("endtime", sa.DateTime(), nullable=True),
                sa.Column("duration", sa.Integer(), nullable=True, comment="Duration in minutes"),
                sa.Column("seat_count", sa.Integer(), nullable=False, server_default="1"),
                sa.Column("revenue_subcategory_id", sa.String(), nullable=False),
                sa.Column(
                    "stream_id",
                    sa.String(),
                    nullable=True,
                    comment="The vehicle / revenue stream used for this trip",
                ),
                sa.Column(
                    "operator_id",
                    sa.String(),
                    nullable=True,
                    comment="Driver / operator assigned to this trip",
                ),
                sa.Column(
                    "route_chart_id",
                    sa.String(),
                    nullable=True,
                    comment="FK to route_charts table (future module)",
                ),
                sa.Column("estimate", sa.Numeric(precision=12, scale=2), nullable=True),
                sa.Column("cost", sa.Numeric(precision=12, scale=2), nullable=True),
                sa.Column("currency", sa.String(10), nullable=True, server_default="UGX"),
                sa.Column("status", sa.String(), nullable=False, server_default="1"),
                sa.Column("datecreated", sa.DateTime(), nullable=False),
                sa.Column("createdby", sa.String(), nullable=True),
                sa.Column("dateupdated", sa.DateTime(), nullable=True),
                sa.Column("updatedby", sa.String(), nullable=True),
                sa.Column("datedeleted", sa.DateTime(), nullable=True),
                sa.PrimaryKeyConstraint("id"),
                sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_trips_user_id"),
                sa.ForeignKeyConstraint(
                    ["revenue_subcategory_id"],
                    ["revenue_subcategories.id"],
                    name="fk_trips_revenue_subcategory_id",
                ),
                sa.ForeignKeyConstraint(
                    ["stream_id"],
                    ["revenue_streams.id"],
                    name="fk_trips_stream_id",
                ),
                sa.ForeignKeyConstraint(
                    ["operator_id"],
                    ["users.id"],
                    name="fk_trips_operator_id",
                ),
            )
        else:
            op.create_table(
                "trips",
                sa.Column("id", sa.String(), nullable=False),
                sa.Column("user_id", sa.String(), nullable=False),
                sa.Column("start_address", sa.String(), nullable=True),
                sa.Column("start_lat", sa.Numeric(precision=10, scale=7), nullable=True),
                sa.Column("start_long", sa.Numeric(precision=10, scale=7), nullable=True),
                sa.Column("start_station", sa.String(), nullable=True),
                sa.Column("end_address", sa.String(), nullable=True),
                sa.Column("end_lat", sa.Numeric(precision=10, scale=7), nullable=True),
                sa.Column("end_long", sa.Numeric(precision=10, scale=7), nullable=True),
                sa.Column("end_station", sa.String(), nullable=True),
                sa.Column("starttime", sa.DateTime(), nullable=False),
                sa.Column("endtime", sa.DateTime(), nullable=True),
                sa.Column("duration", sa.Integer(), nullable=True, comment="Duration in minutes"),
                sa.Column("seat_count", sa.Integer(), nullable=False, server_default="1"),
                sa.Column(
                    "revenue_subcategory_id",
                    sa.String(),
                    nullable=True,
                    comment="Optional legacy service/subcategory id (no revenue catalog in this DB)",
                ),
                sa.Column(
                    "stream_id",
                    sa.String(),
                    nullable=True,
                    comment="Optional route or service identifier for the trip",
                ),
                sa.Column(
                    "operator_id",
                    sa.String(),
                    nullable=True,
                    comment="Driver / operator assigned to this trip",
                ),
                sa.Column(
                    "route_chart_id",
                    sa.String(),
                    nullable=True,
                    comment="Optional route chart reference",
                ),
                sa.Column("estimate", sa.Numeric(precision=12, scale=2), nullable=True),
                sa.Column("cost", sa.Numeric(precision=12, scale=2), nullable=True),
                sa.Column("currency", sa.String(10), nullable=True, server_default="UGX"),
                sa.Column("status", sa.String(), nullable=False, server_default="1"),
                sa.Column("datecreated", sa.DateTime(), nullable=False),
                sa.Column("createdby", sa.String(), nullable=True),
                sa.Column("dateupdated", sa.DateTime(), nullable=True),
                sa.Column("updatedby", sa.String(), nullable=True),
                sa.Column("datedeleted", sa.DateTime(), nullable=True),
                sa.PrimaryKeyConstraint("id"),
                sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_trips_user_id"),
                sa.ForeignKeyConstraint(
                    ["operator_id"],
                    ["users.id"],
                    name="fk_trips_operator_id",
                ),
            )

    if "trips" in _tables(bind):
        for idx_sql in (
            "CREATE INDEX IF NOT EXISTS ix_trips_user_id ON trips (user_id)",
            "CREATE INDEX IF NOT EXISTS ix_trips_stream_id ON trips (stream_id)",
            "CREATE INDEX IF NOT EXISTS ix_trips_operator_id ON trips (operator_id)",
            "CREATE INDEX IF NOT EXISTS ix_trips_revenue_subcategory_id ON trips (revenue_subcategory_id)",
            "CREATE INDEX IF NOT EXISTS ix_trips_starttime ON trips (starttime)",
            "CREATE INDEX IF NOT EXISTS ix_trips_status ON trips (status)",
            "CREATE INDEX IF NOT EXISTS ix_trips_user_status ON trips (user_id, status)",
            "CREATE INDEX IF NOT EXISTS ix_trips_stream_starttime ON trips (stream_id, starttime)",
            "CREATE INDEX IF NOT EXISTS ix_trips_operator_status ON trips (operator_id, status)",
        ):
            op.execute(sa.text(idx_sql))

    tables = _tables(bind)
    if "trip_seats" not in tables:
        op.create_table(
            "trip_seats",
            sa.Column("id", sa.String(), nullable=False),
            sa.Column("trip_id", sa.String(), nullable=False),
            sa.Column(
                "passenger_id",
                sa.String(),
                nullable=True,
                comment="Null = seat reserved but no named passenger yet",
            ),
            sa.Column("seat_label", sa.String(), nullable=True),
            sa.Column("status", sa.String(), nullable=False, server_default="1"),
            sa.Column("datecreated", sa.DateTime(), nullable=False),
            sa.Column("createdby", sa.String(), nullable=True),
            sa.Column("dateupdated", sa.DateTime(), nullable=True),
            sa.Column("updatedby", sa.String(), nullable=True),
            sa.Column("datedeleted", sa.DateTime(), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            sa.ForeignKeyConstraint(
                ["trip_id"],
                ["trips.id"],
                name="fk_trip_seats_trip_id",
            ),
            sa.ForeignKeyConstraint(
                ["passenger_id"],
                ["users.id"],
                name="fk_trip_seats_passenger_id",
            ),
        )

    for idx_sql in (
        "CREATE INDEX IF NOT EXISTS ix_trip_seats_trip_id ON trip_seats (trip_id)",
        "CREATE INDEX IF NOT EXISTS ix_trip_seats_passenger_id ON trip_seats (passenger_id)",
        "CREATE INDEX IF NOT EXISTS ix_trip_seats_status ON trip_seats (status)",
    ):
        if "trip_seats" in _tables(bind):
            op.execute(sa.text(idx_sql))


# ── Downgrade ─────────────────────────────────────────────────────────────────


def downgrade() -> None:
    bind = op.get_bind()
    tables = _tables(bind)

    for name in (
        "ix_trip_seats_status",
        "ix_trip_seats_passenger_id",
        "ix_trip_seats_trip_id",
    ):
        op.execute(sa.text(f"DROP INDEX IF EXISTS {name}"))
    op.execute(sa.text("DROP TABLE IF EXISTS trip_seats"))

    for name in (
        "ix_trips_operator_status",
        "ix_trips_stream_starttime",
        "ix_trips_user_status",
        "ix_trips_status",
        "ix_trips_starttime",
        "ix_trips_revenue_subcategory_id",
        "ix_trips_operator_id",
        "ix_trips_stream_id",
        "ix_trips_user_id",
    ):
        op.execute(sa.text(f"DROP INDEX IF EXISTS {name}"))
    op.execute(sa.text("DROP TABLE IF EXISTS trips"))

    if "revenue_streams" in tables:
        op.execute(
            sa.text("ALTER TABLE revenue_streams DROP COLUMN IF EXISTS reserved_buffer")
        )
        op.execute(sa.text("ALTER TABLE revenue_streams DROP COLUMN IF EXISTS capacity"))
