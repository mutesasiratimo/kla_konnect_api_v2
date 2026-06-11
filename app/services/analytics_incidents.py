"""Incident analytics queries: shared filters, aggregations, chart-oriented payloads.

Date windows use [start, end) in naive UTC. Designed for PostgreSQL; SQLite uses strftime fallbacks.
"""

from __future__ import annotations

import datetime as dt
import hashlib
from typing import Any, Literal

import sqlalchemy as sa

from app.core.config import get_settings
from app.core.datetime_utils import to_utc_naive, to_utc_aware
from app.db.database import database
from app.models.incident import incident_categories_table, incidents_table
from app.models.user import roles_table, user_roles_table, users_table

Granularity = Literal["day", "week", "month"]

DEFAULT_TOP_N = 20
MAX_TOP_N = 100
MAX_EXPORT_ROWS = 100_000


def _db_is_sqlite() -> bool:
    url = (get_settings().DATABASE_URL or "").lower()
    return url.startswith("sqlite")


def clamp_top_n(top_n: int | None) -> int:
    n = top_n if top_n is not None else DEFAULT_TOP_N
    return max(1, min(int(n), MAX_TOP_N))


def parse_bool_str(v: str | None, default: bool = True) -> bool:
    """Parse include_city_reports style query strings."""
    if v is None:
        return default
    s = str(v).strip().lower()
    if s in ("1", "true", "yes", "on"):
        return True
    if s in ("0", "false", "no", "off"):
        return False
    return default


def resolve_range_exclusive(
    start_date: dt.date | None,
    end_date: dt.date | None,
    from_dt: dt.datetime | None,
    to_dt: dt.datetime | None,
) -> tuple[dt.datetime | None, dt.datetime | None]:
    """
    Return (start_naive_utc, end_exclusive_naive_utc) for datecreated filtering.
    If start_date/end_date provided, they win; else from_dt/to_dt (inclusive end for to_dt → +1 day exclusive).
    """
    if start_date is not None and end_date is not None:
        if start_date > end_date:
            raise ValueError("start_date cannot be after end_date")
        start_aware = dt.datetime.combine(start_date, dt.time.min, tzinfo=dt.timezone.utc)
        end_exclusive_aware = dt.datetime.combine(
            end_date + dt.timedelta(days=1), dt.time.min, tzinfo=dt.timezone.utc
        )
        return to_utc_naive(start_aware), to_utc_naive(end_exclusive_aware)

    start_naive = to_utc_naive(to_utc_aware(from_dt)) if from_dt else None
    if to_dt:
        to_a = to_utc_aware(to_dt)
        # inclusive calendar end of day if time is midnight? Treat to_dt as inclusive end-of-day UTC.
        if to_a and to_a.time() == dt.time.min and to_a.microsecond == 0:
            end_exclusive = to_a + dt.timedelta(days=1)
        else:
            end_exclusive = to_a + dt.timedelta(microseconds=1) if to_a else None
        end_naive = to_utc_naive(end_exclusive)
    else:
        end_naive = None
    if start_naive and end_naive and start_naive > end_naive:
        raise ValueError("start_date cannot be after end_date")
    return start_naive, end_naive


def incident_base_conds(
    start_naive: dt.datetime | None,
    end_exclusive_naive: dt.datetime | None,
    *,
    include_city_reports: bool = True,
    include_pending: bool = False,
    category_id: str | None = None,
) -> list:
    conds: list = [incidents_table.c.datedeleted.is_(None)]
    if start_naive is not None:
        conds.append(incidents_table.c.datecreated >= start_naive)
    if end_exclusive_naive is not None:
        conds.append(incidents_table.c.datecreated < end_exclusive_naive)
    if not include_city_reports:
        conds.append(incidents_table.c.iscityreport.is_(False))
    if not include_pending:
        conds.append(incidents_table.c.status != "0")
    if category_id:
        conds.append(incidents_table.c.incident_category_id == category_id)
    return conds


def incident_from_clause(reporter_district: str | None) -> tuple[Any, list]:
    """Base FROM: incidents alone, or incidents JOIN users when filtering by reporter district."""
    if reporter_district and str(reporter_district).strip():
        d = str(reporter_district).strip()
        j = incidents_table.join(
            users_table,
            sa.and_(
                incidents_table.c.createdby == users_table.c.id,
                users_table.c.datedeleted.is_(None),
            ),
        )
        return j, [users_table.c.district == d]
    return incidents_table, []


def _time_bucket_expr(granularity: Granularity):
    col = incidents_table.c.datecreated
    if _db_is_sqlite():
        if granularity == "day":
            return sa.func.strftime("%Y-%m-%d", col).label("bucket")
        if granularity == "month":
            return sa.func.strftime("%Y-%m", col).label("bucket")
        return sa.func.strftime("%Y-W%W", col).label("bucket")
    unit = {"day": "day", "week": "week", "month": "month"}[granularity]
    return sa.func.date_trunc(unit, col).label("bucket")


def _effective_role_id_column():
    """COALESCE(user_roles.role_id, users.role_id) for joined reporter."""
    return sa.func.coalesce(user_roles_table.c.role_id, users_table.c.role_id)


async def resolve_role_id_for_user_type(user_type: str | None) -> str | None:
    if not user_type or not str(user_type).strip():
        return None
    ut = str(user_type).strip().lower()
    row = await database.fetch_one(
        roles_table.select().where(
            sa.and_(
                roles_table.c.datedeleted.is_(None),
                sa.or_(
                    sa.func.lower(roles_table.c.id) == ut,
                    sa.func.lower(roles_table.c.name) == ut,
                ),
            )
        )
    )
    return str(row["id"]) if row else None


