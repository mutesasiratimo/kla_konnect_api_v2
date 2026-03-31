import datetime as dt
import uuid
from typing import Optional

import sqlalchemy as sa
from pydantic import BaseModel, Field, field_validator

from app.db.database import metadata


transactions_table = sa.Table(
    "transactions",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),
    sa.Column("wallet_id", sa.String, sa.ForeignKey("wallets.id"), nullable=True, index=True),
    sa.Column("user_id", sa.String, sa.ForeignKey("users.id"), nullable=False, index=True),
    sa.Column("trip_id", sa.String, sa.ForeignKey("trips.id"), nullable=True, index=True),
    sa.Column("type", sa.String(10), nullable=False),  # credit | debit
    sa.Column("amount", sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column("currency", sa.String(10), nullable=False, server_default=sa.text("'UGX'")),
    sa.Column("payment_method", sa.String(30), nullable=True),
    sa.Column("status", sa.String, nullable=False, server_default=sa.text("'pending'")),
    sa.Column("reference", sa.String, nullable=True, unique=True),
    sa.Column("description", sa.String, nullable=True),
    sa.Column("provider", sa.String(32), nullable=True, index=True),
    sa.Column("provider_reference", sa.String(128), nullable=True, index=True),
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
    sa.Column("createdby", sa.String, nullable=True),
    sa.Column("dateupdated", sa.DateTime, nullable=True),
    sa.Column("updatedby", sa.String, nullable=True),
    sa.Column("datedeleted", sa.DateTime, nullable=True),
)


class TransactionBase(BaseModel):
    user_id: str
    wallet_id: Optional[str] = None
    trip_id: Optional[str] = None
    type: str = Field(pattern="^(credit|debit)$")
    amount: float = Field(gt=0)
    currency: str = "UGX"
    payment_method: Optional[str] = None
    status: str = "pending"
    reference: Optional[str] = None
    description: Optional[str] = None
    provider: Optional[str] = None
    provider_reference: Optional[str] = None

    @field_validator("wallet_id", "trip_id", mode="before")
    @classmethod
    def _empty_fk_to_none(cls, v: object) -> object:
        if v is None:
            return None
        # Defensive: accept empty containers as "missing" so we store NULL for FK columns.
        if isinstance(v, (tuple, list, set, dict)) and not v:
            return None
        if isinstance(v, str) and not v.strip():
            return None
        return v


class TransactionCreate(TransactionBase):
    createdby: Optional[str] = None

    @field_validator("createdby", mode="before")
    @classmethod
    def _empty_createdby_to_none(cls, v: object) -> object:
        if v is None:
            return None
        if isinstance(v, (tuple, list, set, dict)) and not v:
            return None
        if isinstance(v, str) and not v.strip():
            return None
        return v


class TransactionUpdate(BaseModel):
    wallet_id: Optional[str] = None
    trip_id: Optional[str] = None
    type: Optional[str] = Field(default=None, pattern="^(credit|debit)$")
    amount: Optional[float] = Field(default=None, gt=0)
    currency: Optional[str] = None
    payment_method: Optional[str] = None
    status: Optional[str] = None
    reference: Optional[str] = None
    description: Optional[str] = None
    provider: Optional[str] = None
    provider_reference: Optional[str] = None
    updatedby: Optional[str] = None

    @field_validator("wallet_id", "trip_id", "updatedby", mode="before")
    @classmethod
    def _empty_optional_to_none(cls, v: object) -> object:
        if v is None:
            return None
        if isinstance(v, (tuple, list, set, dict)) and not v:
            return None
        if isinstance(v, str) and not v.strip():
            return None
        return v


class TransactionRead(TransactionBase):
    id: str
    datecreated: dt.datetime
    createdby: Optional[str] = None
    dateupdated: Optional[dt.datetime] = None
    updatedby: Optional[str] = None

    class Config:
        from_attributes = True
