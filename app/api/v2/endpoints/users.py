import datetime as dt
import hashlib
import random
import string
import uuid
from pathlib import Path
from typing import List

import sqlalchemy as sa
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.security import OAuth2PasswordRequestForm

from app.auth.deps import get_current_user_id
from app.auth.security import (
    create_access_token,
    create_refresh_token,
    get_password_hash,
    verify_password,
    decode_token,
)
from app.core.datetime_utils import is_before_utc_now, to_utc_aware, to_utc_naive, utc_now
from app.db.database import database, metadata, engine
from app.models.user import (
    roles_table,
    user_roles_table,
    ForgotPasswordRequest,
    LoginRoleInfo,
    LoginResponse,
    RegistrationVerifyRequest,
    ResetPasswordRequest,
    Token,
    TokenRefreshRequest,
    UserCreate,
    UserDeactivatePayload,
    UserLogin,
    UserRead,
    UserRoleAssignRequest,
    UserUpdate,
    users_table,
)
from app.models.incident import incidents_table
from app.models.pagination import PaginatedResponse, build_paginated_response
from app.services.email import (
    send_password_reset_email,
    send_verification_email,
    send_welcome_email,
)
from app.services.sms import send_sms


metadata.create_all(bind=engine)

router = APIRouter(prefix="/users", tags=["users"])

_PROFILE_UPLOAD_ROOT = Path(__file__).resolve().parents[4] / "static" / "uploads" / "image"
_PROFILE_MAX_BYTES = 5 * 1024 * 1024
_PROFILE_ALLOWED_CONTENT_TYPES = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/heic": ".heic",
}


def _generate_tfa_code(length: int = 6) -> str:
    return "".join(random.choices(string.digits, k=length))


def _hash_code(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def _user_row_to_read(row: dict) -> UserRead:
    allowed = set(UserRead.model_fields)
    return UserRead(**{k: row[k] for k in row.keys() if k in allowed})


async def _resolve_role_with_permissions(role_id: str) -> tuple[dict, list[str]]:
    row = await database.fetch_one(
        roles_table.select().where(sa.and_(roles_table.c.id == role_id, roles_table.c.datedeleted.is_(None)))
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown role_id.")
    d = dict(row)
    perms = d.get("permissions") or []
    return d, list(perms)


async def _get_user_role(user_id: str) -> tuple[LoginRoleInfo | None, list[str]]:
    link = await database.fetch_one(
        user_roles_table.select().where(
            sa.and_(user_roles_table.c.user_id == user_id, user_roles_table.c.datedeleted.is_(None))
        )
    )
    if not link:
        user_row = await database.fetch_one(users_table.select().where(users_table.c.id == user_id))
        if not user_row or not user_row["role_id"]:
            return None, []
        link = {"role_id": user_row["role_id"]}
    role_row = await database.fetch_one(
        roles_table.select().where(sa.and_(roles_table.c.id == link["role_id"], roles_table.c.datedeleted.is_(None)))
    )
    if not role_row:
        return None, []
    role = dict(role_row)
    perms = list(role.get("permissions") or [])
    role_info = LoginRoleInfo(
        id=role["id"],
        name=role["name"],
        description=role.get("description"),
        permissions=perms,
    )
    return role_info, perms


@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)
async def register_user(payload: UserCreate) -> UserRead:
    query = users_table.select().where(users_table.c.email == payload.email)
    existing = await database.fetch_one(query)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User with this email already exists.",
        )

    now = utc_now()
    user_id = str(uuid.uuid4())
    tfa_code = _generate_tfa_code()
    tfa_hash = _hash_code(tfa_code)
    expires_at = now + dt.timedelta(minutes=10)

    effective_role_id = payload.role_id or "citizen"
    await _resolve_role_with_permissions(effective_role_id)

    # Pass naive UTC datetimes to avoid asyncpg naive/aware mix (PostgreSQL TIMESTAMP without TZ)
    insert = users_table.insert().values(
        id=user_id,
        email=payload.email,
        phone=payload.phone,
        full_name=payload.full_name,
        firstname=payload.firstname,
        lastothernames=payload.lastothernames,
        id_type=payload.id_type,
        id_number=payload.id_number,
        role_id=effective_role_id,
        hashed_password=get_password_hash(payload.password),
        is_active=False,
        is_verified=False,
        photo=payload.photo,
        id_attachment=payload.id_attachment,
        permit_attachment=payload.permit_attachment,
        has_permit=payload.has_permit,
        permit_expiry_date=to_utc_naive(to_utc_aware(payload.permit_expiry_date)),
        permit_no=payload.permit_no,
        district=payload.district,
        county=payload.county,
        subcounty=payload.subcounty,
        parish=payload.parish,
        village=payload.village,
        tfa_code_hash=tfa_hash,
        tfa_expires_at=to_utc_naive(expires_at),
        datecreated=to_utc_naive(now),
        createdby=payload.email,
        dateupdated=to_utc_naive(now),
        updatedby=payload.email,
    )
    await database.execute(insert)
    await database.execute(
        user_roles_table.insert().values(
            id=str(uuid.uuid4()),
            user_id=user_id,
            role_id=effective_role_id,
            datecreated=to_utc_naive(now),
            createdby=payload.email,
            dateupdated=to_utc_naive(now),
            updatedby=payload.email,
        )
    )

    # Send TFA via email and SMS
    await send_verification_email(payload.email, tfa_code)
    if payload.phone:
        await send_sms(payload.phone, f"Your Kla Konnect verification code is {tfa_code}")

    created = await database.fetch_one(
        users_table.select().where(users_table.c.id == user_id)
    )
    return _user_row_to_read(dict(created))


