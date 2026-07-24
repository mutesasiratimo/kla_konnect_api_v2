"""
Incidents + incident categories (KLA Connect API parity).

Enhancements: JWT on writes (and optional on reads), soft-delete, idempotency, rate limits,
attachments table, workflow status enum, notifications on status change, decibels column.
"""
import datetime as dt
import logging
import math
import uuid
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from sqlalchemy import desc, func, select

from app.auth.deps import get_current_user_id, get_current_user_id_optional
from app.core.config import get_settings
from app.core.datetime_utils import is_after_utc_now, to_utc_aware, to_utc_naive, utc_now
from app.core.rate_limit import incident_register_limiter
from app.db.database import database, engine, metadata
from app.models.incident import (
    IncidentAssignRequest,
    IncidentAssignResponse,
    IncidentAttachmentCreate,
    IncidentAttachmentKind,
    IncidentAttachmentRead,
    IncidentCategoryCreate,
    IncidentCategoryRead,
    IncidentCategoryTreeNode,
    IncidentCategoryUpdate,
    IncidentCreate,
    IncidentDetailRead,
    IncidentNearMeRead,
    IncidentRead,
    IncidentReactionKind,
    IncidentReactionSetPayload,
    IncidentSetStatusPayload,
    IncidentStatusPayload,
    IncidentUpdate,
    IncidentWithCategoryRead,
    IncidentWorkflowStatus,
    haversine_distance_meters,
    incident_attachments_table,
    incident_categories_table,
    incidents_table,
    incident_reactions_table,
    workflow_status_from_value,
)
from app.models.pagination import PaginatedResponse, build_paginated_response
from app.models.user import UserRead, roles_table, user_roles_table, users_table
from app.services.notifications import (
    notify_incident_assigned_to_users,
    notify_incident_status_change,
    send_fcm_v1_to_topic,
)


metadata.create_all(bind=engine)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/incidents", tags=["incidents"])


def _not_deleted():
    return incidents_table.c.datedeleted.is_(None)


def _not_expired(now_naive: dt.datetime):
    """Window not ended: no enddate or enddate strictly after reference time."""
    return sa.or_(
        incidents_table.c.enddate.is_(None),
        incidents_table.c.enddate > now_naive,
    )


def _started(now_naive: dt.datetime):
    """Window has begun: no startdate or startdate at/before reference time."""
    return sa.or_(
        incidents_table.c.startdate.is_(None),
        incidents_table.c.startdate <= now_naive,
    )


def _active_in_window(now_naive: dt.datetime):
    return sa.and_(_started(now_naive), _not_expired(now_naive))


def _visible_incidents(now_naive: dt.datetime):
    return sa.and_(_not_deleted(), _active_in_window(now_naive))


def _row_is_valid_for_listing(row: dict) -> bool:
    """Python-side check (e.g. idempotency) aligned with _active_in_window."""
    start = row.get("startdate")
    if start is not None and is_after_utc_now(start):
        return False
    end = row.get("enddate")
    if end is None:
        return True
    return is_after_utc_now(end)


def _reference_time_from_client(
    client_time: Optional[dt.datetime],
    timezone: Optional[str],
) -> dt.datetime:
    """
    Resolve the client's reference "now" as aware UTC datetime.
    - If client_time has tzinfo, honor it.
    - If client_time is naive, apply provided IANA timezone.
    - If no client_time is provided, default to utc_now().
    """
    if client_time is None:
        return utc_now()
    if client_time.tzinfo is not None:
        return client_time.astimezone(dt.timezone.utc)
    if timezone:
        try:
            tz = ZoneInfo(timezone)
        except ZoneInfoNotFoundError:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid timezone.")
        return client_time.replace(tzinfo=tz).astimezone(dt.timezone.utc)
    return to_utc_aware(client_time)


def _parse_recurrence_timezone(tz_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid recurrence timezone.")


def _to_utc_naive_from_local(
    local_date: dt.date,
    local_time: dt.time,
    timezone: ZoneInfo,
) -> dt.datetime:
    local_dt = dt.datetime.combine(local_date, local_time)
    return to_utc_naive(local_dt.replace(tzinfo=timezone).astimezone(dt.timezone.utc))


def _build_recurrence_occurrences(
    *,
    frequency: str,
    interval: int,
    days_of_week: Optional[list[int]],
    start_date: dt.date,
    end_date: dt.date,
    window_start: dt.time,
    window_end: dt.time,
    timezone_name: str,
) -> list[tuple[dt.datetime, dt.datetime]]:
    if end_date < start_date:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="recurrence.end_date must be >= start_date.")
    if window_end <= window_start:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="recurrence.window_end must be after window_start.")

    tz = _parse_recurrence_timezone(timezone_name)
    selected_days = set(days_of_week or [])
    if frequency == "weekly" and not selected_days:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="recurrence.days_of_week is required for weekly recurrence.")
    if any((d < 0 or d > 6) for d in selected_days):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="recurrence.days_of_week values must be between 0 and 6.")

    occurrences: list[tuple[dt.datetime, dt.datetime]] = []
    cursor = start_date
    max_occurrences = 365
    while cursor <= end_date:
        include = False
        if frequency == "daily":
            offset_days = (cursor - start_date).days
            include = (offset_days % interval) == 0
        elif frequency == "weekly":
            weeks_since_start = (cursor - start_date).days // 7
            include = (weeks_since_start % interval) == 0 and cursor.weekday() in selected_days
        else:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported recurrence.frequency.")

        if include:
            start_utc = _to_utc_naive_from_local(cursor, window_start, tz)
            end_utc = _to_utc_naive_from_local(cursor, window_end, tz)
            occurrences.append((start_utc, end_utc))
            if len(occurrences) > max_occurrences:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Recurrence generates too many incidents (max {max_occurrences}).",
                )
        cursor += dt.timedelta(days=1)

    if not occurrences:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Recurrence generated no incidents.")
    return occurrences


def _require_incident_read_auth(viewer_id: Optional[str]) -> None:
    if get_settings().INCIDENTS_REQUIRE_AUTH_FOR_READ and not viewer_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required for this endpoint.",
        )


def _category_row_to_read(row: dict) -> IncidentCategoryRead:
    allowed = set(IncidentCategoryRead.model_fields)
    return IncidentCategoryRead(**{k: row[k] for k in row.keys() if k in allowed})


def _incident_row_to_read(row: dict) -> IncidentRead:
    d = dict(row)
    st = d.get("status")
    ws = workflow_status_from_value(st)
    d["status"] = ws if ws is not None else IncidentWorkflowStatus.open
    allowed = set(IncidentRead.model_fields)
    return IncidentRead(**{k: d[k] for k in d.keys() if k in allowed})


def _with_category_row_to_read(row: dict) -> IncidentWithCategoryRead:
    allowed = set(IncidentWithCategoryRead.model_fields)
    return IncidentWithCategoryRead(**{k: row[k] for k in row.keys() if k in allowed})


def _attachment_row_to_read(row: dict) -> IncidentAttachmentRead:
    d = dict(row)
    raw = (d.get("attachment_type") or "image").lower()
    if raw in ("image", "video", "audio"):
        d["attachment_type"] = IncidentAttachmentKind(raw)
    else:
        d["attachment_type"] = IncidentAttachmentKind.image
    allowed = set(IncidentAttachmentRead.model_fields)
    return IncidentAttachmentRead(**{k: d[k] for k in d.keys() if k in allowed})


def _user_row_to_read(row: dict) -> UserRead:
    allowed = set(UserRead.model_fields)
    return UserRead(**{k: row[k] for k in row.keys() if k in allowed})