async def count_incidents(conds: list, from_clause: Any | None = None) -> int:
    # SQLAlchemy Table/Join objects cannot be used with `or` (bool clause is undefined).
    fc = incidents_table if from_clause is None else from_clause
    row = await database.fetch_one(sa.select(sa.func.count()).select_from(fc).where(sa.and_(*conds)))
    return int(row[0] or 0) if row else 0


# ----- High-level report builders -----


async def overview_kpis(
    start_naive: dt.datetime | None,
    end_exclusive_naive: dt.datetime | None,
    *,
    include_city_reports: bool = True,
    include_pending: bool = True,
    reporter_district: str | None = None,
) -> dict[str, Any]:
    from_clause, extra = incident_from_clause(reporter_district)
    base = incident_base_conds(
        start_naive,
        end_exclusive_naive,
        include_city_reports=include_city_reports,
        include_pending=include_pending,
    ) + extra
    total = await count_incidents(base, from_clause)
    by_status: dict[str, int] = {}
    for st in ("0", "1", "2", "3", "4"):
        c = base + [incidents_table.c.status == st]
        by_status[st] = await count_incidents(c, from_clause)
    city_reports = await count_incidents(
        base + [incidents_table.c.iscityreport.is_(True)], from_clause
    )
    emergency = await count_incidents(
        base + [incidents_table.c.isemergency.is_(True)], from_clause
    )
    res_stats = await resolution_time_stats(
        start_naive, end_exclusive_naive, include_city_reports=include_city_reports
    )
    return {
        "total_incidents": total,
        "by_status": by_status,
        "city_reports_in_scope": city_reports,
        "emergency_incidents": emergency,
        "avg_resolution_hours": res_stats["avg_resolution_hours"],
        "status_labels": {
            "0": "pending",
            "1": "live",
            "2": "resolved",
            "3": "rejected",
            "4": "archived",
        },
    }


async def incidents_by_category_rows(
    start_naive: dt.datetime | None,
    end_exclusive_naive: dt.datetime | None,
    *,
    include_city_reports: bool = True,
    include_pending: bool = False,
    top_n: int = DEFAULT_TOP_N,
    reporter_district: str | None = None,
    category_id: str | None = None,
) -> list[dict[str, Any]]:
    from_clause, extra = incident_from_clause(reporter_district)
    conds = incident_base_conds(
        start_naive,
        end_exclusive_naive,
        include_city_reports=include_city_reports,
        include_pending=include_pending,
        category_id=category_id,
    ) + extra
    join_stmt = from_clause.join(
        incident_categories_table,
        incidents_table.c.incident_category_id == incident_categories_table.c.id,
    )
    rows = await database.fetch_all(
        sa.select(
            incident_categories_table.c.id.label("category_id"),
            incident_categories_table.c.name.label("category_name"),
            sa.func.count().label("count"),
        )
        .select_from(join_stmt)
        .where(sa.and_(*conds))
        .group_by(incident_categories_table.c.id, incident_categories_table.c.name)
        .order_by(sa.func.count().desc())
        .limit(top_n)
    )
    return [
        {
            "category_id": r["category_id"],
            "label": r["category_name"],
            "value": int(r["count"]),
        }
        for r in rows
    ]


async def hotspots_rows(
    start_naive: dt.datetime | None,
    end_exclusive_naive: dt.datetime | None,
    *,
    include_city_reports: bool = True,
    include_pending: bool = False,
    top_n: int = DEFAULT_TOP_N,
    reporter_district: str | None = None,
) -> list[dict[str, Any]]:
    from_clause, extra = incident_from_clause(reporter_district)
    conds = incident_base_conds(
        start_naive,
        end_exclusive_naive,
        include_city_reports=include_city_reports,
        include_pending=include_pending,
    ) + extra
    conds.append(incidents_table.c.address.is_not(None))
    conds.append(incidents_table.c.address != "")
    rows = await database.fetch_all(
        sa.select(incidents_table.c.address.label("location_label"), sa.func.count().label("count"))
        .select_from(from_clause)
        .where(sa.and_(*conds))
        .group_by(incidents_table.c.address)
        .order_by(sa.func.count().desc())
        .limit(top_n)
    )
    out = []
    for r in rows:
        out.append(
            {
                "label": (r["location_label"] or "")[:500],
                "value": int(r["count"]),
                "address": r["location_label"],
            }
        )
    return out


async def hotspots_geo_rows(
    start_naive: dt.datetime | None,
    end_exclusive_naive: dt.datetime | None,
    *,
    include_city_reports: bool = True,
    include_pending: bool = False,
    top_n: int = DEFAULT_TOP_N,
    precision: int = 3,
    reporter_district: str | None = None,
) -> list[dict[str, Any]]:
    """Group by rounded lat/long for map clustering."""
    from_clause, extra = incident_from_clause(reporter_district)
    conds = incident_base_conds(
        start_naive,
        end_exclusive_naive,
        include_city_reports=include_city_reports,
        include_pending=include_pending,
    ) + extra
    conds.extend(
        [
            incidents_table.c.addresslat.is_not(None),
            incidents_table.c.addresslong.is_not(None),
        ]
    )
    factor = 10**precision
    lat_r = sa.func.round(incidents_table.c.addresslat * factor) / factor
    lng_r = sa.func.round(incidents_table.c.addresslong * factor) / factor
    rows = await database.fetch_all(
        sa.select(lat_r.label("lat"), lng_r.label("lng"), sa.func.count().label("count"))
        .select_from(from_clause)
        .where(sa.and_(*conds))
        .group_by(lat_r, lng_r)
        .order_by(sa.func.count().desc())
        .limit(top_n)
    )
    return [
        {
            "label": f"{float(r['lat']):.{precision}f},{float(r['lng']):.{precision}f}",
            "value": int(r["count"]),
            "lat": float(r["lat"]),
            "lng": float(r["lng"]),
            "incident_count": int(r["count"]),
        }
        for r in rows
    ]