@router.post("/verify-registration", response_model=LoginResponse)
async def verify_registration(payload: RegistrationVerifyRequest) -> LoginResponse:
    query = users_table.select().where(users_table.c.email == payload.email)
    user = await database.fetch_one(query)
    if not user:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid code.")

    if not user["tfa_code_hash"] or not user["tfa_expires_at"]:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No active verification code.")

    if is_before_utc_now(user["tfa_expires_at"]):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Verification code has expired.")

    if _hash_code(payload.code) != user["tfa_code_hash"]:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid verification code.")

    update = (
        users_table.update()
        .where(users_table.c.id == user["id"])
        .values(
            is_active=True,
            is_verified=True,
            tfa_code_hash=None,
            tfa_expires_at=None,
            dateupdated=to_utc_naive(utc_now()),
            updatedby=payload.email,
        )
    )
    await database.execute(update)

    await send_welcome_email(user["email"], full_name=dict(user).get("full_name"))

    access = create_access_token(user["id"])
    refresh = create_refresh_token(user["id"])
    user_read = _user_row_to_read(dict(user))

    role_info, _permissions = await _get_user_role(user["id"])

    return LoginResponse(
        access_token=access,
        refresh_token=refresh,
        user=user_read,
        role=role_info,
    )


@router.post("/login", response_model=LoginResponse)
async def login(payload: UserLogin) -> LoginResponse:
    query = users_table.select().where(
        sa.and_(
            users_table.c.email == payload.username,
            users_table.c.datedeleted.is_(None),
        )
    )
    user = await database.fetch_one(query)
    if not user or not verify_password(payload.password, user["hashed_password"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password.",
        )

    if not user["is_verified"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not verified.",
        )

    now = to_utc_naive(utc_now())
    await database.execute(
        users_table.update()
        .where(users_table.c.id == user["id"])
        .values(last_auth_at=now, dateupdated=now, updatedby=user["email"])
    )
    refreshed_user = await database.fetch_one(users_table.select().where(users_table.c.id == user["id"]))
    if refreshed_user:
        user = refreshed_user

    access = create_access_token(user["id"])
    refresh = create_refresh_token(user["id"])
    user_read = _user_row_to_read(dict(user))

    role_info, _permissions = await _get_user_role(user["id"])

    return LoginResponse(
        access_token=access,
        refresh_token=refresh,
        user=user_read,
        role=role_info,
    )


@router.post("/login/form", response_model=LoginResponse)
async def login_form(form_data: OAuth2PasswordRequestForm = Depends()) -> LoginResponse:
    return await login(UserLogin(username=form_data.username, password=form_data.password))


@router.post("/refresh", response_model=Token)
async def refresh_token(payload: TokenRefreshRequest) -> Token:
    data = decode_token(payload.refresh_token)
    if not data or data.get("type") != "refresh":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token.",
        )

    user_id = data.get("sub")
    query = users_table.select().where(users_table.c.id == user_id)
    user = await database.fetch_one(query)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found.")

    now = to_utc_naive(utc_now())
    await database.execute(
        users_table.update()
        .where(users_table.c.id == user_id)
        .values(last_auth_at=now, dateupdated=now, updatedby=user["email"])
    )

    access = create_access_token(user_id)
    # Optionally rotate refresh token
    refresh = create_refresh_token(user_id)
    return Token(access_token=access, refresh_token=refresh)