async def _attach_reported_by_to_batch(items: list[Any]) -> None:
    user_ids = {getattr(i, "createdby", None) for i in items}
    user_ids = {uid for uid in user_ids if uid}
    if not user_ids:
        return

    rows = await database.fetch_all(users_table.select().where(users_table.c.id.in_(list(user_ids))))
    users_by_id = {str(r["id"]): _user_row_to_read(dict(r)) for r in rows}

    for item in items:
        uid = getattr(item, "createdby", None)
        if uid:
            setattr(item, "reported_by", users_by_id.get(str(uid)))


async def _attach_reported_by_to_single(item: Any) -> None:
    uid = getattr(item, "createdby", None)
    if not uid:
        return
    row = await database.fetch_one(users_table.select().where(users_table.c.id == uid))
    if not row:
        return
    setattr(item, "reported_by", _user_row_to_read(dict(row)))


async def _get_category_or_404(category_id: str) -> dict:
    row = await database.fetch_one(incident_categories_table.select().where(incident_categories_table.c.id == category_id))
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident category not found.")
    return dict(row)


async def _assert_user_exists(user_id: str) -> None:
    u = await database.fetch_one(
        users_table.select().where(sa.and_(users_table.c.id == user_id, users_table.c.datedeleted.is_(None)))
    )
    if not u:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown user id.")


async def _get_role_or_404(role_id: str) -> dict:
    row = await database.fetch_one(
        roles_table.select().where(sa.and_(roles_table.c.id == role_id, roles_table.c.datedeleted.is_(None)))
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Role not found.")
    return dict(row)


async def _user_ids_for_role(role_id: str) -> List[str]:
    """Users linked via user_roles or legacy users.role_id (active rows only)."""
    q1 = (
        select(users_table.c.id)
        .select_from(
            users_table.join(user_roles_table, users_table.c.id == user_roles_table.c.user_id),
        )
        .where(
            sa.and_(
                user_roles_table.c.role_id == role_id,
                user_roles_table.c.datedeleted.is_(None),
                users_table.c.datedeleted.is_(None),
            )
        )
    )
    q2 = select(users_table.c.id).where(
        sa.and_(
            users_table.c.role_id == role_id,
            users_table.c.datedeleted.is_(None),
        )
    )
    rows1 = await database.fetch_all(q1)
    rows2 = await database.fetch_all(q2)
    ids = {dict(r)["id"] for r in rows1} | {dict(r)["id"] for r in rows2}
    return list(ids)


async def _assert_parent_chain_no_cycle(*, category_id: str, parent_id: Optional[str]) -> None:
    if not parent_id:
        return
    if parent_id == category_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Category cannot be its own parent.")
    await _get_category_or_404(parent_id)
    current: Optional[str] = parent_id
    for _ in range(64):
        if current == category_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid parent_category_id (would create a cycle).",
            )
        row = await database.fetch_one(
            incident_categories_table.select().where(incident_categories_table.c.id == current)
        )
        if not row:
            return
        current = row["parent_category_id"]
        if current is None:
            return
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Parent chain too deep.")


# ----- Categories -----


@router.post("/categories", response_model=IncidentCategoryRead, status_code=status.HTTP_201_CREATED)
async def create_incident_category(
    payload: IncidentCategoryCreate,
    _user_id: str = Depends(get_current_user_id),
) -> IncidentCategoryRead:
    if payload.parent_category_id:
        await _get_category_or_404(payload.parent_category_id)
    new_id = str(uuid.uuid4())
    await _assert_parent_chain_no_cycle(category_id=new_id, parent_id=payload.parent_category_id)

    now = utc_now()
    await database.execute(
        incident_categories_table.insert().values(
            id=new_id,
            name=payload.name,
            image=payload.image,
            description=payload.description,
            autoapprove=payload.autoapprove,
            doesexpire=payload.doesexpire,
            hourstoexpire=payload.hourstoexpire,
            parent_category_id=payload.parent_category_id,
            datecreated=to_utc_naive(now),
            createdby=payload.createdby or _user_id,
            dateupdated=to_utc_naive(now),
            updatedby=_user_id,
            status=payload.status or "1",
        )
    )
    row = await database.fetch_one(incident_categories_table.select().where(incident_categories_table.c.id == new_id))
    if not row:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Category not created.")
    return _category_row_to_read(dict(row))


@router.get("/categories", response_model=List[IncidentCategoryRead])
async def list_incident_categories(
    viewer: Optional[str] = Depends(get_current_user_id_optional),
) -> List[IncidentCategoryRead]:
    _require_incident_read_auth(viewer)
    rows = await database.fetch_all(incident_categories_table.select())
    return [_category_row_to_read(dict(r)) for r in rows]


@router.get("/categories/paginated", response_model=PaginatedResponse[IncidentCategoryRead])
async def list_incident_categories_paginated(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
    status_filter: Optional[str] = Query(None, alias="status"),
    viewer: Optional[str] = Depends(get_current_user_id_optional),
) -> PaginatedResponse[IncidentCategoryRead]:
    _require_incident_read_auth(viewer)
    conditions = []
    if status_filter is not None:
        conditions.append(incident_categories_table.c.status == status_filter)
    where_clause = sa.and_(*conditions) if conditions else sa.true()
    total_row = await database.fetch_one(
        select(func.count()).select_from(incident_categories_table).where(where_clause)
    )
    total = int(total_row[0]) if total_row and total_row[0] is not None else 0
    offset = (page - 1) * size
    rows = await database.fetch_all(
        incident_categories_table.select()
        .where(where_clause)
        .order_by(desc(incident_categories_table.c.datecreated))
        .limit(size)
        .offset(offset)
    )
    items = [_category_row_to_read(dict(r)) for r in rows]
    return build_paginated_response(items=items, total=total, page=page, size=size)


@router.get("/categories/roots", response_model=List[IncidentCategoryRead])
async def list_root_incident_categories(
    viewer: Optional[str] = Depends(get_current_user_id_optional),
) -> List[IncidentCategoryRead]:
    _require_incident_read_auth(viewer)
    rows = await database.fetch_all(
        incident_categories_table.select().where(incident_categories_table.c.parent_category_id.is_(None))
    )
    return [_category_row_to_read(dict(r)) for r in rows]


@router.get("/categories/{category_id}/children", response_model=List[IncidentCategoryRead])
async def list_child_incident_categories(
    category_id: str,
    viewer: Optional[str] = Depends(get_current_user_id_optional),
) -> List[IncidentCategoryRead]:
    _require_incident_read_auth(viewer)
    await _get_category_or_404(category_id)
    rows = await database.fetch_all(
        incident_categories_table.select().where(incident_categories_table.c.parent_category_id == category_id)
    )
    return [_category_row_to_read(dict(r)) for r in rows]


@router.get("/categories/tree", response_model=List[IncidentCategoryTreeNode])
async def get_incident_categories_tree(
    viewer: Optional[str] = Depends(get_current_user_id_optional),
) -> List[IncidentCategoryTreeNode]:
    _require_incident_read_auth(viewer)
    rows = await database.fetch_all(incident_categories_table.select())
    by_id: Dict[str, IncidentCategoryTreeNode] = {}
    for r in rows:
        d = dict(r)
        base = _category_row_to_read(d).model_dump()
        node = IncidentCategoryTreeNode(**base, children=[])
        by_id[node.id] = node
    roots: List[IncidentCategoryTreeNode] = []
    for node in by_id.values():
        pid = node.parent_category_id
        if pid and pid in by_id:
            by_id[pid].children.append(node)
        else:
            roots.append(node)
    return roots


