import datetime as dt
import json
import uuid
from typing import List, Optional

import sqlalchemy as sa
from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.db.database import database
from app.models.user import RoleRead, roles_table


router = APIRouter(prefix="/roles", tags=["roles"])


# Hard-coded permission catalogue for the platform.
PERMISSIONS: List[str] = [
    # Superadmin
    "all",
    # System / roles
    "welcome:read",
    "roles:read",
    "roles:write",

    # Users / auth
    "users:read",
    "users:write",
    "users:manage_roles",
    "users:register",
    "users:login",
    "users:verify_registration",
    "users:reset_password",

    # Locations
    "locations:create",
    "locations:read",
    "locations:update",
    "locations:delete",
    "locations:search",

    # Revenue
    "revenue_categories:create",
    "revenue_categories:read",
    "revenue_categories:update",
    "revenue_categories:delete",
    "revenue_subcategories:create",
    "revenue_subcategories:read",
    "revenue_subcategories:update",
    "revenue_subcategories:delete",
    "revenue_streams:create",
    "revenue_streams:read",
    "revenue_streams:update",
    "revenue_streams:delete",
    "revenue_streams:onboard",
    "revenue_subscriptions:create",
    "revenue_subscriptions:read",
    "revenue_stream_operators:create",
    "revenue_stream_operators:read",

    # Stages
    "stages:create",
    "stages:read",
    "stages:update",
    "stages:delete",
    "stages:search",

    # Commute / trips
    "trips:read",
    "trips:write",
    "trips:create",
    "trips:update",
    "trips:delete",
    "trips:workflow",
    "trip_seats:read",
    "trip_seats:update",
    "trip_seats:delete",

    # Commute travel (cards / beneficiaries / prepaid)
    "commute_travel_cards:create",
    "commute_travel_cards:read",
    "commute_travel_cards:update",
    "commute_travel_cards:delete",
    "commute_beneficiaries:create",
    "commute_beneficiaries:read",
    "commute_beneficiaries:update",
    "commute_beneficiaries:delete",
    "commute_prepaid:credit",

    # Wallets / transactions
    "wallet:read",
    "wallet:write",
    "wallet:create",
    "wallet:update",
    "wallet:delete",
    "wallet:topup",
    "wallet:deduct",
    "wallet:adjust",
    "transactions:create",
    "transactions:read",
    "transactions:update",
    "transactions:delete",

    # Route charts
    "route_charts:create",
    "route_charts:read",
    "route_charts:update",
    "route_charts:delete",
    "route_chart_assignments:create",
    "route_chart_assignments:read",
    "route_chart_assignments:update",
    "route_chart_assignments:delete",

    # Payment integrations
    "payment_integrations:collect",
    "payment_integrations:send",
    "payment_integrations:transactions_read",
    "payment_integrations:webhook",
    "payment_integrations:validate_phone",

    # Incidents
    "incident_categories:create",
    "incident_categories:read",
    "incident_categories:update",
    "incident_categories:delete",
    "incidents:create",
    "incidents:read",
    "incidents:update",
    "incidents:delete",
    "incidents:status_update",
    "incidents:assign",
    "incidents:upvote",

    # Analytics & reporting (dashboards, CSV exports)
    "analytics:read",
    "analytics:export",
    "incident_attachments:create",
    "incident_attachments:read",
    "incident_attachments:delete",

    # News
    "news_categories:create",
    "news_categories:read",
    "news_categories:update",
    "news_categories:delete",
    "news_articles:create",
    "news_articles:read",
    "news_articles:update",
    "news_articles:delete",

    # Notifications / uploads
    "notifications:email",
    "notifications:sms",
    "notifications:fcm",
    "uploads:create",
    "uploads:read",
    "uploads:delete",
]


class RoleWithPermissionsRead(RoleRead):
    permissions: List[str] = Field(default_factory=list)


class RoleCreateRequest(BaseModel):
    id: Optional[str] = None
    name: str
    description: Optional[str] = None
    permissions: List[str] = Field(default_factory=list)
    is_system: bool = False
    createdby: Optional[str] = None


class RoleUpdateRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    permissions: Optional[List[str]] = None
    updatedby: Optional[str] = None


class RolePermissionsUpdateRequest(BaseModel):
    permissions: List[str] = Field(default_factory=list)
    updatedby: Optional[str] = None


def _normalize_permissions(perms: List[str]) -> List[str]:
    # "all" supersedes specific permissions.
    cleaned = [str(p).strip() for p in perms if str(p).strip()]
    if any(p == "all" for p in cleaned):
        return ["all"]
    allowed = set(PERMISSIONS)
    invalid = [p for p in cleaned if p not in allowed]
    if invalid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown permissions: {', '.join(invalid)}",
        )
    # Preserve order and de-duplicate.
    out: List[str] = []
    seen: set[str] = set()
    for p in cleaned:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def _role_row_to_read(row: dict) -> RoleWithPermissionsRead:
    d = dict(row)
    perms = d.get("permissions")
    if isinstance(perms, str):
        try:
            parsed = json.loads(perms)
            perms = parsed if isinstance(parsed, list) else []
        except Exception:
            perms = []
    return RoleWithPermissionsRead(
        id=d["id"],
        name=d["name"],
        description=d.get("description"),
        is_system=bool(d.get("is_system")),
        permissions=list(perms or []),
    )