@router.post("/forgot-password")
async def forgot_password(payload: ForgotPasswordRequest) -> dict:
    query = users_table.select().where(users_table.c.email == payload.email)
    user = await database.fetch_one(query)
    if not user:
        # Do not reveal that the email does not exist
        return {"detail": "If an account exists for this email, a code has been sent."}

    now = utc_now()
    code = _generate_tfa_code()
    code_hash = _hash_code(code)
    expires_at = now + dt.timedelta(minutes=10)

    update = (
        users_table.update()
        .where(users_table.c.id == user["id"])
        .values(
            reset_code_hash=code_hash,
            reset_expires_at=to_utc_naive(expires_at),
            dateupdated=to_utc_naive(now),
            updatedby=user["email"],
        )
    )
    await database.execute(update)

    await send_password_reset_email(user["email"], code)
    if user["phone"]:
        await send_sms(user["phone"], f"Your Kla Konnect password reset code is {code}")

    return {"detail": "If an account exists for this email, a code has been sent."}


@router.post("/reset-password")
async def reset_password(payload: ResetPasswordRequest) -> dict:
    query = users_table.select().where(users_table.c.email == payload.email)
    user = await database.fetch_one(query)
    if not user:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid code.")

    if not user["reset_code_hash"] or not user["reset_expires_at"]:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No active reset code.")

    # asyncpg/Postgres may yield naive or aware; utc_now() is aware — never compare raw DB value to utc_now().
    if to_utc_aware(user["reset_expires_at"]) < utc_now():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Reset code has expired.")

    if _hash_code(payload.code) != user["reset_code_hash"]:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid reset code.")

    update = (
        users_table.update()
        .where(users_table.c.id == user["id"])
        .values(
            hashed_password=get_password_hash(payload.new_password),
            reset_code_hash=None,
            reset_expires_at=None,
            dateupdated=to_utc_naive(utc_now()),
            updatedby=payload.email,
        )
    )
    await database.execute(update)

    return {"detail": "Password has been reset."}


@router.get("", response_model=List[UserRead])
async def list_users() -> List[UserRead]:
    """Return all non-deleted users."""
    rows = await database.fetch_all(
        users_table.select().where(users_table.c.datedeleted.is_(None))
    )
    return [_user_row_to_read(dict(row)) for row in rows]


@router.get("/paginated", response_model=PaginatedResponse[UserRead])
async def list_users_paginated(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
) -> PaginatedResponse[UserRead]:
    base = users_table.select().where(users_table.c.datedeleted.is_(None))
    total_row = await database.fetch_one(
        sa.select(sa.func.count()).select_from(users_table).where(users_table.c.datedeleted.is_(None))
    )
    total = int(total_row[0]) if total_row and total_row[0] is not None else 0
    offset = (page - 1) * size
    rows = await database.fetch_all(base.order_by(users_table.c.datecreated.desc()).limit(size).offset(offset))
    items = [_user_row_to_read(dict(row)) for row in rows]
    return build_paginated_response(items=items, total=total, page=page, size=size)


