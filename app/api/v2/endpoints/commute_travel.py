"""Travel cards (wallet M2M), sponsor beneficiaries, prepaid credits."""

import datetime as dt
import uuid
from typing import List, Optional

import sqlalchemy as sa
from fastapi import APIRouter, HTTPException, Query, status

from app.db.database import database, metadata, engine
from app.models.transaction import transactions_table
from app.models.travel_cards import (
    CommuteBeneficiaryCreate,
    CommuteBeneficiaryRead,
    CommuteBeneficiaryUpdate,
    PrepaidCreditPayload,
    PrepaidCreditResult,
    TravelCardCreate,
    TravelCardRead,
    TravelCardUpdate,
    WalletTravelCardLink,
    commute_beneficiaries_table,
    travel_cards_table,
    wallet_travel_cards_table,
)
from app.models.user import users_table
from app.models.wallet import wallets_table

metadata.create_all(bind=engine)

router = APIRouter(prefix="/commute", tags=["commute"])


def _card_row_to_read(row: dict) -> TravelCardRead:
    d = dict(row)
    allowed = set(TravelCardRead.model_fields)
    return TravelCardRead(**{k: d[k] for k in d.keys() if k in allowed})


def _beneficiary_row_to_read(row: dict) -> CommuteBeneficiaryRead:
    d = dict(row)
    allowed = set(CommuteBeneficiaryRead.model_fields)
    return CommuteBeneficiaryRead(**{k: d[k] for k in d.keys() if k in allowed})


async def _user_exists(user_id: str) -> bool:
    u = await database.fetch_one(
        users_table.select().where(sa.and_(users_table.c.id == user_id, users_table.c.datedeleted.is_(None)))
    )
    return u is not None


