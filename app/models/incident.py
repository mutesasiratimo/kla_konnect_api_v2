"""
Incident reporting: categories (with optional parent), incidents, and attachments.

Workflow status (stored as string in DB):
  pending/draft="0" (default for normal incidents)
  live/published="1" (default for city reports)
  resolved="2"
  rejected="3"
  archived="4"
"""
import datetime as dt
import math
import uuid
from enum import Enum
from typing import List, Literal, Optional

import sqlalchemy as sa
from pydantic import BaseModel, Field

from app.db.database import metadata
from app.models.user import UserRead


class IncidentAttachmentKind(str, Enum):
    """Media kind for rows in incident_attachments (stored as attachment_type in DB)."""

    image = "image"
    video = "video"
    audio = "audio"


class IncidentWorkflowStatus(str, Enum):
    """Canonical incident workflow; serializes to legacy string codes."""

    pending = "0"
    open = "1"  # live/published
    resolved = "2"
    rejected = "3"
    archived = "4"


class IncidentReactionKind(str, Enum):
    like = "like"
    dislike = "dislike"


def workflow_status_from_value(v: str | IncidentWorkflowStatus | None) -> Optional[IncidentWorkflowStatus]:
    if v is None:
        return None
    if isinstance(v, IncidentWorkflowStatus):
        return v
    s = str(v).strip()
    for m in IncidentWorkflowStatus:
        if m.value == s:
            return m
    return None


incident_categories_table = sa.Table(
    "incident_categories",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),
    sa.Column("name", sa.String, nullable=False),
    sa.Column("image", sa.String, nullable=True),
    sa.Column("description", sa.String, nullable=True),
    sa.Column("autoapprove", sa.Boolean, nullable=False, server_default=sa.text("false")),
    sa.Column("doesexpire", sa.Boolean, nullable=False, server_default=sa.text("false")),
    sa.Column("hourstoexpire", sa.Integer, nullable=True),
    sa.Column(
        "parent_category_id",
        sa.String,
        sa.ForeignKey("incident_categories.id", ondelete="SET NULL"),
        nullable=True,
    ),
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
    sa.Column("createdby", sa.String, nullable=True),
    sa.Column("dateupdated", sa.DateTime, nullable=True),
    sa.Column("updatedby", sa.String, nullable=True),
    sa.Column("status", sa.String, nullable=True),
)