@router.get("/categories/{category_id}", response_model=IncidentCategoryRead)
async def get_incident_category(
    category_id: str,
    viewer: Optional[str] = Depends(get_current_user_id_optional),
) -> IncidentCategoryRead:
    _require_incident_read_auth(viewer)
    row = await _get_category_or_404(category_id)
    return _category_row_to_read(row)


@router.patch("/categories/{category_id}", response_model=IncidentCategoryRead)
async def update_incident_category(
    category_id: str,
    payload: IncidentCategoryUpdate,
    user_id: str = Depends(get_current_user_id),
) -> IncidentCategoryRead:
    row = await _get_category_or_404(category_id)
    updates = payload.model_dump(exclude_unset=True)
    if "parent_category_id" in updates:
        pid = updates.get("parent_category_id")
        if pid:
            await _get_category_or_404(pid)
        await _assert_parent_chain_no_cycle(category_id=category_id, parent_id=pid)

    if not updates:
        return _category_row_to_read(row)

    now = utc_now()
    updates["dateupdated"] = to_utc_naive(now)
    updates["updatedby"] = updates.get("updatedby") or user_id
    allowed_cols = set(incident_categories_table.c.keys())
    filtered = {k: v for k, v in updates.items() if k in allowed_cols}
    await database.execute(
        incident_categories_table.update()
        .where(incident_categories_table.c.id == category_id)
        .values(**filtered)
    )
    updated = await database.fetch_one(incident_categories_table.select().where(incident_categories_table.c.id == category_id))
    return _category_row_to_read(dict(updated))


@router.delete("/categories/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_incident_category(
    category_id: str,
    _user_id: str = Depends(get_current_user_id),
) -> None:
    await _get_category_or_404(category_id)
    await database.execute(incident_categories_table.delete().where(incident_categories_table.c.id == category_id))


@router.post("/categories/{category_id}/archive", response_model=IncidentCategoryRead)
async def archive_incident_category(
    category_id: str,
    _user_id: str = Depends(get_current_user_id),
) -> IncidentCategoryRead:
    await _get_category_or_404(category_id)
    now = utc_now()
    await database.execute(
        incident_categories_table.update()
        .where(incident_categories_table.c.id == category_id)
        .values(status="0", dateupdated=to_utc_naive(now))
    )
    row = await database.fetch_one(incident_categories_table.select().where(incident_categories_table.c.id == category_id))
    return _category_row_to_read(dict(row))


@router.post("/categories/{category_id}/restore", response_model=IncidentCategoryRead)
async def restore_incident_category(
    category_id: str,
    _user_id: str = Depends(get_current_user_id),
) -> IncidentCategoryRead:
    await _get_category_or_404(category_id)
    now = utc_now()
    await database.execute(
        incident_categories_table.update()
        .where(incident_categories_table.c.id == category_id)
        .values(status="1", dateupdated=to_utc_naive(now))
    )
    row = await database.fetch_one(incident_categories_table.select().where(incident_categories_table.c.id == category_id))
    return _category_row_to_read(dict(row))


# ----- Incidents (static paths before /{incident_id}) -----


@router.get("/with-category", response_model=List[IncidentWithCategoryRead])
async def list_incidents_with_category(
    status_filter: Optional[str] = Query(None, alias="status", description="Filter by workflow status code 0–3"),
    viewer: Optional[str] = Depends(get_current_user_id_optional),
) -> List[IncidentWithCategoryRead]:
    _require_incident_read_auth(viewer)
    now_naive = to_utc_naive(utc_now())
    j = incidents_table.join(
        incident_categories_table,
        incidents_table.c.incident_category_id == incident_categories_table.c.id,
    )
    q = (
        select(
            incidents_table.c.id.label("incident_id"),
            incidents_table.c.name.label("incident_name"),
            incidents_table.c.description.label("incident_description"),
            incidents_table.c.incident_category_id,
            incidents_table.c.isemergency,
            incidents_table.c.iscityreport,
            incidents_table.c.address,
            incidents_table.c.addresslat,
            incidents_table.c.addresslong,
            incidents_table.c.upvotes,
            incidents_table.c.likes_count,
            incidents_table.c.dislikes_count,
            incidents_table.c.views_count,
            incident_categories_table.c.name.label("category_name"),
            incident_categories_table.c.image.label("category_image"),
            incident_categories_table.c.description.label("category_description"),
            incident_categories_table.c.autoapprove.label("category_autoapprove"),
            incident_categories_table.c.doesexpire.label("category_doesexpire"),
            incident_categories_table.c.hourstoexpire.label("category_hourstoexpire"),
            incidents_table.c.createdby,
            incidents_table.c.datecreated,
            incidents_table.c.dateupdated,
            incidents_table.c.updatedby,
            incidents_table.c.status,
            incidents_table.c.startdate,
            incidents_table.c.enddate,
            incidents_table.c.cause,
            incidents_table.c.fulldisruption,
            incidents_table.c.decibels,
            incidents_table.c.assigned_role_id,
        )
        .select_from(j)
        .where(_visible_incidents(now_naive))
        .order_by(desc(incidents_table.c.datecreated))
    )
    if status_filter is not None:
        q = q.where(incidents_table.c.status == status_filter)
    rows = await database.fetch_all(q)
    items = [_with_category_row_to_read(dict(r)) for r in rows]
    await _attach_reported_by_to_batch(items)
    return items


@router.get("", response_model=List[IncidentRead])
async def list_incidents(
    status_filter: Optional[str] = Query(None, alias="status"),
    viewer: Optional[str] = Depends(get_current_user_id_optional),
) -> List[IncidentRead]:
    _require_incident_read_auth(viewer)
    now_naive = to_utc_naive(utc_now())
    q = incidents_table.select().where(_visible_incidents(now_naive)).order_by(desc(incidents_table.c.datecreated))
    if status_filter is not None:
        q = q.where(incidents_table.c.status == status_filter)
    rows = await database.fetch_all(q)
    items = [_incident_row_to_read(dict(r)) for r in rows]
    await _attach_reported_by_to_batch(items)
    return items


@router.get("/paginated", response_model=PaginatedResponse[IncidentRead])
async def list_incidents_paginated(
    status_filter: Optional[str] = Query(None, alias="status"),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
    viewer: Optional[str] = Depends(get_current_user_id_optional),
) -> PaginatedResponse[IncidentRead]:
    _require_incident_read_auth(viewer)
    now_naive = to_utc_naive(utc_now())
    conditions = [_visible_incidents(now_naive)]
    if status_filter is not None:
        conditions.append(incidents_table.c.status == status_filter)
    where_clause = sa.and_(*conditions)
    total_row = await database.fetch_one(select(func.count()).select_from(incidents_table).where(where_clause))
    total = int(total_row[0]) if total_row and total_row[0] is not None else 0
    offset = (page - 1) * size
    rows = await database.fetch_all(
        incidents_table.select().where(where_clause).order_by(desc(incidents_table.c.datecreated)).limit(size).offset(offset)
    )
    items = [_incident_row_to_read(dict(r)) for r in rows]
    await _attach_reported_by_to_batch(items)
    return build_paginated_response(items=items, total=total, page=page, size=size)