async def time_series_rows(
    start_naive: dt.datetime | None,
    end_exclusive_naive: dt.datetime | None,
    granularity: Granularity,
    *,
    include_city_reports: bool = True,
    include_pending: bool = False,
    reporter_district: str | None = None,
) -> list[dict[str, Any]]:
    from_clause, extra = incident_from_clause(reporter_district)
    conds = incident_base_conds(
        start_naive,
        end_exclusive_naive,
        include_city_reports=include_city_reports,
        include_pending=include_pending,
    ) + extra
    bucket = _time_bucket_expr(granularity)
    rows = await database.fetch_all(
        sa.select(bucket, sa.func.count().label("count"))
        .select_from(from_clause)
        .where(sa.and_(*conds))
        .group_by(bucket)
        .order_by(bucket)
    )
    out = []
    for r in rows:
        b = r["bucket"]
        if isinstance(b, dt.datetime):
            label = b.date().isoformat() if granularity == "day" else b.isoformat()
        else:
            label = str(b)
        out.append({"label": label, "value": int(r["count"] or 0), "bucket": label})
    return out


def _resolution_seconds_expr():
    """Seconds between created and updated (resolved rows only)."""
    if _db_is_sqlite():
        return (
            sa.func.julianday(incidents_table.c.dateupdated)
            - sa.func.julianday(incidents_table.c.datecreated)
        ) * 86400.0
    return sa.func.extract("epoch", incidents_table.c.dateupdated - incidents_table.c.datecreated)


async def resolution_time_stats(
    start_naive: dt.datetime | None,
    end_exclusive_naive: dt.datetime | None,
    *,
    include_city_reports: bool = True,
) -> dict[str, Any]:
    conds = incident_base_conds(
        start_naive,
        end_exclusive_naive,
        include_city_reports=include_city_reports,
        include_pending=False,
    )
    conds.extend(
        [
            incidents_table.c.status == "2",
            incidents_table.c.dateupdated.is_not(None),
        ]
    )
    delta = _resolution_seconds_expr()
    row = await database.fetch_one(
        sa.select(
            sa.func.count().label("n"),
            sa.func.avg(delta).label("avg_sec"),
            sa.func.min(delta).label("min_sec"),
            sa.func.max(delta).label("max_sec"),
        )
        .select_from(incidents_table)
        .where(sa.and_(*conds))
    )
    n = int(row["n"] or 0) if row else 0
    avg_sec = float(row["avg_sec"] or 0) if row and row["avg_sec"] is not None else 0.0
    buckets = [
        ("under_1h", 0, 3600),
        ("1h_to_24h", 3600, 86400),
        ("1d_to_7d", 86400, 604800),
        ("over_7d", 604800, None),
    ]
    hist = []
    for name, lo, hi in buckets:
        c = list(conds) + [delta >= lo]
        if hi is not None:
            c.append(delta < hi)
        cr = await database.fetch_one(
            sa.select(sa.func.count()).select_from(incidents_table).where(sa.and_(*c))
        )
        hist.append({"label": name, "value": int(cr[0] or 0)})
    return {
        "resolved_count": n,
        "avg_resolution_seconds": round(avg_sec, 2),
        "avg_resolution_hours": round(avg_sec / 3600, 2) if n else 0.0,
        "min_resolution_seconds": float(row["min_sec"] or 0) if row and n else None,
        "max_resolution_seconds": float(row["max_sec"] or 0) if row and n else None,
        "distribution": hist,
    }


async def categories_performance_rows(
    start_naive: dt.datetime | None,
    end_exclusive_naive: dt.datetime | None,
    *,
    include_city_reports: bool = True,
    top_n: int = DEFAULT_TOP_N,
) -> list[dict[str, Any]]:
    """Per category: totals, resolved count, avg resolution hours."""
    conds = incident_base_conds(
        start_naive,
        end_exclusive_naive,
        include_city_reports=include_city_reports,
        include_pending=False,
    )
    join_stmt = incidents_table.join(
        incident_categories_table,
        incidents_table.c.incident_category_id == incident_categories_table.c.id,
    )
    delta = _resolution_seconds_expr()
    rows = await database.fetch_all(
        sa.select(
            incident_categories_table.c.id.label("category_id"),
            incident_categories_table.c.name.label("category_name"),
            sa.func.count().label("total"),
            sa.func.count()
            .filter(incidents_table.c.status == "2")
            .label("resolved"),
            sa.func.avg(
                sa.case(
                    (
                        sa.and_(
                            incidents_table.c.status == "2",
                            incidents_table.c.dateupdated.is_not(None),
                        ),
                        delta,
                    ),
                    else_=None,
                )
            ).label("avg_res_sec"),
        )
        .select_from(join_stmt)
        .where(sa.and_(*conds))
        .group_by(incident_categories_table.c.id, incident_categories_table.c.name)
        .order_by(sa.func.count().desc())
        .limit(top_n)
    )
    out = []
    for r in rows:
        total = int(r["total"] or 0)
        resolved = int(r["resolved"] or 0)
        avg_sec = float(r["avg_res_sec"] or 0) if r["avg_res_sec"] is not None else 0.0
        out.append(
            {
                "category_id": r["category_id"],
                "label": r["category_name"],
                "total": total,
                "resolved": resolved,
                "resolution_rate": round(resolved / total, 4) if total else 0.0,
                "avg_resolution_hours": round(avg_sec / 3600, 2) if resolved else None,
            }
        )
    return out