@router.get("/search", response_model=List[UserRead])
async def search_users_live(
    id_no: str | None = None,
    id_type: str | None = None,
    limit: int = 20,
) -> List[UserRead]:
    """
    Live search: partial match on ID number, optional filter by ID type.
    Example: GET /api/v2/users/search?id_type=NIN&id_no=CM93
    Returns a list of matching users (empty if none). Use for type-ahead / autocomplete.
    """
    conditions = [users_table.c.datedeleted.is_(None)]
    if id_no and str(id_no).strip():
        term = id_no.strip()
        conditions.append(users_table.c.id_number.ilike(f"%{term}%"))
    if id_type is not None and str(id_type).strip():
        conditions.append(users_table.c.id_type == id_type.strip())
    limit = min(max(1, limit), 50)
    query = (
        users_table.select()
        .where(sa.and_(*conditions))
        .limit(limit)
    )
    rows = await database.fetch_all(query)
    return [_user_row_to_read(dict(row)) for row in rows]


@router.post("/deactivate/{user_id}", response_model=dict)
async def deactivate_user_and_incidents(
    user_id: str,
    body: UserDeactivatePayload,
) -> dict:
    """
    Deactivate (archive) a user account and soft-deactivate incidents reported by that user.

    Returns 400 (not 404) when the user does not exist.
    """
    reason = body.reason.strip()
    if not reason:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Archive reason is required.",
        )
    user = await database.fetch_one(
        users_table.select().where(
            sa.and_(users_table.c.id == user_id, users_table.c.datedeleted.is_(None))
        )
    )
    if not user:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="User not found.")

    now = to_utc_naive(utc_now())
    actor = body.updatedby or user["email"] or "system"

    async with database.transaction():
        await database.execute(
            users_table.update()
            .where(users_table.c.id == user_id)
            .values(
                is_active=False,
                archive_reason=reason,
                dateupdated=now,
                updatedby=actor,
            )
        )
        incidents_updated = await database.execute(
            incidents_table.update()
            .where(
                sa.and_(
                    incidents_table.c.createdby == user_id,
                    incidents_table.c.datedeleted.is_(None),
                )
            )
            .values(
                status="4",
                archive_reason=reason,
                datedeleted=now,
                dateupdated=now,
                updatedby=actor,
            )
        )

    return {
        "status": True,
        "message": "User deactivated successfully.",
        "incidents_deactivated": int(incidents_updated or 0),
    }


@router.get("/{user_id}", response_model=UserRead)
async def get_user_by_id(user_id: str) -> UserRead:
    """Return a single non-deleted user by id."""
    row = await database.fetch_one(
        users_table.select().where(
            sa.and_(users_table.c.id == user_id, users_table.c.datedeleted.is_(None))
        )
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    return _user_row_to_read(dict(row))


async def _sync_user_role_link(user_id: str, role_id: str | None, actor: str, now: dt.datetime) -> None:
    """Keep user_roles_table in sync with users.role_id."""
    existing_link = await database.fetch_one(
        user_roles_table.select().where(
            sa.and_(
                user_roles_table.c.user_id == user_id,
                user_roles_table.c.datedeleted.is_(None),
            )
        )
    )
    if role_id is None:
        if existing_link:
            await database.execute(
                user_roles_table.update()
                .where(user_roles_table.c.id == existing_link["id"])
                .values(datedeleted=now, dateupdated=now, updatedby=actor)
            )
        return
    if existing_link:
        await database.execute(
            user_roles_table.update()
            .where(user_roles_table.c.id == existing_link["id"])
            .values(role_id=role_id, dateupdated=now, updatedby=actor)
        )
    else:
        await database.execute(
            user_roles_table.insert().values(
                id=str(uuid.uuid4()),
                user_id=user_id,
                role_id=role_id,
                datecreated=now,
                createdby=actor,
                dateupdated=now,
                updatedby=actor,
            )
        )


@router.patch("/{user_id}", response_model=UserRead)
async def update_user(user_id: str, payload: UserUpdate) -> UserRead:
    """Update user profile (photo, attachments, permit), role assignment, and account flags."""
    row = await database.fetch_one(
        users_table.select().where(
            sa.and_(
                users_table.c.id == user_id,
                users_table.c.datedeleted.is_(None),
            )
        )
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    update_data = payload.model_dump(exclude_unset=True)
    if not update_data:
        return _user_row_to_read(dict(row))
    if "permit_expiry_date" in update_data and update_data["permit_expiry_date"] is not None:
        update_data["permit_expiry_date"] = to_utc_naive(
            to_utc_aware(update_data["permit_expiry_date"])
        )
    role_in_payload = "role_id" in update_data
    new_role_id = update_data.get("role_id")
    if role_in_payload and new_role_id is not None:
        await _resolve_role_with_permissions(new_role_id)
    now = to_utc_naive(utc_now())
    update_data["dateupdated"] = now
    update_data["updatedby"] = row["email"]
    async with database.transaction():
        await database.execute(
            users_table.update().where(users_table.c.id == user_id).values(**update_data)
        )
        if role_in_payload:
            await _sync_user_role_link(user_id, new_role_id, row["email"], now)
    updated = await database.fetch_one(users_table.select().where(users_table.c.id == user_id))
    return _user_row_to_read(dict(updated))


@router.patch("/{user_id}/profile-picture", response_model=UserRead)
async def update_user_profile_picture(
    user_id: str,
    file: UploadFile = File(...),
    actor_user_id: str = Depends(get_current_user_id),
) -> UserRead:
    row = await database.fetch_one(
        users_table.select().where(
            sa.and_(users_table.c.id == user_id, users_table.c.datedeleted.is_(None))
        )
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    if actor_user_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only update your own profile picture.",
        )
    if not file.filename:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="File name is required.")

    content_type = (file.content_type or "").lower()
    ext = _PROFILE_ALLOWED_CONTENT_TYPES.get(content_type)
    if ext is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported image type. Allowed: jpg, jpeg, png, webp, heic.",
        )

    content = await file.read()
    if not content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded image is empty.")
    if len(content) > _PROFILE_MAX_BYTES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Image must be 5MB or smaller.")

    _PROFILE_UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
    saved_name = f"{uuid.uuid4().hex}{ext}"
    out_path = _PROFILE_UPLOAD_ROOT / saved_name
    out_path.write_bytes(content)
    rel_url = f"/static/uploads/image/{saved_name}"

    now = to_utc_naive(utc_now())
    await database.execute(
        users_table.update()
        .where(users_table.c.id == user_id)
        .values(
            photo=rel_url,
            dateupdated=now,
            updatedby=(row["email"] or actor_user_id),
        )
    )
    updated = await database.fetch_one(users_table.select().where(users_table.c.id == user_id))
    if not updated:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="User update failed.")
    return _user_row_to_read(dict(updated))