@router.get("/city-alerts", response_model=List[IncidentRead])
async def list_city_alerts(
    status_filter: Optional[str] = Query(None, alias="status"),
    viewer: Optional[str] = Depends(get_current_user_id_optional),
) -> List[IncidentRead]:
    _require_incident_read_auth(viewer)
    now_naive = to_utc_naive(utc_now())
    q = (
        incidents_table.select()
        .where(sa.and_(_visible_incidents(now_naive), incidents_table.c.iscityreport.is_(True)))
        .order_by(desc(incidents_table.c.datecreated))
    )
    if status_filter is not None:
        q = q.where(incidents_table.c.status == status_filter)
    rows = await database.fetch_all(q)
    items = [_incident_row_to_read(dict(r)) for r in rows]
    await _attach_reported_by_to_batch(items)
    return items


@router.get("/city-alerts/paginated", response_model=PaginatedResponse[IncidentRead])
async def list_city_alerts_paginated(
    status_filter: Optional[str] = Query(None, alias="status"),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
    viewer: Optional[str] = Depends(get_current_user_id_optional),
) -> PaginatedResponse[IncidentRead]:
    _require_incident_read_auth(viewer)
    now_naive = to_utc_naive(utc_now())
    conditions = [_visible_incidents(now_naive), incidents_table.c.iscityreport.is_(True)]
    if status_filter is not None:
        conditions.append(incidents_table.c.status == status_filter)
    where_clause = sa.and_(*conditions)
    total_row = await database.fetch_one(select(func.count()).select_from(incidents_table).where(where_clause))
    total = int(total_row[0]) if total_row and total_row[0] is not None else 0
    offset = (page - 1) * size
    rows = await database.fetch_all(
        incidents_table.select().where(where_clause).order_by(desc(incidents_table.c.datecreated)).limit(size).offset(offset)
    )
    items = [_incident_row_to_read(dict(r)) for r in rows]
    await _attach_reported_by_to_batch(items)
    return build_paginated_response(items=items, total=total, page=page, size=size)


@router.get("/near-me", response_model=PaginatedResponse[IncidentNearMeRead])
async def list_incidents_near_me_paginated(
    lat: float = Query(..., ge=-90, le=90),
    lng: float = Query(..., ge=-180, le=180),
    time: Optional[dt.datetime] = Query(
        None,
        description="Client local datetime; interpreted with timezone if naive.",
    ),
    timezone: Optional[str] = Query(
        None,
        description="IANA timezone name used when time has no offset (e.g. Africa/Kampala).",
    ),
    radius_m: float = Query(5000, gt=0, le=100000),
    status_filter: Optional[str] = Query(None, alias="status"),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
    viewer: Optional[str] = Depends(get_current_user_id_optional),
) -> PaginatedResponse[IncidentNearMeRead]:
    _require_incident_read_auth(viewer)

    reference_aware = _reference_time_from_client(time, timezone)
    reference_naive = to_utc_naive(reference_aware)

    lat_delta = radius_m / 111320.0
    cos_lat = max(abs(math.cos(math.radians(lat))), 1e-6)
    lng_delta = radius_m / (111320.0 * cos_lat)

    conditions = [
        _not_deleted(),
        sa.or_(incidents_table.c.startdate.is_(None), incidents_table.c.startdate <= reference_naive),
        sa.or_(incidents_table.c.enddate.is_(None), incidents_table.c.enddate > reference_naive),
        incidents_table.c.addresslat.is_not(None),
        incidents_table.c.addresslong.is_not(None),
        incidents_table.c.addresslat >= (lat - lat_delta),
        incidents_table.c.addresslat <= (lat + lat_delta),
        incidents_table.c.addresslong >= (lng - lng_delta),
        incidents_table.c.addresslong <= (lng + lng_delta),
    ]
    if status_filter is not None:
        conditions.append(incidents_table.c.status == status_filter)

    rows = await database.fetch_all(
        incidents_table.select()
        .where(sa.and_(*conditions))
        .order_by(desc(incidents_table.c.datecreated))
    )

    near_items: List[IncidentNearMeRead] = []
    for r in rows:
        d = dict(r)
        distance_meters = haversine_distance_meters(
            lat,
            lng,
            float(d["addresslat"]),
            float(d["addresslong"]),
        )
        if distance_meters > radius_m:
            continue

        base = _incident_row_to_read(d)
        near_items.append(
            IncidentNearMeRead(
                **base.model_dump(),
                distance_meters=distance_meters,
            )
        )

    near_items.sort(key=lambda item: item.distance_meters)
    total = len(near_items)
    offset = (page - 1) * size
    page_items = near_items[offset: offset + size]

    if page_items:
        category_ids = list({item.incident_category_id for item in page_items if item.incident_category_id})
        category_rows = await database.fetch_all(
            incident_categories_table.select().where(incident_categories_table.c.id.in_(category_ids))
        )
        categories_by_id = {str(row["id"]): _category_row_to_read(dict(row)) for row in category_rows}
        for item in page_items:
            item.incident_category = categories_by_id.get(item.incident_category_id)

    await _attach_reported_by_to_batch(page_items)
    return build_paginated_response(items=page_items, total=total, page=page, size=size)


@router.get("/user/{user_id}", response_model=List[IncidentRead])
async def list_incidents_by_user(
    user_id: str,
    viewer: str = Depends(get_current_user_id),
) -> List[IncidentRead]:
    if user_id != viewer:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You can only list your own incidents.")
    await _assert_user_exists(user_id)
    now_naive = to_utc_naive(utc_now())
    rows = await database.fetch_all(
        incidents_table.select()
        .where(sa.and_(incidents_table.c.createdby == user_id, _visible_incidents(now_naive)))
        .order_by(desc(incidents_table.c.datecreated))
    )
    items = [_incident_row_to_read(dict(r)) for r in rows]
    await _attach_reported_by_to_batch(items)
    return items


@router.get("/count")
async def count_incidents(
    viewer: Optional[str] = Depends(get_current_user_id_optional),
) -> dict:
    _require_incident_read_auth(viewer)
    now_naive = to_utc_naive(utc_now())
    cnt_stmt = select(func.count()).select_from(incidents_table).where(_visible_incidents(now_naive))
    row = await database.fetch_one(cnt_stmt)
    c = int(row[0]) if row and row[0] is not None else 0
    return {"count": c}


