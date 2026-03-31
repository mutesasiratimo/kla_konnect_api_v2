import datetime as dt
import uuid
from typing import List, Optional

import sqlalchemy as sa
from fastapi import APIRouter, HTTPException, Query, status

from app.db.database import database, engine, metadata
from app.models.pagination import PaginatedResponse, build_paginated_response
from app.models.revenue import revenue_streams_table, revenue_subcategories_table
from app.models.route_chart import (
    RouteChartCreate,
    RouteChartRead,
    RouteChartUpdate,
    RevenueStreamRouteChartCreate,
    RevenueStreamRouteChartRead,
    RevenueStreamRouteChartUpdate,
    revenue_stream_route_charts_table,
    route_charts_table,
)


metadata.create_all(bind=engine)

router = APIRouter(prefix="/route-charts", tags=["route-charts"])


def _route_chart_row_to_read(row: dict) -> RouteChartRead:
    allowed = set(RouteChartRead.model_fields)
    return RouteChartRead(**{k: row[k] for k in row.keys() if k in allowed})


def _assignment_row_to_read(row: dict) -> RevenueStreamRouteChartRead:
    allowed = set(RevenueStreamRouteChartRead.model_fields)
    return RevenueStreamRouteChartRead(**{k: row[k] for k in row.keys() if k in allowed})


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