async def _get_wallet_or_404(wallet_id: str) -> dict:
    row = await database.fetch_one(
        wallets_table.select().where(sa.and_(wallets_table.c.id == wallet_id, wallets_table.c.datedeleted.is_(None)))
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Wallet not found.")
    return dict(row)


async def _get_travel_card_or_404(card_id: str) -> dict:
    row = await database.fetch_one(
        travel_cards_table.select().where(sa.and_(travel_cards_table.c.id == card_id, travel_cards_table.c.datedeleted.is_(None)))
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Travel card not found.")
    return dict(row)


# ── Travel cards ──────────────────────────────────────────────────────────────


@router.post("/travel-cards", response_model=TravelCardRead, status_code=status.HTTP_201_CREATED)
async def create_travel_card(body: TravelCardCreate) -> TravelCardRead:
    if not await _user_exists(body.holder_user_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown holder user id.")
    now = dt.datetime.utcnow()
    card_id = str(uuid.uuid4())
    await database.execute(
        travel_cards_table.insert().values(
            id=card_id,
            holder_user_id=body.holder_user_id,
            label=body.label,
            masked_last_four=body.masked_last_four,
            status=body.status,
            datecreated=now,
            createdby=body.createdby,
            dateupdated=now,
            updatedby=body.createdby,
        )
    )
    row = await database.fetch_one(travel_cards_table.select().where(travel_cards_table.c.id == card_id))
    if not row:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Travel card not created.")
    return _card_row_to_read(dict(row))


@router.get("/travel-cards", response_model=List[TravelCardRead])
async def list_travel_cards(
    holder_user_id: Optional[str] = Query(None),
    wallet_id: Optional[str] = Query(None),
) -> List[TravelCardRead]:
    if wallet_id:
        q = (
            sa.select(travel_cards_table)
            .select_from(
                travel_cards_table.join(
                    wallet_travel_cards_table,
                    travel_cards_table.c.id == wallet_travel_cards_table.c.travel_card_id,
                )
            )
            .where(
                sa.and_(
                    wallet_travel_cards_table.c.wallet_id == wallet_id,
                    travel_cards_table.c.datedeleted.is_(None),
                )
            )
            .order_by(travel_cards_table.c.datecreated.desc())
        )
        rows = await database.fetch_all(q)
        return [_card_row_to_read(dict(r)) for r in rows]

    cond = [travel_cards_table.c.datedeleted.is_(None)]
    if holder_user_id:
        cond.append(travel_cards_table.c.holder_user_id == holder_user_id)
    rows = await database.fetch_all(
        travel_cards_table.select().where(sa.and_(*cond)).order_by(travel_cards_table.c.datecreated.desc())
    )
    return [_card_row_to_read(dict(r)) for r in rows]


@router.get("/travel-cards/{card_id}", response_model=TravelCardRead)
async def get_travel_card(card_id: str) -> TravelCardRead:
    return _card_row_to_read(await _get_travel_card_or_404(card_id))


@router.patch("/travel-cards/{card_id}", response_model=TravelCardRead)
async def update_travel_card(card_id: str, body: TravelCardUpdate) -> TravelCardRead:
    await _get_travel_card_or_404(card_id)
    updates = body.model_dump(exclude_unset=True)
    if not updates:
        row = await database.fetch_one(travel_cards_table.select().where(travel_cards_table.c.id == card_id))
        return _card_row_to_read(dict(row))
    updates["dateupdated"] = dt.datetime.utcnow()
    await database.execute(travel_cards_table.update().where(travel_cards_table.c.id == card_id).values(**updates))
    row = await database.fetch_one(travel_cards_table.select().where(travel_cards_table.c.id == card_id))
    return _card_row_to_read(dict(row))


@router.delete("/travel-cards/{card_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_travel_card(card_id: str) -> None:
    await _get_travel_card_or_404(card_id)
    now = dt.datetime.utcnow()
    await database.execute(
        travel_cards_table.update().where(travel_cards_table.c.id == card_id).values(datedeleted=now, dateupdated=now)
    )


# ── Wallet ↔ travel card (M2M) ─────────────────────────────────────────────────


@router.get("/wallets/{wallet_id}/travel-cards", response_model=List[TravelCardRead])
async def list_wallet_travel_cards(wallet_id: str) -> List[TravelCardRead]:
    await _get_wallet_or_404(wallet_id)
    q = (
        sa.select(travel_cards_table)
        .select_from(
            travel_cards_table.join(
                wallet_travel_cards_table,
                travel_cards_table.c.id == wallet_travel_cards_table.c.travel_card_id,
            )
        )
        .where(
            sa.and_(
                wallet_travel_cards_table.c.wallet_id == wallet_id,
                travel_cards_table.c.datedeleted.is_(None),
            )
        )
        .order_by(wallet_travel_cards_table.c.datecreated.desc())
    )
    rows = await database.fetch_all(q)
    return [_card_row_to_read(dict(r)) for r in rows]


@router.post("/wallets/{wallet_id}/travel-cards", response_model=dict, status_code=status.HTTP_201_CREATED)
async def link_wallet_travel_card(wallet_id: str, body: WalletTravelCardLink) -> dict:
    await _get_wallet_or_404(wallet_id)
    await _get_travel_card_or_404(body.travel_card_id)
    exists = await database.fetch_one(
        wallet_travel_cards_table.select().where(
            sa.and_(
                wallet_travel_cards_table.c.wallet_id == wallet_id,
                wallet_travel_cards_table.c.travel_card_id == body.travel_card_id,
            )
        )
    )
    if exists:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Card already linked to this wallet.")
    link_id = str(uuid.uuid4())
    now = dt.datetime.utcnow()
    await database.execute(
        wallet_travel_cards_table.insert().values(
            id=link_id,
            wallet_id=wallet_id,
            travel_card_id=body.travel_card_id,
            datecreated=now,
        )
    )
    return {"id": link_id, "wallet_id": wallet_id, "travel_card_id": body.travel_card_id}


@router.delete("/wallets/{wallet_id}/travel-cards/{travel_card_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unlink_wallet_travel_card(wallet_id: str, travel_card_id: str) -> None:
    await _get_wallet_or_404(wallet_id)
    await database.execute(
        wallet_travel_cards_table.delete().where(
            sa.and_(
                wallet_travel_cards_table.c.wallet_id == wallet_id,
                wallet_travel_cards_table.c.travel_card_id == travel_card_id,
            )
        )
    )


# ── Beneficiaries & prepaid credit ────────────────────────────────────────────


@router.post("/beneficiaries", response_model=CommuteBeneficiaryRead, status_code=status.HTTP_201_CREATED)
async def create_beneficiary(body: CommuteBeneficiaryCreate) -> CommuteBeneficiaryRead:
    sponsor = await _get_wallet_or_404(body.sponsor_wallet_id)
    if not await _user_exists(body.beneficiary_user_id):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown beneficiary user id.")
    if sponsor["user_id"] == body.beneficiary_user_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Sponsor and beneficiary must be different users.")

    ben_wallet = await database.fetch_one(
        wallets_table.select().where(
            sa.and_(
                wallets_table.c.user_id == body.beneficiary_user_id,
                wallets_table.c.datedeleted.is_(None),
            )
        )
    )
    if not ben_wallet:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Beneficiary has no wallet. Create one via POST /wallet/bootstrap/{user_id} first.",
        )
    ben_wallet_dict = dict(ben_wallet)
    ben_wallet_id = ben_wallet_dict["id"]
    if sponsor.get("currency") != ben_wallet_dict.get("currency"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Sponsor and beneficiary wallet currencies must match.")

    dup = await database.fetch_one(
        commute_beneficiaries_table.select().where(
            sa.and_(
                commute_beneficiaries_table.c.sponsor_wallet_id == body.sponsor_wallet_id,
                commute_beneficiaries_table.c.beneficiary_user_id == body.beneficiary_user_id,
                commute_beneficiaries_table.c.datedeleted.is_(None),
            )
        )
    )
    if dup:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Beneficiary already linked to this sponsor wallet.")

    bid = str(uuid.uuid4())
    now = dt.datetime.utcnow()
    await database.execute(
        commute_beneficiaries_table.insert().values(
            id=bid,
            sponsor_wallet_id=body.sponsor_wallet_id,
            beneficiary_user_id=body.beneficiary_user_id,
            beneficiary_wallet_id=ben_wallet_id,
            nickname=body.nickname,
            status="1",
            datecreated=now,
            createdby=body.createdby,
            dateupdated=now,
            updatedby=body.createdby,
        )
    )
    row = await database.fetch_one(commute_beneficiaries_table.select().where(commute_beneficiaries_table.c.id == bid))
    if not row:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Beneficiary link not created.")
    return _beneficiary_row_to_read(dict(row))


@router.get("/beneficiaries", response_model=List[CommuteBeneficiaryRead])
async def list_beneficiaries(sponsor_wallet_id: Optional[str] = Query(None)) -> List[CommuteBeneficiaryRead]:
    cond = [commute_beneficiaries_table.c.datedeleted.is_(None)]
    if sponsor_wallet_id:
        cond.append(commute_beneficiaries_table.c.sponsor_wallet_id == sponsor_wallet_id)
    rows = await database.fetch_all(
        commute_beneficiaries_table.select().where(sa.and_(*cond)).order_by(commute_beneficiaries_table.c.datecreated.desc())
    )
    return [_beneficiary_row_to_read(dict(r)) for r in rows]


@router.get("/beneficiaries/{beneficiary_id}", response_model=CommuteBeneficiaryRead)
async def get_beneficiary(beneficiary_id: str) -> CommuteBeneficiaryRead:
    row = await database.fetch_one(
        commute_beneficiaries_table.select().where(
            sa.and_(commute_beneficiaries_table.c.id == beneficiary_id, commute_beneficiaries_table.c.datedeleted.is_(None))
        )
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Beneficiary link not found.")
    return _beneficiary_row_to_read(dict(row))


@router.patch("/beneficiaries/{beneficiary_id}", response_model=CommuteBeneficiaryRead)
async def update_beneficiary(beneficiary_id: str, body: CommuteBeneficiaryUpdate) -> CommuteBeneficiaryRead:
    await get_beneficiary(beneficiary_id)
    updates = body.model_dump(exclude_unset=True)
    if not updates:
        row = await database.fetch_one(commute_beneficiaries_table.select().where(commute_beneficiaries_table.c.id == beneficiary_id))
        return _beneficiary_row_to_read(dict(row))
    updates["dateupdated"] = dt.datetime.utcnow()
    await database.execute(commute_beneficiaries_table.update().where(commute_beneficiaries_table.c.id == beneficiary_id).values(**updates))
    row = await database.fetch_one(commute_beneficiaries_table.select().where(commute_beneficiaries_table.c.id == beneficiary_id))
    return _beneficiary_row_to_read(dict(row))


@router.delete("/beneficiaries/{beneficiary_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_beneficiary(beneficiary_id: str) -> None:
    await get_beneficiary(beneficiary_id)
    now = dt.datetime.utcnow()
    await database.execute(
        commute_beneficiaries_table.update()
        .where(commute_beneficiaries_table.c.id == beneficiary_id)
        .values(datedeleted=now, dateupdated=now)
    )


@router.post("/beneficiaries/{beneficiary_id}/prepaid-credit", response_model=PrepaidCreditResult)
async def credit_beneficiary_prepaid(beneficiary_id: str, body: PrepaidCreditPayload) -> PrepaidCreditResult:
    row = await database.fetch_one(
        commute_beneficiaries_table.select().where(
            sa.and_(commute_beneficiaries_table.c.id == beneficiary_id, commute_beneficiaries_table.c.datedeleted.is_(None))
        )
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Beneficiary link not found.")
    link = dict(row)
    if link.get("status") != "1":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Beneficiary link is inactive.")

    sponsor_wallet_id = link["sponsor_wallet_id"]
    ben_wallet_id = link["beneficiary_wallet_id"]
    sponsor_user_id = (await _get_wallet_or_404(sponsor_wallet_id))["user_id"]
    ben_user_id = link["beneficiary_user_id"]

    amount = float(body.amount)
    currency = (await _get_wallet_or_404(sponsor_wallet_id))["currency"] or "UGX"
    now = dt.datetime.utcnow()
    ref_base = f"PREPAID-{uuid.uuid4().hex[:12].upper()}"

    async with database.transaction():
        sponsor_row = await database.fetch_one(wallets_table.select().where(wallets_table.c.id == sponsor_wallet_id))
        ben_row = await database.fetch_one(wallets_table.select().where(wallets_table.c.id == ben_wallet_id))
        if not sponsor_row or not ben_row:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Wallet not found.")

        sponsor_bal = float(sponsor_row["balance"] or 0)
        if sponsor_bal < amount:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Insufficient balance on sponsor wallet.")

        ben_bal = float(ben_row["balance"] or 0)
        await database.execute(
            wallets_table.update()
            .where(wallets_table.c.id == sponsor_wallet_id)
            .values(balance=sponsor_bal - amount, dateupdated=now, updatedby=body.createdby)
        )
        await database.execute(
            wallets_table.update()
            .where(wallets_table.c.id == ben_wallet_id)
            .values(balance=ben_bal + amount, dateupdated=now, updatedby=body.createdby)
        )

        debit_id = str(uuid.uuid4())
        credit_id = str(uuid.uuid4())
        desc_debit = body.description or f"Prepaid transfer to beneficiary {ben_user_id}"
        desc_credit = f"Prepaid credit from sponsor wallet {sponsor_wallet_id}"
        if body.description:
            desc_credit = body.description

        await database.execute(
            transactions_table.insert().values(
                id=debit_id,
                wallet_id=sponsor_wallet_id,
                user_id=sponsor_user_id,
                trip_id=None,
                type="debit",
                amount=amount,
                currency=currency,
                payment_method="prepaid_beneficiary",
                status="completed",
                reference=f"{ref_base}-D",
                description=desc_debit,
                datecreated=now,
                createdby=body.createdby,
                dateupdated=now,
                updatedby=body.createdby,
            )
        )
        await database.execute(
            transactions_table.insert().values(
                id=credit_id,
                wallet_id=ben_wallet_id,
                user_id=ben_user_id,
                trip_id=None,
                type="credit",
                amount=amount,
                currency=currency,
                payment_method="prepaid_beneficiary",
                status="completed",
                reference=f"{ref_base}-C",
                description=f"{desc_credit} (beneficiary_link={beneficiary_id})",
                datecreated=now,
                createdby=body.createdby,
                dateupdated=now,
                updatedby=body.createdby,
            )
        )

    return PrepaidCreditResult(
        sponsor_wallet_id=sponsor_wallet_id,
        beneficiary_wallet_id=ben_wallet_id,
        amount=amount,
        debit_transaction_id=debit_id,
        credit_transaction_id=credit_id,
    )