async def _increment_upvotes(existing_id: str, updated_by: Optional[str]) -> IncidentRead:
    now = utc_now()
    row = await database.fetch_one(
        incidents_table.select().where(sa.and_(incidents_table.c.id == existing_id, _not_deleted()))
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found.")
    current = int(row["upvotes"] or 0)
    await database.execute(
        incidents_table.update()
        .where(incidents_table.c.id == existing_id)
        .values(
            upvotes=current + 1,
            dateupdated=to_utc_naive(now),
            updatedby=updated_by,
        )
    )
    refreshed = await database.fetch_one(incidents_table.select().where(incidents_table.c.id == existing_id))
    incident = _incident_row_to_read(dict(refreshed))
    await _attach_reported_by_to_single(incident)
    return incident


@router.post("/register", response_model=IncidentRead, status_code=status.HTTP_201_CREATED)
async def register_incident(
    request: Request,
    incident: IncidentCreate,
    user_id: str = Depends(get_current_user_id),
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
    client_request_id: Optional[str] = Header(None, alias="X-Client-Request-Id"),
) -> IncidentRead:
    settings = get_settings()
    ip = request.client.host if request.client else "unknown"
    lim = settings.INCIDENTS_REGISTER_RATE_LIMIT_PER_MINUTE
    ok_ip, _ = incident_register_limiter.allow(f"ip:{ip}", limit=lim, window_seconds=60)
    ok_user, _ = incident_register_limiter.allow(f"uid:{user_id}", limit=lim, window_seconds=60)
    if not ok_ip or not ok_user:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Rate limit exceeded. Try again shortly.")

    idem = (idempotency_key or client_request_id or "").strip()
    if idem:
        existing = await database.fetch_one(
            incidents_table.select().where(
                sa.and_(
                    incidents_table.c.client_request_id == idem,
                    _not_deleted(),
                )
            )
        )
        if existing and _row_is_valid_for_listing(dict(existing)):
            incident = _incident_row_to_read(dict(existing))
            await _attach_reported_by_to_single(incident)
            return incident

    await _assert_user_exists(user_id)
    cat = await _get_category_or_404(incident.incident_category_id)
    if str(cat.get("status") or "") == "0":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Incident category is archived.")

    g_date = utc_now()
    g_date_naive = to_utc_naive(g_date)
    time_window_minutes = 5
    radius_m = 500.0
    time_threshold = g_date - dt.timedelta(minutes=time_window_minutes)
    time_threshold_naive = to_utc_naive(time_threshold)

    j = incidents_table.join(
        incident_categories_table,
        incidents_table.c.incident_category_id == incident_categories_table.c.id,
    )
    candidate_query = (
        select(
            incidents_table.c.id,
            incidents_table.c.name,
            incidents_table.c.description,
            incidents_table.c.isemergency,
            incidents_table.c.iscityreport,
            incidents_table.c.incident_category_id,
            incidents_table.c.address,
            incidents_table.c.addresslat,
            incidents_table.c.addresslong,
            incidents_table.c.upvotes,
            incidents_table.c.createdby,
            incidents_table.c.datecreated,
            incidents_table.c.dateupdated,
            incidents_table.c.updatedby,
            incidents_table.c.status,
            incidents_table.c.startdate,
            incidents_table.c.enddate,
            incident_categories_table.c.doesexpire.label("category_doesexpire"),
            incident_categories_table.c.hourstoexpire.label("category_hourstoexpire"),
        )
        .select_from(j)
        .where(
            sa.and_(
                incidents_table.c.incident_category_id == incident.incident_category_id,
                _visible_incidents(to_utc_naive(g_date)),
                sa.or_(
                    incidents_table.c.datecreated >= time_threshold_naive,
                    incidents_table.c.createdby == user_id,
                ),
            )
        )
        .order_by(desc(incidents_table.c.datecreated))
    )
    candidates = await database.fetch_all(candidate_query)

    same_user_duplicate: Optional[dict] = None
    nearby_same_category: Optional[tuple] = None

    for row in candidates:
        r = dict(row)
        try:
            row_lat = float(r["addresslat"]) if r["addresslat"] is not None else None
            row_lon = float(r["addresslong"]) if r["addresslong"] is not None else None
        except (TypeError, ValueError):
            row_lat, row_lon = None, None

        if row_lat is None or row_lon is None:
            continue
        if incident.addresslat is None or incident.addresslong is None:
            continue

        distance_m = haversine_distance_meters(
            float(incident.addresslat), float(incident.addresslong), row_lat, row_lon
        )
        dc = r["datecreated"]
        dc_aware = to_utc_aware(dc) if dc else None
        minutes_diff = (
            abs((g_date - dc_aware).total_seconds()) / 60.0 if dc_aware else 9999.0
        )
        is_same_user = r["createdby"] == user_id

        if str(r["status"] or "") in ("0", "2"):
            continue

        if is_same_user and (distance_m <= radius_m or minutes_diff <= time_window_minutes):
            same_user_duplicate = r
            break

        if (not is_same_user) and (distance_m <= radius_m):
            if nearby_same_category is None:
                nearby_same_category = (r, distance_m)
            elif distance_m < nearby_same_category[1]:
                nearby_same_category = (r, distance_m)

    if same_user_duplicate is not None:
        logger.info(
            "incident_duplicate_merged reason=same_user existing_id=%s reporter=%s",
            same_user_duplicate["id"],
            user_id,
        )
        return await _increment_upvotes(same_user_duplicate["id"], user_id)

    if nearby_same_category is not None:
        existing, _ = nearby_same_category
        logger.info(
            "incident_duplicate_merged reason=nearby existing_id=%s reporter=%s",
            existing["id"],
            user_id,
        )
        return await _increment_upvotes(existing["id"], user_id)

    incident_startdate = incident.startdate
    incident_enddate = incident.enddate
    if incident_startdate is not None:
        incident_startdate = to_utc_naive(to_utc_aware(incident_startdate))
    if incident_enddate is not None:
        incident_enddate = to_utc_naive(to_utc_aware(incident_enddate))

    # Default status is pending/draft ("0") for normal incidents.
    # City reports are published immediately ("1").
    status_val = incident.status.value
    if bool(incident.iscityreport):
        status_val = IncidentWorkflowStatus.open.value
    cause_val = incident.cause
    fulldisruption_val = incident.fulldisruption

    recurrence = incident.recurrence
    if recurrence is not None:
        occurrences = _build_recurrence_occurrences(
            frequency=recurrence.frequency,
            interval=recurrence.interval,
            days_of_week=recurrence.days_of_week,
            start_date=recurrence.start_date,
            end_date=recurrence.end_date,
            window_start=recurrence.window_start,
            window_end=recurrence.window_end,
            timezone_name=recurrence.timezone,
        )

        created_ids: list[str] = []
        series_id = str(uuid.uuid4())
        async with database.transaction():
            for index, (occ_start, occ_end) in enumerate(occurrences):
                occ_id = str(uuid.uuid4())
                occ_vals = {
                    "id": occ_id,
                    "name": incident.name,
                    "description": incident.description,
                    "isemergency": incident.isemergency,
                    "iscityreport": incident.iscityreport,
                    "incident_category_id": incident.incident_category_id,
                    "address": incident.address,
                    "addresslat": incident.addresslat,
                    "addresslong": incident.addresslong,
                    "createdby": user_id,
                    "datecreated": g_date_naive,
                    "status": status_val,
                    "startdate": occ_start,
                    "enddate": occ_end,
                    "cause": cause_val,
                    "fulldisruption": fulldisruption_val,
                    "decibels": incident.decibels,
                    "dateupdated": g_date_naive,
                    "updatedby": user_id,
                    "upvotes": 0,
                    "series_id": series_id,
                    "is_series_master": index == 0,
                    "recurrence_frequency": recurrence.frequency,
                    "recurrence_interval": recurrence.interval,
                    "recurrence_days_of_week": recurrence.days_of_week,
                    "recurrence_timezone": recurrence.timezone,
                    "recurrence_start_date": recurrence.start_date,
                    "recurrence_end_date": recurrence.end_date,
                    "recurrence_window_start": recurrence.window_start,
                    "recurrence_window_end": recurrence.window_end,
                }
                await database.execute(incidents_table.insert().values(**occ_vals))
                created_ids.append(occ_id)

        # Return the closest active/next occurrence; fallback to first generated.
        selected_id = created_ids[0]
        for occ_id, (occ_start, occ_end) in zip(created_ids, occurrences):
            if occ_start <= g_date_naive < occ_end:
                selected_id = occ_id
                break
            if occ_start > g_date_naive:
                selected_id = occ_id
                break

        row = await database.fetch_one(incidents_table.select().where(incidents_table.c.id == selected_id))
        if not row:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Recurring incidents not created.")
        incident_created = _incident_row_to_read(dict(row))
        await _attach_reported_by_to_single(incident_created)
        return incident_created

    if incident_startdate is None or incident_enddate is None:
        if bool(cat["doesexpire"]) and cat["hourstoexpire"] is not None:
            if incident_startdate is None:
                incident_startdate = g_date_naive
            if incident_enddate is None:
                incident_enddate = to_utc_naive(g_date + dt.timedelta(hours=int(cat["hourstoexpire"])))

    # Single enddate for listings: category window wins when doesexpire (same as legacy expiry column).
    if bool(cat.get("doesexpire")) and cat.get("hourstoexpire") is not None:
        incident_enddate = to_utc_naive(g_date + dt.timedelta(hours=int(cat["hourstoexpire"])))

    # Default start to "now" (UTC, naive) when the client omits or sends null.
    if incident_startdate is None:
        incident_startdate = g_date_naive

    new_id = str(uuid.uuid4())
    insert_vals = {
        "id": new_id,
        "name": incident.name,
        "description": incident.description,
        "isemergency": incident.isemergency,
        "iscityreport": incident.iscityreport,
        "incident_category_id": incident.incident_category_id,
        "address": incident.address,
        "addresslat": incident.addresslat,
        "addresslong": incident.addresslong,
        "createdby": user_id,
        "datecreated": g_date_naive,
        "status": status_val,
        "startdate": incident_startdate,
        "enddate": incident_enddate,
        "cause": cause_val,
        "fulldisruption": fulldisruption_val,
        "decibels": incident.decibels,
        "dateupdated": g_date_naive,
        "updatedby": user_id,
        "upvotes": 0,
    }
    if idem:
        insert_vals["client_request_id"] = idem

    await database.execute(incidents_table.insert().values(**insert_vals))
    row = await database.fetch_one(incidents_table.select().where(incidents_table.c.id == new_id))
    if not row:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Incident not created.")
    incident_created = _incident_row_to_read(dict(row))
    await _attach_reported_by_to_single(incident_created)

    # Publish city alert to FCM topic when a city report is newly created/opened.
    try:
        if bool(incident_created.iscityreport) and str(status_val) == IncidentWorkflowStatus.open.value:
            category_name = str(cat.get("name") or "City Alerts")
            address_text = (incident_created.address or "").strip() or "Location not specified"
            ok = await send_fcm_v1_to_topic(
                "city-alerts",
                title="",
                body="",
                data={
                    "topic": "city-alerts",
                    "type": "city-alert",
                    "title": f"{category_name}: {incident_created.name}",
                    "body": f"New incident at {address_text}",
                    "deeplink": "klakonnect://incidents",
                    "incident_id": incident_created.id,
                    "category_name": category_name,
                    "address": address_text,
                },
                include_notification=False,
            )
            if not ok:
                logger.warning("FCM topic city-alerts publish failed (incident_id=%s)", incident_created.id)
    except Exception as e:
        logger.warning("FCM topic city-alerts publish error: %s", e)

    return incident_created


async def _fetch_incident_detail(incident_id: str) -> IncidentDetailRead:
    now_naive = to_utc_naive(utc_now())
    row = await database.fetch_one(
        incidents_table.select().where(sa.and_(incidents_table.c.id == incident_id, _visible_incidents(now_naive)))
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Incident not found or no longer active (expired).",
        )

    # Count views when the detail endpoint is hit.
    await database.execute(
        incidents_table.update()
        .where(sa.and_(incidents_table.c.id == incident_id, _visible_incidents(now_naive)))
        .values(views_count=incidents_table.c.views_count + 1)
    )

    row2 = await database.fetch_one(
        incidents_table.select().where(sa.and_(incidents_table.c.id == incident_id, _visible_incidents(now_naive)))
    )
    base = _incident_row_to_read(dict(row2 or row))
    atts = await database.fetch_all(
        incident_attachments_table.select()
        .where(incident_attachments_table.c.incident_id == incident_id)
        .order_by(incident_attachments_table.c.sort_order, incident_attachments_table.c.datecreated)
    )
    attachments = [_attachment_row_to_read(dict(a)) for a in atts]
    return IncidentDetailRead(**base.model_dump(), attachments=attachments)


async def _notify_if_terminal(prev_status: Optional[str], new_status: str, row: dict) -> None:
    if prev_status == new_status:
        return
    # Notify reporter on terminal outcomes (archived, resolved, rejected).
    if str(new_status) not in ("2", "3", "4"):
        return
    await notify_incident_status_change(
        reporter_user_id=row.get("createdby"),
        incident_name=row.get("name") or "Incident",
        incident_id=row["id"],
        new_status=str(new_status),
        incident_address=row.get("address"),
        incident_datecreated=row.get("datecreated"),
    )


@router.post("/archive", response_model=IncidentRead)
async def archive_incident(
    body: IncidentStatusPayload,
    user_id: str = Depends(get_current_user_id),
) -> IncidentRead:
    reason = (body.reason or "").strip()
    if not reason:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Archive reason is required.",
        )
    prev = await database.fetch_one(incidents_table.select().where(incidents_table.c.id == body.id))
    if not prev:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found.")
    prev_d = dict(prev)
    now = utc_now()
    now_naive = to_utc_naive(now)
    ub = body.updatedby or user_id
    await database.execute(
        incidents_table.update()
        .where(incidents_table.c.id == body.id)
        .values(
            status=IncidentWorkflowStatus.archived.value,
            archive_reason=reason,
            updatedby=ub,
            dateupdated=now_naive,
        )
    )
    # For recurring incidents, archive all future occurrences in the same series.
    series_id = prev_d.get("series_id")
    if series_id:
        await database.execute(
            incidents_table.update()
            .where(
                sa.and_(
                    incidents_table.c.series_id == series_id,
                    incidents_table.c.id != body.id,
                    incidents_table.c.startdate.is_not(None),
                    incidents_table.c.startdate > now_naive,
                    incidents_table.c.datedeleted.is_(None),
                )
            )
            .values(
                status=IncidentWorkflowStatus.archived.value,
                archive_reason=reason,
                updatedby=ub,
                dateupdated=now_naive,
            )
        )
    row = await database.fetch_one(incidents_table.select().where(incidents_table.c.id == body.id))
    assert row
    d = dict(row)
    await _notify_if_terminal(str(prev_d["status"]), IncidentWorkflowStatus.archived.value, d)
    incident = _incident_row_to_read(d)
    await _attach_reported_by_to_single(incident)
    return incident