async def users_activity_rows(
    start_naive: dt.datetime | None,
    end_exclusive_naive: dt.datetime | None,
    *,
    role_id_filter: str | None = None,
    top_n: int = DEFAULT_TOP_N,
) -> list[dict[str, Any]]:
    """Incidents created per user (reporter) in window."""
    conds = incident_base_conds(
        start_naive,
        end_exclusive_naive,
        include_city_reports=True,
        include_pending=True,
    )
    conds.append(incidents_table.c.createdby.is_not(None))
    join_stmt = incidents_table.outerjoin(users_table, incidents_table.c.createdby == users_table.c.id)
    join_stmt = join_stmt.outerjoin(
        user_roles_table,
        sa.and_(
            user_roles_table.c.user_id == users_table.c.id,
            user_roles_table.c.datedeleted.is_(None),
        ),
    )
    role_col = _effective_role_id_column()
    if role_id_filter:
        conds.append(role_col == role_id_filter)

    rows = await database.fetch_all(
        sa.select(
            incidents_table.c.createdby.label("user_id"),
            users_table.c.full_name.label("full_name"),
            users_table.c.firstname.label("firstname"),
            users_table.c.lastothernames.label("lastothernames"),
            users_table.c.email.label("email"),
            sa.func.count().label("incidents_created"),
        )
        .select_from(join_stmt)
        .where(sa.and_(*conds, users_table.c.datedeleted.is_(None)))
        .group_by(
            incidents_table.c.createdby,
            users_table.c.full_name,
            users_table.c.firstname,
            users_table.c.lastothernames,
            users_table.c.email,
        )
        .order_by(sa.func.count().desc())
        .limit(top_n)
    )
    out = []
    for r in rows:
        name = (r["full_name"] or "").strip() or " ".join(
            p for p in [r["firstname"], r["lastothernames"]] if p
        ).strip()
        out.append(
            {
                "user_id": r["user_id"],
                "name": name or str(r["user_id"])[:8] + "…",
                "email": r["email"],
                "label": name or str(r["user_id"])[:8] + "…",
                "value": int(r["incidents_created"]),
                "incident_count": int(r["incidents_created"]),
            }
        )
    return out


async def users_activity_summary(
    start_naive: dt.datetime | None,
    end_exclusive_naive: dt.datetime | None,
    *,
    role_id_filter: str | None = None,
) -> dict[str, Any]:
    """User KPIs for the activity report: totals plus registrations per day in window."""
    eff = _effective_role_id_column()
    base_from = _users_from_effective_role()
    conds = [users_table.c.datedeleted.is_(None)]
    if role_id_filter:
        conds.append(eff == role_id_filter)

    total_row = await database.fetch_one(
        sa.select(sa.func.count(sa.distinct(users_table.c.id)))
        .select_from(base_from)
        .where(sa.and_(*conds))
    )
    active_row = await database.fetch_one(
        sa.select(sa.func.count(sa.distinct(users_table.c.id)))
        .select_from(base_from)
        .where(sa.and_(*conds, users_table.c.is_active.is_(True)))
    )

    reg_conds = list(conds)
    if start_naive is not None:
        reg_conds.append(users_table.c.datecreated >= start_naive)
    if end_exclusive_naive is not None:
        reg_conds.append(users_table.c.datecreated < end_exclusive_naive)
    reg_col = users_table.c.datecreated
    if _db_is_sqlite():
        bucket = sa.func.strftime("%Y-%m-%d", reg_col).label("bucket")
    else:
        bucket = sa.func.date_trunc("day", reg_col).label("bucket")
    reg_rows = await database.fetch_all(
        sa.select(bucket, sa.func.count(sa.distinct(users_table.c.id)).label("count"))
        .select_from(base_from)
        .where(sa.and_(*reg_conds))
        .group_by(bucket)
        .order_by(bucket)
    )
    trend = []
    for r in reg_rows:
        b = r["bucket"]
        label = b.date().isoformat() if isinstance(b, dt.datetime) else str(b)
        trend.append({"date": label, "count": int(r["count"] or 0)})

    return {
        "total_users": int(total_row[0] or 0) if total_row else 0,
        "active_users": int(active_row[0] or 0) if active_row else 0,
        "registration_trend": trend,
    }


def _previous_window(
    start_naive: dt.datetime | None, end_exclusive_naive: dt.datetime | None
) -> tuple[dt.datetime | None, dt.datetime | None]:
    if start_naive is None or end_exclusive_naive is None:
        return None, None
    length = end_exclusive_naive - start_naive
    prev_end = start_naive
    prev_start = start_naive - length
    return prev_start, prev_end