incidents_table = sa.Table(
    "incidents",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),
    sa.Column("name", sa.String, nullable=False),
    sa.Column("description", sa.String, nullable=True),
    sa.Column("isemergency", sa.Boolean, nullable=False, server_default=sa.text("false")),
    sa.Column("iscityreport", sa.Boolean, nullable=False, server_default=sa.text("false")),
    sa.Column(
        "incident_category_id",
        sa.String,
        sa.ForeignKey("incident_categories.id"),
        nullable=False,
    ),
    sa.Column("address", sa.String, nullable=True),
    sa.Column("addresslat", sa.Float, nullable=True),
    sa.Column("addresslong", sa.Float, nullable=True),
    sa.Column("likes_count", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("dislikes_count", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("views_count", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("upvotes", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("cause", sa.String, nullable=True),
    sa.Column("fulldisruption", sa.Boolean, nullable=True, server_default=sa.text("false")),
    sa.Column("decibels", sa.Float, nullable=True),
    sa.Column("startdate", sa.DateTime, nullable=True),
    # Valid-until for listings (naive UTC); set from category doesexpire/hourstoexpire or client; NULL = no time limit
    sa.Column("enddate", sa.DateTime, nullable=True),
    sa.Column("series_id", sa.String, nullable=True, index=True),
    sa.Column("is_series_master", sa.Boolean, nullable=False, server_default=sa.text("false")),
    sa.Column("recurrence_frequency", sa.String, nullable=True),
    sa.Column("recurrence_interval", sa.Integer, nullable=True),
    sa.Column("recurrence_days_of_week", sa.JSON, nullable=True),
    sa.Column("recurrence_timezone", sa.String, nullable=True),
    sa.Column("recurrence_start_date", sa.Date, nullable=True),
    sa.Column("recurrence_end_date", sa.Date, nullable=True),
    sa.Column("recurrence_window_start", sa.Time, nullable=True),
    sa.Column("recurrence_window_end", sa.Time, nullable=True),
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
    sa.Column("createdby", sa.String, sa.ForeignKey("users.id"), nullable=True),
    sa.Column("dateupdated", sa.DateTime, nullable=True),
    sa.Column("updatedby", sa.String, nullable=True),
    sa.Column("status", sa.String, nullable=True),
    sa.Column("archive_reason", sa.Text, nullable=True),
    sa.Column("datedeleted", sa.DateTime, nullable=True),
    sa.Column("client_request_id", sa.String, nullable=True),
    sa.Column(
        "assigned_role_id",
        sa.String,
        sa.ForeignKey("roles.id", ondelete="SET NULL"),
        nullable=True,
    ),
)

incident_reactions_table = sa.Table(
    "incident_reactions",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),
    sa.Column(
        "incident_id",
        sa.String,
        sa.ForeignKey("incidents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    ),
    sa.Column(
        "user_id",
        sa.String,
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    ),
    sa.Column("reaction", sa.String, nullable=False),
    # Audit fields
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
    sa.Column("createdby", sa.String, nullable=True),
    sa.Column("dateupdated", sa.DateTime, nullable=True),
    sa.Column("updatedby", sa.String, nullable=True),
    sa.Column("datedeleted", sa.DateTime, nullable=True),
    sa.UniqueConstraint("incident_id", "user_id", name="uq_incident_reactions_incident_user"),
)


incident_attachments_table = sa.Table(
    "incident_attachments",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),
    sa.Column("incident_id", sa.String, sa.ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False),
    sa.Column("url", sa.Text, nullable=False),
    sa.Column("mime_type", sa.String, nullable=True),
    sa.Column(
        "attachment_type",
        sa.String,
        nullable=False,
        server_default=sa.text("'image'"),
    ),
    sa.Column("sort_order", sa.Integer, nullable=False, server_default=sa.text("0")),
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
    sa.Column("createdby", sa.String, nullable=True),
)


# ----- Pydantic -----


class IncidentCategoryBase(BaseModel):
    name: str
    image: Optional[str] = None
    description: Optional[str] = None
    autoapprove: bool = False
    doesexpire: bool = False
    hourstoexpire: Optional[int] = None
    parent_category_id: Optional[str] = None
    status: Optional[str] = "1"


class IncidentCategoryCreate(IncidentCategoryBase):
    createdby: Optional[str] = None


class IncidentCategoryRead(IncidentCategoryBase):
    id: str
    datecreated: dt.datetime
    createdby: Optional[str] = None
    dateupdated: Optional[dt.datetime] = None
    updatedby: Optional[str] = None

    class Config:
        from_attributes = True


class IncidentCategoryUpdate(BaseModel):
    name: Optional[str] = None
    image: Optional[str] = None
    description: Optional[str] = None
    autoapprove: Optional[bool] = None
    doesexpire: Optional[bool] = None
    hourstoexpire: Optional[int] = None
    parent_category_id: Optional[str] = None
    status: Optional[str] = None
    updatedby: Optional[str] = None


class IncidentAttachmentCreate(BaseModel):
    url: str
    attachment_type: IncidentAttachmentKind = IncidentAttachmentKind.image
    mime_type: Optional[str] = None
    sort_order: int = 0


class IncidentAttachmentRead(BaseModel):
    id: str
    incident_id: str
    url: str
    attachment_type: IncidentAttachmentKind
    mime_type: Optional[str] = None
    sort_order: int = 0
    datecreated: dt.datetime
    createdby: Optional[str] = None

    class Config:
        from_attributes = True


class IncidentBase(BaseModel):
    name: str
    description: Optional[str] = None
    isemergency: bool = False
    iscityreport: bool = False
    incident_category_id: str
    address: Optional[str] = None
    addresslat: Optional[float] = None
    addresslong: Optional[float] = None
    cause: Optional[str] = None
    fulldisruption: Optional[bool] = None
    decibels: Optional[float] = None
    startdate: Optional[dt.datetime] = Field(
        default=None,
        description="If omitted or null on register, stored as current UTC time.",
    )
    enddate: Optional[dt.datetime] = None  # valid-until for listings; NULL = no time limit
    status: IncidentWorkflowStatus = IncidentWorkflowStatus.pending


class IncidentCreate(IncidentBase):
    """Payload for registering an incident; createdby is set from JWT in API (not body)."""

    createdby: Optional[str] = Field(
        default=None,
        description="Deprecated: ignored when JWT is used; reporter is taken from token.",
    )
    recurrence: Optional["IncidentRecurrenceCreate"] = None


class IncidentRead(IncidentBase):
    id: str
    upvotes: int = 0
    assigned_role_id: Optional[str] = None
    likes_count: int = 0
    dislikes_count: int = 0
    views_count: int = 0
    series_id: Optional[str] = None
    is_series_master: bool = False
    recurrence_frequency: Optional[str] = None
    recurrence_interval: Optional[int] = None
    recurrence_days_of_week: Optional[List[int]] = None
    recurrence_timezone: Optional[str] = None
    recurrence_start_date: Optional[dt.date] = None
    recurrence_end_date: Optional[dt.date] = None
    recurrence_window_start: Optional[dt.time] = None
    recurrence_window_end: Optional[dt.time] = None
    datecreated: dt.datetime
    createdby: Optional[str] = None
    reported_by: Optional[UserRead] = None
    dateupdated: Optional[dt.datetime] = None
    updatedby: Optional[str] = None
    archive_reason: Optional[str] = None

    class Config:
        from_attributes = True


class IncidentDetailRead(IncidentRead):
    attachments: List[IncidentAttachmentRead] = Field(default_factory=list)


class IncidentUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    isemergency: Optional[bool] = None
    iscityreport: Optional[bool] = None
    incident_category_id: Optional[str] = None
    address: Optional[str] = None
    addresslat: Optional[float] = None
    addresslong: Optional[float] = None
    cause: Optional[str] = None
    fulldisruption: Optional[bool] = None
    decibels: Optional[float] = None
    startdate: Optional[dt.datetime] = None
    enddate: Optional[dt.datetime] = None
    assigned_role_id: Optional[str] = None
    updatedby: Optional[str] = None


class IncidentRecurrenceCreate(BaseModel):
    """Simple pre-generated recurrence pattern for city reports/incidents."""

    frequency: Literal["daily", "weekly"] = "daily"
    interval: int = Field(default=1, ge=1, le=30)
    days_of_week: Optional[List[int]] = Field(
        default=None,
        description="0=Monday ... 6=Sunday. Optional for daily; required for weekly.",
    )
    timezone: str = Field(default="UTC", description="IANA timezone, e.g. Africa/Kampala")
    start_date: dt.date
    end_date: dt.date
    window_start: dt.time
    window_end: dt.time


class IncidentReactionSetPayload(BaseModel):
    reaction: IncidentReactionKind


class IncidentWithCategoryRead(BaseModel):
    """Incident row joined with its category (list/dashboard views)."""

    incident_id: str
    incident_name: str
    incident_description: Optional[str] = None
    incident_category_id: str
    isemergency: bool
    iscityreport: bool
    address: Optional[str] = None
    addresslat: Optional[float] = None
    addresslong: Optional[float] = None
    upvotes: int = 0
    likes_count: int = 0
    dislikes_count: int = 0
    views_count: int = 0
    category_name: Optional[str] = None
    category_image: Optional[str] = None
    category_description: Optional[str] = None
    category_autoapprove: bool = False
    category_doesexpire: bool = False
    category_hourstoexpire: Optional[int] = None
    createdby: Optional[str] = None
    datecreated: dt.datetime
    dateupdated: Optional[dt.datetime] = None
    updatedby: Optional[str] = None
    status: Optional[str] = None
    startdate: Optional[dt.datetime] = None
    enddate: Optional[dt.datetime] = None
    cause: Optional[str] = None
    fulldisruption: Optional[bool] = None
    decibels: Optional[float] = None
    assigned_role_id: Optional[str] = None
    reported_by: Optional[UserRead] = None

    class Config:
        from_attributes = True


class IncidentNearMeRead(IncidentRead):
    """Incident payload for near-me endpoint with nested category details."""

    incident_category: Optional[IncidentCategoryRead] = None
    distance_meters: float

    class Config:
        from_attributes = True


class IncidentAssignRequest(BaseModel):
    """Assign an incident to all users mapped to a role (user_roles and legacy users.role_id)."""

    role_id: str


class IncidentAssignResponse(BaseModel):
    incident: IncidentRead
    notified_users: int


class IncidentStatusPayload(BaseModel):
    """Body for archive / resolve / etc. (legacy-style)."""

    id: str
    updatedby: Optional[str] = None
    reason: Optional[str] = Field(
        default=None,
        description="Required when archiving; ignored by resolve/restore/reject.",
    )


class IncidentSetStatusPayload(BaseModel):
    id: str
    status: IncidentWorkflowStatus
    updatedby: Optional[str] = None
    reason: Optional[str] = Field(
        default=None,
        description="Required when status is archived.",
    )


class IncidentCategoryTreeNode(IncidentCategoryRead):
    children: List["IncidentCategoryTreeNode"] = Field(default_factory=list)


IncidentCategoryTreeNode.model_rebuild()
IncidentCreate.model_rebuild()


def haversine_distance_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in meters (same as legacy register_incident)."""
    r_earth = 6371000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return r_earth * c