@router.patch("/{user_id}/role", response_model=LoginRoleInfo)
async def assign_user_role(user_id: str, payload: UserRoleAssignRequest) -> LoginRoleInfo:
    user_row = await database.fetch_one(
        users_table.select().where(
            sa.and_(users_table.c.id == user_id, users_table.c.datedeleted.is_(None))
        )
    )
    if not user_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    role_row, permissions = await _resolve_role_with_permissions(payload.role_id)
    now = to_utc_naive(utc_now())
    actor = payload.updatedby or user_row["email"]

    async with database.transaction():
        await database.execute(
            users_table.update()
            .where(users_table.c.id == user_id)
            .values(role_id=payload.role_id, dateupdated=now, updatedby=actor)
        )
        await _sync_user_role_link(user_id, payload.role_id, actor, now)

    return LoginRoleInfo(
        id=role_row["id"],
        name=role_row["name"],
        description=role_row.get("description"),
        permissions=permissions,
    )


@router.delete("/{user_id}", response_model=dict)
async def soft_delete_user(user_id: str) -> dict:
    """Soft delete a user by setting datedeleted."""
    now = utc_now()
    # Ensure user exists
    user = await database.fetch_one(users_table.select().where(users_table.c.id == user_id))
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    update = (
        users_table.update()
        .where(users_table.c.id == user_id)
        .values(
            datedeleted=to_utc_naive(now),
            dateupdated=to_utc_naive(now),
            updatedby=user["email"],
        )
    )
    await database.execute(update)
    return {"status": True, "message": "User soft-deleted."}


@router.delete("/{user_id}/hard", response_model=dict)
async def hard_delete_user(user_id: str) -> dict:
    """Hard delete a user by physically removing the record."""
    # Ensure user exists
    user = await database.fetch_one(users_table.select().where(users_table.c.id == user_id))
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    delete = users_table.delete().where(users_table.c.id == user_id)
    await database.execute(delete)
    return {"status": True, "message": "User hard-deleted."}

