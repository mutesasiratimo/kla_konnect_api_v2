import datetime as dt
import uuid
from typing import Optional

import sqlalchemy as sa
from pydantic import BaseModel, Field

from app.db.database import metadata


travel_cards_table = sa.Table(
    "travel_cards",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),
    sa.Column("holder_user_id", sa.String, sa.ForeignKey("users.id"), nullable=False, index=True),
    sa.Column("label", sa.String, nullable=True),
    sa.Column("masked_last_four", sa.String(4), nullable=True),
    sa.Column("status", sa.String, nullable=False, server_default=sa.text("'1'")),
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
    sa.Column("createdby", sa.String, nullable=True),
    sa.Column("dateupdated", sa.DateTime, nullable=True),
    sa.Column("updatedby", sa.String, nullable=True),
    sa.Column("datedeleted", sa.DateTime, nullable=True),
)


wallet_travel_cards_table = sa.Table(
    "wallet_travel_cards",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),
    sa.Column("wallet_id", sa.String, sa.ForeignKey("wallets.id", ondelete="CASCADE"), nullable=False, index=True),
    sa.Column("travel_card_id", sa.String, sa.ForeignKey("travel_cards.id", ondelete="CASCADE"), nullable=False, index=True),
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
    sa.UniqueConstraint("wallet_id", "travel_card_id", name="uq_wallet_travel_card"),
)


commute_beneficiaries_table = sa.Table(
    "commute_beneficiaries",
    metadata,
    sa.Column("id", sa.String, primary_key=True, default=lambda: str(uuid.uuid4())),
    sa.Column("sponsor_wallet_id", sa.String, sa.ForeignKey("wallets.id"), nullable=False, index=True),
    sa.Column("beneficiary_user_id", sa.String, sa.ForeignKey("users.id"), nullable=False, index=True),
    sa.Column("beneficiary_wallet_id", sa.String, sa.ForeignKey("wallets.id"), nullable=False, index=True),
    sa.Column("nickname", sa.String, nullable=True),
    sa.Column("status", sa.String, nullable=False, server_default=sa.text("'1'")),
    sa.Column("datecreated", sa.DateTime, nullable=False, default=dt.datetime.utcnow),
    sa.Column("createdby", sa.String, nullable=True),
    sa.Column("dateupdated", sa.DateTime, nullable=True),
    sa.Column("updatedby", sa.String, nullable=True),
    sa.Column("datedeleted", sa.DateTime, nullable=True),
    sa.UniqueConstraint("sponsor_wallet_id", "beneficiary_user_id", name="uq_sponsor_beneficiary_user"),
)


class TravelCardBase(BaseModel):
    holder_user_id: str
    label: Optional[str] = None
    masked_last_four: Optional[str] = Field(default=None, max_length=4)
    status: str = "1"


class TravelCardCreate(TravelCardBase):
    createdby: Optional[str] = None


class TravelCardUpdate(BaseModel):
    label: Optional[str] = None
    masked_last_four: Optional[str] = Field(default=None, max_length=4)
    status: Optional[str] = None
    updatedby: Optional[str] = None


class TravelCardRead(TravelCardBase):
    id: str
    datecreated: dt.datetime
    createdby: Optional[str] = None
    dateupdated: Optional[dt.datetime] = None
    updatedby: Optional[str] = None

    class Config:
        from_attributes = True


class WalletTravelCardLink(BaseModel):
    travel_card_id: str


class CommuteBeneficiaryCreate(BaseModel):
    sponsor_wallet_id: str
    beneficiary_user_id: str
    nickname: Optional[str] = None
    createdby: Optional[str] = None


class CommuteBeneficiaryUpdate(BaseModel):
    nickname: Optional[str] = None
    status: Optional[str] = None
    updatedby: Optional[str] = None


class CommuteBeneficiaryRead(BaseModel):
    id: str
    sponsor_wallet_id: str
    beneficiary_user_id: str
    beneficiary_wallet_id: str
    nickname: Optional[str] = None
    status: str
    datecreated: dt.datetime
    createdby: Optional[str] = None
    dateupdated: Optional[dt.datetime] = None
    updatedby: Optional[str] = None

    class Config:
        from_attributes = True


class PrepaidCreditPayload(BaseModel):
    amount: float = Field(gt=0)
    description: Optional[str] = None
    createdby: Optional[str] = None


class PrepaidCreditResult(BaseModel):
    sponsor_wallet_id: str
    beneficiary_wallet_id: str
    amount: float
    debit_transaction_id: str
    credit_transaction_id: str
