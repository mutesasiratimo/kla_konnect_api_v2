import datetime as dt
import uuid
from typing import List

import sqlalchemy as sa
from fastapi import APIRouter, HTTPException, Query, status

from app.db.database import database, engine, metadata
from app.models.pagination import PaginatedResponse, build_paginated_response
from app.models.revenue import revenue_subcategories_table
from app.models.subscription_package import (
    SubscriptionPackageCreate,
    SubscriptionPackageRead,
    SubscriptionPackageUpdate,
    subscription_packages_table,
)

metadata.create_all(bind=engine)

router = APIRouter(prefix="/subscription-packages", tags=["subscription-packages"])


def _row_to_read(row: dict) -> SubscriptionPackageRead:
    allowed = set(SubscriptionPackageRead.model_fields)
    return SubscriptionPackageRead(**{k: row[k] for k in row.keys() if k in allowed})


async def _assert_subcategory_exists(subcategory_id: str) -> None:
    row = await database.fetch_one(
        revenue_subcategories_table.select().where(
            sa.and_(
                revenue_subcategories_table.c.id == subcategory_id,
                revenue_subcategories_table.c.datedeleted.is_(None),
            )
        )
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown revenue_subcategory_id.")


async def _get_or_404(package_id: str) -> dict:
    row = await database.fetch_one(
        subscription_packages_table.select().where(
            sa.and_(
                subscription_packages_table.c.id == package_id,
                subscription_packages_table.c.datedeleted.is_(None),
            )
        )
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subscription package not found.")
    return dict(row)


@router.post("", response_model=SubscriptionPackageRead, status_code=status.HTTP_201_CREATED)
async def create_subscription_package(payload: SubscriptionPackageCreate) -> SubscriptionPackageRead:
    await _assert_subcategory_exists(payload.revenue_subcategory_id)
    now = dt.datetime.utcnow()
    pid = str(uuid.uuid4())
    await database.execute(
        subscription_packages_table.insert().values(
            id=pid,
            name=payload.name,
            cost=payload.cost,
            revenue_subcategory_id=payload.revenue_subcategory_id,
            duration=payload.duration,
            features=payload.features,
            datecreated=now,
            createdby=payload.createdby,
            dateupdated=now,
            updatedby=payload.createdby,
        )
    )
    row = await database.fetch_one(subscription_packages_table.select().where(subscription_packages_table.c.id == pid))
    if not row:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Subscription package not created.")
    return _row_to_read(dict(row))


@router.get("", response_model=List[SubscriptionPackageRead])
async def list_subscription_packages(revenue_subcategory_id: str | None = Query(None)) -> List[SubscriptionPackageRead]:
    q = subscription_packages_table.select().where(subscription_packages_table.c.datedeleted.is_(None))
    if revenue_subcategory_id:
        q = q.where(subscription_packages_table.c.revenue_subcategory_id == revenue_subcategory_id)
    rows = await database.fetch_all(q.order_by(subscription_packages_table.c.datecreated.desc()))
    return [_row_to_read(dict(r)) for r in rows]


@router.get("/paginated", response_model=PaginatedResponse[SubscriptionPackageRead])
async def list_subscription_packages_paginated(
    revenue_subcategory_id: str | None = Query(None),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
) -> PaginatedResponse[SubscriptionPackageRead]:
    conditions = [subscription_packages_table.c.datedeleted.is_(None)]
    if revenue_subcategory_id:
        conditions.append(subscription_packages_table.c.revenue_subcategory_id == revenue_subcategory_id)
    where_clause = sa.and_(*conditions)
    total_row = await database.fetch_one(
        sa.select(sa.func.count()).select_from(subscription_packages_table).where(where_clause)
    )
    total = int(total_row[0]) if total_row and total_row[0] is not None else 0
    offset = (page - 1) * size
    rows = await database.fetch_all(
        subscription_packages_table.select()
        .where(where_clause)
        .order_by(subscription_packages_table.c.datecreated.desc())
        .limit(size)
        .offset(offset)
    )
    items = [_row_to_read(dict(r)) for r in rows]
    return build_paginated_response(items=items, total=total, page=page, size=size)


@router.get("/{package_id}", response_model=SubscriptionPackageRead)
async def get_subscription_package(package_id: str) -> SubscriptionPackageRead:
    return _row_to_read(await _get_or_404(package_id))


@router.patch("/{package_id}", response_model=SubscriptionPackageRead)
async def update_subscription_package(package_id: str, payload: SubscriptionPackageUpdate) -> SubscriptionPackageRead:
    await _get_or_404(package_id)
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No fields provided for update.")
    if "revenue_subcategory_id" in updates and updates["revenue_subcategory_id"]:
        await _assert_subcategory_exists(updates["revenue_subcategory_id"])
    updates["dateupdated"] = dt.datetime.utcnow()
    await database.execute(
        subscription_packages_table.update().where(subscription_packages_table.c.id == package_id).values(**updates)
    )
    row = await database.fetch_one(subscription_packages_table.select().where(subscription_packages_table.c.id == package_id))
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subscription package not found.")
    return _row_to_read(dict(row))


@router.delete("/{package_id}")
async def delete_subscription_package(package_id: str, hard: bool = Query(False)) -> dict:
    await _get_or_404(package_id)
    if hard:
        await database.execute(subscription_packages_table.delete().where(subscription_packages_table.c.id == package_id))
        return {"message": "Subscription package deleted permanently."}
    await database.execute(
        subscription_packages_table.update()
        .where(subscription_packages_table.c.id == package_id)
        .values(datedeleted=dt.datetime.utcnow(), dateupdated=dt.datetime.utcnow())
    )
    return {"message": "Subscription package deleted."}