@router.get("", response_model=list[RoleRead])
async def list_roles() -> list[RoleRead]:
    """Return roles from DB."""
    rows = await database.fetch_all(
        roles_table.select().where(roles_table.c.datedeleted.is_(None)).order_by(sa.asc(roles_table.c.name))
    )
    items: list[RoleRead] = []
    for r in rows:
        d = dict(r)
        items.append(
            RoleRead(
                id=d["id"],
                name=d["name"],
                description=d.get("description"),
                is_system=bool(d.get("is_system")),
            )
        )
    return items


@router.get("/with-permissions", response_model=list[RoleWithPermissionsRead])
async def list_roles_with_permissions() -> list[RoleWithPermissionsRead]:
    rows = await database.fetch_all(
        roles_table.select().where(roles_table.c.datedeleted.is_(None)).order_by(sa.asc(roles_table.c.name))
    )
    return [_role_row_to_read(dict(r)) for r in rows]


@router.get("/permissions", response_model=list[str])
async def list_permissions() -> list[str]:
    """Return the full list of permissions available in the system."""
    return PERMISSIONS


@router.get("/{role_id}", response_model=RoleWithPermissionsRead)
async def get_role(role_id: str) -> RoleWithPermissionsRead:
    row = await database.fetch_one(
        roles_table.select().where(sa.and_(roles_table.c.id == role_id, roles_table.c.datedeleted.is_(None)))
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Role not found.")
    return _role_row_to_read(dict(row))


@router.post("", response_model=RoleWithPermissionsRead, status_code=status.HTTP_201_CREATED)
async def create_role(payload: RoleCreateRequest) -> RoleWithPermissionsRead:
    perms = _normalize_permissions(payload.permissions)
    role_id = payload.id or str(uuid.uuid4())
    now = dt.datetime.utcnow()
    existing = await database.fetch_one(roles_table.select().where(roles_table.c.id == role_id))
    if existing:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Role id already exists.")
    by_name = await database.fetch_one(
        roles_table.select().where(sa.and_(roles_table.c.name == payload.name, roles_table.c.datedeleted.is_(None)))
    )
    if by_name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Role name already exists.")
    await database.execute(
        roles_table.insert().values(
            id=role_id,
            name=payload.name,
            description=payload.description,
            permissions=perms,
            is_system=payload.is_system,
            datecreated=now,
            createdby=payload.createdby,
            dateupdated=now,
            updatedby=payload.createdby,
        )
    )
    row = await database.fetch_one(roles_table.select().where(roles_table.c.id == role_id))
    return _role_row_to_read(dict(row))


@router.patch("/{role_id}", response_model=RoleWithPermissionsRead)
async def update_role(role_id: str, payload: RoleUpdateRequest) -> RoleWithPermissionsRead:
    row = await database.fetch_one(
        roles_table.select().where(sa.and_(roles_table.c.id == role_id, roles_table.c.datedeleted.is_(None)))
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Role not found.")
    updates = payload.model_dump(exclude_unset=True)
    if "permissions" in updates and updates["permissions"] is not None:
        updates["permissions"] = _normalize_permissions(updates["permissions"])
    if not updates:
        return _role_row_to_read(dict(row))
    updates["dateupdated"] = dt.datetime.utcnow()
    await database.execute(roles_table.update().where(roles_table.c.id == role_id).values(**updates))
    updated = await database.fetch_one(roles_table.select().where(roles_table.c.id == role_id))
    return _role_row_to_read(dict(updated))


@router.put("/{role_id}/permissions", response_model=RoleWithPermissionsRead)
async def set_role_permissions(role_id: str, payload: RolePermissionsUpdateRequest) -> RoleWithPermissionsRead:
    row = await database.fetch_one(
        roles_table.select().where(sa.and_(roles_table.c.id == role_id, roles_table.c.datedeleted.is_(None)))
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Role not found.")
    perms = _normalize_permissions(payload.permissions)
    now = dt.datetime.utcnow()
    await database.execute(
        roles_table.update()
        .where(roles_table.c.id == role_id)
        .values(permissions=perms, dateupdated=now, updatedby=payload.updatedby)
    )
    updated = await database.fetch_one(roles_table.select().where(roles_table.c.id == role_id))
    return _role_row_to_read(dict(updated))


@router.get("/{role_id}/permissions", response_model=list[str])
async def get_role_permissions(role_id: str) -> list[str]:
    """Return permissions from DB role record."""
    row = await database.fetch_one(
        roles_table.select().where(sa.and_(roles_table.c.id == role_id, roles_table.c.datedeleted.is_(None)))
    )
    if not row:
        return []
    d = dict(row)
    perms = d.get("permissions")
    if isinstance(perms, str):
        try:
            decoded = json.loads(perms)
            if isinstance(decoded, list):
                return [str(p) for p in decoded]
        except Exception:
            return []
    return list(perms or [])


@router.delete("/{role_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_role(
    role_id: str,
    hard: bool = Query(False),
    force_system: bool = Query(False, description="Required to delete protected system roles"),
) -> None:
    row = await database.fetch_one(
        roles_table.select().where(sa.and_(roles_table.c.id == role_id, roles_table.c.datedeleted.is_(None)))
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Role not found.")
    d = dict(row)
    is_protected = d["id"] in {"citizen", "superadmin"}
    if is_protected and not (hard and force_system):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Protected system role. Use hard=true and force_system=true to delete.",
        )
    if hard:
        await database.execute(roles_table.delete().where(roles_table.c.id == role_id))
        return
    now = dt.datetime.utcnow()
    await database.execute(
        roles_table.update()
        .where(roles_table.c.id == role_id)
        .values(datedeleted=now, dateupdated=now)
    )