@router.post("/restore", response_model=IncidentRead)
async def restore_incident(
    body: IncidentStatusPayload,
    user_id: str = Depends(get_current_user_id),
) -> IncidentRead:
    prev = await database.fetch_one(incidents_table.select().where(incidents_table.c.id == body.id))
    if not prev:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found.")
    now = utc_now()
    ub = body.updatedby or user_id
    # Restoring an archived incident returns it to its default "published" state:
    # city reports -> open/live, normal incidents -> pending/draft.
    restored_status = (
        IncidentWorkflowStatus.open.value if bool(prev.get("iscityreport")) else IncidentWorkflowStatus.pending.value
    )
    await database.execute(
        incidents_table.update()
        .where(incidents_table.c.id == body.id)
        .values(status=restored_status, updatedby=ub, dateupdated=to_utc_naive(now))
    )
    row = await database.fetch_one(incidents_table.select().where(incidents_table.c.id == body.id))
    assert row
    # Publish city alert to FCM topic when it transitions into open/published state.
    try:
        prev_status = str(prev.get("status") or "")
        if (
            prev_status != IncidentWorkflowStatus.open.value
            and restored_status == IncidentWorkflowStatus.open.value
            and bool(row.get("iscityreport"))
        ):
            cat = await _get_category_or_404(row["incident_category_id"])
            category_name = str(cat.get("name") or "City Alerts")
            address_text = (row.get("address") or "").strip() or "Location not specified"
            ok = await send_fcm_v1_to_topic(
                "city-alerts",
                title="",
                body="",
                data={
                    "topic": "city-alerts",
                    "type": "city-alert",
                    "title": f"{category_name}: {row.get('name') or 'City alert'}",
                    "body": f"New incident at {address_text}",
                    "deeplink": "klakonnect://incidents",
                    "incident_id": str(row["id"]),
                    "category_name": category_name,
                    "address": address_text,
                },
                include_notification=False,
            )
            if not ok:
                logger.warning("FCM topic city-alerts publish failed (incident_id=%s)", row["id"])
    except Exception as e:
        logger.warning("FCM topic city-alerts publish error: %s", e)
    incident = _incident_row_to_read(dict(row))
    await _attach_reported_by_to_single(incident)
    return incident


