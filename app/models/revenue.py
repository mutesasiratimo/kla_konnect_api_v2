import datetime as dt
import uuid
from typing import Optional

import sqlalchemy as sa
from pydantic import BaseModel, EmailStr, Field

from app.db.database import metadata
from app.models.user import UserRead

# Owner and operator are both represented by the same User entity (users table).
# We use owner_id and primary_operator_id FKs to users; no separate Owner/Operator classes.


revenue_categories_table = sa.Table(
    "revenue_categories",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),
    sa.Column("code", sa.String, nullable=False, unique=True),
    sa.Column("name", sa.String, nullable=False),
    sa.Column("description", sa.String, nullable=True),
    # Audit fields
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
    sa.Column("createdby", sa.String, nullable=True),
    sa.Column("dateupdated", sa.DateTime, nullable=True),
    sa.Column("updatedby", sa.String, nullable=True),
    sa.Column("datedeleted", sa.DateTime, nullable=True),
)


revenue_subcategories_table = sa.Table(
    "revenue_subcategories",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),
    sa.Column("category_id", sa.String, sa.ForeignKey("revenue_categories.id"), nullable=False),
    sa.Column("code", sa.String, nullable=False),
    sa.Column("name", sa.String, nullable=False),
    sa.Column("description", sa.String, nullable=True),
    sa.Column("photo_url", sa.String, nullable=True),
    sa.Column("can_hail", sa.Boolean, nullable=False, server_default=sa.text("false")),
    # Audit fields
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
    sa.Column("createdby", sa.String, nullable=True),
    sa.Column("dateupdated", sa.DateTime, nullable=True),
    sa.Column("updatedby", sa.String, nullable=True),
    sa.Column("datedeleted", sa.DateTime, nullable=True),
    sa.UniqueConstraint("category_id", "code", name="uq_revenue_subcategories_category_code"),
)


revenue_streams_table = sa.Table(
    "revenue_streams",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),
    sa.Column("reg_reference_no", sa.String, nullable=True),  # City Revenue Assurance Identity (CRAIN)
    sa.Column("name", sa.String, nullable=False),
    sa.Column("description", sa.String, nullable=True),
    sa.Column("category_id", sa.String, sa.ForeignKey("revenue_categories.id"), nullable=False),
    sa.Column("subcategory_id", sa.String, sa.ForeignKey("revenue_subcategories.id"), nullable=True),
    sa.Column("category_subtype_id", sa.String, nullable=True),  # legacy / optional
    # Tariff / subscription
    sa.Column("tariff_frequency", sa.String, nullable=True),
    sa.Column("tariff_amount", sa.Float, nullable=True),
    sa.Column("last_payment_date", sa.DateTime, nullable=True),
    sa.Column("last_renewal_date", sa.DateTime, nullable=True),
    sa.Column("next_renewal_date", sa.DateTime, nullable=True),
    sa.Column("revenue_activity", sa.String, nullable=True),
    # Vessel (marine/water transport)
    sa.Column("vessel_type", sa.String, nullable=True),
    sa.Column("vessel_storage", sa.String, nullable=True),
    sa.Column("vessel_material", sa.String, nullable=True),
    sa.Column("vessel_safety_equip", sa.String, nullable=True),
    sa.Column("vessel_length", sa.Float, nullable=True),
    sa.Column("vessel_propulsion", sa.String, nullable=True),
    sa.Column("daily_active_hours", sa.Float, nullable=True),
    # Business
    sa.Column("company_type", sa.String, nullable=True),  # sole proprietor, LLC, etc
    sa.Column("business_type", sa.String, nullable=True),  # tour & travel, GH, L, VH, etc
    sa.Column("reg_no", sa.String, nullable=True),
    sa.Column("vin", sa.String, nullable=True),
    sa.Column("tin", sa.String, nullable=True),
    sa.Column("brn", sa.String, nullable=True),
    sa.Column("business_name", sa.String, nullable=True),
    sa.Column("trading_name", sa.String, nullable=True),
    sa.Column("establishment_type", sa.String, nullable=True),
    sa.Column("staff_count_male", sa.Integer, nullable=True),
    sa.Column("staff_count_female", sa.Integer, nullable=True),
    sa.Column("bed_count", sa.Integer, nullable=True),
    sa.Column("room_count", sa.Integer, nullable=True),
    sa.Column("has_restaurant", sa.Boolean, nullable=True),
    sa.Column("has_bar", sa.Boolean, nullable=True),
    sa.Column("has_gym", sa.Boolean, nullable=True),
    sa.Column("has_health_club", sa.Boolean, nullable=True),
    sa.Column("has_conference", sa.Boolean, nullable=True),
    sa.Column("has_pool", sa.Boolean, nullable=True),
    sa.Column("permit_no", sa.String, nullable=True),
    # Vehicle / asset
    sa.Column("color", sa.String, nullable=True),
    sa.Column("logbook_no", sa.String, nullable=True),
    sa.Column("engine_hp", sa.Float, nullable=True),
    sa.Column("engine_no", sa.String, nullable=True),
    sa.Column("model", sa.String, nullable=True),
    # Owner/operator and location
    sa.Column("owner_id", sa.String, sa.ForeignKey("users.id"), nullable=True),
    sa.Column("primary_operator_id", sa.String, sa.ForeignKey("users.id"), nullable=True),
    sa.Column("address", sa.String, nullable=True),
    sa.Column("address_lat", sa.Float, nullable=True),
    sa.Column("address_long", sa.Float, nullable=True),
    sa.Column("district", sa.String, nullable=True),
    sa.Column("county", sa.String, nullable=True),
    sa.Column("subcounty", sa.String, nullable=True),
    sa.Column("parish", sa.String, nullable=True),
    sa.Column("village", sa.String, nullable=True),
    sa.Column("division_id", sa.String, nullable=True),
    sa.Column("stage_id", sa.String, nullable=True),
    sa.Column("purpose", sa.String, nullable=True),
    sa.Column("type", sa.String, nullable=True),  # stream type / classification
    # Booking/Capacity Fields
    sa.Column("capacity", sa.Integer, nullable=True, comment="Total seats on this vehicle"),
    sa.Column("reserved_buffer", sa.Integer, nullable=True, default=0, comment="Seats held back by operator"),
    # Audit fields
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
    sa.Column("createdby", sa.String, nullable=True),
    sa.Column("dateupdated", sa.DateTime, nullable=True),
    sa.Column("updatedby", sa.String, nullable=True),
    sa.Column("datedeleted", sa.DateTime, nullable=True),
)


