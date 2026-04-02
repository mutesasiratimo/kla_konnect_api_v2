import csv
import datetime as dt
import io

import sqlalchemy as sa
from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import Response
from pydantic import BaseModel

from app.api.v2.endpoints.revenue import _build_subcategory_compliance_summary, _is_stream_compliant
from app.core.datetime_utils import to_utc_aware, to_utc_naive, utc_now
from app.db.database import database
from app.models.incident import incident_categories_table, incidents_table
from app.models.revenue import revenue_streams_table
from app.models.user import users_table


router = APIRouter(prefix="/analytics", tags=["analytics"])


class DashboardTotals(BaseModel):
    total_registered: int
    total_compliant: int
    total_uncompliant: int
    total_revenue_collected: float
    total_arrears: float
    overall_compliance_rate: float


class DashboardIncidentStats(BaseModel):
    total: int
    pending: int
    live: int
    resolved: int
    archived: int
    rejected: int


class DashboardUserStats(BaseModel):
    total: int
    active_last_30_days: int


class DashboardRevenueStreamStats(BaseModel):
    total: int
    compliant: int
    pending: int


def _validate_date_range(from_date: dt.datetime | None, to_date: dt.datetime | None) -> None:
    if from_date and to_date and from_date > to_date:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="from_date cannot be after to_date.")


def _incident_filters(
    from_date: dt.datetime | None,
    to_date: dt.datetime | None,
    is_city_report: bool | None = None,
    include_pending: bool = False,
):
    conds = [incidents_table.c.datedeleted.is_(None)]
    if from_date is not None:
        conds.append(incidents_table.c.datecreated >= to_utc_naive(to_utc_aware(from_date)))
    if to_date is not None:
        conds.append(incidents_table.c.datecreated <= to_utc_naive(to_utc_aware(to_date)))
    if is_city_report is not None:
        conds.append(incidents_table.c.iscityreport.is_(is_city_report))
    if not include_pending:
        conds.append(incidents_table.c.status != "0")
    return conds


@router.get("/dashboard/subscriptions/summary")
async def dashboard_subscriptions_summary(
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    as_of: dt.datetime | None = Query(None),
) -> dict:
    _validate_date_range(from_date, to_date)
    rows = await _build_subcategory_compliance_summary(from_date=from_date, to_date=to_date, at_time=as_of)
    total_registered = sum(r.total_registered for r in rows)
    total_compliant = sum(r.total_compliant for r in rows)
    total_uncompliant = sum(r.total_uncompliant for r in rows)
    total_revenue_collected = round(sum(r.revenue_collected for r in rows), 2)
    total_arrears = round(sum(r.arrears for r in rows), 2)
    overall_compliance_rate = round((total_compliant / total_registered) * 100, 2) if total_registered else 0.0
    return {
        "totals": DashboardTotals(
            total_registered=total_registered,
            total_compliant=total_compliant,
            total_uncompliant=total_uncompliant,
            total_revenue_collected=total_revenue_collected,
            total_arrears=total_arrears,
            overall_compliance_rate=overall_compliance_rate,
        ),
        "by_subcategory": rows,
    }


@router.get("/charts/subscriptions/compliance-by-subcategory")
async def chart_compliance_by_subcategory(
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    as_of: dt.datetime | None = Query(None),
) -> dict:
    _validate_date_range(from_date, to_date)
    rows = await _build_subcategory_compliance_summary(from_date=from_date, to_date=to_date, at_time=as_of)
    return {
        "labels": [r.subcategory_name for r in rows],
        "series": {
            "registered": [r.total_registered for r in rows],
            "compliant": [r.total_compliant for r in rows],
            "uncompliant": [r.total_uncompliant for r in rows],
            "compliance_rate": [r.compliance_rate for r in rows],
            "revenue_collected": [r.revenue_collected for r in rows],
            "arrears": [r.arrears for r in rows],
        },
    }


