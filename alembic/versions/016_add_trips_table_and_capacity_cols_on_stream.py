"""add commute module - trips, trip_seats; add capacity to revenue_streams

Revision ID: a3f7c1d84e02
Revises: 015
Create Date: 2026-03-22 10:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# ── Revision identifiers ──────────────────────────────────────────────────────
revision: str = 'a3f7c1d84e02'
down_revision: Union[str, None] = "015"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# ── Upgrade ───────────────────────────────────────────────────────────────────

def upgrade() -> None:

    # ── 1. Add capacity columns to revenue_streams ────────────────────────────
    op.add_column(
        'revenue_streams',
        sa.Column(
            'capacity',
            sa.Integer(),
            nullable=True,
            comment='Total seats on this vehicle',
        ),
    )
    op.add_column(
        'revenue_streams',
        sa.Column(
            'reserved_buffer',
            sa.Integer(),
            nullable=True,
            server_default='0',
            comment='Seats held back by operator',
        ),
    )

    # ── 2. Create trips table ─────────────────────────────────────────────────
    op.create_table(
        'trips',

        sa.Column('id', sa.String(), nullable=False),

        # Passenger
        sa.Column('user_id', sa.String(), nullable=False),

        # Origin
        sa.Column('start_address', sa.String(), nullable=True),
        sa.Column('start_lat', sa.Numeric(precision=10, scale=7), nullable=True),
        sa.Column('start_long', sa.Numeric(precision=10, scale=7), nullable=True),
        sa.Column('start_station', sa.String(), nullable=True),

        # Destination
        sa.Column('end_address', sa.String(), nullable=True),
        sa.Column('end_lat', sa.Numeric(precision=10, scale=7), nullable=True),
        sa.Column('end_long', sa.Numeric(precision=10, scale=7), nullable=True),
        sa.Column('end_station', sa.String(), nullable=True),

        # Timing
        sa.Column('starttime', sa.DateTime(), nullable=False),
        sa.Column('endtime', sa.DateTime(), nullable=True),
        sa.Column('duration', sa.Integer(), nullable=True, comment='Duration in minutes'),

        # Seats
        sa.Column('seat_count', sa.Integer(), nullable=False, server_default='1'),

        # Relations
        sa.Column('revenue_subcategory_id', sa.String(), nullable=False),
        sa.Column(
            'stream_id',
            sa.String(),
            nullable=True,
            comment='The vehicle / revenue stream used for this trip',
        ),
        sa.Column(
            'operator_id',
            sa.String(),
            nullable=True,
            comment='Driver / operator assigned to this trip',
        ),
        sa.Column(
            'route_chart_id',
            sa.String(),
            nullable=True,
            comment='FK to route_charts table (future module)',
        ),

        # Pricing
        sa.Column('estimate', sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column('cost', sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column('currency', sa.String(10), nullable=True, server_default='UGX'),

        # Workflow
        # 0=cancelled 1=pending 2=confirmed 3=in_progress 4=completed 5=no_show
        sa.Column('status', sa.String(), nullable=False, server_default='1'),

        # Audit
        sa.Column('datecreated', sa.DateTime(), nullable=False),
        sa.Column('createdby', sa.String(), nullable=True),
        sa.Column('dateupdated', sa.DateTime(), nullable=True),
        sa.Column('updatedby', sa.String(), nullable=True),
        sa.Column('datedeleted', sa.DateTime(), nullable=True),

        # Constraints
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_trips_user_id'),
        sa.ForeignKeyConstraint(
            ['revenue_subcategory_id'],
            ['revenue_subcategories.id'],
            name='fk_trips_revenue_subcategory_id',
        ),
        sa.ForeignKeyConstraint(
            ['stream_id'],
            ['revenue_streams.id'],
            name='fk_trips_stream_id',
        ),
        sa.ForeignKeyConstraint(
            ['operator_id'],
            ['users.id'],
            name='fk_trips_operator_id',
        ),
    )

    # Trips indexes
    op.create_index('ix_trips_user_id', 'trips', ['user_id'])
    op.create_index('ix_trips_stream_id', 'trips', ['stream_id'])
    op.create_index('ix_trips_operator_id', 'trips', ['operator_id'])
    op.create_index('ix_trips_revenue_subcategory_id', 'trips', ['revenue_subcategory_id'])
    op.create_index('ix_trips_starttime', 'trips', ['starttime'])
    op.create_index('ix_trips_status', 'trips', ['status'])
    op.create_index('ix_trips_user_status', 'trips', ['user_id', 'status'])
    op.create_index('ix_trips_stream_starttime', 'trips', ['stream_id', 'starttime'])
    op.create_index('ix_trips_operator_status', 'trips', ['operator_id', 'status'])

    # ── 3. Create trip_seats table ────────────────────────────────────────────
    op.create_table(
        'trip_seats',

        sa.Column('id', sa.String(), nullable=False),
        sa.Column('trip_id', sa.String(), nullable=False),
        sa.Column(
            'passenger_id',
            sa.String(),
            nullable=True,
            comment='Null = seat reserved but no named passenger yet',
        ),
        sa.Column('seat_label', sa.String(), nullable=True),

        # 0=cancelled 1=reserved 2=confirmed 3=boarded 4=completed
        sa.Column('status', sa.String(), nullable=False, server_default='1'),

        # Audit
        sa.Column('datecreated', sa.DateTime(), nullable=False),
        sa.Column('createdby', sa.String(), nullable=True),
        sa.Column('dateupdated', sa.DateTime(), nullable=True),
        sa.Column('updatedby', sa.String(), nullable=True),
        sa.Column('datedeleted', sa.DateTime(), nullable=True),

        # Constraints
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(
            ['trip_id'],
            ['trips.id'],
            name='fk_trip_seats_trip_id',
        ),
        sa.ForeignKeyConstraint(
            ['passenger_id'],
            ['users.id'],
            name='fk_trip_seats_passenger_id',
        ),
    )

    # Trip seats indexes
    op.create_index('ix_trip_seats_trip_id', 'trip_seats', ['trip_id'])
    op.create_index('ix_trip_seats_passenger_id', 'trip_seats', ['passenger_id'])
    op.create_index('ix_trip_seats_status', 'trip_seats', ['status'])


# ── Downgrade ─────────────────────────────────────────────────────────────────

def downgrade() -> None:

    # Drop trip_seats first (child table)
    op.drop_index('ix_trip_seats_status', table_name='trip_seats')
    op.drop_index('ix_trip_seats_passenger_id', table_name='trip_seats')
    op.drop_index('ix_trip_seats_trip_id', table_name='trip_seats')
    op.drop_table('trip_seats')

    # Drop trips
    op.drop_index('ix_trips_operator_status', table_name='trips')
    op.drop_index('ix_trips_stream_starttime', table_name='trips')
    op.drop_index('ix_trips_user_status', table_name='trips')
    op.drop_index('ix_trips_status', table_name='trips')
    op.drop_index('ix_trips_starttime', table_name='trips')
    op.drop_index('ix_trips_revenue_subcategory_id', table_name='trips')
    op.drop_index('ix_trips_operator_id', table_name='trips')
    op.drop_index('ix_trips_stream_id', table_name='trips')
    op.drop_index('ix_trips_user_id', table_name='trips')
    op.drop_table('trips')

    # Remove capacity columns from revenue_streams
    op.drop_column('revenue_streams', 'reserved_buffer')
    op.drop_column('revenue_streams', 'capacity')