revenue_stream_operators_table = sa.Table(
    "revenue_stream_operators",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),
    sa.Column("revenue_stream_id", sa.String, sa.ForeignKey("revenue_streams.id"), nullable=False),
    sa.Column("operator_id", sa.String, sa.ForeignKey("users.id"), nullable=False),
    sa.Column("is_primary", sa.Boolean, nullable=False, server_default=sa.text("false")),
    # Audit fields
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
    sa.Column("createdby", sa.String, nullable=True),
    sa.Column("dateupdated", sa.DateTime, nullable=True),
    sa.Column("updatedby", sa.String, nullable=True),
    sa.Column("datedeleted", sa.DateTime, nullable=True),
)


revenue_subscriptions_table = sa.Table(
    "revenue_subscriptions",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),
    sa.Column("category_id", sa.String, sa.ForeignKey("revenue_categories.id"), nullable=False),
    sa.Column("revenue_stream_id", sa.String, sa.ForeignKey("revenue_streams.id"), nullable=True),
    sa.Column("package_id", sa.String, sa.ForeignKey("subscription_packages.id"), nullable=True),
    sa.Column("amount", sa.Float, nullable=False),
    sa.Column("amount_paid", sa.Float, nullable=False, server_default=sa.text("0")),
    sa.Column("currency", sa.String, nullable=True),
    sa.Column("frequency", sa.String, nullable=False),  # e.g. DAILY, WEEKLY, MONTHLY
    sa.Column("frequency_days", sa.Integer, nullable=True),
    sa.Column("start_date", sa.DateTime, nullable=True),
    sa.Column("end_date", sa.DateTime, nullable=True),
    sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.text("true")),
    # Audit fields
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
    sa.Column("createdby", sa.String, nullable=True),
    sa.Column("dateupdated", sa.DateTime, nullable=True),
    sa.Column("updatedby", sa.String, nullable=True),
    sa.Column("datedeleted", sa.DateTime, nullable=True),
)


class RevenueCategoryBase(BaseModel):
    code: str
    name: str
    description: Optional[str] = None


class RevenueCategoryCreate(RevenueCategoryBase):
    pass


class RevenueCategoryRead(RevenueCategoryBase):
    id: str

    class Config:
        from_attributes = True


class RevenueCategoryUpdate(BaseModel):
    code: Optional[str] = None
    name: Optional[str] = None
    description: Optional[str] = None


class RevenueSubcategoryBase(BaseModel):
    category_id: str
    code: str
    name: str
    description: Optional[str] = None
    photo_url: Optional[str] = None
    can_hail: bool = False


class RevenueSubcategoryCreate(RevenueSubcategoryBase):
    pass


class RevenueSubcategoryRead(RevenueSubcategoryBase):
    id: str

    class Config:
        from_attributes = True


class RevenueSubcategoryUpdate(BaseModel):
    code: Optional[str] = None
    name: Optional[str] = None
    description: Optional[str] = None
    photo_url: Optional[str] = None
    can_hail: Optional[bool] = None


