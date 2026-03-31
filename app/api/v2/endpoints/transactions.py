import datetime as dt
import uuid
from typing import List

import sqlalchemy as sa
from fastapi import APIRouter, HTTPException, Query, status

from app.db.database import database, metadata, engine
from app.models.transaction import (
    TransactionCreate,
    TransactionRead,
    TransactionUpdate,
    transactions_table,
)
from app.models.user import users_table
from app.models.wallet import wallets_table
from app.models.pagination import PaginatedResponse, build_paginated_response


metadata.create_all(bind=engine)

router = APIRouter(prefix="/transactions", tags=["transactions"])


def _tx_row_to_read(row: dict) -> TransactionRead:
    d = dict(row)
    d["amount"] = float(d.get("amount") or 0)
    allowed = set(TransactionRead.model_fields)
    return TransactionRead(**{k: d[k] for k in d.keys() if k in allowed})


async def _get_tx_or_404(tx_id: str) -> dict:
    row = await database.fetch_one(
        transactions_table.select().where(sa.and_(transactions_table.c.id == tx_id, transactions_table.c.datedeleted.is_(None)))
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found.")
    return dict(row)


async def _assert_user_exists(user_id: str) -> None:
    u = await database.fetch_one(users_table.select().where(sa.and_(users_table.c.id == user_id, users_table.c.datedeleted.is_(None))))
    if not u:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown user id.")


async def _assert_wallet_exists(wallet_id: str) -> None:
    w = await database.fetch_one(wallets_table.select().where(sa.and_(wallets_table.c.id == wallet_id, wallets_table.c.datedeleted.is_(None))))
    if not w:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown wallet id.")


@router.post("", response_model=TransactionRead, status_code=status.HTTP_201_CREATED)
async def create_transaction(payload: TransactionCreate) -> TransactionRead:
    await _assert_user_exists(payload.user_id)
    if payload.wallet_id:
        await _assert_wallet_exists(payload.wallet_id)
    tx_id = str(uuid.uuid4())
    now = dt.datetime.utcnow()
    ref = payload.reference or f"TX-{uuid.uuid4().hex[:12].upper()}"
    await database.execute(
        transactions_table.insert().values(
            id=tx_id,
            wallet_id=payload.wallet_id,
            user_id=payload.user_id,
            trip_id=payload.trip_id,
            type=payload.type,
            amount=payload.amount,
            currency=payload.currency,
            payment_method=payload.payment_method,
            status=payload.status,
            reference=ref,
            description=payload.description,
            provider=payload.provider,
            provider_reference=payload.provider_reference,
            datecreated=now,
            createdby=payload.createdby,
            dateupdated=now,
            updatedby=payload.createdby,
        )
    )
    row = await database.fetch_one(transactions_table.select().where(transactions_table.c.id == tx_id))
    if not row:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Transaction not created.")
    return _tx_row_to_read(dict(row))


@router.post("/bootstrap/{user_id}", response_model=TransactionRead)
async def bootstrap_transaction(user_id: str) -> TransactionRead:
    await _assert_user_exists(user_id)
    wallet = await database.fetch_one(
        wallets_table.select().where(sa.and_(wallets_table.c.user_id == user_id, wallets_table.c.datedeleted.is_(None)))
    )
    if not wallet:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="User has no wallet. Bootstrap wallet first.")
    return await create_transaction(
        TransactionCreate(
            user_id=user_id,
            wallet_id=wallet["id"],
            type="credit",
            amount=0.01,
            status="completed",
            payment_method="wallet",
            description="Bootstrap wallet transaction",
            createdby="system",
        )
    )


@router.get("", response_model=List[TransactionRead])
async def list_transactions(
    user_id: str | None = Query(None),
    wallet_id: str | None = Query(None),
    trip_id: str | None = Query(None),
    status_filter: str | None = Query(None, alias="status"),
) -> List[TransactionRead]:
    q = transactions_table.select().where(transactions_table.c.datedeleted.is_(None))
    if user_id:
        q = q.where(transactions_table.c.user_id == user_id)
    if wallet_id:
        q = q.where(transactions_table.c.wallet_id == wallet_id)
    if trip_id:
        q = q.where(transactions_table.c.trip_id == trip_id)
    if status_filter:
        q = q.where(transactions_table.c.status == status_filter)
    rows = await database.fetch_all(q.order_by(transactions_table.c.datecreated.desc()))
    return [_tx_row_to_read(dict(r)) for r in rows]


@router.get("/paginated", response_model=PaginatedResponse[TransactionRead])
async def list_transactions_paginated(
    user_id: str | None = Query(None),
    wallet_id: str | None = Query(None),
    trip_id: str | None = Query(None),
    status_filter: str | None = Query(None, alias="status"),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
) -> PaginatedResponse[TransactionRead]:
    conditions = [transactions_table.c.datedeleted.is_(None)]
    if user_id:
        conditions.append(transactions_table.c.user_id == user_id)
    if wallet_id:
        conditions.append(transactions_table.c.wallet_id == wallet_id)
    if trip_id:
        conditions.append(transactions_table.c.trip_id == trip_id)
    if status_filter:
        conditions.append(transactions_table.c.status == status_filter)
    where_clause = sa.and_(*conditions)
    total_row = await database.fetch_one(
        sa.select(sa.func.count()).select_from(transactions_table).where(where_clause)
    )
    total = int(total_row[0]) if total_row and total_row[0] is not None else 0
    offset = (page - 1) * size
    rows = await database.fetch_all(
        transactions_table.select()
        .where(where_clause)
        .order_by(transactions_table.c.datecreated.desc())
        .limit(size)
        .offset(offset)
    )
    items = [_tx_row_to_read(dict(r)) for r in rows]
    return build_paginated_response(items=items, total=total, page=page, size=size)


@router.get("/{transaction_id}", response_model=TransactionRead)
async def get_transaction(transaction_id: str) -> TransactionRead:
    return _tx_row_to_read(await _get_tx_or_404(transaction_id))


@router.patch("/{transaction_id}", response_model=TransactionRead)
async def update_transaction(transaction_id: str, payload: TransactionUpdate) -> TransactionRead:
    await _get_tx_or_404(transaction_id)
    updates = payload.model_dump(exclude_unset=True)
    if "wallet_id" in updates and updates["wallet_id"]:
        await _assert_wallet_exists(updates["wallet_id"])
    if "user_id" in updates and updates["user_id"]:
        await _assert_user_exists(updates["user_id"])
    if not updates:
        row = await database.fetch_one(transactions_table.select().where(transactions_table.c.id == transaction_id))
        return _tx_row_to_read(dict(row))
    updates["dateupdated"] = dt.datetime.utcnow()
    await database.execute(transactions_table.update().where(transactions_table.c.id == transaction_id).values(**updates))
    row = await database.fetch_one(transactions_table.select().where(transactions_table.c.id == transaction_id))
    return _tx_row_to_read(dict(row))


@router.delete("/{transaction_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_transaction(transaction_id: str, hard: bool = Query(False)) -> None:
    await _get_tx_or_404(transaction_id)
    if hard:
        await database.execute(transactions_table.delete().where(transactions_table.c.id == transaction_id))
        return
    now = dt.datetime.utcnow()
    await database.execute(
        transactions_table.update().where(transactions_table.c.id == transaction_id).values(datedeleted=now, dateupdated=now)
    )
