import datetime as dt
import uuid
from typing import List

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query
from fastapi_pagination import Page, LimitOffsetPage, Params, paginate

from app.db.database import database, metadata, engine
from app.models.location import LocationCreate, LocationRead, locations_table
from app.models.pagination import PaginatedResponse, build_paginated_response


metadata.create_all(bind=engine)

router = APIRouter(prefix="/locations", tags=["locations"])


def _normalize(value: str) -> str:
    return value.strip().upper()


@router.post("", response_model=dict)
async def create_locations(locations: List[LocationCreate]) -> dict:
    """
    Batch insert locations.

    - Normalizes all parts of the hierarchy to upper-case.
    - De-duplicates within the incoming batch.
    - Skips rows that already exist in the database (by full hierarchy).
    """
    if not locations:
        return {"inserted": 0, "skipped_existing": 0}

    # De-duplicate within incoming payload
    seen_keys: set[tuple[str, str, str, str, str]] = set()
    normalized_items: list[tuple[LocationCreate, tuple[str, str, str, str, str]]] = []

    for loc in locations:
        key = (
            _normalize(loc.district),
            _normalize(loc.county),
            _normalize(loc.subcounty),
            _normalize(loc.parish),
            _normalize(loc.village),
        )
        if key in seen_keys:
            continue
        seen_keys.add(key)
        normalized_items.append((loc, key))

    if not normalized_items:
        return {"inserted": 0, "skipped_existing": 0}

    existing_keys: set[tuple[str, str, str, str, str]] = set()
    # Find existing locations in chunks to avoid hitting the DB parameter limit
    CHUNK_SIZE = 1000
    for i in range(0, len(normalized_items), CHUNK_SIZE):
        chunk = normalized_items[i : i + CHUNK_SIZE]
        conditions = [
            sa.and_(
                locations_table.c.district == k[0],
                locations_table.c.county == k[1],
                locations_table.c.subcounty == k[2],
                locations_table.c.parish == k[3],
                locations_table.c.village == k[4],
                locations_table.c.datedeleted.is_(None),
            )
            for _, k in chunk
        ]
        if not conditions:
            continue
        query = locations_table.select().where(sa.or_(*conditions))
        rows = await database.fetch_all(query)
        for row in rows:
            existing_keys.add(
                (
                    row["district"],
                    row["county"],
                    row["subcounty"],
                    row["parish"],
                    row["village"],
                )
            )

    to_insert: list[dict] = []
    now = dt.datetime.utcnow()
    for loc, key in normalized_items:
        if key in existing_keys:
            continue
        to_insert.append(
            {
                "id": str(uuid.uuid4()),
                "district": key[0],
                "county": key[1],
                "subcounty": key[2],
                "parish": key[3],
                "village": key[4],
                "status": "1",
                "datecreated": now,
                "createdby": None,
                "dateupdated": now,
                "updatedby": None,
            }
        )

    inserted_count = 0
    if to_insert:
        query = locations_table.insert()
        await database.execute_many(query, to_insert)
        inserted_count = len(to_insert)

    skipped_existing = len(normalized_items) - inserted_count
    return {"inserted": inserted_count, "skipped_existing": skipped_existing}


@router.get(
    "/default",
    response_model=Page[LocationRead],
)
@router.get(
    "/limit-offset",
    response_model=LimitOffsetPage[LocationRead],
)
async def get_all_locations(params: Params = Depends()) -> Page[LocationRead]:
    query = (
        locations_table.select()
        .where(locations_table.c.datedeleted.is_(None))
        .order_by(sa.asc(locations_table.c.district))
    )
    rows = await database.fetch_all(query)
    return paginate(rows)


@router.get("/paginated", response_model=PaginatedResponse[LocationRead])
async def get_locations_paginated(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
    status_filter: str | None = Query(None, alias="status"),
) -> PaginatedResponse[LocationRead]:
    conditions = [locations_table.c.datedeleted.is_(None)]
    if status_filter is not None:
        conditions.append(locations_table.c.status == status_filter)
    where_clause = sa.and_(*conditions)
    total_row = await database.fetch_one(
        sa.select(sa.func.count()).select_from(locations_table).where(where_clause)
    )
    total = int(total_row[0]) if total_row and total_row[0] is not None else 0
    offset = (page - 1) * size
    rows = await database.fetch_all(
        locations_table.select()
        .where(where_clause)
        .order_by(sa.asc(locations_table.c.district))
        .limit(size)
        .offset(offset)
    )
    items = [
        LocationRead(
            id=row["id"],
            district=row["district"],
            county=row["county"],
            subcounty=row["subcounty"],
            parish=row["parish"],
            village=row["village"],
        )
        for row in rows
    ]
    return build_paginated_response(items=items, total=total, page=page, size=size)


