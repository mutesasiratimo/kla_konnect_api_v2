import datetime as dt
import uuid
from typing import Optional

import sqlalchemy as sa
from pydantic import BaseModel, Field

from app.db.database import metadata


route_charts_table = sa.Table(
    "route_charts",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),
    sa.Column("name", sa.String, nullable=False),
    sa.Column("start_address", sa.String, nullable=False),
    sa.Column("start_lat", sa.Float, nullable=False),
    sa.Column("start_long", sa.Float, nullable=False),
    sa.Column("end_address", sa.String, nullable=False),
    sa.Column("end_lat", sa.Float, nullable=False),
    sa.Column("end_long", sa.Float, nullable=False),
    sa.Column("length", sa.Float, nullable=False),
    sa.Column(
        "revenue_subcategory_id",
        sa.String,
        sa.ForeignKey("revenue_subcategories.id"),
        nullable=False,
        index=True,
    ),
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
    sa.Column("createdby", sa.String, nullable=True),
    sa.Column("dateupdated", sa.DateTime, nullable=True),
    sa.Column("updatedby", sa.String, nullable=True),
    sa.Column("datedeleted", sa.DateTime, nullable=True),
)


revenue_stream_route_charts_table = sa.Table(
    "revenue_stream_route_charts",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),
    sa.Column(
        "revenue_stream_id",
        sa.String,
        sa.ForeignKey("revenue_streams.id"),
        nullable=False,
        index=True,
    ),
    sa.Column(
        "route_chart_id",
        sa.String,
        sa.ForeignKey("route_charts.id"),
        nullable=False,
        index=True,
    ),
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
    sa.Column("createdby", sa.String, nullable=True),
    sa.Column("dateupdated", sa.DateTime, nullable=True),
    sa.Column("updatedby", sa.String, nullable=True),
    sa.Column("datedeleted", sa.DateTime, nullable=True),
    sa.UniqueConstraint(
        "revenue_stream_id",
        "route_chart_id",
        name="uq_revenue_stream_route_chart",
    ),
)


class RouteChartBase(BaseModel):
    name: str
    start_address: str
    start_lat: float
    start_long: float
    end_address: str
    end_lat: float
    end_long: float
    length: float = Field(gt=0)
    revenue_subcategory_id: str


class RouteChartCreate(RouteChartBase):
    createdby: Optional[str] = None


class RouteChartUpdate(BaseModel):
    name: Optional[str] = None
    start_address: Optional[str] = None
    start_lat: Optional[float] = None
    start_long: Optional[float] = None
    end_address: Optional[str] = None
    end_lat: Optional[float] = None
    end_long: Optional[float] = None
    length: Optional[float] = Field(default=None, gt=0)
    revenue_subcategory_id: Optional[str] = None
    updatedby: Optional[str] = None


class RouteChartRead(RouteChartBase):
    id: str
    datecreated: dt.datetime
    createdby: Optional[str] = None
    dateupdated: Optional[dt.datetime] = None
    updatedby: Optional[str] = None

    class Config:
        from_attributes = True


class RevenueStreamRouteChartBase(BaseModel):
    revenue_stream_id: str
    route_chart_id: str


class RevenueStreamRouteChartCreate(RevenueStreamRouteChartBase):
    createdby: Optional[str] = None


class RevenueStreamRouteChartUpdate(BaseModel):
    revenue_stream_id: Optional[str] = None
    route_chart_id: Optional[str] = None
    updatedby: Optional[str] = None


class RevenueStreamRouteChartRead(RevenueStreamRouteChartBase):
    id: str
    datecreated: dt.datetime
    createdby: Optional[str] = None
    dateupdated: Optional[dt.datetime] = None
    updatedby: Optional[str] = None

    class Config:
        from_attributes = True