@router.post("/resolve", response_model=IncidentRead)
async def resolve_incident(
    body: IncidentStatusPayload,
    user_id: str = Depends(get_current_user_id),
) -> IncidentRead:
    prev = await database.fetch_one(incidents_table.select().where(incidents_table.c.id == body.id))
    if not prev:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found.")
    now = utc_now()
    ub = body.updatedby or user_id
    await database.execute(
        incidents_table.update()
        .where(incidents_table.c.id == body.id)
        .values(status="2", updatedby=ub, dateupdated=to_utc_naive(now))
    )
    row = await database.fetch_one(incidents_table.select().where(incidents_table.c.id == body.id))
    assert row
    d = dict(row)
    await _notify_if_terminal(str(prev["status"]), "2", d)
    incident = _incident_row_to_read(d)
    await _attach_reported_by_to_single(incident)
    return incident


@router.post("/reject", response_model=IncidentRead)
async def reject_incident(
    body: IncidentStatusPayload,
    user_id: str = Depends(get_current_user_id),
) -> IncidentRead:
    prev = await database.fetch_one(incidents_table.select().where(incidents_table.c.id == body.id))
    if not prev:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found.")
    now = utc_now()
    ub = body.updatedby or user_id
    await database.execute(
        incidents_table.update()
        .where(incidents_table.c.id == body.id)
        .values(status="3", updatedby=ub, dateupdated=to_utc_naive(now))
    )
    row = await database.fetch_one(incidents_table.select().where(incidents_table.c.id == body.id))
    assert row
    d = dict(row)
    await _notify_if_terminal(str(prev["status"]), "3", d)
    incident = _incident_row_to_read(d)
    await _attach_reported_by_to_single(incident)
    return incident


@router.post("/state", response_model=IncidentRead)
async def set_incident_state(
    body: IncidentSetStatusPayload,
    user_id: str = Depends(get_current_user_id),
) -> IncidentRead:
    prev = await database.fetch_one(incidents_table.select().where(incidents_table.c.id == body.id))
    if not prev:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found.")
    now = utc_now()
    ub = body.updatedby or user_id
    nv = body.status.value
    values = {"status": nv, "updatedby": ub, "dateupdated": to_utc_naive(now)}
    if body.status == IncidentWorkflowStatus.archived:
        reason = (body.reason or "").strip()
        if not reason:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Archive reason is required.",
            )
        values["archive_reason"] = reason
    await database.execute(
        incidents_table.update()
        .where(incidents_table.c.id == body.id)
        .values(**values)
    )
    row = await database.fetch_one(incidents_table.select().where(incidents_table.c.id == body.id))
    assert row
    d = dict(row)
    await _notify_if_terminal(str(prev["status"]), nv, d)
    # Publish city alert to FCM topic when city report transitions into open/published.
    try:
        prev_status = str(prev.get("status") or "")
        if nv == IncidentWorkflowStatus.open.value and prev_status != IncidentWorkflowStatus.open.value and bool(d.get("iscityreport")):
            cat = await _get_category_or_404(d["incident_category_id"])
            category_name = str(cat.get("name") or "City Alerts")
            address_text = (d.get("address") or "").strip() or "Location not specified"
            ok = await send_fcm_v1_to_topic(
                "city-alerts",
                title="",
                body="",
                data={
                    "topic": "city-alerts",
                    "type": "city-alert",
                    "title": f"{category_name}: {d.get('name') or 'City alert'}",
                    "body": f"New incident at {address_text}",
                    "deeplink": "klakonnect://incidents",
                    "incident_id": str(d["id"]),
                    "category_name": category_name,
                    "address": address_text,
                },
                include_notification=False,
            )
            if not ok:
                logger.warning("FCM topic city-alerts publish failed (incident_id=%s)", d["id"])
    except Exception as e:
        logger.warning("FCM topic city-alerts publish error: %s", e)
    incident = _incident_row_to_read(d)
    await _attach_reported_by_to_single(incident)
    return incident


