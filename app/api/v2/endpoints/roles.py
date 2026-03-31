import json
from typing import List

import sqlalchemy as sa
from fastapi import APIRouter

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
    "incidents:upvote",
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


@router.get("/permissions", response_model=list[str])
async def list_permissions() -> list[str]:
    """Return the full list of permissions available in the system."""
    return PERMISSIONS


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