@router.get("/export/subscriptions")
async def export_subscriptions_summary(
    format: str = Query("json", pattern="^(json|csv)$"),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    as_of: dt.datetime | None = Query(None),
):
    _validate_date_range(from_date, to_date)
    rows = await _build_subcategory_compliance_summary(from_date=from_date, to_date=to_date, at_time=as_of)
    if format == "json":
        return {"items": rows, "count": len(rows)}

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "subcategory_id",
            "subcategory_name",
            "total_registered",
            "total_compliant",
            "total_uncompliant",
            "compliance_rate",
            "revenue_collected",
            "arrears",
        ]
    )
    for r in rows:
        writer.writerow(
            [
                r.subcategory_id,
                r.subcategory_name,
                r.total_registered,
                r.total_compliant,
                r.total_uncompliant,
                r.compliance_rate,
                r.revenue_collected,
                r.arrears,
            ]
        )
    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=subscriptions-summary.csv"},
    )


@router.get("/dashboard-summary-stats")
async def dashboard_summary_stats(
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    as_of: dt.datetime | None = Query(None),
    iscityreport: bool | None = Query(None, description="Filter incidents by city-report flag."),
) -> dict:
    _validate_date_range(from_date, to_date)
    as_of_dt = to_utc_aware(as_of) if as_of else utc_now()

    # Incidents status mapping:
    # 0=pending/draft, 1=live/open, 2=resolved, 3=rejected, 4=archived
    # Dashboard includes pending to reflect queue/backlog.
    incident_conds = _incident_filters(from_date, to_date, iscityreport, include_pending=True)
    incident_base = sa.and_(*incident_conds)
    total_row = await database.fetch_one(sa.select(sa.func.count()).select_from(incidents_table).where(incident_base))
    total_incidents = int(total_row[0]) if total_row and total_row[0] is not None else 0

    status_counts = {"0": 0, "1": 0, "2": 0, "3": 0, "4": 0}
    for st in ("0", "1", "2", "3", "4"):
        row = await database.fetch_one(
            sa.select(sa.func.count())
            .select_from(incidents_table)
            .where(sa.and_(incident_base, incidents_table.c.status == st))
        )
        status_counts[st] = int(row[0]) if row and row[0] is not None else 0

    incidents_obj = DashboardIncidentStats(
        total=total_incidents,
        pending=status_counts["0"],
        live=status_counts["1"],
        resolved=status_counts["2"],
        archived=status_counts["4"],
        rejected=status_counts["3"],
    )

    # Users
    user_conds = [users_table.c.datedeleted.is_(None)]
    total_users_row = await database.fetch_one(sa.select(sa.func.count()).select_from(users_table).where(sa.and_(*user_conds)))
    total_users = int(total_users_row[0]) if total_users_row and total_users_row[0] is not None else 0
    active_cutoff = to_utc_naive(as_of_dt - dt.timedelta(days=30))
    active_row = await database.fetch_one(
        sa.select(sa.func.count()).select_from(users_table).where(
            sa.and_(
                users_table.c.datedeleted.is_(None),
                users_table.c.last_auth_at.is_not(None),
                users_table.c.last_auth_at >= active_cutoff,
            )
        )
    )
    active_users = int(active_row[0]) if active_row and active_row[0] is not None else 0
    users_obj = DashboardUserStats(total=total_users, active_last_30_days=active_users)

    # Revenue streams
    stream_conds = [revenue_streams_table.c.datedeleted.is_(None)]
    if from_date is not None:
        stream_conds.append(revenue_streams_table.c.datecreated >= to_utc_naive(to_utc_aware(from_date)))
    if to_date is not None:
        stream_conds.append(revenue_streams_table.c.datecreated <= to_utc_naive(to_utc_aware(to_date)))
    streams = await database.fetch_all(revenue_streams_table.select().where(sa.and_(*stream_conds)))
    total_streams = len(streams)
    compliant = 0
    for s in streams:
        _, is_compliant, _, _ = await _is_stream_compliant(
            s["id"], from_date=from_date, to_date=to_date, at_time=as_of_dt
        )
        if is_compliant:
            compliant += 1
    if "status" in revenue_streams_table.c.keys():
        pending_row = await database.fetch_one(
            sa.select(sa.func.count()).select_from(revenue_streams_table).where(
                sa.and_(*stream_conds, revenue_streams_table.c.status == "0")
            )
        )
        pending_streams = int(pending_row[0]) if pending_row and pending_row[0] is not None else 0
    else:
        pending_streams = max(total_streams - compliant, 0)
    streams_obj = DashboardRevenueStreamStats(total=total_streams, compliant=compliant, pending=pending_streams)

    return {
        "incidents": incidents_obj,
        "users": users_obj,
        "revenue_streams": streams_obj,
        "meta": {
            "as_of": as_of_dt.isoformat(),
            "incident_status_mapping": {
                "0": "pending",
                "1": "live",
                "2": "resolved",
                "3": "rejected",
                "4": "archived",
            },
        },
    }


