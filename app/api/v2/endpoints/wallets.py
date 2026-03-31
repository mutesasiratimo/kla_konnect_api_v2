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
    WalletTxnAction,
    WalletTxnResult,
    WalletUpdate,
    wallets_table,
)
from app.models.transaction import transactions_table
from app.models.pagination import PaginatedResponse, build_paginated_response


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


@router.get("/paginated", response_model=PaginatedResponse[WalletRead])
async def list_wallets_paginated(
    user_id: str | None = Query(None),
    status_filter: str | None = Query(None, alias="status"),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
) -> PaginatedResponse[WalletRead]:
    conditions = [wallets_table.c.datedeleted.is_(None)]
    if user_id:
        conditions.append(wallets_table.c.user_id == user_id)
    if status_filter is not None:
        conditions.append(wallets_table.c.status == status_filter)
    where_clause = sa.and_(*conditions)
    total_row = await database.fetch_one(
        sa.select(sa.func.count()).select_from(wallets_table).where(where_clause)
    )
    total = int(total_row[0]) if total_row and total_row[0] is not None else 0
    offset = (page - 1) * size
    rows = await database.fetch_all(
        wallets_table.select()
        .where(where_clause)
        .order_by(wallets_table.c.datecreated.desc())
        .limit(size)
        .offset(offset)
    )
    items = [_wallet_row_to_read(dict(r)) for r in rows]
    return build_paginated_response(items=items, total=total, page=page, size=size)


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


@router.post("/{wallet_id}/adjust", response_model=WalletTxnResult)
async def adjust_wallet_balance(wallet_id: str, payload: WalletBalanceAdjust) -> WalletTxnResult:
    row = await _get_wallet_or_404(wallet_id)
    if float(payload.amount) == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Adjustment amount cannot be 0.")
    signed_amount = float(payload.amount)
    current = float(row.get("balance") or 0)
    new_balance = current + signed_amount
    if new_balance < 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Insufficient wallet balance.")
    now = dt.datetime.utcnow()
    tx_id = str(uuid.uuid4())
    tx_type = "credit" if signed_amount > 0 else "debit"
    tx_amount = abs(signed_amount)
    tx_ref = f"WAL-ADJ-{uuid.uuid4().hex[:12].upper()}"

    async with database.transaction():
        await database.execute(
            wallets_table.update()
            .where(wallets_table.c.id == wallet_id)
            .values(balance=new_balance, dateupdated=now, updatedby=payload.updatedby)
        )
        await database.execute(
            transactions_table.insert().values(
                id=tx_id,
                wallet_id=wallet_id,
                user_id=row["user_id"],
                trip_id=None,
                type=tx_type,
                amount=tx_amount,
                currency=row.get("currency") or "UGX",
                payment_method="wallet_adjust",
                status="completed",
                reference=tx_ref,
                description=payload.reason or "Wallet balance adjustment",
                datecreated=now,
                createdby=payload.updatedby,
                dateupdated=now,
                updatedby=payload.updatedby,
            )
        )

    updated = await database.fetch_one(wallets_table.select().where(wallets_table.c.id == wallet_id))
    return WalletTxnResult(
        wallet=_wallet_row_to_read(dict(updated)),
        transaction_id=tx_id,
        transaction_type=tx_type,
    )


@router.post("/{wallet_id}/topup", response_model=WalletTxnResult, status_code=status.HTTP_201_CREATED)
async def topup_wallet(wallet_id: str, payload: WalletTxnAction) -> WalletTxnResult:
    row = await _get_wallet_or_404(wallet_id)
    now = dt.datetime.utcnow()
    amount = float(payload.amount)
    current = float(row.get("balance") or 0)
    new_balance = current + amount
    tx_id = str(uuid.uuid4())
    ref = payload.reference or f"WAL-TOPUP-{uuid.uuid4().hex[:12].upper()}"

    async with database.transaction():
        await database.execute(
            wallets_table.update()
            .where(wallets_table.c.id == wallet_id)
            .values(balance=new_balance, dateupdated=now, updatedby=payload.updatedby)
        )
        await database.execute(
            transactions_table.insert().values(
                id=tx_id,
                wallet_id=wallet_id,
                user_id=row["user_id"],
                trip_id=None,
                type="credit",
                amount=amount,
                currency=row.get("currency") or "UGX",
                payment_method=payload.payment_method or "wallet",
                status="completed",
                reference=ref,
                description=payload.reason or "Wallet top-up",
                datecreated=now,
                createdby=payload.updatedby,
                dateupdated=now,
                updatedby=payload.updatedby,
            )
        )

    updated = await database.fetch_one(wallets_table.select().where(wallets_table.c.id == wallet_id))
    return WalletTxnResult(
        wallet=_wallet_row_to_read(dict(updated)),
        transaction_id=tx_id,
        transaction_type="credit",
    )


@router.post("/{wallet_id}/deduct", response_model=WalletTxnResult, status_code=status.HTTP_201_CREATED)
async def deduct_wallet(wallet_id: str, payload: WalletTxnAction) -> WalletTxnResult:
    row = await _get_wallet_or_404(wallet_id)
    now = dt.datetime.utcnow()
    amount = float(payload.amount)
    current = float(row.get("balance") or 0)
    if current < amount:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Insufficient wallet balance.")
    new_balance = current - amount
    tx_id = str(uuid.uuid4())
    ref = payload.reference or f"WAL-DEDUCT-{uuid.uuid4().hex[:12].upper()}"

    async with database.transaction():
        await database.execute(
            wallets_table.update()
            .where(wallets_table.c.id == wallet_id)
            .values(balance=new_balance, dateupdated=now, updatedby=payload.updatedby)
        )
        await database.execute(
            transactions_table.insert().values(
                id=tx_id,
                wallet_id=wallet_id,
                user_id=row["user_id"],
                trip_id=None,
                type="debit",
                amount=amount,
                currency=row.get("currency") or "UGX",
                payment_method=payload.payment_method or "wallet",
                status="completed",
                reference=ref,
                description=payload.reason or "Wallet deduction",
                datecreated=now,
                createdby=payload.updatedby,
                dateupdated=now,
                updatedby=payload.updatedby,
            )
        )

    updated = await database.fetch_one(wallets_table.select().where(wallets_table.c.id == wallet_id))
    return WalletTxnResult(
        wallet=_wallet_row_to_read(dict(updated)),
        transaction_id=tx_id,
        transaction_type="debit",
    )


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