async def frequency_by_category_rows(
    start_naive: dt.datetime | None,
    end_exclusive_naive: dt.datetime | None,
    *,
    include_city_reports: bool = True,
    include_pending: bool = False,
    top_n: int = DEFAULT_TOP_N,
    reporter_district: str | None = None,
    category_id: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    current = await incidents_by_category_rows(
        start_naive,
        end_exclusive_naive,
        include_city_reports=include_city_reports,
        include_pending=include_pending,
        top_n=top_n,
        reporter_district=reporter_district,
        category_id=category_id,
    )
    ps, pe = _previous_window(start_naive, end_exclusive_naive)
    prev_rows = await incidents_by_category_rows(
        ps,
        pe,
        include_city_reports=include_city_reports,
        include_pending=include_pending,
        top_n=500,
        reporter_district=reporter_district,
        category_id=category_id,
    )
    prev_map = {r["category_id"]: r["value"] for r in prev_rows}
    total_cur = sum(r["value"] for r in current)
    enriched = []
    for r in current:
        cid = r["category_id"]
        pv = prev_map.get(cid, 0)
        cv = r["value"]
        delta = cv - pv
        pct_prev = ((delta / pv) * 100.0) if pv else (100.0 if cv else 0.0)
        share = (cv / total_cur) if total_cur else 0.0
        enriched.append(
            {
                **r,
                "previous_period_count": pv,
                "delta_vs_previous": delta,
                "pct_change_vs_previous": round(pct_prev, 2),
                "share_of_total": round(share, 4),
            }
        )
    summary = {
        "total_in_period": total_cur,
        "previous_window_available": ps is not None,
    }
    return enriched, summary


async def frequency_by_subcategory_rows(
    start_naive: dt.datetime | None,
    end_exclusive_naive: dt.datetime | None,
    *,
    include_city_reports: bool = True,
    include_pending: bool = False,
    top_n: int = DEFAULT_TOP_N,
    category_id: str | None = None,
    reporter_district: str | None = None,
) -> list[dict[str, Any]]:
    from_clause, extra = incident_from_clause(reporter_district)
    conds = incident_base_conds(
        start_naive,
        end_exclusive_naive,
        include_city_reports=include_city_reports,
        include_pending=include_pending,
    ) + extra
    join_stmt = from_clause.join(
        incident_categories_table,
        incidents_table.c.incident_category_id == incident_categories_table.c.id,
    )
    conds.append(incident_categories_table.c.parent_category_id.is_not(None))
    if category_id:
        conds.append(incident_categories_table.c.parent_category_id == category_id)
    rows = await database.fetch_all(
        sa.select(
            incident_categories_table.c.id.label("subcategory_id"),
            incident_categories_table.c.name.label("subcategory_name"),
            incident_categories_table.c.parent_category_id.label("parent_id"),
            sa.func.count().label("count"),
        )
        .select_from(join_stmt)
        .where(sa.and_(*conds))
        .group_by(
            incident_categories_table.c.id,
            incident_categories_table.c.name,
            incident_categories_table.c.parent_category_id,
        )
        .order_by(sa.func.count().desc())
        .limit(top_n)
    )
    return [
        {
            "subcategory_id": r["subcategory_id"],
            "parent_category_id": r["parent_id"],
            "label": r["subcategory_name"],
            "value": int(r["count"]),
        }
        for r in rows
    ]


async def repeat_locations_rows(
    start_naive: dt.datetime | None,
    end_exclusive_naive: dt.datetime | None,
    *,
    include_city_reports: bool = True,
    include_pending: bool = False,
    top_n: int = DEFAULT_TOP_N,
    min_distinct_incidents: int = 2,
    reporter_district: str | None = None,
) -> list[dict[str, Any]]:
    from_clause, extra = incident_from_clause(reporter_district)
    conds = incident_base_conds(
        start_naive,
        end_exclusive_naive,
        include_city_reports=include_city_reports,
        include_pending=include_pending,
    ) + extra
    conds.append(incidents_table.c.address.is_not(None))
    conds.append(incidents_table.c.address != "")
    having = sa.func.count() >= min_distinct_incidents
    rows = await database.fetch_all(
        sa.select(incidents_table.c.address.label("address"), sa.func.count().label("incident_count"))
        .select_from(from_clause)
        .where(sa.and_(*conds))
        .group_by(incidents_table.c.address)
        .having(having)
        .order_by(sa.func.count().desc())
        .limit(top_n)
    )
    return [
        {
            "label": (r["address"] or "")[:500],
            "address": r["address"],
            "incident_count": int(r["incident_count"]),
            "value": int(r["incident_count"]),
        }
        for r in rows
    ]


def _hash_reporter(user_id: str, salt: str) -> str:
    h = hashlib.sha256(f"{salt}:{user_id}".encode()).hexdigest()[:16]
    return f"rpt_{h}"


async def frequency_by_reporter_rows(
    start_naive: dt.datetime | None,
    end_exclusive_naive: dt.datetime | None,
    *,
    min_count_threshold: int = 5,
    top_n: int = DEFAULT_TOP_N,
    hash_salt: str = "reporter",
) -> list[dict[str, Any]]:
    """Privacy: only rows meeting min_count_threshold; pseudonymous bucket ids."""
    conds = incident_base_conds(
        start_naive,
        end_exclusive_naive,
        include_city_reports=True,
        include_pending=True,
    )
    conds.append(incidents_table.c.createdby.is_not(None))
    rows = await database.fetch_all(
        sa.select(incidents_table.c.createdby.label("user_id"), sa.func.count().label("cnt"))
        .where(sa.and_(*conds))
        .group_by(incidents_table.c.createdby)
        .having(sa.func.count() >= min_count_threshold)
        .order_by(sa.func.count().desc())
        .limit(top_n)
    )
    return [
        {
            "reporter_bucket": _hash_reporter(str(r["user_id"]), hash_salt),
            "label": _hash_reporter(str(r["user_id"]), hash_salt),
            "value": int(r["cnt"]),
            "incident_count": int(r["cnt"]),
        }
        for r in rows
    ]


async def frequency_by_hour_rows(
    start_naive: dt.datetime | None,
    end_exclusive_naive: dt.datetime | None,
    *,
    include_city_reports: bool = True,
    include_pending: bool = False,
    field: Literal["created", "resolved"] = "created",
) -> list[dict[str, Any]]:
    conds = incident_base_conds(
        start_naive,
        end_exclusive_naive,
        include_city_reports=include_city_reports,
        include_pending=include_pending,
    )
    if field == "resolved":
        conds.extend([incidents_table.c.status == "2", incidents_table.c.dateupdated.is_not(None)])
        col = incidents_table.c.dateupdated
    else:
        col = incidents_table.c.datecreated
    if _db_is_sqlite():
        hour_expr = sa.cast(sa.func.strftime("%H", col), sa.Integer).label("hr")
    else:
        hour_expr = sa.cast(sa.extract("hour", col), sa.Integer).label("hr")
    rows = await database.fetch_all(
        sa.select(hour_expr, sa.func.count().label("cnt"))
        .select_from(incidents_table)
        .where(sa.and_(*conds))
        .group_by(hour_expr)
        .order_by(hour_expr)
    )
    return [{"label": f"{int(r['hr']):02d}:00", "hour": int(r["hr"]), "value": int(r["cnt"])} for r in rows]


async def frequency_by_dow_rows(
    start_naive: dt.datetime | None,
    end_exclusive_naive: dt.datetime | None,
    *,
    include_city_reports: bool = True,
    include_pending: bool = False,
    field: Literal["created", "resolved"] = "created",
) -> list[dict[str, Any]]:
    conds = incident_base_conds(
        start_naive,
        end_exclusive_naive,
        include_city_reports=include_city_reports,
        include_pending=include_pending,
    )
    if field == "resolved":
        conds.extend([incidents_table.c.status == "2", incidents_table.c.dateupdated.is_not(None)])
        col = incidents_table.c.dateupdated
    else:
        col = incidents_table.c.datecreated
    if _db_is_sqlite():
        dow = sa.cast(sa.func.strftime("%w", col), sa.Integer).label("dow")
    else:
        dow = sa.cast(sa.extract("dow", col), sa.Integer).label("dow")
    rows = await database.fetch_all(
        sa.select(dow, sa.func.count().label("cnt"))
        .select_from(incidents_table)
        .where(sa.and_(*conds))
        .group_by(dow)
        .order_by(dow)
    )
    names = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
    out = []
    for r in rows:
        d = int(r["dow"])
        out.append({"label": names[d % 7], "day_of_week": d, "value": int(r["cnt"])})
    return out


async def trending_categories_rows(
    start_naive: dt.datetime | None,
    end_exclusive_naive: dt.datetime | None,
    *,
    include_city_reports: bool = True,
    include_pending: bool = False,
    top_n: int = DEFAULT_TOP_N,
    reporter_district: str | None = None,
) -> list[dict[str, Any]]:
    enriched, _ = await frequency_by_category_rows(
        start_naive,
        end_exclusive_naive,
        include_city_reports=include_city_reports,
        include_pending=include_pending,
        top_n=500,
        reporter_district=reporter_district,
    )
    enriched.sort(key=lambda x: x.get("delta_vs_previous", 0), reverse=True)
    return enriched[:top_n]


def chart_block(
    chart_type: str,
    x_key: str,
    series: list[dict[str, Any]],
    *,
    hint: str | None = None,
) -> dict[str, Any]:
    block: dict[str, Any] = {
        "type": chart_type,
        "x_key": x_key,
        "series": series,
    }
    if hint:
        block["chart_hint"] = hint
    return {"chart": block}


def ensure_export_row_cap(row_count: int, max_rows: int = MAX_EXPORT_ROWS) -> None:
    if row_count > max_rows:
        raise ValueError(f"Result has {row_count} rows; max export is {max_rows}. Narrow the date range.")


# ----- User rollups (effective role = COALESCE(user_roles.role_id, users.role_id)) -----


def _users_from_effective_role() -> Any:
    return users_table.outerjoin(
        user_roles_table,
        sa.and_(
            user_roles_table.c.user_id == users_table.c.id,
            user_roles_table.c.datedeleted.is_(None),
        ),
    )


async def count_users_by_effective_role(role_id: str) -> int:
    """Distinct active users whose effective role matches ``role_id``."""
    eff = _effective_role_id_column()
    row = await database.fetch_one(
        sa.select(sa.func.count(sa.distinct(users_table.c.id)))
        .select_from(_users_from_effective_role())
        .where(sa.and_(users_table.c.datedeleted.is_(None), eff == role_id))
    )
    return int(row[0] or 0) if row else 0


async def count_users_by_effective_role_active_since(role_id: str, since_naive: dt.datetime) -> int:
    eff = _effective_role_id_column()
    row = await database.fetch_one(
        sa.select(sa.func.count(sa.distinct(users_table.c.id)))
        .select_from(_users_from_effective_role())
        .where(
            sa.and_(
                users_table.c.datedeleted.is_(None),
                eff == role_id,
                users_table.c.last_auth_at.is_not(None),
                users_table.c.last_auth_at >= since_naive,
            )
        )
    )
    return int(row[0] or 0) if row else 0


# ----- Incident engagement (views / likes / dislikes) -----


def _engagement_conds(
    start_naive: dt.datetime | None,
    end_exclusive_naive: dt.datetime | None,
    *,
    include_city_reports: bool = True,
    include_pending: bool = False,
    city_report_only: bool | None = None,
) -> list:
    if city_report_only is True:
        conds = incident_base_conds(
            start_naive,
            end_exclusive_naive,
            include_city_reports=True,
            include_pending=include_pending,
        )
        conds.append(incidents_table.c.iscityreport.is_(True))
        return conds
    if city_report_only is False:
        conds = incident_base_conds(
            start_naive,
            end_exclusive_naive,
            include_city_reports=True,
            include_pending=include_pending,
        )
        conds.append(incidents_table.c.iscityreport.is_(False))
        return conds
    return incident_base_conds(
        start_naive,
        end_exclusive_naive,
        include_city_reports=include_city_reports,
        include_pending=include_pending,
    )


async def incident_engagement_summary(
    start_naive: dt.datetime | None,
    end_exclusive_naive: dt.datetime | None,
    *,
    include_city_reports: bool = True,
    include_pending: bool = False,
    city_report_only: bool | None = None,
) -> dict[str, Any]:
    conds = _engagement_conds(
        start_naive,
        end_exclusive_naive,
        include_city_reports=include_city_reports,
        include_pending=include_pending,
        city_report_only=city_report_only,
    )
    row = await database.fetch_one(
        sa.select(
            sa.func.count().label("incident_count"),
            sa.func.coalesce(sa.func.sum(incidents_table.c.views_count), 0).label("total_views"),
            sa.func.coalesce(sa.func.sum(incidents_table.c.likes_count), 0).label("total_likes"),
            sa.func.coalesce(sa.func.sum(incidents_table.c.dislikes_count), 0).label("total_dislikes"),
        )
        .select_from(incidents_table)
        .where(sa.and_(*conds))
    )
    if not row:
        return {
            "incident_count": 0,
            "total_views": 0,
            "total_likes": 0,
            "total_dislikes": 0,
            "net_sentiment": 0,
        }
    n = int(row["incident_count"] or 0)
    tv = int(row["total_views"] or 0)
    tl = int(row["total_likes"] or 0)
    td = int(row["total_dislikes"] or 0)
    return {
        "incident_count": n,
        "total_views": tv,
        "total_likes": tl,
        "total_dislikes": td,
        "net_sentiment": tl - td,
        "avg_views_per_incident": round(tv / n, 2) if n else 0.0,
    }


async def incident_engagement_by_incident_rows(
    start_naive: dt.datetime | None,
    end_exclusive_naive: dt.datetime | None,
    *,
    include_city_reports: bool = True,
    include_pending: bool = False,
    city_report_only: bool | None = None,
    top_n: int = 50,
    order_by: Literal["views", "likes", "dislikes", "created"] = "views",
) -> list[dict[str, Any]]:
    conds = _engagement_conds(
        start_naive,
        end_exclusive_naive,
        include_city_reports=include_city_reports,
        include_pending=include_pending,
        city_report_only=city_report_only,
    )
    order_col = {
        "views": incidents_table.c.views_count,
        "likes": incidents_table.c.likes_count,
        "dislikes": incidents_table.c.dislikes_count,
        "created": incidents_table.c.datecreated,
    }[order_by]
    tn = clamp_top_n(top_n)
    rows = await database.fetch_all(
        sa.select(
            incidents_table.c.id,
            incidents_table.c.name,
            incidents_table.c.views_count,
            incidents_table.c.likes_count,
            incidents_table.c.dislikes_count,
            incidents_table.c.iscityreport,
            incidents_table.c.status,
            incidents_table.c.incident_category_id,
            incidents_table.c.datecreated,
        )
        .where(sa.and_(*conds))
        .order_by(order_col.desc(), incidents_table.c.id.asc())
        .limit(tn)
    )
    return [
        {
            "incident_id": str(r["id"]),
            "name": str(r["name"]),
            "views_count": int(r["views_count"] or 0),
            "likes_count": int(r["likes_count"] or 0),
            "dislikes_count": int(r["dislikes_count"] or 0),
            "iscityreport": bool(r["iscityreport"]),
            "status": str(r["status"]) if r["status"] is not None else None,
            "incident_category_id": str(r["incident_category_id"]),
            "datecreated": r["datecreated"].isoformat() if r["datecreated"] else None,
            "net_sentiment": int(r["likes_count"] or 0) - int(r["dislikes_count"] or 0),
        }
        for r in rows
    ]


async def count_incidents_for_engagement_export(
    start_naive: dt.datetime | None,
    end_exclusive_naive: dt.datetime | None,
    *,
    include_city_reports: bool = True,
    include_pending: bool = False,
    city_report_only: bool | None = None,
) -> int:
    conds = _engagement_conds(
        start_naive,
        end_exclusive_naive,
        include_city_reports=include_city_reports,
        include_pending=include_pending,
        city_report_only=city_report_only,
    )
    return await count_incidents(conds)


async def incident_engagement_export_rows(
    start_naive: dt.datetime | None,
    end_exclusive_naive: dt.datetime | None,
    *,
    include_city_reports: bool = True,
    include_pending: bool = False,
    city_report_only: bool | None = None,
    order_by: Literal["views", "likes", "dislikes", "created"] = "views",
    limit: int = MAX_EXPORT_ROWS,
) -> list[dict[str, Any]]:
    conds = _engagement_conds(
        start_naive,
        end_exclusive_naive,
        include_city_reports=include_city_reports,
        include_pending=include_pending,
        city_report_only=city_report_only,
    )
    order_col = {
        "views": incidents_table.c.views_count,
        "likes": incidents_table.c.likes_count,
        "dislikes": incidents_table.c.dislikes_count,
        "created": incidents_table.c.datecreated,
    }[order_by]
    lim = max(1, min(int(limit), MAX_EXPORT_ROWS))
    rows = await database.fetch_all(
        sa.select(
            incidents_table.c.id,
            incidents_table.c.name,
            incidents_table.c.views_count,
            incidents_table.c.likes_count,
            incidents_table.c.dislikes_count,
            incidents_table.c.iscityreport,
            incidents_table.c.status,
            incidents_table.c.incident_category_id,
            incidents_table.c.datecreated,
        )
        .where(sa.and_(*conds))
        .order_by(order_col.desc(), incidents_table.c.id.asc())
        .limit(lim)
    )
    return [
        {
            "incident_id": str(r["id"]),
            "name": str(r["name"]),
            "views_count": int(r["views_count"] or 0),
            "likes_count": int(r["likes_count"] or 0),
            "dislikes_count": int(r["dislikes_count"] or 0),
            "iscityreport": bool(r["iscityreport"]),
            "status": str(r["status"]) if r["status"] is not None else None,
            "incident_category_id": str(r["incident_category_id"]),
            "datecreated": r["datecreated"].isoformat() if r["datecreated"] else None,
            "net_sentiment": int(r["likes_count"] or 0) - int(r["dislikes_count"] or 0),
        }
        for r in rows
    ]


async def incident_feedback_by_category_rows(
    start_naive: dt.datetime | None,
    end_exclusive_naive: dt.datetime | None,
    *,
    include_city_reports: bool = True,
    include_pending: bool = False,
    city_report_only: bool | None = None,
    top_n: int | None = None,
) -> list[dict[str, Any]]:
    conds = _engagement_conds(
        start_naive,
        end_exclusive_naive,
        include_city_reports=include_city_reports,
        include_pending=include_pending,
        city_report_only=city_report_only,
    )
    join_stmt = incidents_table.join(
        incident_categories_table,
        incidents_table.c.incident_category_id == incident_categories_table.c.id,
    )
    likes_sum = sa.func.coalesce(sa.func.sum(incidents_table.c.likes_count), 0)
    dislikes_sum = sa.func.coalesce(sa.func.sum(incidents_table.c.dislikes_count), 0)
    q = (
        sa.select(
            incident_categories_table.c.id.label("category_id"),
            incident_categories_table.c.name.label("category_name"),
            sa.func.count().label("incident_count"),
            likes_sum.label("total_likes"),
            dislikes_sum.label("total_dislikes"),
        )
        .select_from(join_stmt)
        .where(sa.and_(*conds))
        .group_by(incident_categories_table.c.id, incident_categories_table.c.name)
        .order_by((likes_sum + dislikes_sum).desc())
    )
    if top_n is not None:
        q = q.limit(clamp_top_n(top_n))
    rows = await database.fetch_all(q)
    out: list[dict[str, Any]] = []
    for r in rows:
        tl = int(r["total_likes"] or 0)
        td = int(r["total_dislikes"] or 0)
        out.append(
            {
                "category_id": str(r["category_id"]),
                "label": str(r["category_name"]),
                "category_name": str(r["category_name"]),
                "incident_count": int(r["incident_count"] or 0),
                "total_likes": tl,
                "total_dislikes": td,
                "net_sentiment": tl - td,
            }
        )
    return out


async def incident_feedback_summary_extra(
    start_naive: dt.datetime | None,
    end_exclusive_naive: dt.datetime | None,
    *,
    include_city_reports: bool = True,
    include_pending: bool = False,
    city_report_only: bool | None = None,
) -> dict[str, Any]:
    """Counts of incidents that received at least one like or dislike (counters > 0)."""
    conds = _engagement_conds(
        start_naive,
        end_exclusive_naive,
        include_city_reports=include_city_reports,
        include_pending=include_pending,
        city_report_only=city_report_only,
    )
    row_l = await database.fetch_one(
        sa.select(sa.func.count())
        .select_from(incidents_table)
        .where(sa.and_(*conds, incidents_table.c.likes_count > 0))
    )
    row_d = await database.fetch_one(
        sa.select(sa.func.count())
        .select_from(incidents_table)
        .where(sa.and_(*conds, incidents_table.c.dislikes_count > 0))
    )
    row_any = await database.fetch_one(
        sa.select(sa.func.count())
        .select_from(incidents_table)
        .where(
            sa.and_(
                *conds,
                sa.or_(
                    incidents_table.c.likes_count > 0,
                    incidents_table.c.dislikes_count > 0,
                ),
            )
        )
    )
    return {
        "incidents_with_any_reaction": int(row_any[0] or 0) if row_any else 0,
        "incidents_with_likes": int(row_l[0] or 0) if row_l else 0,
        "incidents_with_dislikes": int(row_d[0] or 0) if row_d else 0,
    }