@router.post("/{incident_id}/attachments", response_model=IncidentAttachmentRead, status_code=status.HTTP_201_CREATED)
async def add_incident_attachment(
    incident_id: str,
    payload: IncidentAttachmentCreate,
    user_id: str = Depends(get_current_user_id),
) -> IncidentAttachmentRead:
    row = await database.fetch_one(
        incidents_table.select().where(sa.and_(incidents_table.c.id == incident_id, _not_deleted()))
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found.")
    aid = str(uuid.uuid4())
    now = utc_now()
    await database.execute(
        incident_attachments_table.insert().values(
            id=aid,
            incident_id=incident_id,
            url=payload.url,
            mime_type=payload.mime_type,
            attachment_type=payload.attachment_type.value,
            sort_order=payload.sort_order,
            datecreated=to_utc_naive(now),
            createdby=user_id,
        )
    )
    r = await database.fetch_one(incident_attachments_table.select().where(incident_attachments_table.c.id == aid))
    if not r:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Attachment not created.")
    return _attachment_row_to_read(dict(r))


@router.get("/{incident_id}/attachments", response_model=List[IncidentAttachmentRead])
async def list_incident_attachments(
    incident_id: str,
    viewer: Optional[str] = Depends(get_current_user_id_optional),
) -> List[IncidentAttachmentRead]:
    _require_incident_read_auth(viewer)
    now_naive = to_utc_naive(utc_now())
    exists = await database.fetch_one(
        incidents_table.select().where(sa.and_(incidents_table.c.id == incident_id, _visible_incidents(now_naive)))
    )
    if not exists:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found.")
    rows = await database.fetch_all(
        incident_attachments_table.select()
        .where(incident_attachments_table.c.incident_id == incident_id)
        .order_by(incident_attachments_table.c.sort_order, incident_attachments_table.c.datecreated)
    )
    return [_attachment_row_to_read(dict(r)) for r in rows]


@router.delete("/{incident_id}/attachments/{attachment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_incident_attachment(
    incident_id: str,
    attachment_id: str,
    _user_id: str = Depends(get_current_user_id),
) -> None:
    row = await database.fetch_one(
        incident_attachments_table.select().where(
            sa.and_(
                incident_attachments_table.c.id == attachment_id,
                incident_attachments_table.c.incident_id == incident_id,
            )
        )
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attachment not found.")
    await database.execute(
        incident_attachments_table.delete().where(incident_attachments_table.c.id == attachment_id)
    )


@router.post("/{incident_id}/assign", response_model=IncidentAssignResponse)
async def assign_incident_to_role(
    incident_id: str,
    body: IncidentAssignRequest,
    user_id: str = Depends(get_current_user_id),
) -> IncidentAssignResponse:
    row = await database.fetch_one(
        incidents_table.select().where(sa.and_(incidents_table.c.id == incident_id, _not_deleted()))
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found.")
    await _get_role_or_404(body.role_id)
    assignees = await _user_ids_for_role(body.role_id)
    if not assignees:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No users found for this role.",
        )
    now = utc_now()
    await database.execute(
        incidents_table.update()
        .where(incidents_table.c.id == incident_id)
        .values(
            assigned_role_id=body.role_id,
            dateupdated=to_utc_naive(now),
            updatedby=user_id,
        )
    )
    updated = await database.fetch_one(incidents_table.select().where(incidents_table.c.id == incident_id))
    if not updated:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Incident update failed.")
    d = dict(updated)
    cat = await _get_category_or_404(d["incident_category_id"])
    category_name = str(cat.get("name") or "Unknown category")
    await notify_incident_assigned_to_users(
        user_ids=assignees,
        category_name=category_name,
        address=d.get("address"),
        incident_id=incident_id,
        incident_name=str(d.get("name") or "Incident"),
    )
    incident = _incident_row_to_read(d)
    await _attach_reported_by_to_single(incident)
    return IncidentAssignResponse(incident=incident, notified_users=len(assignees))


@router.post("/{incident_id}/reaction", response_model=IncidentRead)
async def set_incident_reaction(
    incident_id: str,
    payload: IncidentReactionSetPayload,
    user_id: str = Depends(get_current_user_id),
) -> IncidentRead:
    """
    Like or dislike an incident (or city alert).
    One active reaction per user per incident; changing reaction updates counters.
    """
    row = await database.fetch_one(
        incidents_table.select().where(sa.and_(incidents_table.c.id == incident_id, _not_deleted()))
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found.")

    desired = str(payload.reaction.value)
    now = utc_now()

    existing = await database.fetch_one(
        incident_reactions_table.select().where(
            sa.and_(
                incident_reactions_table.c.incident_id == incident_id,
                incident_reactions_table.c.user_id == user_id,
                incident_reactions_table.c.datedeleted.is_(None),
            )
        )
    )

    prev = str(existing["reaction"]) if existing else None
    if prev == desired:
        incident = _incident_row_to_read(dict(row))
        await _attach_reported_by_to_single(incident)
        return incident

    delta_like = 0
    delta_dislike = 0
    if prev == IncidentReactionKind.like.value:
        delta_like -= 1
    elif prev == IncidentReactionKind.dislike.value:
        delta_dislike -= 1

    if desired == IncidentReactionKind.like.value:
        delta_like += 1
    elif desired == IncidentReactionKind.dislike.value:
        delta_dislike += 1

    if existing:
        await database.execute(
            incident_reactions_table.update()
            .where(incident_reactions_table.c.id == existing["id"])
            .values(
                reaction=desired,
                dateupdated=to_utc_naive(now),
                updatedby=user_id,
            )
        )
    else:
        rid = str(uuid.uuid4())
        await database.execute(
            incident_reactions_table.insert().values(
                id=rid,
                incident_id=incident_id,
                user_id=user_id,
                reaction=desired,
                datecreated=to_utc_naive(now),
                createdby=user_id,
            )
        )

    await database.execute(
        incidents_table.update()
        .where(incidents_table.c.id == incident_id)
        .values(
            likes_count=incidents_table.c.likes_count + delta_like,
            dislikes_count=incidents_table.c.dislikes_count + delta_dislike,
            dateupdated=to_utc_naive(now),
            updatedby=user_id,
        )
    )

    updated = await database.fetch_one(incidents_table.select().where(incidents_table.c.id == incident_id))
    if not updated:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to update reaction.")

    incident = _incident_row_to_read(dict(updated))
    await _attach_reported_by_to_single(incident)
    return incident


@router.get("/{incident_id}", response_model=IncidentDetailRead)
async def get_incident(
    incident_id: str,
    viewer: Optional[str] = Depends(get_current_user_id_optional),
) -> IncidentDetailRead:
    _require_incident_read_auth(viewer)
    detail = await _fetch_incident_detail(incident_id)
    await _attach_reported_by_to_single(detail)
    return detail


@router.patch("/{incident_id}", response_model=IncidentRead)
async def update_incident(
    incident_id: str,
    payload: IncidentUpdate,
    user_id: str = Depends(get_current_user_id),
) -> IncidentRead:
    row = await database.fetch_one(
        incidents_table.select().where(sa.and_(incidents_table.c.id == incident_id, _not_deleted()))
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found.")
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        incident = _incident_row_to_read(dict(row))
        await _attach_reported_by_to_single(incident)
        return incident
    if "incident_category_id" in updates and updates["incident_category_id"]:
        ncat = await _get_category_or_404(updates["incident_category_id"])
        if "enddate" not in updates:
            if bool(ncat.get("doesexpire")) and ncat.get("hourstoexpire") is not None:
                dc_a = to_utc_aware(row["datecreated"])
                updates["enddate"] = to_utc_naive(
                    dc_a + dt.timedelta(hours=int(ncat["hourstoexpire"]))
                )
            else:
                updates["enddate"] = None
    if "assigned_role_id" in updates and updates["assigned_role_id"]:
        await _get_role_or_404(str(updates["assigned_role_id"]))
    now = utc_now()
    updates["dateupdated"] = to_utc_naive(now)
    updates["updatedby"] = updates.get("updatedby") or user_id
    allowed = set(incidents_table.c.keys())
    filtered = {k: v for k, v in updates.items() if k in allowed}
    await database.execute(incidents_table.update().where(incidents_table.c.id == incident_id).values(**filtered))
    updated = await database.fetch_one(incidents_table.select().where(incidents_table.c.id == incident_id))
    incident = _incident_row_to_read(dict(updated))
    await _attach_reported_by_to_single(incident)
    return incident


@router.delete("/{incident_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_incident(
    incident_id: str,
    hard: bool = Query(False, description="Permanently delete row (admin/maintenance). Default is soft-delete."),
    _user_id: str = Depends(get_current_user_id),
) -> None:
    row = await database.fetch_one(incidents_table.select().where(incidents_table.c.id == incident_id))
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found.")
    row_d = dict(row)
    series_id = row_d.get("series_id")
    now_naive = to_utc_naive(utc_now())
    if hard:
        if series_id:
            await database.execute(
                incidents_table.delete().where(
                    sa.and_(
                        incidents_table.c.series_id == series_id,
                        incidents_table.c.startdate.is_not(None),
                        incidents_table.c.startdate > now_naive,
                    )
                )
            )
        await database.execute(incident_attachments_table.delete().where(incident_attachments_table.c.incident_id == incident_id))
        await database.execute(incidents_table.delete().where(incidents_table.c.id == incident_id))
        return
    now = utc_now()
    if series_id:
        await database.execute(
            incidents_table.update()
            .where(
                sa.and_(
                    incidents_table.c.series_id == series_id,
                    incidents_table.c.startdate.is_not(None),
                    incidents_table.c.startdate > now_naive,
                    incidents_table.c.datedeleted.is_(None),
                )
            )
            .values(
                datedeleted=to_utc_naive(now),
                dateupdated=to_utc_naive(now),
                updatedby=_user_id,
                status=IncidentWorkflowStatus.archived.value,
            )
        )
    await database.execute(
        incidents_table.update()
        .where(incidents_table.c.id == incident_id)
        .values(datedeleted=to_utc_naive(now), dateupdated=to_utc_naive(now), updatedby=_user_id)
    )