@router.get("/incidents-vs-time")
async def incidents_vs_time(
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    as_of: dt.datetime | None = Query(None),
    iscityreport: bool | None = Query(None, description="Filter incidents by city-report flag."),
    include_pending: bool = Query(False, description="Include pending/draft incidents (status=0). Default false."),
) -> dict:
    _validate_date_range(from_date, to_date)
    as_of_dt = to_utc_aware(as_of) if as_of else utc_now()
    year = as_of_dt.year
    conds = _incident_filters(from_date, to_date, iscityreport, include_pending=include_pending)

    monthly = []
    for m in range(1, 13):
        row = await database.fetch_one(
            sa.select(sa.func.count()).select_from(incidents_table).where(
                sa.and_(
                    *conds,
                    sa.extract("year", incidents_table.c.datecreated) == year,
                    sa.extract("month", incidents_table.c.datecreated) == m,
                )
            )
        )
        monthly.append({"month": dt.date(year, m, 1).strftime("%b"), "count": int(row[0] or 0)})

    quarters = []
    quarter_ranges = [(1, 3), (4, 6), (7, 9), (10, 12)]
    for idx, (start_m, end_m) in enumerate(quarter_ranges, start=1):
        row = await database.fetch_one(
            sa.select(sa.func.count()).select_from(incidents_table).where(
                sa.and_(
                    *conds,
                    sa.extract("year", incidents_table.c.datecreated) == year,
                    sa.extract("month", incidents_table.c.datecreated) >= start_m,
                    sa.extract("month", incidents_table.c.datecreated) <= end_m,
                )
            )
        )
        quarters.append({"quarter": f"Q{idx}", "count": int(row[0] or 0)})

    annual_rows = await database.fetch_all(
        sa.select(
            sa.extract("year", incidents_table.c.datecreated).label("yr"),
            sa.func.count().label("count"),
        )
        .where(sa.and_(*conds))
        .group_by(sa.extract("year", incidents_table.c.datecreated))
        .order_by(sa.extract("year", incidents_table.c.datecreated))
    )
    annual = [{"year": int(r["yr"]), "count": int(r["count"])} for r in annual_rows]

    return {
        "monthly_this_year": monthly,
        "quarterly_this_year": quarters,
        "annual": annual,
        "meta": {"year": year, "as_of": as_of_dt.isoformat()},
    }


@router.get("/incidents-by-category")
async def incidents_by_category(
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    iscityreport: bool = Query(False, description="Filter incidents by city-report flag."),
    include_pending: bool = Query(False, description="Include pending/draft incidents (status=0). Default false."),
) -> dict:
    _validate_date_range(from_date, to_date)
    conds = _incident_filters(from_date, to_date, iscityreport, include_pending=include_pending)
    join_stmt = incidents_table.join(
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
    )
    items = [
        {"category_id": r["category_id"], "label": r["category_name"], "count": int(r["count"])}
        for r in rows
    ]
    return {"items": items, "total_categories": len(items)}
