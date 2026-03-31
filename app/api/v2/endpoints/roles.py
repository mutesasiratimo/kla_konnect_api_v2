from typing import Dict, List

from fastapi import APIRouter

from app.models.user import RoleRead


router = APIRouter(prefix="/roles", tags=["roles"])


# Hard-coded permission catalogue for the platform.
PERMISSIONS: List[str] = [
    "users:read",
    "users:write",
    "users:manage_roles",
    "roles:read",
    "roles:write",
    "vehicles:read",
    "vehicles:write",
    "trips:read",
    "trips:write",
    "wallet:read",
    "wallet:write",
]


# Hard-coded role definitions. Role IDs are string identifiers stored on users.
ROLE_DEFINITIONS: Dict[str, Dict[str, object]] = {
    "superadmin": {
        "id": "superadmin",
        "name": "Super Administrator",
        "description": "Full system access, including configuration and role management.",
        "permissions": PERMISSIONS,
    },
    "admin": {
        "id": "admin",
        "name": "Administrator",
        "description": "Manage users, vehicles, trips and wallets.",
        "permissions": [
            "users:read",
            "users:write",
            "users:manage_roles",
            "roles:read",
            "vehicles:read",
            "vehicles:write",
            "trips:read",
            "trips:write",
            "wallet:read",
            "wallet:write",
        ],
    },
    "clerk": {
        "id": "clerk",
        "name": "Clerk",
        "description": "Operational staff handling registrations and updates.",
        "permissions": [
            "users:read",
            "vehicles:read",
            "vehicles:write",
            "trips:read",
            "trips:write",
        ],
    },
    "operator": {
        "id": "operator",
        "name": "Operator",
        "description": "Transport operator with access to their own fleet and trips.",
        "permissions": [
            "vehicles:read",
            "trips:read",
        ],
    },
}


@router.get("", response_model=list[RoleRead])
async def list_roles() -> list[RoleRead]:
    """Return the known roles with their metadata (from hard-coded catalogue)."""
    return [
        RoleRead(
            id=v["id"],
            name=v["name"],
            description=v.get("description"),
            is_system=True,
        )
        for v in ROLE_DEFINITIONS.values()
    ]


@router.get("/permissions", response_model=list[str])
async def list_permissions() -> list[str]:
    """Return the full list of permissions available in the system."""
    return PERMISSIONS


@router.get("/{role_id}/permissions", response_model=list[str])
async def get_role_permissions(role_id: str) -> list[str]:
    """Return the permissions attached to a single role."""
    role = ROLE_DEFINITIONS.get(role_id)
    if not role:
        return []
    return list(role["permissions"])