class RevenueStreamBase(BaseModel):
    name: str
    description: Optional[str] = None
    category_id: str
    subcategory_id: Optional[str] = None
    category_subtype_id: Optional[str] = None
    reg_reference_no: Optional[str] = None
    # Tariff
    tariff_frequency: Optional[str] = None
    tariff_amount: Optional[float] = None
    last_payment_date: Optional[dt.datetime] = None
    last_renewal_date: Optional[dt.datetime] = None
    next_renewal_date: Optional[dt.datetime] = None
    revenue_activity: Optional[str] = None
    # Vessel
    vessel_type: Optional[str] = None
    vessel_storage: Optional[str] = None
    vessel_material: Optional[str] = None
    vessel_safety_equip: Optional[str] = None
    vessel_length: Optional[float] = None
    vessel_propulsion: Optional[str] = None
    daily_active_hours: Optional[float] = None
    # Business
    company_type: Optional[str] = None
    business_type: Optional[str] = None
    reg_no: Optional[str] = None
    vin: Optional[str] = None
    tin: Optional[str] = None
    brn: Optional[str] = None
    business_name: Optional[str] = None
    trading_name: Optional[str] = None
    establishment_type: Optional[str] = None
    staff_count_male: Optional[int] = None
    staff_count_female: Optional[int] = None
    bed_count: Optional[int] = None
    room_count: Optional[int] = None
    has_restaurant: Optional[bool] = None
    has_bar: Optional[bool] = None
    has_gym: Optional[bool] = None
    has_health_club: Optional[bool] = None
    has_conference: Optional[bool] = None
    has_pool: Optional[bool] = None
    permit_no: Optional[str] = None
    # Vehicle / asset
    color: Optional[str] = None
    logbook_no: Optional[str] = None
    engine_hp: Optional[float] = None
    engine_no: Optional[str] = None
    model: Optional[str] = None
    # Booking/Capacity Fields
    capacity: Optional[int] = None
    reserved_buffer: Optional[int] = None
    # Owner/operator and location
    owner_id: Optional[str] = None
    primary_operator_id: Optional[str] = None
    address: Optional[str] = None
    address_lat: Optional[float] = None
    address_long: Optional[float] = None
    district: Optional[str] = None
    county: Optional[str] = None
    subcounty: Optional[str] = None
    parish: Optional[str] = None
    village: Optional[str] = None
    division_id: Optional[str] = None
    stage_id: Optional[str] = None
    purpose: Optional[str] = None
    type: Optional[str] = None


class RevenueStreamCreate(RevenueStreamBase):
    pass


class UserOnboardingInput(BaseModel):
    """
    Shared object for primary_operator and owner when onboarding a revenue stream.
    Same User entity for both. If id is provided and non-empty, use it and skip DB lookups.
    """
    id: Optional[str] = Field(None, description="Existing user id; if set and non-empty, skip lookups.")
    email: EmailStr
    phone: Optional[str] = None
    full_name: Optional[str] = None
    firstname: Optional[str] = None
    lastothernames: Optional[str] = None
    id_type: Optional[str] = None
    id_number: Optional[str] = None
    role_id: Optional[str] = None
    photo: Optional[str] = None
    id_attachment: Optional[str] = None
    permit_attachment: Optional[str] = None
    has_permit: Optional[str] = None
    permit_expiry_date: Optional[dt.datetime] = None
    permit_no: Optional[str] = None
    password: Optional[str] = Field(
        None,
        description="Optional. Defaults to empty when creating a new user; account inactive until verified.",
    )
    district: Optional[str] = None
    county: Optional[str] = None
    subcounty: Optional[str] = None
    parish: Optional[str] = None
    village: Optional[str] = None


class RevenueStreamOnboardRequest(RevenueStreamBase):
    """Onboard a revenue stream with optional owner and primary_operator as user objects (create or link by email)."""
    owner: Optional[UserOnboardingInput] = None
    primary_operator: Optional[UserOnboardingInput] = None


class RevenueStreamRead(RevenueStreamBase):
    id: str
    owner: Optional[UserRead] = None
    primary_operator: Optional[UserRead] = None

    class Config:
        from_attributes = True


class RevenueSubscriptionBase(BaseModel):
    category_id: str
    revenue_stream_id: Optional[str] = None
    package_id: Optional[str] = None
    amount: float
    amount_paid: float = 0
    currency: Optional[str] = None
    frequency: str = Field(..., description="E.g. DAILY, WEEKLY, MONTHLY")
    frequency_days: Optional[int] = None
    start_date: Optional[dt.datetime] = None
    end_date: Optional[dt.datetime] = None


class RevenueSubscriptionCreate(RevenueSubscriptionBase):
    pass


class RevenueSubscriptionRead(RevenueSubscriptionBase):
    id: str
    is_active: bool

    class Config:
        from_attributes = True


class RevenueSubscriptionUpdate(BaseModel):
    category_id: Optional[str] = None
    revenue_stream_id: Optional[str] = None
    package_id: Optional[str] = None
    amount: Optional[float] = None
    amount_paid: Optional[float] = None
    currency: Optional[str] = None
    frequency: Optional[str] = None
    frequency_days: Optional[int] = None
    start_date: Optional[dt.datetime] = None
    end_date: Optional[dt.datetime] = None
    is_active: Optional[bool] = None


class RevenueStreamOperatorBase(BaseModel):
    revenue_stream_id: str
    operator_id: str
    is_primary: bool = False


class RevenueStreamOperatorCreate(RevenueStreamOperatorBase):
    pass


class RevenueStreamOperatorRead(RevenueStreamOperatorBase):
    id: str

    class Config:
        from_attributes = True