async def _assert_stream_exists(stream_id: str) -> None:
    row = await database.fetch_one(
        revenue_streams_table.select().where(
            sa.and_(
                revenue_streams_table.c.id == stream_id,
                revenue_streams_table.c.datedeleted.is_(None),
            )
        )
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown revenue_stream_id.")


async def _get_route_chart_or_404(route_chart_id: str) -> dict:
    row = await database.fetch_one(
        route_charts_table.select().where(
            sa.and_(route_charts_table.c.id == route_chart_id, route_charts_table.c.datedeleted.is_(None))
        )
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Route chart not found.")
    return dict(row)


async def _get_assignment_or_404(assignment_id: str) -> dict:
    row = await database.fetch_one(
        revenue_stream_route_charts_table.select().where(
            sa.and_(
                revenue_stream_route_charts_table.c.id == assignment_id,
                revenue_stream_route_charts_table.c.datedeleted.is_(None),
            )
        )
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Route chart assignment not found.")
    return dict(row)


@router.post("", response_model=RouteChartRead, status_code=status.HTTP_201_CREATED)
async def create_route_chart(payload: RouteChartCreate) -> RouteChartRead:
    await _assert_subcategory_exists(payload.revenue_subcategory_id)
    now = dt.datetime.utcnow()
    rid = str(uuid.uuid4())
    await database.execute(
        route_charts_table.insert().values(
            id=rid,
            name=payload.name,
            start_address=payload.start_address,
            start_lat=payload.start_lat,
            start_long=payload.start_long,
            end_address=payload.end_address,
            end_lat=payload.end_lat,
            end_long=payload.end_long,
            length=payload.length,
            revenue_subcategory_id=payload.revenue_subcategory_id,
            datecreated=now,
            createdby=payload.createdby,
            dateupdated=now,
            updatedby=payload.createdby,
        )
    )
    row = await database.fetch_one(route_charts_table.select().where(route_charts_table.c.id == rid))
    if not row:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Route chart not created.")
    return _route_chart_row_to_read(dict(row))


@router.get("", response_model=List[RouteChartRead])
async def list_route_charts(
    revenue_subcategory_id: Optional[str] = Query(None),
) -> List[RouteChartRead]:
    q = route_charts_table.select().where(route_charts_table.c.datedeleted.is_(None))
    if revenue_subcategory_id:
        q = q.where(route_charts_table.c.revenue_subcategory_id == revenue_subcategory_id)
    rows = await database.fetch_all(q.order_by(route_charts_table.c.datecreated.desc()))
    return [_route_chart_row_to_read(dict(r)) for r in rows]


@router.get("/paginated", response_model=PaginatedResponse[RouteChartRead])
async def list_route_charts_paginated(
    revenue_subcategory_id: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
) -> PaginatedResponse[RouteChartRead]:
    conditions = [route_charts_table.c.datedeleted.is_(None)]
    if revenue_subcategory_id:
        conditions.append(route_charts_table.c.revenue_subcategory_id == revenue_subcategory_id)
    where_clause = sa.and_(*conditions)
    total_row = await database.fetch_one(sa.select(sa.func.count()).select_from(route_charts_table).where(where_clause))
    total = int(total_row[0]) if total_row and total_row[0] is not None else 0
    offset = (page - 1) * size
    rows = await database.fetch_all(
        route_charts_table.select()
        .where(where_clause)
        .order_by(route_charts_table.c.datecreated.desc())
        .limit(size)
        .offset(offset)
    )
    items = [_route_chart_row_to_read(dict(r)) for r in rows]
    return build_paginated_response(items=items, total=total, page=page, size=size)


@router.get("/{route_chart_id}", response_model=RouteChartRead)
async def get_route_chart(route_chart_id: str) -> RouteChartRead:
    return _route_chart_row_to_read(await _get_route_chart_or_404(route_chart_id))


@router.patch("/{route_chart_id}", response_model=RouteChartRead)
async def update_route_chart(route_chart_id: str, payload: RouteChartUpdate) -> RouteChartRead:
    await _get_route_chart_or_404(route_chart_id)
    updates = payload.model_dump(exclude_unset=True)
    if "revenue_subcategory_id" in updates and updates["revenue_subcategory_id"]:
        await _assert_subcategory_exists(updates["revenue_subcategory_id"])
    if not updates:
        row = await database.fetch_one(route_charts_table.select().where(route_charts_table.c.id == route_chart_id))
        return _route_chart_row_to_read(dict(row))
    updates["dateupdated"] = dt.datetime.utcnow()
    await database.execute(route_charts_table.update().where(route_charts_table.c.id == route_chart_id).values(**updates))
    row = await database.fetch_one(route_charts_table.select().where(route_charts_table.c.id == route_chart_id))
    return _route_chart_row_to_read(dict(row))


@router.delete("/{route_chart_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_route_chart(route_chart_id: str, hard: bool = Query(False)) -> None:
    await _get_route_chart_or_404(route_chart_id)
    if hard:
        await database.execute(route_charts_table.delete().where(route_charts_table.c.id == route_chart_id))
        return
    now = dt.datetime.utcnow()
    await database.execute(
        route_charts_table.update()
        .where(route_charts_table.c.id == route_chart_id)
        .values(datedeleted=now, dateupdated=now)
    )


@router.post("/assignments", response_model=RevenueStreamRouteChartRead, status_code=status.HTTP_201_CREATED)
async def create_assignment(payload: RevenueStreamRouteChartCreate) -> RevenueStreamRouteChartRead:
    await _assert_stream_exists(payload.revenue_stream_id)
    await _get_route_chart_or_404(payload.route_chart_id)
    existing = await database.fetch_one(
        revenue_stream_route_charts_table.select().where(
            sa.and_(
                revenue_stream_route_charts_table.c.revenue_stream_id == payload.revenue_stream_id,
                revenue_stream_route_charts_table.c.route_chart_id == payload.route_chart_id,
                revenue_stream_route_charts_table.c.datedeleted.is_(None),
            )
        )
    )
    if existing:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Assignment already exists.")
    now = dt.datetime.utcnow()
    aid = str(uuid.uuid4())
    await database.execute(
        revenue_stream_route_charts_table.insert().values(
            id=aid,
            revenue_stream_id=payload.revenue_stream_id,
            route_chart_id=payload.route_chart_id,
            datecreated=now,
            createdby=payload.createdby,
            dateupdated=now,
            updatedby=payload.createdby,
        )
    )
    row = await database.fetch_one(
        revenue_stream_route_charts_table.select().where(revenue_stream_route_charts_table.c.id == aid)
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Assignment not created.")
    return _assignment_row_to_read(dict(row))


@router.get("/assignments", response_model=List[RevenueStreamRouteChartRead])
async def list_assignments(
    revenue_stream_id: Optional[str] = Query(None),
    route_chart_id: Optional[str] = Query(None),
) -> List[RevenueStreamRouteChartRead]:
    q = revenue_stream_route_charts_table.select().where(revenue_stream_route_charts_table.c.datedeleted.is_(None))
    if revenue_stream_id:
        q = q.where(revenue_stream_route_charts_table.c.revenue_stream_id == revenue_stream_id)
    if route_chart_id:
        q = q.where(revenue_stream_route_charts_table.c.route_chart_id == route_chart_id)
    rows = await database.fetch_all(q.order_by(revenue_stream_route_charts_table.c.datecreated.desc()))
    return [_assignment_row_to_read(dict(r)) for r in rows]


@router.get("/assignments/paginated", response_model=PaginatedResponse[RevenueStreamRouteChartRead])
async def list_assignments_paginated(
    revenue_stream_id: Optional[str] = Query(None),
    route_chart_id: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
) -> PaginatedResponse[RevenueStreamRouteChartRead]:
    conditions = [revenue_stream_route_charts_table.c.datedeleted.is_(None)]
    if revenue_stream_id:
        conditions.append(revenue_stream_route_charts_table.c.revenue_stream_id == revenue_stream_id)
    if route_chart_id:
        conditions.append(revenue_stream_route_charts_table.c.route_chart_id == route_chart_id)
    where_clause = sa.and_(*conditions)
    total_row = await database.fetch_one(
        sa.select(sa.func.count()).select_from(revenue_stream_route_charts_table).where(where_clause)
    )
    total = int(total_row[0]) if total_row and total_row[0] is not None else 0
    offset = (page - 1) * size
    rows = await database.fetch_all(
        revenue_stream_route_charts_table.select()
        .where(where_clause)
        .order_by(revenue_stream_route_charts_table.c.datecreated.desc())
        .limit(size)
        .offset(offset)
    )
    items = [_assignment_row_to_read(dict(r)) for r in rows]
    return build_paginated_response(items=items, total=total, page=page, size=size)


@router.get("/assignments/{assignment_id}", response_model=RevenueStreamRouteChartRead)
async def get_assignment(assignment_id: str) -> RevenueStreamRouteChartRead:
    return _assignment_row_to_read(await _get_assignment_or_404(assignment_id))


@router.patch("/assignments/{assignment_id}", response_model=RevenueStreamRouteChartRead)
async def update_assignment(
    assignment_id: str,
    payload: RevenueStreamRouteChartUpdate,
) -> RevenueStreamRouteChartRead:
    row = await _get_assignment_or_404(assignment_id)
    updates = payload.model_dump(exclude_unset=True)
    new_stream_id = updates.get("revenue_stream_id") or row["revenue_stream_id"]
    new_route_chart_id = updates.get("route_chart_id") or row["route_chart_id"]
    if "revenue_stream_id" in updates and updates["revenue_stream_id"]:
        await _assert_stream_exists(updates["revenue_stream_id"])
    if "route_chart_id" in updates and updates["route_chart_id"]:
        await _get_route_chart_or_404(updates["route_chart_id"])
    if not updates:
        return _assignment_row_to_read(row)
    duplicate = await database.fetch_one(
        revenue_stream_route_charts_table.select().where(
            sa.and_(
                revenue_stream_route_charts_table.c.id != assignment_id,
                revenue_stream_route_charts_table.c.revenue_stream_id == new_stream_id,
                revenue_stream_route_charts_table.c.route_chart_id == new_route_chart_id,
                revenue_stream_route_charts_table.c.datedeleted.is_(None),
            )
        )
    )
    if duplicate:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Assignment already exists.")
    updates["dateupdated"] = dt.datetime.utcnow()
    await database.execute(
        revenue_stream_route_charts_table.update()
        .where(revenue_stream_route_charts_table.c.id == assignment_id)
        .values(**updates)
    )
    updated = await database.fetch_one(
        revenue_stream_route_charts_table.select().where(revenue_stream_route_charts_table.c.id == assignment_id)
    )
    return _assignment_row_to_read(dict(updated))


@router.delete("/assignments/{assignment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_assignment(assignment_id: str, hard: bool = Query(False)) -> None:
    await _get_assignment_or_404(assignment_id)
    if hard:
        await database.execute(
            revenue_stream_route_charts_table.delete().where(revenue_stream_route_charts_table.c.id == assignment_id)
        )
        return
    now = dt.datetime.utcnow()
    await database.execute(
        revenue_stream_route_charts_table.update()
        .where(revenue_stream_route_charts_table.c.id == assignment_id)
        .values(datedeleted=now, dateupdated=now)
    )
