import datetime as dt
import uuid
from typing import List

import sqlalchemy as sa
from fastapi import APIRouter, HTTPException, Query, status

from app.db.database import database, metadata, engine
from app.models.user import users_table
from app.models.wallet import (
    WalletBalanceAdjust,
    WalletCreate,
    WalletRead,
    WalletUpdate,
    wallets_table,
)


metadata.create_all(bind=engine)

router = APIRouter(prefix="/wallet", tags=["wallet"])


def _wallet_row_to_read(row: dict) -> WalletRead:
    d = dict(row)
    d["balance"] = float(d.get("balance") or 0)
    allowed = set(WalletRead.model_fields)
    return WalletRead(**{k: d[k] for k in d.keys() if k in allowed})


async def _get_wallet_or_404(wallet_id: str) -> dict:
    row = await database.fetch_one(
        wallets_table.select().where(sa.and_(wallets_table.c.id == wallet_id, wallets_table.c.datedeleted.is_(None)))
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Wallet not found.")
    return dict(row)


async def _assert_user_exists(user_id: str) -> None:
    u = await database.fetch_one(users_table.select().where(sa.and_(users_table.c.id == user_id, users_table.c.datedeleted.is_(None))))
    if not u:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown user id.")


@router.post("", response_model=WalletRead, status_code=status.HTTP_201_CREATED)
async def create_wallet(payload: WalletCreate) -> WalletRead:
    await _assert_user_exists(payload.user_id)
    existing = await database.fetch_one(
        wallets_table.select().where(sa.and_(wallets_table.c.user_id == payload.user_id, wallets_table.c.datedeleted.is_(None)))
    )
    if existing:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Wallet already exists for user.")
    now = dt.datetime.utcnow()
    wallet_id = str(uuid.uuid4())
    await database.execute(
        wallets_table.insert().values(
            id=wallet_id,
            user_id=payload.user_id,
            balance=payload.initial_balance,
            currency=payload.currency,
            status=payload.status,
            datecreated=now,
            createdby=payload.createdby,
            dateupdated=now,
            updatedby=payload.createdby,
        )
    )
    row = await database.fetch_one(wallets_table.select().where(wallets_table.c.id == wallet_id))
    if not row:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Wallet not created.")
    return _wallet_row_to_read(dict(row))


@router.post("/bootstrap/{user_id}", response_model=WalletRead)
async def bootstrap_wallet(user_id: str) -> WalletRead:
    await _assert_user_exists(user_id)
    row = await database.fetch_one(
        wallets_table.select().where(sa.and_(wallets_table.c.user_id == user_id, wallets_table.c.datedeleted.is_(None)))
    )
    if row:
        return _wallet_row_to_read(dict(row))
    return await create_wallet(WalletCreate(user_id=user_id, initial_balance=0.0, status="1"))


@router.get("", response_model=List[WalletRead])
async def list_wallets(user_id: str | None = Query(None)) -> List[WalletRead]:
    q = wallets_table.select().where(wallets_table.c.datedeleted.is_(None))
    if user_id:
        q = q.where(wallets_table.c.user_id == user_id)
    rows = await database.fetch_all(q.order_by(wallets_table.c.datecreated.desc()))
    return [_wallet_row_to_read(dict(r)) for r in rows]


@router.get("/{wallet_id}", response_model=WalletRead)
async def get_wallet(wallet_id: str) -> WalletRead:
    return _wallet_row_to_read(await _get_wallet_or_404(wallet_id))


@router.patch("/{wallet_id}", response_model=WalletRead)
async def update_wallet(wallet_id: str, payload: WalletUpdate) -> WalletRead:
    await _get_wallet_or_404(wallet_id)
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        row = await database.fetch_one(wallets_table.select().where(wallets_table.c.id == wallet_id))
        return _wallet_row_to_read(dict(row))
    updates["dateupdated"] = dt.datetime.utcnow()
    await database.execute(wallets_table.update().where(wallets_table.c.id == wallet_id).values(**updates))
    row = await database.fetch_one(wallets_table.select().where(wallets_table.c.id == wallet_id))
    return _wallet_row_to_read(dict(row))


@router.post("/{wallet_id}/adjust", response_model=WalletRead)
async def adjust_wallet_balance(wallet_id: str, payload: WalletBalanceAdjust) -> WalletRead:
    row = await _get_wallet_or_404(wallet_id)
    current = float(row.get("balance") or 0)
    new_balance = current + float(payload.amount)
    await database.execute(
        wallets_table.update()
        .where(wallets_table.c.id == wallet_id)
        .values(balance=new_balance, dateupdated=dt.datetime.utcnow(), updatedby=payload.updatedby)
    )
    updated = await database.fetch_one(wallets_table.select().where(wallets_table.c.id == wallet_id))
    return _wallet_row_to_read(dict(updated))


@router.delete("/{wallet_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_wallet(wallet_id: str, hard: bool = Query(False)) -> None:
    await _get_wallet_or_404(wallet_id)
    if hard:
        await database.execute(wallets_table.delete().where(wallets_table.c.id == wallet_id))
        return
    now = dt.datetime.utcnow()
    await database.execute(
        wallets_table.update().where(wallets_table.c.id == wallet_id).values(datedeleted=now, dateupdated=now)
    )
