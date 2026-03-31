import datetime as dt
import uuid
from typing import Optional

import sqlalchemy as sa
from pydantic import BaseModel, Field

from app.db.database import metadata


wallets_table = sa.Table(
    "wallets",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),
    sa.Column("user_id", sa.String, sa.ForeignKey("users.id"), nullable=False, unique=True, index=True),
    sa.Column("balance", sa.Numeric(precision=14, scale=2), nullable=False, server_default=sa.text("0")),
    sa.Column("currency", sa.String(10), nullable=False, server_default=sa.text("'UGX'")),
    sa.Column("status", sa.String, nullable=False, server_default=sa.text("'1'")),
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
    sa.Column("createdby", sa.String, nullable=True),
    sa.Column("dateupdated", sa.DateTime, nullable=True),
    sa.Column("updatedby", sa.String, nullable=True),
    sa.Column("datedeleted", sa.DateTime, nullable=True),
)


class WalletBase(BaseModel):
    user_id: str
    currency: str = "UGX"
    status: str = "1"


class WalletCreate(WalletBase):
    initial_balance: float = Field(default=0.0, ge=0)
    createdby: Optional[str] = None


class WalletUpdate(BaseModel):
    status: Optional[str] = None
    currency: Optional[str] = None
    updatedby: Optional[str] = None


class WalletBalanceAdjust(BaseModel):
    amount: float
    reason: Optional[str] = None
    updatedby: Optional[str] = None


class WalletTxnAction(BaseModel):
    amount: float = Field(gt=0)
    reason: Optional[str] = None
    payment_method: Optional[str] = "wallet"
    reference: Optional[str] = None
    updatedby: Optional[str] = None


class WalletTxnResult(BaseModel):
    wallet: "WalletRead"
    transaction_id: str
    transaction_type: str


class WalletRead(WalletBase):
    id: str
    balance: float
    datecreated: dt.datetime
    createdby: Optional[str] = None
    dateupdated: Optional[dt.datetime] = None
    updatedby: Optional[str] = None

    class Config:
        from_attributes = True
