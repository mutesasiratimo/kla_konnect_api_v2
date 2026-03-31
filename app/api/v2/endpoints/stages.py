import datetime as dt
import uuid
from typing import List

import sqlalchemy as sa
from fastapi import APIRouter, HTTPException, Query, status

from app.db.database import database, metadata, engine
from app.models.stage import (
    StageCreate,
    StageRead,
    StageReadWithLeadership,
    StageLeadershipSummary,
    StageUpdate,
    stages_table,
)
from app.models.user import users_table
from app.models.pagination import PaginatedResponse, build_paginated_response


metadata.create_all(bind=engine)

router = APIRouter(prefix="/stages", tags=["stages"])


def _stage_row_to_read(row: dict) -> StageRead:
    allowed = set(StageRead.model_fields)
    return StageRead(**{k: row[k] for k in row.keys() if k in allowed})


def _escape_like(value: str) -> str:
    """Escape % and _ for safe use in SQL LIKE/ILIKE."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router.get("/search", response_model=List[StageReadWithLeadership])
async def search_stages_live(
    q: str = Query(..., min_length=1, description="Search term (partial match on display name, village, county)"),
    limit: int = Query(20, ge=1, le=50),
    include_leadership: bool = Query(True, description="Include leadership user summary"),
) -> List[StageReadWithLeadership]:
    """
    Live search: partial match on display_name, village, and county.
    Use for type-ahead / autocomplete. Example: GET /api/v2/stages/search?q=central
    """
    term = _escape_like(q.strip())
    pattern = f"%{term}%"
    query = (
        stages_table.select()
        .where(
            sa.and_(
                stages_table.c.datedeleted.is_(None),
                sa.or_(
                    stages_table.c.display_name.ilike(pattern, escape="\\"),
                    stages_table.c.village.ilike(pattern, escape="\\"),
                    stages_table.c.county.ilike(pattern, escape="\\"),
                ),
            )
        )
        .order_by(stages_table.c.display_name)
        .limit(limit)
    )
    rows = await database.fetch_all(query)
    rows = [dict(r) for r in rows]
    leadership_ids = list({r["leadership_id"] for r in rows if r.get("leadership_id")})
    users_map = {}
    if leadership_ids and include_leadership:
        users = await database.fetch_all(
            users_table.select().where(users_table.c.id.in_(leadership_ids))
        )
        users_map = {u["id"]: dict(u) for u in users}
    result = []
    for r in rows:
        base = _stage_row_to_read(r)
        leadership = None
        if include_leadership and r.get("leadership_id") and r["leadership_id"] in users_map:
            u = users_map[r["leadership_id"]]
            leadership = StageLeadershipSummary(id=u["id"], full_name=u.get("full_name"))
        result.append(StageReadWithLeadership(**base.model_dump(), leadership=leadership))
    return result


@router.post("", response_model=StageRead, status_code=status.HTTP_201_CREATED)
async def create_stage(payload: StageCreate) -> StageRead:
    now = dt.datetime.utcnow()
    stage_id = str(uuid.uuid4())
    payload_dict = payload.model_dump()
    insert_values = {k: payload_dict.get(k) for k in stages_table.c.keys() if k in payload_dict}
    insert_values["id"] = stage_id
    insert_values["datecreated"] = now
    insert_values["createdby"] = None
    insert_values["dateupdated"] = now
    insert_values["updatedby"] = None
    insert = stages_table.insert().values(**insert_values)
    await database.execute(insert)

    row = await database.fetch_one(stages_table.select().where(stages_table.c.id == stage_id))
    if not row:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Stage not created.")
    return _stage_row_to_read(dict(row))


@router.get("", response_model=List[StageReadWithLeadership])
async def list_stages(
    include_leadership: bool = Query(True, description="Include leadership user summary"),
) -> List[StageReadWithLeadership]:
    rows = await database.fetch_all(
        stages_table.select().where(stages_table.c.datedeleted.is_(None))
    )
    rows = [dict(r) for r in rows]
    leadership_ids = list({r["leadership_id"] for r in rows if r.get("leadership_id")})
    users_map = {}
    if leadership_ids and include_leadership:
        users = await database.fetch_all(
            users_table.select().where(users_table.c.id.in_(leadership_ids))
        )
        users_map = {u["id"]: dict(u) for u in users}
    result = []
    for r in rows:
        base = _stage_row_to_read(r)
        leadership = None
        if include_leadership and r.get("leadership_id") and r["leadership_id"] in users_map:
            u = users_map[r["leadership_id"]]
            leadership = StageLeadershipSummary(id=u["id"], full_name=u.get("full_name"))
        result.append(StageReadWithLeadership(**base.model_dump(), leadership=leadership))
    return result


@router.get("/paginated", response_model=PaginatedResponse[StageReadWithLeadership])
async def list_stages_paginated(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
    include_leadership: bool = Query(True, description="Include leadership user summary"),
) -> PaginatedResponse[StageReadWithLeadership]:
    where_clause = stages_table.c.datedeleted.is_(None)
    total_row = await database.fetch_one(
        sa.select(sa.func.count()).select_from(stages_table).where(where_clause)
    )
    total = int(total_row[0]) if total_row and total_row[0] is not None else 0
    offset = (page - 1) * size
    rows = await database.fetch_all(
        stages_table.select()
        .where(where_clause)
        .order_by(stages_table.c.datecreated.desc())
        .limit(size)
        .offset(offset)
    )
    rows = [dict(r) for r in rows]
    leadership_ids = list({r["leadership_id"] for r in rows if r.get("leadership_id")})
    users_map = {}
    if leadership_ids and include_leadership:
        users = await database.fetch_all(users_table.select().where(users_table.c.id.in_(leadership_ids)))
        users_map = {u["id"]: dict(u) for u in users}
    items = []
    for r in rows:
        base = _stage_row_to_read(r)
        leadership = None
        if include_leadership and r.get("leadership_id") and r["leadership_id"] in users_map:
            u = users_map[r["leadership_id"]]
            leadership = StageLeadershipSummary(id=u["id"], full_name=u.get("full_name"))
        items.append(StageReadWithLeadership(**base.model_dump(), leadership=leadership))
    return build_paginated_response(items=items, total=total, page=page, size=size)


@router.get("/{stage_id}", response_model=StageRead)
async def get_stage(stage_id: str) -> StageRead:
    row = await database.fetch_one(
        stages_table.select().where(
            sa.and_(
                stages_table.c.id == stage_id,
                stages_table.c.datedeleted.is_(None),
            )
        )
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stage not found.")
    return _stage_row_to_read(dict(row))


@router.patch("/{stage_id}", response_model=StageRead)
async def update_stage(stage_id: str, payload: StageUpdate) -> StageRead:
    row = await database.fetch_one(
        stages_table.select().where(
            sa.and_(
                stages_table.c.id == stage_id,
                stages_table.c.datedeleted.is_(None),
            )
        )
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stage not found.")

    update_data = payload.model_dump(exclude_unset=True)
    if not update_data:
        return _stage_row_to_read(dict(row))

    update_data["dateupdated"] = dt.datetime.utcnow()
    update_data["updatedby"] = None
    query = (
        stages_table.update()
        .where(stages_table.c.id == stage_id)
        .values(**update_data)
    )
    await database.execute(query)

    updated = await database.fetch_one(stages_table.select().where(stages_table.c.id == stage_id))
    return _stage_row_to_read(dict(updated))


@router.delete("/{stage_id}", response_model=dict)
async def soft_delete_stage(stage_id: str) -> dict:
    row = await database.fetch_one(stages_table.select().where(stages_table.c.id == stage_id))
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stage not found.")
    now = dt.datetime.utcnow()
    await database.execute(
        stages_table.update()
        .where(stages_table.c.id == stage_id)
        .values(datedeleted=now, dateupdated=now)
    )
    return {"status": True, "message": "Stage soft-deleted."}
