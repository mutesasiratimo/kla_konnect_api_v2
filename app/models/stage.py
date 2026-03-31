import datetime as dt
import uuid
from typing import Any, Optional

import sqlalchemy as sa
from pydantic import BaseModel, Field

from app.db.database import metadata


stages_table = sa.Table(
    "stages",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),
    sa.Column("display_name", sa.String, nullable=False),
    sa.Column("registered_name", sa.String, nullable=True),
    sa.Column("address", sa.String, nullable=True),
    sa.Column("lat", sa.Float, nullable=True),
    sa.Column("lng", sa.Float, nullable=True),
    sa.Column("district", sa.String, nullable=True),
    sa.Column("county", sa.String, nullable=True),
    sa.Column("subcounty", sa.String, nullable=True),
    sa.Column("parish", sa.String, nullable=True),
    sa.Column("village", sa.String, nullable=True),
    sa.Column("leadership_id", sa.String, sa.ForeignKey("users.id"), nullable=True),
    # Audit fields
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
    sa.Column("createdby", sa.String, nullable=True),
    sa.Column("dateupdated", sa.DateTime, nullable=True),
    sa.Column("updatedby", sa.String, nullable=True),
    sa.Column("datedeleted", sa.DateTime, nullable=True),
)


class StageBase(BaseModel):
    display_name: str
    registered_name: Optional[str] = None
    address: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    district: Optional[str] = None
    county: Optional[str] = None
    subcounty: Optional[str] = None
    parish: Optional[str] = None
    village: Optional[str] = None
    leadership_id: Optional[str] = None


class StageCreate(StageBase):
    pass


class StageRead(StageBase):
    id: str

    class Config:
        from_attributes = True


class StageLeadershipSummary(BaseModel):
    id: str
    full_name: Optional[str] = None


class StageReadWithLeadership(StageRead):
    """Stage with optional leadership user summary for list/table views."""
    leadership: Optional[StageLeadershipSummary] = None


class StageUpdate(BaseModel):
    display_name: Optional[str] = None
    registered_name: Optional[str] = None
    address: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    district: Optional[str] = None
    county: Optional[str] = None
    subcounty: Optional[str] = None
    parish: Optional[str] = None
    village: Optional[str] = None
    leadership_id: Optional[str] = None
