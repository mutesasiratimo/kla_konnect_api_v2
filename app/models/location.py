import datetime as dt
import uuid

import sqlalchemy as sa
from pydantic import BaseModel

from app.db.database import metadata


locations_table = sa.Table(
    "locations",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),
    sa.Column("district", sa.String, nullable=False),
    sa.Column("county", sa.String, nullable=False),
    sa.Column("subcounty", sa.String, nullable=False),
    sa.Column("parish", sa.String, nullable=False),
    sa.Column("village", sa.String, nullable=False),
    sa.Column("status", sa.String, nullable=True),
    # Audit fields
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
    sa.Column("createdby", sa.String, nullable=True),
    sa.Column("dateupdated", sa.DateTime, nullable=True),
    sa.Column("updatedby", sa.String, nullable=True),
    sa.Column("datedeleted", sa.DateTime, nullable=True),
    sa.UniqueConstraint(
        "district", "county", "subcounty", "parish", "village", name="uq_location_full_name"
    ),
)


class LocationBase(BaseModel):
    district: str
    county: str
    subcounty: str
    parish: str
    village: str


class LocationCreate(LocationBase):
    pass


class LocationRead(LocationBase):
    id: str

    class Config:
        from_attributes = True