def _escape_like(value: str) -> str:
    """Escape % and _ for safe use in SQL LIKE/ILIKE."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router.get("/search/villages", response_model=List[LocationRead])
async def search_villages_live(
    q: str = Query(..., min_length=1, description="Village name (partial match)"),
    limit: int = Query(20, ge=1, le=50),
) -> List[LocationRead]:
    """
    Live search by village name. Returns matching locations with full hierarchy:
    district, county, subcounty, parish, village. Use for type-ahead / autocomplete.
    """
    term = _escape_like(q.strip())
    query = (
        locations_table.select()
        .where(
            sa.and_(
                locations_table.c.village.ilike(f"%{term}%", escape="\\"),
                locations_table.c.datedeleted.is_(None),
            )
        )
        .order_by(locations_table.c.village)
        .limit(limit)
    )
    rows = await database.fetch_all(query)
    return [LocationRead(id=row["id"], district=row["district"], county=row["county"], subcounty=row["subcounty"], parish=row["parish"], village=row["village"]) for row in rows]


@router.get("/districts", response_model=list[str])
async def get_districts() -> list[str]:
    query = (
        locations_table.select()
        .where(locations_table.c.datedeleted.is_(None))
        .order_by(sa.asc(locations_table.c.district))
    )
    results = await database.fetch_all(query)
    res: list[str] = []
    for row in results:
        district = row["district"]
        if district not in res:
            if district.upper() == "KAMPALA":
                res.insert(0, "KAMPALA")
            else:
                res.append(district)
    return res


@router.get("/counties/{district}", response_model=list[str])
async def get_counties(district: str) -> list[str]:
    query = locations_table.select().where(
        sa.and_(
            locations_table.c.district == _normalize(district),
            locations_table.c.datedeleted.is_(None),
        )
    )
    results = await database.fetch_all(query)
    res: list[str] = []
    for row in results:
        # Kept for backward compatibility with legacy behavior
        subcounty = row["subcounty"]
        if subcounty not in res:
            res.append(subcounty)
    return res


@router.get("/subcounties/{subcounty}", response_model=list[str])
async def get_subcounties(subcounty: str) -> list[str]:
    query = locations_table.select().where(
        sa.and_(
            locations_table.c.subcounty == _normalize(subcounty),
            locations_table.c.datedeleted.is_(None),
        )
    )
    results = await database.fetch_all(query)
    res: list[str] = []
    for row in results:
        county = row["county"]
        if county not in res:
            res.append(county)
    return res


@router.get("/subcountiesbydistrict/{district}", response_model=list[str])
async def get_subcounties_by_districts(district: str) -> list[str]:
    query = locations_table.select().where(
        sa.and_(
            locations_table.c.district == _normalize(district),
            locations_table.c.datedeleted.is_(None),
        )
    )
    results = await database.fetch_all(query)
    res: list[str] = []
    for row in results:
        subcounty = row["subcounty"]
        if subcounty not in res:
            res.append(subcounty)
    return res


@router.get("/parishes/{subcounty}", response_model=list[str])
async def get_parishes(subcounty: str) -> list[str]:
    query = locations_table.select().where(
        sa.and_(
            locations_table.c.county == _normalize(subcounty),
            locations_table.c.datedeleted.is_(None),
        )
    )
    results = await database.fetch_all(query)
    res: list[str] = []
    for row in results:
        parish = row["parish"]
        if parish not in res:
            res.append(parish)
    return res


@router.get("/villages/{parish}", response_model=list[str])
async def get_villages(parish: str) -> list[str]:
    query = locations_table.select().where(
        sa.and_(
            locations_table.c.parish == _normalize(parish),
            locations_table.c.datedeleted.is_(None),
        )
    )
    results = await database.fetch_all(query)
    res: list[str] = []
    for row in results:
        village = row["village"]
        if village not in res:
            res.append(village)
    return res


@router.delete("/by-district/{district}", response_model=dict)
async def delete_locations_by_district(district: str) -> dict:
    now = dt.datetime.utcnow()
    query = (
        locations_table.update()
        .where(
            sa.and_(
                locations_table.c.district == _normalize(district),
                locations_table.c.datedeleted.is_(None),
            )
        )
        .values(
            datedeleted=now,
            dateupdated=now,
        )
    )
    await database.execute(query)
    return {"status": True, "message": "Locations for this district have been soft-deleted."}


@router.delete("/by-subcounty/{subcounty}", response_model=dict)
async def delete_locations_by_subcounty(subcounty: str) -> dict:
    now = dt.datetime.utcnow()
    query = (
        locations_table.update()
        .where(
            sa.and_(
                locations_table.c.subcounty == _normalize(subcounty),
                locations_table.c.datedeleted.is_(None),
            )
        )
        .values(
            datedeleted=now,
            dateupdated=now,
        )
    )
    await database.execute(query)
    return {"status": True, "message": "Locations for this subcounty have been soft-deleted."}

