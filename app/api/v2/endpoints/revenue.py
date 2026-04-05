import datetime as dt
import calendar
import uuid
from typing import List

import sqlalchemy as sa
from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel

from app.auth.security import hash_onboarding_password
from app.core.datetime_utils import to_utc_aware, to_utc_naive, utc_now
from app.db.database import database, metadata, engine
from app.models.revenue import (
    RevenueCategoryCreate,
    RevenueCategoryRead,
    RevenueCategoryUpdate,
    RevenueSubcategoryCreate,
    RevenueSubcategoryRead,
    RevenueSubcategoryUpdate,
    RevenueStreamCreate,
    RevenueStreamRead,
    RevenueStreamOnboardRequest,
    UserOnboardingInput,
    RevenueSubscriptionCreate,
    RevenueSubscriptionRead,
    RevenueSubscriptionUpdate,
    RevenueStreamOperatorCreate,
    RevenueStreamOperatorRead,
    revenue_categories_table,
    revenue_subcategories_table,
    revenue_streams_table,
    revenue_subscriptions_table,
    revenue_stream_operators_table,
)
from app.models.user import UserRead, users_table, roles_table, user_roles_table
from app.models.wallet import wallets_table
from app.models.pagination import PaginatedResponse, build_paginated_response
from app.models.subscription_package import subscription_packages_table
from app.services.notifications import notify_revenue_stream_onboard


metadata.create_all(bind=engine)

router = APIRouter(prefix="/revenue", tags=["revenue"])


def _normalize_duration_keyword(value: str | None) -> str:
    v = (value or "").strip().lower()
    allowed = {"weekly", "monthly", "quarterly", "bi-annual", "annually"}
    if v not in allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Duration/frequency must be one of: weekly, monthly, quarterly, bi-annual, annually.",
        )
    return v


def _add_months(start: dt.datetime, months: int) -> dt.datetime:
    """Calendar-aware month addition (handles month lengths and leap years)."""
    month_index = start.month - 1 + months
    year = start.year + month_index // 12
    month = month_index % 12 + 1
    max_day = calendar.monthrange(year, month)[1]
    day = min(start.day, max_day)
    return start.replace(year=year, month=month, day=day)


def _compute_subscription_window(start_at: dt.datetime, duration: str) -> tuple[dt.datetime, int]:
    if duration == "weekly":
        end_at = start_at + dt.timedelta(days=7)
    elif duration == "monthly":
        end_at = _add_months(start_at, 1)
    elif duration == "quarterly":
        end_at = _add_months(start_at, 3)
    elif duration == "bi-annual":
        end_at = _add_months(start_at, 6)
    elif duration == "annually":
        end_at = _add_months(start_at, 12)
    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported duration/frequency.")
    frequency_days = (end_at - start_at).days
    return end_at, frequency_days


class SubscriptionComplianceSummaryRow(BaseModel):
    subcategory_id: str
    subcategory_name: str
    total_registered: int
    total_compliant: int
    total_uncompliant: int
    compliance_rate: float
    revenue_collected: float
    arrears: float


class StreamComplianceRow(BaseModel):
    revenue_stream_id: str
    stream_name: str | None = None
    subcategory_id: str | None = None
    has_active_subscription: bool
    is_compliant: bool
    active_subscription_amount: float
    active_subscription_amount_paid: float
    arrears: float


def _is_active_in_window(sub: dict, at_time: dt.datetime) -> bool:
    if not bool(sub.get("is_active")):
        return False
    start_date = sub.get("start_date")
    end_date = sub.get("end_date")
    if start_date is not None and to_utc_aware(start_date) > at_time:
        return False
    if end_date is not None and to_utc_aware(end_date) < at_time:
        return False
    return True


async def _is_stream_compliant(
    stream_id: str,
    *,
    from_date: dt.datetime | None = None,
    to_date: dt.datetime | None = None,
    at_time: dt.datetime | None = None,
) -> tuple[bool, bool, float, float]:
    q = revenue_subscriptions_table.select().where(
        sa.and_(
            revenue_subscriptions_table.c.revenue_stream_id == stream_id,
            revenue_subscriptions_table.c.is_active.is_(True),
            revenue_subscriptions_table.c.datedeleted.is_(None),
        )
    )
    if from_date is not None:
        q = q.where(revenue_subscriptions_table.c.datecreated >= to_utc_naive(to_utc_aware(from_date)))
    if to_date is not None:
        q = q.where(revenue_subscriptions_table.c.datecreated <= to_utc_naive(to_utc_aware(to_date)))
    rows = await database.fetch_all(q.order_by(revenue_subscriptions_table.c.datecreated.desc()))
    now_ref = to_utc_aware(at_time) if at_time is not None else utc_now()
    active_sub = None
    for r in rows:
        d = dict(r)
        if _is_active_in_window(d, now_ref):
            active_sub = d
            break
    if not active_sub:
        return False, False, 0.0, 0.0
    amount = float(active_sub.get("amount") or 0)
    paid = float(active_sub.get("amount_paid") or 0)
    return True, paid >= amount, amount, paid


async def _build_subcategory_compliance_summary(
    *,
    from_date: dt.datetime | None = None,
    to_date: dt.datetime | None = None,
    at_time: dt.datetime | None = None,
) -> list[SubscriptionComplianceSummaryRow]:
    subcategories = await database.fetch_all(
        revenue_subcategories_table.select().where(revenue_subcategories_table.c.datedeleted.is_(None))
    )
    results: list[SubscriptionComplianceSummaryRow] = []
    for sub in subcategories:
        sub_id = sub["id"]
        streams = await database.fetch_all(
            revenue_streams_table.select().where(
                sa.and_(
                    revenue_streams_table.c.subcategory_id == sub_id,
                    revenue_streams_table.c.datedeleted.is_(None),
                )
            )
        )
        total_registered = len(streams)
        total_compliant = 0
        revenue_collected = 0.0
        arrears = 0.0
        for st in streams:
            _, is_compliant, amount, paid = await _is_stream_compliant(
                st["id"], from_date=from_date, to_date=to_date, at_time=at_time
            )
            if is_compliant:
                total_compliant += 1
            revenue_collected += paid
            arrears += max(amount - paid, 0.0)
        total_uncompliant = max(total_registered - total_compliant, 0)
        compliance_rate = round((total_compliant / total_registered) * 100, 2) if total_registered else 0.0
        results.append(
            SubscriptionComplianceSummaryRow(
                subcategory_id=sub_id,
                subcategory_name=sub["name"],
                total_registered=total_registered,
                total_compliant=total_compliant,
                total_uncompliant=total_uncompliant,
                compliance_rate=compliance_rate,
                revenue_collected=round(revenue_collected, 2),
                arrears=round(arrears, 2),
            )
        )
    return results


