import datetime as dt
import uuid
from typing import Optional

import sqlalchemy as sa
from pydantic import BaseModel, Field

from app.db.database import metadata


# ── Tables ────────────────────────────────────────────────────────────────────

trips_table = sa.Table(
    "trips",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),

    # ── Passenger ─────────────────────────────────────────────────────────────
    sa.Column("user_id", sa.String, sa.ForeignKey("users.id"), nullable=False, index=True),

    # ── Origin ────────────────────────────────────────────────────────────────
    sa.Column("start_address", sa.String, nullable=True),
    sa.Column("start_lat", sa.Numeric(precision=10, scale=7), nullable=True),
    sa.Column("start_long", sa.Numeric(precision=10, scale=7), nullable=True),
    sa.Column("start_station", sa.String, nullable=True),

    # ── Destination ───────────────────────────────────────────────────────────
    sa.Column("end_address", sa.String, nullable=True),
    sa.Column("end_lat", sa.Numeric(precision=10, scale=7), nullable=True),
    sa.Column("end_long", sa.Numeric(precision=10, scale=7), nullable=True),
    sa.Column("end_station", sa.String, nullable=True),

    # ── Timing ────────────────────────────────────────────────────────────────
    sa.Column("starttime", sa.DateTime, nullable=False),
    sa.Column("endtime", sa.DateTime, nullable=True),
    sa.Column("duration", sa.Integer, nullable=True, comment="Duration in minutes"),

    # ── Seat booking ──────────────────────────────────────────────────────────
    sa.Column("seat_count", sa.Integer, nullable=False, default=1),

    # ── Relations ─────────────────────────────────────────────────────────────
    sa.Column(
        "revenue_subcategory_id",
        sa.String,
        sa.ForeignKey("revenue_subcategories.id"),
        nullable=True,
        index=True,
        comment="Must reference a subcategory where can_hail=true",
    ),
    sa.Column(
        "stream_id",
        sa.String,
        sa.ForeignKey("revenue_streams.id"),
        nullable=True,
        index=True,
        comment="The vehicle / revenue stream used for this trip",
    ),
    sa.Column(
        "operator_id",
        sa.String,
        sa.ForeignKey("users.id"),
        nullable=True,
        index=True,
        comment="Driver / operator assigned to this trip",
    ),
    sa.Column(
        "route_chart_id",
        sa.String,
        nullable=True,
        index=True,
        comment="FK to route_charts table (future module)",
    ),

    # ── Pricing ───────────────────────────────────────────────────────────────
    sa.Column("estimate", sa.Numeric(precision=12, scale=2), nullable=True),
    sa.Column("estimate_cost", sa.Numeric(precision=12, scale=2), nullable=True),
    sa.Column("cost", sa.Numeric(precision=12, scale=2), nullable=True),
    sa.Column("payment_method", sa.String(30), nullable=True),
    sa.Column("currency", sa.String(10), nullable=True, default="UGX"),

    # ── Workflow ──────────────────────────────────────────────────────────────
    # 0=cancelled, 1=pending, 2=confirmed, 3=in_progress, 4=completed, 5=no_show
    sa.Column("status", sa.String, nullable=False, default="1"),

    # ── Audit ─────────────────────────────────────────────────────────────────
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
    sa.Column("createdby", sa.String, nullable=True),
    sa.Column("dateupdated", sa.DateTime, nullable=True),
    sa.Column("updatedby", sa.String, nullable=True),
    sa.Column("datedeleted", sa.DateTime, nullable=True),

    sa.Index("ix_trips_user_status", "user_id", "status"),
    sa.Index("ix_trips_stream_starttime", "stream_id", "starttime"),
    sa.Index("ix_trips_operator_status", "operator_id", "status"),
)


