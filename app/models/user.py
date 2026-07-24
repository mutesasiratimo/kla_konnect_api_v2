import datetime as dt
import uuid
from typing import List, Literal, Optional

import sqlalchemy as sa
from pydantic import BaseModel, EmailStr, Field

from app.db.database import metadata

# Permit status for user/operator
HasPermitStatus = Literal["Yes", "No", "Expired", "Lapsed"]


roles_table = sa.Table(
    "roles",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),
    sa.Column("name", sa.String, nullable=False, unique=True),
    sa.Column("description", sa.String, nullable=True),
    sa.Column("permissions", sa.JSON, nullable=False, server_default=sa.text("'[]'")),
    sa.Column("is_system", sa.Boolean, nullable=False, server_default=sa.text("true")),
    # Audit fields
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
    sa.Column("createdby", sa.String, nullable=True),
    sa.Column("dateupdated", sa.DateTime, nullable=True),
    sa.Column("updatedby", sa.String, nullable=True),
    sa.Column("datedeleted", sa.DateTime, nullable=True),
)


user_roles_table = sa.Table(
    "user_roles",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),
    sa.Column("user_id", sa.String, sa.ForeignKey("users.id"), nullable=False, unique=True, index=True),
    sa.Column("role_id", sa.String, sa.ForeignKey("roles.id"), nullable=False, index=True),
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
    sa.Column("createdby", sa.String, nullable=True),
    sa.Column("dateupdated", sa.DateTime, nullable=True),
    sa.Column("updatedby", sa.String, nullable=True),
    sa.Column("datedeleted", sa.DateTime, nullable=True),
)


users_table = sa.Table(
    "users",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),
    sa.Column("email", sa.String, nullable=False, unique=True, index=True),
    sa.Column("phone", sa.String, nullable=True, index=True),
    sa.Column("full_name", sa.String, nullable=True),
    sa.Column("firstname", sa.String, nullable=True),
    sa.Column("lastothernames", sa.String, nullable=True),
    sa.Column("id_type", sa.String, nullable=True),
    sa.Column("id_number", sa.String, nullable=True, index=True),
    sa.Column("hashed_password", sa.String, nullable=False),
    sa.Column("role_id", sa.String, sa.ForeignKey("roles.id"), nullable=True),
    sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.text("false")),
    sa.Column("is_verified", sa.Boolean, nullable=False, server_default=sa.text("false")),
    # Photo and document attachments (user / operator)
    sa.Column("photo", sa.String, nullable=True),
    sa.Column("id_attachment", sa.String, nullable=True),
    sa.Column("permit_attachment", sa.String, nullable=True),
    sa.Column("has_permit", sa.String, nullable=True),  # Yes, No, Expired, Lapsed
    sa.Column("permit_expiry_date", sa.DateTime, nullable=True),
    sa.Column("permit_no", sa.String, nullable=True),
    sa.Column("fcm_token", sa.String, nullable=True),
    # Location hierarchy
    sa.Column("district", sa.String, nullable=True),
    sa.Column("county", sa.String, nullable=True),
    sa.Column("subcounty", sa.String, nullable=True),
    sa.Column("parish", sa.String, nullable=True),
    sa.Column("village", sa.String, nullable=True),
    # Registration TFA
    sa.Column("tfa_code_hash", sa.String, nullable=True),
    sa.Column("tfa_expires_at", sa.DateTime, nullable=True),
    # Password reset TFA
    sa.Column("reset_code_hash", sa.String, nullable=True),
    sa.Column("reset_expires_at", sa.DateTime, nullable=True),
    sa.Column("last_auth_at", sa.DateTime, nullable=True),
    # Audit fields
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
    sa.Column("createdby", sa.String, nullable=True),
    sa.Column("dateupdated", sa.DateTime, nullable=True),
    sa.Column("updatedby", sa.String, nullable=True),
    sa.Column("datedeleted", sa.DateTime, nullable=True),
    sa.Column("archive_reason", sa.Text, nullable=True),
)


class UserBase(BaseModel):
    email: EmailStr
    phone: Optional[str] = None
    full_name: Optional[str] = None
    firstname: Optional[str] = None
    lastothernames: Optional[str] = None
    id_type: Optional[str] = None
    id_number: Optional[str] = None
    role_id: Optional[str] = None
    # Photo and document attachments (user / operator)
    photo: Optional[str] = None
    id_attachment: Optional[str] = None
    permit_attachment: Optional[str] = None
    has_permit: Optional[HasPermitStatus] = None  # Yes, No, Expired, Lapsed
    permit_expiry_date: Optional[dt.datetime] = None
    permit_no: Optional[str] = None
    fcm_token: Optional[str] = None  # For push notifications
    # Location hierarchy
    district: Optional[str] = None
    county: Optional[str] = None
    subcounty: Optional[str] = None
    parish: Optional[str] = None
    village: Optional[str] = None


class UserCreate(UserBase):
    password: str = Field(min_length=6)


class UserUpdate(BaseModel):
    """Partial update for user profile (photo, attachments, permit, role, account flags)."""
    full_name: Optional[str] = None
    firstname: Optional[str] = None
    lastothernames: Optional[str] = None
    id_type: Optional[str] = None
    id_number: Optional[str] = None
    phone: Optional[str] = None
    photo: Optional[str] = None
    id_attachment: Optional[str] = None
    permit_attachment: Optional[str] = None
    has_permit: Optional[HasPermitStatus] = None
    permit_expiry_date: Optional[dt.datetime] = None
    permit_no: Optional[str] = None
    fcm_token: Optional[str] = None
    district: Optional[str] = None
    county: Optional[str] = None
    subcounty: Optional[str] = None
    parish: Optional[str] = None
    village: Optional[str] = None
    role_id: Optional[str] = None
    is_active: Optional[bool] = None
    is_verified: Optional[bool] = None


class UserLogin(BaseModel):
    username: str
    password: str


class UserRead(UserBase):
    id: str
    is_active: bool
    is_verified: bool
    archive_reason: Optional[str] = None

    class Config:
        from_attributes = True


class UserDeactivatePayload(BaseModel):
    """Body for deactivating (archiving) a user account."""

    reason: str = Field(..., min_length=1, description="Reason for deactivating the user.")
    updatedby: Optional[str] = None


class Token(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class LoginRoleInfo(BaseModel):
    """Role info returned with login (from DB roles table)."""
    id: str
    name: str
    description: Optional[str] = None
    permissions: List[str] = Field(default_factory=list)


class LoginResponse(BaseModel):
    """Login response with tokens plus user and role metadata."""
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    user: "UserRead"
    role: Optional[LoginRoleInfo] = None


class TokenRefreshRequest(BaseModel):
    refresh_token: str


class RegistrationVerifyRequest(BaseModel):
    email: EmailStr
    code: str


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    email: EmailStr
    code: str
    new_password: str = Field(min_length=6)


class RoleBase(BaseModel):
    name: str
    description: Optional[str] = None


class RoleCreate(RoleBase):
    id: Optional[str] = None


class RoleRead(RoleBase):
    id: str
    is_system: bool

    class Config:
        from_attributes = True


class UserRoleAssignRequest(BaseModel):
    role_id: str
    updatedby: Optional[str] = None