def _subcategory_row_to_read(row) -> RevenueSubcategoryRead:
    d = dict(row)
    return RevenueSubcategoryRead(
        id=d["id"],
        category_id=d["category_id"],
        code=d["code"],
        name=d["name"],
        description=d.get("description"),
        photo_url=d.get("photo_url"),
        can_hail=bool(d.get("can_hail")),
    )


@router.post("/categories", response_model=RevenueCategoryRead, status_code=status.HTTP_201_CREATED)
async def create_category(payload: RevenueCategoryCreate) -> RevenueCategoryRead:
    now = utc_now()
    category_id = str(uuid.uuid4())
    insert = revenue_categories_table.insert().values(
        id=category_id,
        code=payload.code,
        name=payload.name,
        description=payload.description,
        datecreated=to_utc_naive(now),
        createdby="system",
        dateupdated=to_utc_naive(now),
        updatedby="system",
    )
    await database.execute(insert)

    row = await database.fetch_one(
        revenue_categories_table.select().where(revenue_categories_table.c.id == category_id)
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Category not created.")
    return RevenueCategoryRead(
        id=row["id"],
        code=row["code"],
        name=row["name"],
        description=row["description"],
    )


@router.get("/categories", response_model=List[RevenueCategoryRead])
async def list_categories() -> List[RevenueCategoryRead]:
    rows = await database.fetch_all(
        revenue_categories_table.select().where(revenue_categories_table.c.datedeleted.is_(None))
    )
    return [
        RevenueCategoryRead(
            id=row["id"],
            code=row["code"],
            name=row["name"],
            description=row["description"],
        )
        for row in rows
    ]


@router.get("/categories/paginated", response_model=PaginatedResponse[RevenueCategoryRead])
async def list_categories_paginated(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
) -> PaginatedResponse[RevenueCategoryRead]:
    where_clause = revenue_categories_table.c.datedeleted.is_(None)
    total_row = await database.fetch_one(
        sa.select(sa.func.count()).select_from(revenue_categories_table).where(where_clause)
    )
    total = int(total_row[0]) if total_row and total_row[0] is not None else 0
    offset = (page - 1) * size
    rows = await database.fetch_all(
        revenue_categories_table.select()
        .where(where_clause)
        .order_by(revenue_categories_table.c.datecreated.desc())
        .limit(size)
        .offset(offset)
    )
    items = [
        RevenueCategoryRead(
            id=row["id"],
            code=row["code"],
            name=row["name"],
            description=row["description"],
        )
        for row in rows
    ]
    return build_paginated_response(items=items, total=total, page=page, size=size)


@router.get("/categories/{category_id}", response_model=RevenueCategoryRead)
async def get_category(category_id: str) -> RevenueCategoryRead:
    row = await database.fetch_one(
        revenue_categories_table.select().where(
            sa.and_(
                revenue_categories_table.c.id == category_id,
                revenue_categories_table.c.datedeleted.is_(None),
            )
        )
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")
    return RevenueCategoryRead(id=row["id"], code=row["code"], name=row["name"], description=row["description"])


@router.patch("/categories/{category_id}", response_model=RevenueCategoryRead)
async def update_category(category_id: str, payload: RevenueCategoryUpdate) -> RevenueCategoryRead:
    row = await database.fetch_one(
        revenue_categories_table.select().where(
            sa.and_(
                revenue_categories_table.c.id == category_id,
                revenue_categories_table.c.datedeleted.is_(None),
            )
        )
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return RevenueCategoryRead(id=row["id"], code=row["code"], name=row["name"], description=row["description"])
    updates["dateupdated"] = to_utc_naive(utc_now())
    updates["updatedby"] = "system"
    await database.execute(
        revenue_categories_table.update()
        .where(revenue_categories_table.c.id == category_id)
        .values(**updates)
    )
    updated = await database.fetch_one(
        revenue_categories_table.select().where(revenue_categories_table.c.id == category_id)
    )
    return RevenueCategoryRead(
        id=updated["id"], code=updated["code"], name=updated["name"], description=updated["description"]
    )


@router.delete("/categories/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_category(category_id: str, hard: bool = False) -> None:
    row = await database.fetch_one(
        revenue_categories_table.select().where(revenue_categories_table.c.id == category_id)
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")
    if hard:
        await database.execute(revenue_categories_table.delete().where(revenue_categories_table.c.id == category_id))
    else:
        await database.execute(
            revenue_categories_table.update()
            .where(revenue_categories_table.c.id == category_id)
            .values(datedeleted=to_utc_naive(utc_now()), updatedby="system", dateupdated=to_utc_naive(utc_now()))
        )


# ----- Subcategories -----


@router.post("/subcategories", response_model=RevenueSubcategoryRead, status_code=status.HTTP_201_CREATED)
async def create_subcategory(payload: RevenueSubcategoryCreate) -> RevenueSubcategoryRead:
    category = await database.fetch_one(
        revenue_categories_table.select().where(
            sa.and_(
                revenue_categories_table.c.id == payload.category_id,
                revenue_categories_table.c.datedeleted.is_(None),
            )
        )
    )
    if not category:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown category_id.")
    now = utc_now()
    sub_id = str(uuid.uuid4())
    await database.execute(
        revenue_subcategories_table.insert().values(
            id=sub_id,
            category_id=payload.category_id,
            code=payload.code,
            name=payload.name,
            description=payload.description,
            photo_url=payload.photo_url,
            can_hail=payload.can_hail,
            datecreated=to_utc_naive(now),
            createdby="system",
            dateupdated=to_utc_naive(now),
            updatedby="system",
        )
    )
    row = await database.fetch_one(
        revenue_subcategories_table.select().where(revenue_subcategories_table.c.id == sub_id)
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Subcategory not created.")
    return _subcategory_row_to_read(row)


@router.get("/subcategories", response_model=List[RevenueSubcategoryRead])
async def list_subcategories(category_id: str | None = None) -> List[RevenueSubcategoryRead]:
    q = revenue_subcategories_table.select().where(
        revenue_subcategories_table.c.datedeleted.is_(None)
    )
    if category_id:
        q = q.where(revenue_subcategories_table.c.category_id == category_id)
    rows = await database.fetch_all(q)
    return [_subcategory_row_to_read(row) for row in rows]


@router.get("/subcategories/paginated", response_model=PaginatedResponse[RevenueSubcategoryRead])
async def list_subcategories_paginated(
    category_id: str | None = Query(None),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
) -> PaginatedResponse[RevenueSubcategoryRead]:
    conditions = [revenue_subcategories_table.c.datedeleted.is_(None)]
    if category_id:
        conditions.append(revenue_subcategories_table.c.category_id == category_id)
    where_clause = sa.and_(*conditions)
    total_row = await database.fetch_one(
        sa.select(sa.func.count()).select_from(revenue_subcategories_table).where(where_clause)
    )
    total = int(total_row[0]) if total_row and total_row[0] is not None else 0
    offset = (page - 1) * size
    rows = await database.fetch_all(
        revenue_subcategories_table.select()
        .where(where_clause)
        .order_by(revenue_subcategories_table.c.datecreated.desc())
        .limit(size)
        .offset(offset)
    )
    items = [_subcategory_row_to_read(row) for row in rows]
    return build_paginated_response(items=items, total=total, page=page, size=size)


@router.get("/subcategories/categoryid/{category_id}", response_model=List[RevenueSubcategoryRead])
async def list_subcategories_by_category(category_id: str) -> List[RevenueSubcategoryRead]:
    """List all subcategories for a given category (non-deleted)."""
    rows = await database.fetch_all(
        revenue_subcategories_table.select().where(
            sa.and_(
                revenue_subcategories_table.c.category_id == category_id,
                revenue_subcategories_table.c.datedeleted.is_(None),
            )
        )
    )
    return [_subcategory_row_to_read(row) for row in rows]


@router.get("/subcategories/{subcategory_id}", response_model=RevenueSubcategoryRead)
async def get_subcategory(subcategory_id: str) -> RevenueSubcategoryRead:
    row = await database.fetch_one(
        revenue_subcategories_table.select().where(
            sa.and_(
                revenue_subcategories_table.c.id == subcategory_id,
                revenue_subcategories_table.c.datedeleted.is_(None),
            )
        )
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subcategory not found.")
    return _subcategory_row_to_read(row)


@router.patch("/subcategories/{subcategory_id}", response_model=RevenueSubcategoryRead)
async def update_subcategory(subcategory_id: str, payload: RevenueSubcategoryUpdate) -> RevenueSubcategoryRead:
    row = await database.fetch_one(
        revenue_subcategories_table.select().where(
            sa.and_(
                revenue_subcategories_table.c.id == subcategory_id,
                revenue_subcategories_table.c.datedeleted.is_(None),
            )
        )
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subcategory not found.")
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return _subcategory_row_to_read(row)
    updates["dateupdated"] = to_utc_naive(utc_now())
    updates["updatedby"] = "system"
    allowed_cols = set(revenue_subcategories_table.c.keys())
    filtered = {k: v for k, v in updates.items() if k in allowed_cols}
    await database.execute(
        revenue_subcategories_table.update()
        .where(revenue_subcategories_table.c.id == subcategory_id)
        .values(**filtered)
    )
    updated = await database.fetch_one(
        revenue_subcategories_table.select().where(revenue_subcategories_table.c.id == subcategory_id)
    )
    return _subcategory_row_to_read(updated)


@router.delete("/subcategories/{subcategory_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_subcategory(subcategory_id: str, hard: bool = False) -> None:
    row = await database.fetch_one(
        revenue_subcategories_table.select().where(revenue_subcategories_table.c.id == subcategory_id)
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subcategory not found.")
    if hard:
        await database.execute(
            revenue_subcategories_table.delete().where(revenue_subcategories_table.c.id == subcategory_id)
        )
    else:
        await database.execute(
            revenue_subcategories_table.update()
            .where(revenue_subcategories_table.c.id == subcategory_id)
            .values(datedeleted=to_utc_naive(utc_now()), updatedby="system", dateupdated=to_utc_naive(utc_now()))
        )


def _stream_row_to_read(row: dict) -> RevenueStreamRead:
    """Build RevenueStreamRead from a DB row (only keys that exist on the model)."""
    allowed = set(RevenueStreamRead.model_fields)
    return RevenueStreamRead(**{k: row[k] for k in row.keys() if k in allowed})


def _user_row_to_read_for_stream(row: dict) -> UserRead:
    allowed = set(UserRead.model_fields)
    return UserRead(**{k: row[k] for k in row.keys() if k in allowed})


async def _streams_with_owner_operator(rows: list) -> List[RevenueStreamRead]:
    """Attach owner and primary_operator UserRead objects (batch fetch)."""
    if not rows:
        return []
    user_ids: set[str] = set()
    for row in rows:
        d = dict(row)
        if d.get("owner_id"):
            user_ids.add(str(d["owner_id"]))
        if d.get("primary_operator_id"):
            user_ids.add(str(d["primary_operator_id"]))
    umap: dict[str, UserRead] = {}
    if user_ids:
        urows = await database.fetch_all(
            users_table.select().where(
                sa.and_(users_table.c.id.in_(user_ids), users_table.c.datedeleted.is_(None))
            )
        )
        umap = {str(u["id"]): _user_row_to_read_for_stream(dict(u)) for u in urows}
    out: List[RevenueStreamRead] = []
    for row in rows:
        d = dict(row)
        base = _stream_row_to_read(d)
        out.append(
            base.model_copy(
                update={
                    "owner": umap.get(str(d["owner_id"])) if d.get("owner_id") else None,
                    "primary_operator": umap.get(str(d["primary_operator_id"]))
                    if d.get("primary_operator_id")
                    else None,
                }
            )
        )
    return out


async def _single_stream_with_people(row: dict) -> RevenueStreamRead:
    items = await _streams_with_owner_operator([row])
    return items[0]


def _normalize(s: str | None) -> str:
    return (s or "").strip().lower()


async def _find_user_by_onboarding(u: UserOnboardingInput) -> dict | None:
    """
    Find existing user by id_number, email, or phone (in that order).
    Matching id_number catches the same person registering with a different ID type (e.g. NIN vs TIN/Passport).
    """
    if u.id_number and u.id_number.strip():
        row = await database.fetch_one(
            users_table.select().where(
                sa.and_(
                    users_table.c.id_number == u.id_number.strip(),
                    users_table.c.datedeleted.is_(None),
                )
            )
        )
        if row:
            return dict(row)
    if u.email:
        row = await database.fetch_one(
            users_table.select().where(
                sa.and_(
                    users_table.c.email == u.email,
                    users_table.c.datedeleted.is_(None),
                )
            )
        )
        if row:
            return dict(row)
    if u.phone and u.phone.strip():
        row = await database.fetch_one(
            users_table.select().where(
                sa.and_(
                    users_table.c.phone == u.phone.strip(),
                    users_table.c.datedeleted.is_(None),
                )
            )
        )
        if row:
            return dict(row)
    return None


async def _same_person(u: UserOnboardingInput, existing_user_id: str) -> bool:
    """Return True if u matches the existing user by id_number, email, or phone."""
    existing = await database.fetch_one(
        users_table.select().where(users_table.c.id == existing_user_id)
    )
    if not existing:
        return False
    ex = dict(existing)
    if u.id_number and ex.get("id_number") and (u.id_number.strip() == ex["id_number"]):
        return True
    if u.email and ex.get("email") and _normalize(u.email) == _normalize(ex["email"]):
        return True
    if u.phone and ex.get("phone") and (u.phone.strip() == (ex.get("phone") or "")):
        return True
    return False


async def _ensure_wallet_for_user(user_id: str, createdby: str) -> None:
    """Create a wallet for the user if one doesn't exist (soft-delete safe)."""
    existing = await database.fetch_one(
        wallets_table.select().where(
            sa.and_(
                wallets_table.c.user_id == user_id,
                wallets_table.c.datedeleted.is_(None),
            )
        )
    )
    if existing:
        return

    now = dt.datetime.utcnow()
    wallet_id = str(uuid.uuid4())
    await database.execute(
        wallets_table.insert().values(
            id=wallet_id,
            user_id=user_id,
            balance=0.0,
            currency="UGX",
            status="1",
            datecreated=now,
            createdby=createdby,
            dateupdated=now,
            updatedby=createdby,
        )
    )


async def _backfill_user_fields_from_onboarding(
    user_id: str,
    u: UserOnboardingInput,
    createdby: str,
) -> None:
    """
    If an onboarding match resolves to an existing user, fill missing fields from the
    onboarding payload.

    Only updates columns that are currently NULL/empty in DB AND where the payload has a
    non-empty value.
    """
    now = utc_now()
    row = await database.fetch_one(
        users_table.select().where(
            sa.and_(users_table.c.id == user_id, users_table.c.datedeleted.is_(None))
        )
    )
    if not row:
        return

    existing = dict(row)

    def _is_missing(v: object) -> bool:
        return v is None or (isinstance(v, str) and not v.strip())

    updates: dict = {}

    id_type_val = (u.id_type or "").strip()
    if _is_missing(existing.get("id_type")) and id_type_val:
        updates["id_type"] = id_type_val

    id_no_val = (u.id_number or "").strip()
    if _is_missing(existing.get("id_number")) and id_no_val:
        updates["id_number"] = id_no_val

    for col_name in ("district", "county", "subcounty", "parish", "village"):
        payload_val = (getattr(u, col_name) or "").strip()
        if payload_val and _is_missing(existing.get(col_name)):
            updates[col_name] = payload_val

    if not updates:
        return

    updates["dateupdated"] = to_utc_naive(now)
    updates["updatedby"] = createdby
    await database.execute(
        users_table.update().where(users_table.c.id == user_id).values(**updates)
    )


async def _create_user_from_onboarding(u: UserOnboardingInput, createdby: str) -> str:
    """Create a new user from onboarding payload; returns user id. Password defaults to empty (inactive until verified)."""
    now = utc_now()
    role_id = u.role_id or "citizen"
    role_row = await database.fetch_one(
        roles_table.select().where(sa.and_(roles_table.c.id == role_id, roles_table.c.datedeleted.is_(None)))
    )
    if not role_row:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown role_id for onboarding user.")
    user_id = str(uuid.uuid4())
    await database.execute(
        users_table.insert().values(
            id=user_id,
            email=u.email,
            phone=u.phone,
            full_name=u.full_name,
            firstname=u.firstname,
            lastothernames=u.lastothernames,
            id_type=u.id_type,
            id_number=u.id_number,
            hashed_password=hash_onboarding_password(u.password),
            role_id=role_id,
            is_active=False,
            is_verified=False,
            photo=u.photo,
            id_attachment=u.id_attachment,
            permit_attachment=u.permit_attachment,
            has_permit=u.has_permit,
            permit_expiry_date=to_utc_naive(to_utc_aware(u.permit_expiry_date)) if u.permit_expiry_date is not None else None,
            permit_no=u.permit_no,
            district=u.district,
            county=u.county,
            subcounty=u.subcounty,
            parish=u.parish,
            village=u.village,
            datecreated=to_utc_naive(now),
            createdby=createdby,
            dateupdated=to_utc_naive(now),
            updatedby=createdby,
        )
    )
    await database.execute(
        user_roles_table.insert().values(
            id=str(uuid.uuid4()),
            user_id=user_id,
            role_id=role_id,
            datecreated=to_utc_naive(now),
            createdby=createdby,
            dateupdated=to_utc_naive(now),
            updatedby=createdby,
        )
    )
    await _ensure_wallet_for_user(user_id=user_id, createdby=createdby)
    return user_id


async def _resolve_onboarding_user(
    u: UserOnboardingInput,
    createdby: str,
    existing_user_id: str | None = None,
) -> str:
    """
    Resolve to a user id: use passed id if non-empty; else find by id_number/email/phone;
    if same as existing_user_id reuse it; else create. Returns user id string.
    """
    if u.id and str(u.id).strip():
        user_id = str(u.id).strip()
        await _ensure_wallet_for_user(user_id=user_id, createdby=createdby)
        return user_id
    existing = await _find_user_by_onboarding(u)
    if existing:
        user_id = existing["id"]
        await _ensure_wallet_for_user(user_id=user_id, createdby=createdby)
        await _backfill_user_fields_from_onboarding(user_id=user_id, u=u, createdby=createdby)
        return user_id
    if existing_user_id and await _same_person(u, existing_user_id):
        await _ensure_wallet_for_user(user_id=existing_user_id, createdby=createdby)
        await _backfill_user_fields_from_onboarding(
            user_id=existing_user_id, u=u, createdby=createdby
        )
        return existing_user_id
    return await _create_user_from_onboarding(u, createdby)


@router.post("/streams", response_model=RevenueStreamRead, status_code=status.HTTP_201_CREATED)
async def create_stream(payload: RevenueStreamCreate) -> RevenueStreamRead:
    # Ensure category exists
    category = await database.fetch_one(
        revenue_categories_table.select().where(revenue_categories_table.c.id == payload.category_id)
    )
    if not category:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown category_id.")

    now = utc_now()
    stream_id = str(uuid.uuid4())
    # All stream columns from payload + audit
    payload_dict = payload.model_dump()
    insert_values = {k: payload_dict.get(k) for k in revenue_streams_table.c.keys() if k in payload_dict}
    insert_values["id"] = stream_id
    insert_values["datecreated"] = to_utc_naive(now)
    insert_values["dateupdated"] = to_utc_naive(now)
    insert_values["createdby"] = "system"
    insert_values["updatedby"] = "system"
    for key in ("last_payment_date", "last_renewal_date", "next_renewal_date"):
        if key in insert_values and insert_values[key] is not None:
            insert_values[key] = to_utc_naive(to_utc_aware(insert_values[key]))
    insert = revenue_streams_table.insert().values(**insert_values)
    await database.execute(insert)

    row = await database.fetch_one(
        revenue_streams_table.select().where(revenue_streams_table.c.id == stream_id)
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Stream not created.")
    return await _single_stream_with_people(dict(row))


@router.post(
    "/streams/onboard",
    response_model=RevenueStreamRead,
    status_code=status.HTTP_201_CREATED,
    summary="Onboard a revenue stream with owner and primary operator as user objects",
)
async def onboard_revenue_stream(payload: RevenueStreamOnboardRequest) -> RevenueStreamRead:
    """
    Create a revenue stream and attach owner and primary_operator (same User entity).
    If owner/operator object has a non-empty id, use it and skip DB checks.
    Otherwise find user by id_number (then email, then phone) to catch same person with
    different ID type; create user if not found. Owner is reused from operator if same person.
    Notifications (email, SMS, FCM) are sent to owner and operator; one consolidated
    message if they are the same person.
    """
    category = await database.fetch_one(
        revenue_categories_table.select().where(
            sa.and_(
                revenue_categories_table.c.id == payload.category_id,
                revenue_categories_table.c.datedeleted.is_(None),
            )
        )
    )
    if not category:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown category_id.")

    if payload.subcategory_id:
        sub = await database.fetch_one(
            revenue_subcategories_table.select().where(
                sa.and_(
                    revenue_subcategories_table.c.id == payload.subcategory_id,
                    revenue_subcategories_table.c.datedeleted.is_(None),
                    revenue_subcategories_table.c.category_id == payload.category_id,
                )
            )
        )
        if not sub:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unknown or invalid subcategory_id for this category.",
            )

    # Resolve operator first (may create user)
    primary_operator_id: str | None = payload.primary_operator_id
    if payload.primary_operator:
        primary_operator_id = await _resolve_onboarding_user(
            payload.primary_operator, createdby="revenue_onboard", existing_user_id=None
        )

    # Resolve owner; reuse operator id if same person (already created via operator)
    owner_id: str | None = payload.owner_id
    if payload.owner:
        owner_id = await _resolve_onboarding_user(
            payload.owner,
            createdby="revenue_onboard",
            existing_user_id=primary_operator_id,
        )

    # Create revenue stream using resolved owner and operator ids
    now = utc_now()
    stream_id = str(uuid.uuid4())
    payload_dict = payload.model_dump(exclude={"owner", "primary_operator"})
    insert_values = {k: payload_dict.get(k) for k in revenue_streams_table.c.keys() if k in payload_dict}
    insert_values["id"] = stream_id
    insert_values["owner_id"] = owner_id
    insert_values["primary_operator_id"] = primary_operator_id
    insert_values["datecreated"] = to_utc_naive(now)
    insert_values["dateupdated"] = to_utc_naive(now)
    insert_values["createdby"] = "system"
    insert_values["updatedby"] = "system"
    # Convert any datetime in payload to naive UTC for asyncpg
    for key in ("last_payment_date", "last_renewal_date", "next_renewal_date"):
        if key in insert_values and insert_values[key] is not None:
            insert_values[key] = to_utc_naive(to_utc_aware(insert_values[key]))
    await database.execute(revenue_streams_table.insert().values(**insert_values))

    if primary_operator_id:
        rel_id = str(uuid.uuid4())
        await database.execute(
            revenue_stream_operators_table.insert().values(
                id=rel_id,
                revenue_stream_id=stream_id,
                operator_id=primary_operator_id,
                is_primary=True,
                datecreated=to_utc_naive(now),
                createdby="system",
                dateupdated=to_utc_naive(now),
                updatedby="system",
            )
        )

    stream_name = payload.name or "Revenue stream"
    is_same_person = bool(owner_id and primary_operator_id and owner_id == primary_operator_id)
    if owner_id and primary_operator_id:
        await notify_revenue_stream_onboard(
            owner_id=owner_id,
            operator_id=primary_operator_id,
            stream_name=stream_name,
            is_same_person=is_same_person,
        )

    row = await database.fetch_one(
        revenue_streams_table.select().where(revenue_streams_table.c.id == stream_id)
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Stream not created.")
    return await _single_stream_with_people(dict(row))


@router.get("/streams", response_model=List[RevenueStreamRead])
async def list_streams() -> List[RevenueStreamRead]:
    rows = await database.fetch_all(
        revenue_streams_table.select().where(revenue_streams_table.c.datedeleted.is_(None))
    )
    return await _streams_with_owner_operator(list(rows))


@router.get("/streams/paginated", response_model=PaginatedResponse[RevenueStreamRead])
async def list_streams_paginated(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
) -> PaginatedResponse[RevenueStreamRead]:
    where_clause = revenue_streams_table.c.datedeleted.is_(None)
    total_row = await database.fetch_one(
        sa.select(sa.func.count()).select_from(revenue_streams_table).where(where_clause)
    )
    total = int(total_row[0]) if total_row and total_row[0] is not None else 0
    offset = (page - 1) * size
    rows = await database.fetch_all(
        revenue_streams_table.select()
        .where(where_clause)
        .order_by(revenue_streams_table.c.datecreated.desc())
        .limit(size)
        .offset(offset)
    )
    items = await _streams_with_owner_operator(list(rows))
    return build_paginated_response(items=items, total=total, page=page, size=size)


@router.get("/streams/{stream_id}", response_model=RevenueStreamRead)
async def get_stream_by_id(stream_id: str) -> RevenueStreamRead:
    """Return one revenue stream (vehicle) with owner and primary_operator populated when present."""
    row = await database.fetch_one(
        revenue_streams_table.select().where(
            sa.and_(revenue_streams_table.c.id == stream_id, revenue_streams_table.c.datedeleted.is_(None))
        )
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stream not found.")
    return await _single_stream_with_people(dict(row))


@router.post(
    "/subscriptions",
    response_model=RevenueSubscriptionRead,
    status_code=status.HTTP_201_CREATED,
)
async def create_subscription(payload: RevenueSubscriptionCreate) -> RevenueSubscriptionRead:
    # Ensure category exists
    category = await database.fetch_one(
        revenue_categories_table.select().where(revenue_categories_table.c.id == payload.category_id)
    )
    if not category:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown category_id.")

    # If revenue_stream_id is provided, ensure it exists
    if payload.revenue_stream_id:
        stream = await database.fetch_one(
            revenue_streams_table.select().where(revenue_streams_table.c.id == payload.revenue_stream_id)
        )
        if not stream:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown revenue_stream_id.")
        unpaid_existing = await database.fetch_one(
            revenue_subscriptions_table.select().where(
                sa.and_(
                    revenue_subscriptions_table.c.revenue_stream_id == payload.revenue_stream_id,
                    revenue_subscriptions_table.c.datedeleted.is_(None),
                    revenue_subscriptions_table.c.amount > sa.func.coalesce(revenue_subscriptions_table.c.amount_paid, 0),
                )
            )
        )
        if unpaid_existing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "Cannot create a new subscription for this revenue_stream_id while "
                    "a previous subscription has outstanding balance (amount > amount_paid)."
                ),
            )

    package_row = None
    if payload.package_id:
        package_row = await database.fetch_one(
            subscription_packages_table.select().where(
                sa.and_(
                    subscription_packages_table.c.id == payload.package_id,
                    subscription_packages_table.c.datedeleted.is_(None),
                )
            )
        )
        if not package_row:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown package_id.")

    duration_keyword = _normalize_duration_keyword(package_row["duration"] if package_row else payload.frequency)
    start_at = to_utc_aware(payload.start_date) if payload.start_date else utc_now()
    end_at, frequency_days = _compute_subscription_window(start_at, duration_keyword)

    now = utc_now()
    sub_id = str(uuid.uuid4())
    insert = revenue_subscriptions_table.insert().values(
        id=sub_id,
        category_id=payload.category_id,
        revenue_stream_id=payload.revenue_stream_id,
        package_id=payload.package_id,
        amount=float(package_row["cost"]) if package_row else payload.amount,
        amount_paid=payload.amount_paid,
        currency=payload.currency,
        frequency=duration_keyword,
        frequency_days=frequency_days,
        start_date=to_utc_naive(start_at),
        end_date=to_utc_naive(end_at),
        is_active=True,
        datecreated=to_utc_naive(now),
        createdby="system",
        dateupdated=to_utc_naive(now),
        updatedby="system",
    )
    await database.execute(insert)

    row = await database.fetch_one(
        revenue_subscriptions_table.select().where(revenue_subscriptions_table.c.id == sub_id)
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Subscription not created.")
    return RevenueSubscriptionRead(
        id=row["id"],
        category_id=row["category_id"],
        revenue_stream_id=row["revenue_stream_id"],
        package_id=row["package_id"],
        amount=row["amount"],
        amount_paid=row["amount_paid"],
        currency=row["currency"],
        frequency=row["frequency"],
        frequency_days=row["frequency_days"],
        start_date=row["start_date"],
        end_date=row["end_date"],
        is_active=row["is_active"],
    )


@router.get("/subscriptions", response_model=List[RevenueSubscriptionRead])
async def list_subscriptions() -> List[RevenueSubscriptionRead]:
    rows = await database.fetch_all(
        revenue_subscriptions_table.select().where(revenue_subscriptions_table.c.datedeleted.is_(None))
    )
    return [
        RevenueSubscriptionRead(
            id=row["id"],
            category_id=row["category_id"],
            revenue_stream_id=row["revenue_stream_id"],
            package_id=row["package_id"],
            amount=row["amount"],
            amount_paid=row["amount_paid"],
            currency=row["currency"],
            frequency=row["frequency"],
            frequency_days=row["frequency_days"],
            start_date=row["start_date"],
            end_date=row["end_date"],
            is_active=row["is_active"],
        )
        for row in rows
    ]


@router.get("/subscriptions/paginated", response_model=PaginatedResponse[RevenueSubscriptionRead])
async def list_subscriptions_paginated(
    category_id: str | None = Query(None),
    revenue_stream_id: str | None = Query(None),
    is_active: bool | None = Query(None),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
) -> PaginatedResponse[RevenueSubscriptionRead]:
    conditions = [revenue_subscriptions_table.c.datedeleted.is_(None)]
    if category_id:
        conditions.append(revenue_subscriptions_table.c.category_id == category_id)
    if revenue_stream_id:
        conditions.append(revenue_subscriptions_table.c.revenue_stream_id == revenue_stream_id)
    if is_active is not None:
        conditions.append(revenue_subscriptions_table.c.is_active == is_active)
    where_clause = sa.and_(*conditions)

    total_row = await database.fetch_one(
        sa.select(sa.func.count()).select_from(revenue_subscriptions_table).where(where_clause)
    )
    total = int(total_row[0]) if total_row and total_row[0] is not None else 0
    offset = (page - 1) * size
    rows = await database.fetch_all(
        revenue_subscriptions_table.select()
        .where(where_clause)
        .order_by(revenue_subscriptions_table.c.datecreated.desc())
        .limit(size)
        .offset(offset)
    )
    items = [
        RevenueSubscriptionRead(
            id=row["id"],
            category_id=row["category_id"],
            revenue_stream_id=row["revenue_stream_id"],
            package_id=row["package_id"],
            amount=row["amount"],
            amount_paid=row["amount_paid"],
            currency=row["currency"],
            frequency=row["frequency"],
            frequency_days=row["frequency_days"],
            start_date=row["start_date"],
            end_date=row["end_date"],
            is_active=row["is_active"],
        )
        for row in rows
    ]
    return build_paginated_response(items=items, total=total, page=page, size=size)


@router.get(
    "/subscriptions/summary/subcategories",
    response_model=PaginatedResponse[SubscriptionComplianceSummaryRow],
)
async def subscriptions_summary_by_subcategory(
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    as_of: dt.datetime | None = Query(None),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
) -> PaginatedResponse[SubscriptionComplianceSummaryRow]:
    if from_date and to_date and from_date > to_date:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="from_date cannot be after to_date.")
    rows = await _build_subcategory_compliance_summary(from_date=from_date, to_date=to_date, at_time=as_of)
    total = len(rows)
    start = (page - 1) * size
    end = start + size
    return build_paginated_response(items=rows[start:end], total=total, page=page, size=size)


@router.get("/subscriptions/by-subcategory/{subcategory_id}", response_model=List[RevenueSubscriptionRead])
async def list_subscriptions_by_subcategory(subcategory_id: str) -> List[RevenueSubscriptionRead]:
    stream_ids = await database.fetch_all(
        sa.select(revenue_streams_table.c.id).where(
            sa.and_(
                revenue_streams_table.c.subcategory_id == subcategory_id,
                revenue_streams_table.c.datedeleted.is_(None),
            )
        )
    )
    ids = [r["id"] for r in stream_ids]
    if not ids:
        return []
    rows = await database.fetch_all(
        revenue_subscriptions_table.select().where(
            sa.and_(
                revenue_subscriptions_table.c.revenue_stream_id.in_(ids),
                revenue_subscriptions_table.c.datedeleted.is_(None),
            )
        )
    )
    return [
        RevenueSubscriptionRead(
            id=row["id"],
            category_id=row["category_id"],
            revenue_stream_id=row["revenue_stream_id"],
            package_id=row["package_id"],
            amount=row["amount"],
            amount_paid=row["amount_paid"],
            currency=row["currency"],
            frequency=row["frequency"],
            frequency_days=row["frequency_days"],
            start_date=row["start_date"],
            end_date=row["end_date"],
            is_active=row["is_active"],
        )
        for row in rows
    ]


@router.get("/subscriptions/by-stream/{revenue_stream_id}", response_model=List[RevenueSubscriptionRead])
async def list_subscriptions_by_stream(revenue_stream_id: str) -> List[RevenueSubscriptionRead]:
    rows = await database.fetch_all(
        revenue_subscriptions_table.select().where(
            sa.and_(
                revenue_subscriptions_table.c.revenue_stream_id == revenue_stream_id,
                revenue_subscriptions_table.c.datedeleted.is_(None),
            )
        )
    )
    return [
        RevenueSubscriptionRead(
            id=row["id"],
            category_id=row["category_id"],
            revenue_stream_id=row["revenue_stream_id"],
            package_id=row["package_id"],
            amount=row["amount"],
            amount_paid=row["amount_paid"],
            currency=row["currency"],
            frequency=row["frequency"],
            frequency_days=row["frequency_days"],
            start_date=row["start_date"],
            end_date=row["end_date"],
            is_active=row["is_active"],
        )
        for row in rows
    ]


@router.get("/subscriptions/enforcement/uncompliant-streams", response_model=PaginatedResponse[StreamComplianceRow])
async def list_uncompliant_streams(
    subcategory_id: str | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    as_of: dt.datetime | None = Query(None),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
) -> PaginatedResponse[StreamComplianceRow]:
    if from_date and to_date and from_date > to_date:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="from_date cannot be after to_date.")
    q = revenue_streams_table.select().where(revenue_streams_table.c.datedeleted.is_(None))
    if subcategory_id:
        q = q.where(revenue_streams_table.c.subcategory_id == subcategory_id)
    streams = await database.fetch_all(q)
    out: list[StreamComplianceRow] = []
    for st in streams:
        has_active, is_compliant, amount, paid = await _is_stream_compliant(
            st["id"], from_date=from_date, to_date=to_date, at_time=as_of
        )
        if not is_compliant:
            out.append(
                StreamComplianceRow(
                    revenue_stream_id=st["id"],
                    stream_name=st["name"],
                    subcategory_id=st["subcategory_id"],
                    has_active_subscription=has_active,
                    is_compliant=False,
                    active_subscription_amount=round(amount, 2),
                    active_subscription_amount_paid=round(paid, 2),
                    arrears=round(max(amount - paid, 0), 2),
                )
            )
    total = len(out)
    start = (page - 1) * size
    end = start + size
    return build_paginated_response(items=out[start:end], total=total, page=page, size=size)


@router.get("/subscriptions/{subscription_id}", response_model=RevenueSubscriptionRead)
async def get_subscription(subscription_id: str) -> RevenueSubscriptionRead:
    row = await database.fetch_one(
        revenue_subscriptions_table.select().where(
            sa.and_(
                revenue_subscriptions_table.c.id == subscription_id,
                revenue_subscriptions_table.c.datedeleted.is_(None),
            )
        )
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subscription not found.")
    return RevenueSubscriptionRead(
        id=row["id"],
        category_id=row["category_id"],
        revenue_stream_id=row["revenue_stream_id"],
        package_id=row["package_id"],
        amount=row["amount"],
        amount_paid=row["amount_paid"],
        currency=row["currency"],
        frequency=row["frequency"],
        frequency_days=row["frequency_days"],
        start_date=row["start_date"],
        end_date=row["end_date"],
        is_active=row["is_active"],
    )


@router.patch("/subscriptions/{subscription_id}", response_model=RevenueSubscriptionRead)
async def update_subscription(subscription_id: str, payload: RevenueSubscriptionUpdate) -> RevenueSubscriptionRead:
    row = await database.fetch_one(
        revenue_subscriptions_table.select().where(
            sa.and_(
                revenue_subscriptions_table.c.id == subscription_id,
                revenue_subscriptions_table.c.datedeleted.is_(None),
            )
        )
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subscription not found.")

    updates = payload.model_dump(exclude_unset=True)
    if "category_id" in updates and updates["category_id"]:
        category = await database.fetch_one(
            revenue_categories_table.select().where(
                sa.and_(
                    revenue_categories_table.c.id == updates["category_id"],
                    revenue_categories_table.c.datedeleted.is_(None),
                )
            )
        )
        if not category:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown category_id.")
    if "revenue_stream_id" in updates and updates["revenue_stream_id"]:
        stream = await database.fetch_one(
            revenue_streams_table.select().where(
                sa.and_(
                    revenue_streams_table.c.id == updates["revenue_stream_id"],
                    revenue_streams_table.c.datedeleted.is_(None),
                )
            )
        )
        if not stream:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown revenue_stream_id.")
    package_row = None
    if "package_id" in updates and updates["package_id"]:
        package_row = await database.fetch_one(
            subscription_packages_table.select().where(
                sa.and_(
                    subscription_packages_table.c.id == updates["package_id"],
                    subscription_packages_table.c.datedeleted.is_(None),
                )
            )
        )
        if not package_row:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown package_id.")
        # Keep subscription amount aligned with package amount when package is set/changed.
        updates["amount"] = float(package_row["cost"])
    if "start_date" in updates and updates["start_date"] is not None:
        updates["start_date"] = to_utc_naive(to_utc_aware(updates["start_date"]))
    if "end_date" in updates and updates["end_date"] is not None:
        updates["end_date"] = to_utc_naive(to_utc_aware(updates["end_date"]))

    # Keep frequency text aligned with duration keyword and recompute frequency_days/end_date.
    if "package_id" in updates or "frequency" in updates or "start_date" in updates:
        effective_frequency = (
            _normalize_duration_keyword(package_row["duration"])
            if package_row
            else _normalize_duration_keyword(updates.get("frequency", row["frequency"]))
        )
        if "start_date" in updates:
            base_start = to_utc_aware(updates["start_date"])
        else:
            base_start = to_utc_aware(row["start_date"]) if row["start_date"] else utc_now()
        end_at, frequency_days = _compute_subscription_window(base_start, effective_frequency)
        updates["frequency"] = effective_frequency
        updates["frequency_days"] = frequency_days
        updates["end_date"] = to_utc_naive(end_at)

    if not updates:
        return RevenueSubscriptionRead(
            id=row["id"],
            category_id=row["category_id"],
            revenue_stream_id=row["revenue_stream_id"],
            package_id=row["package_id"],
            amount=row["amount"],
            amount_paid=row["amount_paid"],
            currency=row["currency"],
            frequency=row["frequency"],
            frequency_days=row["frequency_days"],
            start_date=row["start_date"],
            end_date=row["end_date"],
            is_active=row["is_active"],
        )

    updates["dateupdated"] = to_utc_naive(utc_now())
    updates["updatedby"] = "system"
    await database.execute(
        revenue_subscriptions_table.update()
        .where(revenue_subscriptions_table.c.id == subscription_id)
        .values(**updates)
    )
    updated = await database.fetch_one(
        revenue_subscriptions_table.select().where(revenue_subscriptions_table.c.id == subscription_id)
    )
    return RevenueSubscriptionRead(
        id=updated["id"],
        category_id=updated["category_id"],
        revenue_stream_id=updated["revenue_stream_id"],
        package_id=updated["package_id"],
        amount=updated["amount"],
        amount_paid=updated["amount_paid"],
        currency=updated["currency"],
        frequency=updated["frequency"],
        frequency_days=updated["frequency_days"],
        start_date=updated["start_date"],
        end_date=updated["end_date"],
        is_active=updated["is_active"],
    )


@router.delete("/subscriptions/{subscription_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_subscription(subscription_id: str, hard: bool = Query(False)) -> None:
    row = await database.fetch_one(
        revenue_subscriptions_table.select().where(revenue_subscriptions_table.c.id == subscription_id)
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subscription not found.")
    if hard:
        await database.execute(
            revenue_subscriptions_table.delete().where(revenue_subscriptions_table.c.id == subscription_id)
        )
        return
    await database.execute(
        revenue_subscriptions_table.update()
        .where(revenue_subscriptions_table.c.id == subscription_id)
        .values(datedeleted=to_utc_naive(utc_now()), updatedby="system", dateupdated=to_utc_naive(utc_now()))
    )


@router.post(
    "/streams/operators",
    response_model=RevenueStreamOperatorRead,
    status_code=status.HTTP_201_CREATED,
)
async def add_stream_operator(payload: RevenueStreamOperatorCreate) -> RevenueStreamOperatorRead:
    # Ensure stream exists
    stream = await database.fetch_one(
        revenue_streams_table.select().where(revenue_streams_table.c.id == payload.revenue_stream_id)
    )
    if not stream:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown revenue_stream_id.")

    now = utc_now()
    rel_id = str(uuid.uuid4())
    insert = revenue_stream_operators_table.insert().values(
        id=rel_id,
        revenue_stream_id=payload.revenue_stream_id,
        operator_id=payload.operator_id,
        is_primary=payload.is_primary,
        datecreated=to_utc_naive(now),
        createdby="system",
        dateupdated=to_utc_naive(now),
        updatedby="system",
    )
    await database.execute(insert)

    row = await database.fetch_one(
        revenue_stream_operators_table.select().where(revenue_stream_operators_table.c.id == rel_id)
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Stream operator relation not created.",
        )
    return RevenueStreamOperatorRead(
        id=row["id"],
        revenue_stream_id=row["revenue_stream_id"],
        operator_id=row["operator_id"],
        is_primary=row["is_primary"],
    )


@router.get(
    "/streams/{stream_id}/operators",
    response_model=List[RevenueStreamOperatorRead],
)
async def list_stream_operators(stream_id: str) -> List[RevenueStreamOperatorRead]:
    rows = await database.fetch_all(
        revenue_stream_operators_table.select().where(
            sa.and_(
                revenue_stream_operators_table.c.revenue_stream_id == stream_id,
                revenue_stream_operators_table.c.datedeleted.is_(None),
            )
        )
    )
    return [
        RevenueStreamOperatorRead(
            id=row["id"],
            revenue_stream_id=row["revenue_stream_id"],
            operator_id=row["operator_id"],
            is_primary=row["is_primary"],
        )
        for row in rows
    ]