trip_seats_table = sa.Table(
    "trip_seats",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),
    sa.Column("trip_id", sa.String, sa.ForeignKey("trips.id"), nullable=False, index=True),
    sa.Column(
        "passenger_id",
        sa.String,
        sa.ForeignKey("users.id"),
        nullable=True,
        comment="Null = seat reserved but no named passenger yet",
    ),
    sa.Column("seat_label", sa.String, nullable=True, comment="E.g. 'A1', 'Window', etc."),
    # 0=cancelled, 1=reserved, 2=confirmed, 3=boarded, 4=completed
    sa.Column("status", sa.String, nullable=False, default="1"),
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
    sa.Column("createdby", sa.String, nullable=True),
    sa.Column("dateupdated", sa.DateTime, nullable=True),
    sa.Column("updatedby", sa.String, nullable=True),
    sa.Column("datedeleted", sa.DateTime, nullable=True),
)


# ── Pydantic schemas ──────────────────────────────────────────────────────────

class TripSeatCreate(BaseModel):
    passenger_id: Optional[str] = None
    seat_label: Optional[str] = None


class TripSeatRead(BaseModel):
    id: str
    trip_id: str
    passenger_id: Optional[str] = None
    seat_label: Optional[str] = None
    status: str
    datecreated: dt.datetime

    class Config:
        from_attributes = True


class TripBase(BaseModel):
    # Origin
    start_address: Optional[str] = None
    start_lat: Optional[float] = None
    start_long: Optional[float] = None
    start_station: Optional[str] = None
    # Destination
    end_address: Optional[str] = None
    end_lat: Optional[float] = None
    end_long: Optional[float] = None
    end_station: Optional[str] = None
    # Timing
    starttime: dt.datetime
    endtime: Optional[dt.datetime] = None
    duration: Optional[int] = None
    # Seats
    seat_count: int = Field(default=1, ge=1)
    # Relations
    revenue_subcategory_id: Optional[str] = None
    stream_id: Optional[str] = None
    operator_id: Optional[str] = None
    route_chart_id: Optional[str] = None
    # Pricing
    estimate: Optional[float] = None
    estimate_cost: Optional[float] = None
    cost: Optional[float] = None
    payment_method: Optional[str] = None
    currency: Optional[str] = "UGX"


class TripCreate(TripBase):
    user_id: str
    createdby: Optional[str] = None
    # Optional named seats supplied at booking time
    seats: Optional[list[TripSeatCreate]] = Field(
        default=None,
        description="Optional per-seat details. If omitted, seat_count blank seats are created.",
    )


class TripUpdate(BaseModel):
    start_address: Optional[str] = None
    start_lat: Optional[float] = None
    start_long: Optional[float] = None
    start_station: Optional[str] = None
    end_address: Optional[str] = None
    end_lat: Optional[float] = None
    end_long: Optional[float] = None
    end_station: Optional[str] = None
    starttime: Optional[dt.datetime] = None
    endtime: Optional[dt.datetime] = None
    duration: Optional[int] = None
    seat_count: Optional[int] = Field(default=None, ge=1)
    stream_id: Optional[str] = None
    operator_id: Optional[str] = None
    route_chart_id: Optional[str] = None
    estimate: Optional[float] = None
    estimate_cost: Optional[float] = None
    cost: Optional[float] = None
    payment_method: Optional[str] = None
    currency: Optional[str] = None
    updatedby: Optional[str] = None


class TripRead(TripBase):
    id: str
    user_id: str
    status: str
    datecreated: dt.datetime
    createdby: Optional[str] = None
    dateupdated: Optional[dt.datetime] = None
    updatedby: Optional[str] = None

    class Config:
        from_attributes = True


class TripDetailRead(TripRead):
    seats: list[TripSeatRead] = []

    class Config:
        from_attributes = True


class TripStatusPayload(BaseModel):
    id: str
    updatedby: Optional[str] = None


class TripSetStatusPayload(BaseModel):
    id: str
    status: str
    updatedby: Optional[str] = None