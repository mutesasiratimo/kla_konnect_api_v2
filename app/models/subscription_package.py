import datetime as dt
import uuid
from typing import Any, Optional
from typing_extensions import Literal

import sqlalchemy as sa
from pydantic import BaseModel, Field

from app.db.database import metadata


subscription_packages_table = sa.Table(
    "subscription_packages",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),
    sa.Column("name", sa.String, nullable=False),
    sa.Column("cost", sa.Float, nullable=False),
    sa.Column(
        "revenue_subcategory_id",
        sa.String,
        sa.ForeignKey("revenue_subcategories.id"),
        nullable=False,
        index=True,
    ),
    sa.Column("duration", sa.String, nullable=False),  # monthly, weekly, quarterly, bi-annual, annually
    sa.Column("features", sa.JSON, nullable=True),
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
    sa.Column("createdby", sa.String, nullable=True),
    sa.Column("dateupdated", sa.DateTime, nullable=True),
    sa.Column("updatedby", sa.String, nullable=True),
    sa.Column("datedeleted", sa.DateTime, nullable=True),
)


class SubscriptionPackageBase(BaseModel):
    name: str
    cost: float = Field(gt=0)
    revenue_subcategory_id: str
    duration: Literal["monthly", "weekly", "quarterly", "bi-annual", "annually"]
    features: Optional[dict[str, Any]] = None


class SubscriptionPackageCreate(SubscriptionPackageBase):
    createdby: Optional[str] = None


class SubscriptionPackageUpdate(BaseModel):
    name: Optional[str] = None
    cost: Optional[float] = Field(default=None, gt=0)
    revenue_subcategory_id: Optional[str] = None
    duration: Optional[Literal["monthly", "weekly", "quarterly", "bi-annual", "annually"]] = None
    features: Optional[dict[str, Any]] = None
    updatedby: Optional[str] = None


class SubscriptionPackageRead(SubscriptionPackageBase):
    id: str
    datecreated: dt.datetime
    createdby: Optional[str] = None
    dateupdated: Optional[dt.datetime] = None
    updatedby: Optional[str] = None

    class Config:
        from_attributes = True
