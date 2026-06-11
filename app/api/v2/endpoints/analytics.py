import csv
import datetime as dt
import hashlib
import io
from typing import Any, Literal

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from pydantic import BaseModel

from app.auth.deps import get_current_user_id
from app.core.config import get_settings
from app.core.datetime_utils import to_utc_aware, to_utc_naive, utc_now
from app.db.database import database
from app.models.incident import incident_categories_table, incidents_table
from app.models.user import users_table
from app.services import analytics_incidents as inc_an


router = APIRouter(prefix="/analytics", tags=["analytics"])

CHART_COLOR_PRIMARY = "#227032"
DEFAULT_GRANULARITY: Literal["day", "week", "month"] = "day"


def _csv_attachment(content: str, filename: str, bom: bool = True) -> Response:
    body = ("\ufeff" + content) if bom else content
    return Response(
        content=body.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _xlsx_attachment(
    rows: list[list[Any]],
    filename: str,
    header_rows: set[int] | None = None,
) -> Response:
    """Build an .xlsx attachment. Rows listed in ``header_rows`` (default: first row) are bold."""
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    bold_rows = header_rows if header_rows is not None else {0}
    wb = Workbook()
    ws = wb.active
    ws.title = "Report"
    bold = Font(bold=True)
    col_widths: dict[int, int] = {}
    for i, row in enumerate(rows):
        ws.append(row)
        for j, cell_value in enumerate(row):
            width = len(str(cell_value)) if cell_value is not None else 0
            col_widths[j] = max(col_widths.get(j, 0), width)
        if i in bold_rows:
            for cell in ws[i + 1]:
                cell.font = bold
    for j, width in col_widths.items():
        ws.column_dimensions[get_column_letter(j + 1)].width = min(max(width + 2, 10), 60)
    buf = io.BytesIO()
    wb.save(buf)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


ExportFormat = Literal["csv", "xlsx"]


def _table_attachment(
    rows: list[list[Any]],
    filename_base: str,
    fmt: ExportFormat = "csv",
    header_rows: set[int] | None = None,
) -> Response:
    """Render tabular rows as a CSV or XLSX (bold headers) attachment."""
    if fmt == "xlsx":
        return _xlsx_attachment(rows, f"{filename_base}.xlsx", header_rows)
    buf = io.StringIO()
    w = csv.writer(buf)
    for row in rows:
        w.writerow(row)
    return _csv_attachment(buf.getvalue(), f"{filename_base}.csv")


def _resolve_range_or_422(
    start_date: dt.date | None,
    end_date: dt.date | None,
    from_date: dt.datetime | None,
    to_date: dt.datetime | None,
) -> tuple[dt.datetime | None, dt.datetime | None]:
    if (start_date is None) != (end_date is None):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide both start_date and end_date, or use from_date/to_date instead.",
        )
    try:
        return inc_an.resolve_range_exclusive(start_date, end_date, from_date, to_date)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from e


def _include_city_reports_flag(
    include_city_reports: str | None,
    *,
    default: bool = True,
) -> bool:
    return inc_an.parse_bool_str(include_city_reports, default=default)


def _reporter_hash_salt() -> str:
    key = (get_settings().JWT_SECRET_KEY or "kla-konnect-analytics")[:64]
    return hashlib.sha256(key.encode()).hexdigest()[:32]


def _bar_chart_spec(x_key: str = "label", data_key: str = "value") -> dict[str, Any]:
    return {
        "type": "bar",
        "x_key": x_key,
        "series": [{"name": "Incidents", "data_key": data_key, "color": CHART_COLOR_PRIMARY}],
    }


def _line_time_series_spec(x_key: str = "label") -> dict[str, Any]:
    return {
        "type": "time_series",
        "x_key": x_key,
        "series": [{"name": "Count", "data_key": "value", "color": CHART_COLOR_PRIMARY}],
    }


def _pie_chart_spec() -> dict[str, Any]:
    return {
        "type": "pie",
        "x_key": "label",
        "series": [{"name": "Share", "data_key": "value", "color": CHART_COLOR_PRIMARY}],
    }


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
    citizens_total: int
    citizens_active_last_30_days: int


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


@router.get("/dashboard-summary-stats")
async def dashboard_summary_stats(
    from_date: dt.datetime | None = Query(None, description="Alias: use with to_date (legacy)."),
    to_date: dt.datetime | None = Query(None),
    start_date: dt.date | None = Query(None, description="YYYY-MM-DD; inclusive window with end_date."),
    end_date: dt.date | None = Query(None, description="YYYY-MM-DD; inclusive."),
    as_of: dt.datetime | None = Query(None),
    iscityreport: bool | None = Query(None, description="Filter incidents by city-report flag."),
    _user_id: str = Depends(get_current_user_id),
) -> dict:
    if start_date is not None and end_date is not None:
        from_date = dt.datetime.combine(start_date, dt.time.min, tzinfo=dt.timezone.utc)
        to_date = dt.datetime.combine(end_date, dt.time.max, tzinfo=dt.timezone.utc)
    elif start_date is not None or end_date is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide both start_date and end_date, or use from_date/to_date.",
        )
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

    citizen_role_id = await inc_an.resolve_role_id_for_user_type("citizen")
    if citizen_role_id:
        citizens_total = await inc_an.count_users_by_effective_role(citizen_role_id)
        citizens_active = await inc_an.count_users_by_effective_role_active_since(citizen_role_id, active_cutoff)
    else:
        citizens_total = 0
        citizens_active = 0

    users_obj = DashboardUserStats(
        total=total_users,
        active_last_30_days=active_users,
        citizens_total=citizens_total,
        citizens_active_last_30_days=citizens_active,
    )

    return {
        "incidents": incidents_obj,
        "users": users_obj,
        "meta": {
            "as_of": as_of_dt.isoformat(),
            "citizen_role_configured": citizen_role_id is not None,
            "incident_status_mapping": {
                "0": "pending",
                "1": "live",
                "2": "resolved",
                "3": "rejected",
                "4": "archived",
            },
        },
    }


@router.get("/dashboard-summary-stats/export")
async def dashboard_summary_stats_export(
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    as_of: dt.datetime | None = Query(None),
    iscityreport: bool | None = Query(None),
    _user_id: str = Depends(get_current_user_id),
):
    d = await dashboard_summary_stats(
        from_date=from_date,
        to_date=to_date,
        start_date=start_date,
        end_date=end_date,
        as_of=as_of,
        iscityreport=iscityreport,
        _user_id=_user_id,
    )
    lines = ["section,metric,value"]
    for section in ("incidents", "users"):
        block = d[section]
        data = block.model_dump() if hasattr(block, "model_dump") else block
        for k, v in data.items():
            lines.append(f"{section},{k},{v}")
    lines.append(f"meta,as_of,{d['meta']['as_of']}")
    lines.append(f"meta,citizen_role_configured,{d['meta'].get('citizen_role_configured', '')}")
    return _csv_attachment("\n".join(lines), "dashboard-summary-stats.csv")


# --- Engagement & feedback (views / likes / dislikes per incident or city alert) ---


@router.get(
    "/incidents/engagement",
    summary="Per-post views and reaction counters (incidents and city alerts)",
)
async def incidents_engagement(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(False),
    city_reports_only: bool | None = Query(
        None,
        description="True: only city-alert posts. False: only non-city incidents. Omitted: use include_city_reports.",
    ),
    top_n: int | None = Query(None, ge=1, le=inc_an.MAX_TOP_N),
    order_by: Literal["views", "likes", "dislikes", "created"] = Query(
        "views", description="Sort order for the per-incident list."
    ),
    _user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    tn = inc_an.clamp_top_n(top_n)
    summary = await inc_an.incident_engagement_summary(
        sn, en, include_city_reports=icr, include_pending=include_pending, city_report_only=city_reports_only
    )
    by_incident = await inc_an.incident_engagement_by_incident_rows(
        sn,
        en,
        include_city_reports=icr,
        include_pending=include_pending,
        city_report_only=city_reports_only,
        top_n=tn,
        order_by=order_by,
    )
    return {
        "summary": summary,
        "by_incident": by_incident,
        "meta": {
            "top_n": tn,
            "order_by": order_by,
            "include_city_reports": icr,
            "city_reports_only": city_reports_only,
        },
    }


@router.get("/incidents/engagement/export")
async def incidents_engagement_export(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(False),
    city_reports_only: bool | None = Query(None),
    order_by: Literal["views", "likes", "dislikes", "created"] = Query("views"),
    _user_id: str = Depends(get_current_user_id),
):
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    n = await inc_an.count_incidents_for_engagement_export(
        sn, en, include_city_reports=icr, include_pending=include_pending, city_report_only=city_reports_only
    )
    try:
        inc_an.ensure_export_row_cap(n)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from e
    rows = await inc_an.incident_engagement_export_rows(
        sn,
        en,
        include_city_reports=icr,
        include_pending=include_pending,
        city_report_only=city_reports_only,
        order_by=order_by,
    )
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(
        [
            "incident_id",
            "name",
            "views_count",
            "likes_count",
            "dislikes_count",
            "net_sentiment",
            "iscityreport",
            "status",
            "incident_category_id",
            "datecreated",
        ]
    )
    for r in rows:
        w.writerow(
            [
                r.get("incident_id"),
                r.get("name"),
                r.get("views_count"),
                r.get("likes_count"),
                r.get("dislikes_count"),
                r.get("net_sentiment"),
                r.get("iscityreport"),
                r.get("status"),
                r.get("incident_category_id"),
                r.get("datecreated"),
            ]
        )
    return _csv_attachment(buf.getvalue(), "incidents-engagement.csv")


@router.get(
    "/incidents/feedback/summary",
    summary="Positive vs negative feedback totals (likes / dislikes) in scope",
)
async def incidents_feedback_summary(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(False),
    city_reports_only: bool | None = Query(None),
    _user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    base = await inc_an.incident_engagement_summary(
        sn, en, include_city_reports=icr, include_pending=include_pending, city_report_only=city_reports_only
    )
    extra = await inc_an.incident_feedback_summary_extra(
        sn, en, include_city_reports=icr, include_pending=include_pending, city_report_only=city_reports_only
    )
    return {
        "totals": {**base, **extra},
        "meta": {
            "positive_feedback_label": "likes (reactions)",
            "negative_feedback_label": "dislikes (reactions)",
            "include_city_reports": icr,
            "city_reports_only": city_reports_only,
        },
    }


@router.get("/incidents/feedback/by-category")
async def incidents_feedback_by_category(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(False),
    city_reports_only: bool | None = Query(None),
    top_n: int | None = Query(None, ge=1, le=inc_an.MAX_TOP_N),
    _user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    tn = inc_an.clamp_top_n(top_n) if top_n is not None else None
    rows = await inc_an.incident_feedback_by_category_rows(
        sn,
        en,
        include_city_reports=icr,
        include_pending=include_pending,
        city_report_only=city_reports_only,
        top_n=tn,
    )
    return {
        "chart": _bar_chart_spec("label", "net_sentiment"),
        "data": rows,
        "meta": {"top_n": tn, "value_note": "Chart uses net_sentiment (likes - dislikes) per category."},
    }


@router.get("/incidents/feedback/by-category/export")
async def incidents_feedback_by_category_export(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(False),
    city_reports_only: bool | None = Query(None),
    _user_id: str = Depends(get_current_user_id),
):
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    rows = await inc_an.incident_feedback_by_category_rows(
        sn, en, include_city_reports=icr, include_pending=include_pending, city_report_only=city_reports_only, top_n=None
    )
    try:
        inc_an.ensure_export_row_cap(len(rows))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from e
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(
        ["category_id", "category_name", "incident_count", "total_likes", "total_dislikes", "net_sentiment"]
    )
    for r in rows:
        w.writerow(
            [
                r.get("category_id"),
                r.get("category_name"),
                r.get("incident_count"),
                r.get("total_likes"),
                r.get("total_dislikes"),
                r.get("net_sentiment"),
            ]
        )
    return _csv_attachment(buf.getvalue(), "incidents-feedback-by-category.csv")


@router.get("/incidents/feedback/summary/export")
async def incidents_feedback_summary_export(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(False),
    city_reports_only: bool | None = Query(None),
    _user_id: str = Depends(get_current_user_id),
):
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    base = await inc_an.incident_engagement_summary(
        sn, en, include_city_reports=icr, include_pending=include_pending, city_report_only=city_reports_only
    )
    extra = await inc_an.incident_feedback_summary_extra(
        sn, en, include_city_reports=icr, include_pending=include_pending, city_report_only=city_reports_only
    )
    merged = {**base, **extra}
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["metric", "value"])
    for k, v in merged.items():
        w.writerow([k, v])
    return _csv_attachment(buf.getvalue(), "incidents-feedback-summary.csv")


async def _build_incidents_vs_time_dict(
    from_date: dt.datetime | None,
    to_date: dt.datetime | None,
    start_date: dt.date | None,
    end_date: dt.date | None,
    as_of: dt.datetime | None,
    iscityreport: bool | None,
    include_pending: bool,
) -> dict[str, Any]:
    if start_date is not None and end_date is not None:
        from_date = dt.datetime.combine(start_date, dt.time.min, tzinfo=dt.timezone.utc)
        to_date = dt.datetime.combine(end_date, dt.time.max, tzinfo=dt.timezone.utc)
    elif start_date is not None or end_date is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide both start_date and end_date, or use from_date/to_date.",
        )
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


@router.get("/incidents-vs-time")
async def incidents_vs_time(
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    as_of: dt.datetime | None = Query(None),
    iscityreport: bool | None = Query(None, description="Filter incidents by city-report flag."),
    include_pending: bool = Query(False, description="Include pending/draft incidents (status=0). Default false."),
    _user_id: str = Depends(get_current_user_id),
) -> dict:
    d = await _build_incidents_vs_time_dict(
        from_date, to_date, start_date, end_date, as_of, iscityreport, include_pending
    )
    return {
        **d,
        "chart": _line_time_series_spec("label"),
        "data": [{"label": f"{x['month']} {d['meta']['year']}", "value": x["count"]} for x in d["monthly_this_year"]],
    }


@router.get("/incidents-vs-time/export")
async def incidents_vs_time_export(
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    as_of: dt.datetime | None = Query(None),
    iscityreport: bool | None = Query(None),
    include_pending: bool = Query(False),
    _user_id: str = Depends(get_current_user_id),
):
    d = await _build_incidents_vs_time_dict(
        from_date, to_date, start_date, end_date, as_of, iscityreport, include_pending
    )
    rows_out = (
        [("monthly_this_year", x["month"], x["count"]) for x in d["monthly_this_year"]]
        + [("quarterly_this_year", x["quarter"], x["count"]) for x in d["quarterly_this_year"]]
        + [("annual", str(x["year"]), x["count"]) for x in d["annual"]]
    )
    try:
        inc_an.ensure_export_row_cap(len(rows_out))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from e
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["series", "label", "count"])
    for series, label, count in rows_out:
        w.writerow([series, label, count])
    return _csv_attachment(buf.getvalue(), "incidents-vs-time.csv")


@router.get("/incidents-by-category")
async def incidents_by_category(
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    iscityreport: bool = Query(False, description="Filter incidents by city-report flag."),
    include_pending: bool = Query(False, description="Include pending/draft incidents (status=0). Default false."),
    _user_id: str = Depends(get_current_user_id),
) -> dict:
    if start_date is not None and end_date is not None:
        from_date = dt.datetime.combine(start_date, dt.time.min, tzinfo=dt.timezone.utc)
        to_date = dt.datetime.combine(end_date, dt.time.max, tzinfo=dt.timezone.utc)
    elif start_date is not None or end_date is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide both start_date and end_date, or use from_date/to_date.",
        )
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
    chart_data = [{"label": i["label"], "value": i["count"]} for i in items]
    return {
        "items": items,
        "total_categories": len(items),
        "chart": _pie_chart_spec(),
        "data": chart_data,
        "meta": {
            "timezone_note": "Date filters use UTC calendar boundaries when using start_date/end_date.",
            "sla_note": "Heavy ranges may take several seconds; default DB statement timeout applies.",
        },
    }


# ---------------------------------------------------------------------------
# Incident analytics (chart-oriented JSON + CSV exports) — requires Bearer JWT
# ---------------------------------------------------------------------------


@router.get(
    "/incidents/overview",
    summary="General incident summary (KPIs)",
    responses={422: {"description": "Invalid date range"}},
)
async def incidents_overview(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(True, description="Overview includes pending backlog by default."),
    reporter_district: str | None = Query(None),
    _user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    kpis = await inc_an.overview_kpis(
        sn, en, include_city_reports=icr, include_pending=include_pending, reporter_district=reporter_district
    )
    return {
        "summary": kpis,
        "meta": {
            "chart_hint": "Use by_status for stacked bar or donut segments.",
            "timezone_note": "All dates interpreted in UTC.",
        },
    }


@router.get("/incidents/overview/export")
async def incidents_overview_export(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(True),
    reporter_district: str | None = Query(None),
    format: ExportFormat = Query("csv"),
    _user_id: str = Depends(get_current_user_id),
):
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    kpis = await inc_an.overview_kpis(
        sn, en, include_city_reports=icr, include_pending=include_pending, reporter_district=reporter_district
    )
    rows: list[list[Any]] = [
        ["metric", "value"],
        ["total_incidents", kpis["total_incidents"]],
        ["city_reports", kpis["city_reports_in_scope"]],
        ["emergency_incidents", kpis["emergency_incidents"]],
        ["avg_resolution_hours", kpis["avg_resolution_hours"]],
    ]
    labels = kpis.get("status_labels", {})
    for k, v in kpis["by_status"].items():
        rows.append([f"status_{labels.get(k, k)}", v])
    return _table_attachment(rows, "incidents-overview", format)


@router.get("/incidents/by-category", summary="Incidents by category (chart JSON)")
async def incidents_by_category_v2(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(False),
    top_n: int | None = Query(None, ge=1, le=inc_an.MAX_TOP_N),
    category_id: str | None = Query(None),
    reporter_district: str | None = Query(None),
    _user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    tn = inc_an.clamp_top_n(top_n)
    rows = await inc_an.incidents_by_category_rows(
        sn,
        en,
        include_city_reports=icr,
        include_pending=include_pending,
        top_n=tn,
        reporter_district=reporter_district,
        category_id=category_id,
    )
    inc_an.ensure_export_row_cap(len(rows))
    return {
        "chart": _bar_chart_spec(),
        "data": rows,
        "total_categories": len(rows),
        "meta": {"top_n": tn},
    }


@router.get("/incidents/by-category/export")
async def incidents_by_category_export(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(False),
    top_n: int | None = Query(None, ge=1, le=inc_an.MAX_TOP_N),
    category_id: str | None = Query(None),
    reporter_district: str | None = Query(None),
    format: ExportFormat = Query("csv"),
    _user_id: str = Depends(get_current_user_id),
):
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    tn = inc_an.clamp_top_n(top_n)
    rows = await inc_an.incidents_by_category_rows(
        sn, en, include_city_reports=icr, include_pending=include_pending, top_n=tn,
        reporter_district=reporter_district, category_id=category_id,
    )
    try:
        inc_an.ensure_export_row_cap(len(rows))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from e
    table: list[list[Any]] = [["category_id", "label", "value"]]
    for r in rows:
        table.append([r.get("category_id"), r.get("label"), r.get("value")])
    return _table_attachment(table, "incidents-by-category", format)


@router.get("/incidents/hotspots", summary="Top incident locations by address")
async def incidents_hotspots(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(False),
    top_n: int | None = Query(None, ge=1, le=inc_an.MAX_TOP_N),
    reporter_district: str | None = Query(None),
    geo: bool = Query(False, description="If true, include lat/lng bucket data for maps."),
    _user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    tn = inc_an.clamp_top_n(top_n)
    addr_rows = await inc_an.hotspots_rows(
        sn, en, include_city_reports=icr, include_pending=include_pending, top_n=tn, reporter_district=reporter_district
    )
    out: dict[str, Any] = {
        "chart": _bar_chart_spec(),
        "data": addr_rows,
        "meta": {"top_n": tn, "chart_hint": "For maps use geo_clusters when geo=true."},
    }
    if geo:
        out["geo_clusters"] = await inc_an.hotspots_geo_rows(
            sn, en, include_city_reports=icr, include_pending=include_pending, top_n=tn, reporter_district=reporter_district
        )
    return out


@router.get("/incidents/hotspots/export")
async def incidents_hotspots_export(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(False),
    top_n: int | None = Query(None, ge=1, le=inc_an.MAX_TOP_N),
    reporter_district: str | None = Query(None),
    format: ExportFormat = Query("csv"),
    _user_id: str = Depends(get_current_user_id),
):
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    tn = inc_an.clamp_top_n(top_n)
    rows = await inc_an.hotspots_rows(
        sn, en, include_city_reports=icr, include_pending=include_pending, top_n=tn, reporter_district=reporter_district
    )
    try:
        inc_an.ensure_export_row_cap(len(rows))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from e
    table: list[list[Any]] = [["address", "incident_count"]]
    for r in rows:
        table.append([r.get("address"), r.get("value")])
    return _table_attachment(table, "incidents-hotspots", format)


@router.get("/incidents/time-series", summary="Incidents over time (bucketed)")
async def incidents_time_series(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    granularity: Literal["day", "week", "month"] = Query(DEFAULT_GRANULARITY),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(False),
    reporter_district: str | None = Query(None),
    _user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    rows = await inc_an.time_series_rows(
        sn, en, granularity, include_city_reports=icr, include_pending=include_pending, reporter_district=reporter_district
    )
    return {
        "chart": _line_time_series_spec(),
        "data": rows,
        "meta": {"granularity": granularity},
    }


@router.get("/incidents/time-series/export")
async def incidents_time_series_export(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    granularity: Literal["day", "week", "month"] = Query(DEFAULT_GRANULARITY),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(False),
    reporter_district: str | None = Query(None),
    format: ExportFormat = Query("csv"),
    _user_id: str = Depends(get_current_user_id),
):
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    rows = await inc_an.time_series_rows(
        sn, en, granularity, include_city_reports=icr, include_pending=include_pending, reporter_district=reporter_district
    )
    try:
        inc_an.ensure_export_row_cap(len(rows))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from e
    table: list[list[Any]] = [["bucket_label", "count"]]
    for r in rows:
        table.append([r.get("label"), r.get("value")])
    return _table_attachment(table, "incidents-time-series", format)


@router.get("/incidents/resolution-time", summary="Resolution time distribution & averages")
async def incidents_resolution_time(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    _user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    stats = await inc_an.resolution_time_stats(sn, en, include_city_reports=icr)
    return {
        "summary": {k: v for k, v in stats.items() if k != "distribution"},
        "chart": _bar_chart_spec(),
        "data": stats["distribution"],
        "meta": {"chart_hint": "distribution buckets are counts of resolved incidents."},
    }


@router.get("/incidents/resolution-time/export")
async def incidents_resolution_time_export(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    format: ExportFormat = Query("csv"),
    _user_id: str = Depends(get_current_user_id),
):
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    stats = await inc_an.resolution_time_stats(sn, en, include_city_reports=icr)
    table: list[list[Any]] = [
        ["metric", "value"],
        ["resolved_count", stats["resolved_count"]],
        ["avg_resolution_hours", stats["avg_resolution_hours"]],
    ]
    for d in stats["distribution"]:
        table.append([f"bucket_{d['label']}", d["value"]])
    return _table_attachment(table, "incidents-resolution-time", format)


@router.get("/categories/performance", summary="Per-category resolution performance")
async def categories_performance(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    top_n: int | None = Query(None, ge=1, le=inc_an.MAX_TOP_N),
    _user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    tn = inc_an.clamp_top_n(top_n)
    rows = await inc_an.categories_performance_rows(sn, en, include_city_reports=icr, top_n=tn)
    return {"chart": _bar_chart_spec("label", "total"), "data": rows, "meta": {"top_n": tn}}


@router.get("/categories/performance/export")
async def categories_performance_export(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    top_n: int | None = Query(None, ge=1, le=inc_an.MAX_TOP_N),
    format: ExportFormat = Query("csv"),
    _user_id: str = Depends(get_current_user_id),
):
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    tn = inc_an.clamp_top_n(top_n)
    rows = await inc_an.categories_performance_rows(sn, en, include_city_reports=icr, top_n=tn)
    try:
        inc_an.ensure_export_row_cap(len(rows))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from e
    table: list[list[Any]] = [
        ["category_id", "label", "total", "resolved", "resolution_rate", "avg_resolution_hours"]
    ]
    for r in rows:
        table.append(
            [
                r.get("category_id"),
                r.get("label"),
                r.get("total"),
                r.get("resolved"),
                r.get("resolution_rate"),
                r.get("avg_resolution_hours"),
            ]
        )
    return _table_attachment(table, "categories-performance", format)


@router.get("/users/activity", summary="Top reporters by incidents created")
async def users_activity(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    user_type: str | None = Query(
        None,
        description="Filter by role id or role name (e.g. citizen, clerk, engineer, admin).",
    ),
    top_n: int | None = Query(None, ge=1, le=inc_an.MAX_TOP_N),
    _user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    role_id = await inc_an.resolve_role_id_for_user_type(user_type)
    if user_type and not role_id:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Unknown user_type / role.")
    tn = inc_an.clamp_top_n(top_n)
    rows = await inc_an.users_activity_rows(sn, en, role_id_filter=role_id, top_n=tn)
    summary = await inc_an.users_activity_summary(sn, en, role_id_filter=role_id)
    return {
        "chart": _bar_chart_spec(),
        "data": rows,
        "total_users": summary["total_users"],
        "active_users": summary["active_users"],
        "registration_trend": summary["registration_trend"],
        "top_contributors": rows,
        "meta": {"top_n": tn},
    }


@router.get("/users/activity/export")
async def users_activity_export(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    user_type: str | None = Query(None),
    top_n: int | None = Query(None, ge=1, le=inc_an.MAX_TOP_N),
    format: ExportFormat = Query("csv"),
    _user_id: str = Depends(get_current_user_id),
):
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    role_id = await inc_an.resolve_role_id_for_user_type(user_type)
    if user_type and not role_id:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Unknown user_type / role.")
    tn = inc_an.clamp_top_n(top_n)
    rows = await inc_an.users_activity_rows(sn, en, role_id_filter=role_id, top_n=tn)
    summary = await inc_an.users_activity_summary(sn, en, role_id_filter=role_id)
    try:
        inc_an.ensure_export_row_cap(len(rows))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from e
    table: list[list[Any]] = [
        ["metric", "value"],
        ["total_users", summary["total_users"]],
        ["active_users", summary["active_users"]],
        [],
        ["user_id", "name", "email", "incidents_created"],
    ]
    for r in rows:
        table.append([r.get("user_id"), r.get("name"), r.get("email"), r.get("value")])
    # Two header rows: the metric header and the contributors header.
    return _table_attachment(table, "users-activity", format, header_rows={0, 4})


# --- Frequency analytics ---


@router.get("/incidents/frequency/by-category")
async def frequency_by_category(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(False),
    top_n: int | None = Query(None, ge=1, le=inc_an.MAX_TOP_N),
    category_id: str | None = Query(None),
    reporter_district: str | None = Query(None),
    _user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    tn = inc_an.clamp_top_n(top_n)
    rows, summary = await inc_an.frequency_by_category_rows(
        sn,
        en,
        include_city_reports=icr,
        include_pending=include_pending,
        top_n=tn,
        reporter_district=reporter_district,
        category_id=category_id,
    )
    return {"chart": _bar_chart_spec(), "data": rows, "summary": summary}


@router.get("/incidents/frequency/by-category/export")
async def frequency_by_category_export(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(False),
    top_n: int | None = Query(None, ge=1, le=inc_an.MAX_TOP_N),
    category_id: str | None = Query(None),
    reporter_district: str | None = Query(None),
    _user_id: str = Depends(get_current_user_id),
):
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    tn = inc_an.clamp_top_n(top_n)
    rows, _ = await inc_an.frequency_by_category_rows(
        sn, en, include_city_reports=icr, include_pending=include_pending, top_n=tn,
        reporter_district=reporter_district, category_id=category_id,
    )
    try:
        inc_an.ensure_export_row_cap(len(rows))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from e
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(
        [
            "category_id",
            "label",
            "value",
            "previous_period_count",
            "delta_vs_previous",
            "pct_change_vs_previous",
            "share_of_total",
        ]
    )
    for r in rows:
        w.writerow(
            [
                r.get("category_id"),
                r.get("label"),
                r.get("value"),
                r.get("previous_period_count"),
                r.get("delta_vs_previous"),
                r.get("pct_change_vs_previous"),
                r.get("share_of_total"),
            ]
        )
    return _csv_attachment(buf.getvalue(), "frequency-by-category.csv")


@router.get("/incidents/frequency/by-subcategory")
async def frequency_by_subcategory(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(False),
    top_n: int | None = Query(None, ge=1, le=inc_an.MAX_TOP_N),
    category_id: str | None = Query(None, description="Limit to subcategories of this parent (optional)."),
    reporter_district: str | None = Query(None),
    _user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    tn = inc_an.clamp_top_n(top_n)
    rows = await inc_an.frequency_by_subcategory_rows(
        sn,
        en,
        include_city_reports=icr,
        include_pending=include_pending,
        top_n=tn,
        category_id=category_id,
        reporter_district=reporter_district,
    )
    return {"chart": _bar_chart_spec(), "data": rows}


@router.get("/incidents/frequency/by-subcategory/export")
async def frequency_by_subcategory_export(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(False),
    top_n: int | None = Query(None, ge=1, le=inc_an.MAX_TOP_N),
    category_id: str | None = Query(None),
    reporter_district: str | None = Query(None),
    _user_id: str = Depends(get_current_user_id),
):
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    tn = inc_an.clamp_top_n(top_n)
    rows = await inc_an.frequency_by_subcategory_rows(
        sn, en, include_city_reports=icr, include_pending=include_pending, top_n=tn,
        category_id=category_id, reporter_district=reporter_district,
    )
    try:
        inc_an.ensure_export_row_cap(len(rows))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from e
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["subcategory_id", "parent_category_id", "label", "value"])
    for r in rows:
        w.writerow([r.get("subcategory_id"), r.get("parent_category_id"), r.get("label"), r.get("value")])
    return _csv_attachment(buf.getvalue(), "frequency-by-subcategory.csv")


@router.get("/incidents/frequency/hotspots")
async def frequency_hotspots(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(False),
    top_n: int | None = Query(None, ge=1, le=inc_an.MAX_TOP_N),
    reporter_district: str | None = Query(None),
    geo: bool = Query(True),
    _user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Alias-style frequency hotspots (same data as /incidents/hotspots with frequency naming)."""
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    tn = inc_an.clamp_top_n(top_n)
    data = await inc_an.hotspots_rows(
        sn, en, include_city_reports=icr, include_pending=include_pending, top_n=tn, reporter_district=reporter_district
    )
    out: dict[str, Any] = {"chart": _bar_chart_spec(), "data": data}
    if geo:
        out["geo_clusters"] = await inc_an.hotspots_geo_rows(
            sn, en, include_city_reports=icr, include_pending=include_pending, top_n=tn, reporter_district=reporter_district
        )
    return out


@router.get("/incidents/frequency/hotspots/export")
async def frequency_hotspots_export(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(False),
    top_n: int | None = Query(None, ge=1, le=inc_an.MAX_TOP_N),
    reporter_district: str | None = Query(None),
    _user_id: str = Depends(get_current_user_id),
):
    return await incidents_hotspots_export(
        start_date=start_date,
        end_date=end_date,
        from_date=from_date,
        to_date=to_date,
        include_city_reports=include_city_reports,
        include_pending=include_pending,
        top_n=top_n,
        reporter_district=reporter_district,
        _user_id=_user_id,
    )


@router.get("/incidents/frequency/repeat-locations")
async def frequency_repeat_locations(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(False),
    top_n: int | None = Query(None, ge=1, le=inc_an.MAX_TOP_N),
    min_incidents: int = Query(2, ge=2, le=1000),
    reporter_district: str | None = Query(None),
    _user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    tn = inc_an.clamp_top_n(top_n)
    rows = await inc_an.repeat_locations_rows(
        sn,
        en,
        include_city_reports=icr,
        include_pending=include_pending,
        top_n=tn,
        min_distinct_incidents=min_incidents,
        reporter_district=reporter_district,
    )
    return {"chart": _bar_chart_spec(), "data": rows, "meta": {"min_incidents": min_incidents}}


@router.get("/incidents/frequency/repeat-locations/export")
async def frequency_repeat_locations_export(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(False),
    top_n: int | None = Query(None, ge=1, le=inc_an.MAX_TOP_N),
    min_incidents: int = Query(2, ge=2, le=1000),
    reporter_district: str | None = Query(None),
    _user_id: str = Depends(get_current_user_id),
):
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    tn = inc_an.clamp_top_n(top_n)
    rows = await inc_an.repeat_locations_rows(
        sn, en, include_city_reports=icr, include_pending=include_pending, top_n=tn,
        min_distinct_incidents=min_incidents, reporter_district=reporter_district,
    )
    try:
        inc_an.ensure_export_row_cap(len(rows))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from e
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["address", "incident_count"])
    for r in rows:
        w.writerow([r.get("address"), r.get("incident_count")])
    return _csv_attachment(buf.getvalue(), "frequency-repeat-locations.csv")


@router.get("/incidents/frequency/by-reporter")
async def frequency_by_reporter(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    top_n: int | None = Query(None, ge=1, le=inc_an.MAX_TOP_N),
    min_count_threshold: int = Query(5, ge=1, le=500, description="Suppress low-count buckets for privacy."),
    _user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    tn = inc_an.clamp_top_n(top_n)
    rows = await inc_an.frequency_by_reporter_rows(
        sn,
        en,
        min_count_threshold=min_count_threshold,
        top_n=tn,
        hash_salt=_reporter_hash_salt(),
    )
    return {
        "chart": _bar_chart_spec(),
        "data": rows,
        "meta": {
            "privacy": "pseudonymous buckets; raw user ids are not listed.",
            "min_count_threshold": min_count_threshold,
        },
    }


@router.get("/incidents/frequency/by-reporter/export")
async def frequency_by_reporter_export(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    top_n: int | None = Query(None, ge=1, le=inc_an.MAX_TOP_N),
    min_count_threshold: int = Query(5, ge=1, le=500),
    _user_id: str = Depends(get_current_user_id),
):
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    tn = inc_an.clamp_top_n(top_n)
    rows = await inc_an.frequency_by_reporter_rows(
        sn, en, min_count_threshold=min_count_threshold, top_n=tn, hash_salt=_reporter_hash_salt()
    )
    try:
        inc_an.ensure_export_row_cap(len(rows))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from e
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["reporter_bucket", "incident_count"])
    for r in rows:
        w.writerow([r.get("reporter_bucket"), r.get("incident_count")])
    return _csv_attachment(buf.getvalue(), "frequency-by-reporter.csv")


@router.get("/incidents/frequency/by-hour-of-day")
async def frequency_by_hour_of_day(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(False),
    field: Literal["created", "resolved"] = Query("created"),
    _user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    rows = await inc_an.frequency_by_hour_rows(
        sn, en, include_city_reports=icr, include_pending=include_pending, field=field
    )
    return {
        "chart": _line_time_series_spec("label"),
        "data": rows,
        "meta": {"field": field},
    }


@router.get("/incidents/frequency/by-hour-of-day/export")
async def frequency_by_hour_export(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(False),
    field: Literal["created", "resolved"] = Query("created"),
    _user_id: str = Depends(get_current_user_id),
):
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    rows = await inc_an.frequency_by_hour_rows(
        sn, en, include_city_reports=icr, include_pending=include_pending, field=field
    )
    try:
        inc_an.ensure_export_row_cap(len(rows))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from e
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["hour_label", "hour", "count"])
    for r in rows:
        w.writerow([r.get("label"), r.get("hour"), r.get("value")])
    return _csv_attachment(buf.getvalue(), "frequency-by-hour-of-day.csv")


@router.get("/incidents/frequency/by-day-of-week")
async def frequency_by_day_of_week(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(False),
    field: Literal["created", "resolved"] = Query("created"),
    _user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    rows = await inc_an.frequency_by_dow_rows(
        sn, en, include_city_reports=icr, include_pending=include_pending, field=field
    )
    return {"chart": _bar_chart_spec(), "data": rows, "meta": {"field": field}}


@router.get("/incidents/frequency/by-day-of-week/export")
async def frequency_by_dow_export(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(False),
    field: Literal["created", "resolved"] = Query("created"),
    _user_id: str = Depends(get_current_user_id),
):
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    rows = await inc_an.frequency_by_dow_rows(
        sn, en, include_city_reports=icr, include_pending=include_pending, field=field
    )
    try:
        inc_an.ensure_export_row_cap(len(rows))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from e
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["day_label", "day_of_week", "count"])
    for r in rows:
        w.writerow([r.get("label"), r.get("day_of_week"), r.get("value")])
    return _csv_attachment(buf.getvalue(), "frequency-by-day-of-week.csv")


@router.get("/incidents/frequency/trending")
async def frequency_trending(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(False),
    top_n: int | None = Query(None, ge=1, le=inc_an.MAX_TOP_N),
    reporter_district: str | None = Query(None),
    _user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    tn = inc_an.clamp_top_n(top_n)
    rows = await inc_an.trending_categories_rows(
        sn, en, include_city_reports=icr, include_pending=include_pending, top_n=tn, reporter_district=reporter_district
    )
    return {
        "chart": _bar_chart_spec(),
        "data": rows,
        "meta": {"sorted_by": "delta_vs_previous_desc"},
    }


@router.get("/incidents/frequency/trending/export")
async def frequency_trending_export(
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(False),
    top_n: int | None = Query(None, ge=1, le=inc_an.MAX_TOP_N),
    reporter_district: str | None = Query(None),
    _user_id: str = Depends(get_current_user_id),
):
    sn, en = _resolve_range_or_422(start_date, end_date, from_date, to_date)
    icr = _include_city_reports_flag(include_city_reports, default=True)
    tn = inc_an.clamp_top_n(top_n)
    rows = await inc_an.trending_categories_rows(
        sn, en, include_city_reports=icr, include_pending=include_pending, top_n=tn, reporter_district=reporter_district
    )
    try:
        inc_an.ensure_export_row_cap(len(rows))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from e
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(
        [
            "category_id",
            "label",
            "value",
            "previous_period_count",
            "delta_vs_previous",
            "pct_change_vs_previous",
            "share_of_total",
        ]
    )
    for r in rows:
        w.writerow(
            [
                r.get("category_id"),
                r.get("label"),
                r.get("value"),
                r.get("previous_period_count"),
                r.get("delta_vs_previous"),
                r.get("pct_change_vs_previous"),
                r.get("share_of_total"),
            ]
        )
    return _csv_attachment(buf.getvalue(), "frequency-trending.csv")


@router.get("/incidents/frequency/text-similarity")
async def frequency_text_similarity(
    _user_id: str = Depends(get_current_user_id),
):
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Text similarity clustering is not enabled (privacy / legal review required).",
    )


@router.get(
    "/export",
    summary="Unified CSV export by report type",
    description="Same filters as the matching JSON routes; format is always CSV.",
)
async def analytics_export_unified(
    type: str = Query(
        ...,
        description=(
            "incidents_overview | incidents_by_category | incidents_hotspots | incidents_time_series | "
            "dashboard_summary | incidents_vs_time | resolution_time | categories_performance | users_activity | "
            "frequency_by_category | frequency_by_subcategory | frequency_repeat_locations | "
            "frequency_by_reporter | frequency_by_hour | frequency_by_dow | frequency_trending | "
            "incidents_engagement | incidents_feedback_by_category | incidents_feedback_summary"
        ),
    ),
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    as_of: dt.datetime | None = Query(None, description="For dashboard_summary export."),
    include_city_reports: str | None = Query("true"),
    include_pending: bool = Query(False),
    granularity: Literal["day", "week", "month"] = Query(DEFAULT_GRANULARITY),
    top_n: int | None = Query(None, ge=1, le=inc_an.MAX_TOP_N),
    category_id: str | None = Query(None),
    reporter_district: str | None = Query(None),
    user_type: str | None = Query(None),
    field: Literal["created", "resolved"] = Query("created"),
    min_count_threshold: int = Query(5, ge=1, le=500),
    min_incidents: int = Query(2, ge=2, le=1000),
    iscityreport: bool | None = Query(None, description="For incidents_vs_time export only."),
    city_reports_only: bool | None = Query(
        None,
        description="For engagement / feedback exports: restrict to city alerts (true) or non-city (false).",
    ),
    order_by: Literal["views", "likes", "dislikes", "created"] = Query(
        "views", description="For incidents_engagement export: sort column."
    ),
    _user_id: str = Depends(get_current_user_id),
):
    """Dispatch to the same CSV builders as dedicated /export routes."""
    t = type.strip().lower().replace("-", "_")
    if t == "dashboard_summary":
        return await dashboard_summary_stats_export(
            from_date=from_date,
            to_date=to_date,
            start_date=start_date,
            end_date=end_date,
            as_of=as_of,
            iscityreport=iscityreport,
            _user_id=_user_id,
        )
    if t == "incidents_overview":
        return await incidents_overview_export(
            start_date, end_date, from_date, to_date, include_city_reports, True, reporter_district, _user_id
        )
    if t == "incidents_by_category":
        return await incidents_by_category_export(
            start_date, end_date, from_date, to_date, include_city_reports, include_pending,
            top_n, category_id, reporter_district, _user_id,
        )
    if t == "incidents_hotspots":
        return await incidents_hotspots_export(
            start_date, end_date, from_date, to_date, include_city_reports, include_pending, top_n, reporter_district, _user_id,
        )
    if t == "incidents_time_series":
        return await incidents_time_series_export(
            start_date, end_date, from_date, to_date, granularity, include_city_reports, include_pending, reporter_district, _user_id,
        )
    if t == "incidents_vs_time":
        return await incidents_vs_time_export(
            from_date=from_date,
            to_date=to_date,
            start_date=start_date,
            end_date=end_date,
            as_of=None,
            iscityreport=iscityreport,
            include_pending=include_pending,
            _user_id=_user_id,
        )
    if t == "resolution_time":
        return await incidents_resolution_time_export(start_date, end_date, from_date, to_date, include_city_reports, _user_id)
    if t == "categories_performance":
        return await categories_performance_export(
            start_date, end_date, from_date, to_date, include_city_reports, top_n, _user_id,
        )
    if t == "users_activity":
        return await users_activity_export(start_date, end_date, from_date, to_date, user_type, top_n, _user_id)
    if t == "frequency_by_category":
        return await frequency_by_category_export(
            start_date, end_date, from_date, to_date, include_city_reports, include_pending,
            top_n, category_id, reporter_district, _user_id,
        )
    if t == "frequency_by_subcategory":
        return await frequency_by_subcategory_export(
            start_date, end_date, from_date, to_date, include_city_reports, include_pending,
            top_n, category_id, reporter_district, _user_id,
        )
    if t == "frequency_repeat_locations":
        return await frequency_repeat_locations_export(
            start_date, end_date, from_date, to_date, include_city_reports, include_pending,
            top_n, min_incidents, reporter_district, _user_id,
        )
    if t == "frequency_by_reporter":
        return await frequency_by_reporter_export(
            start_date, end_date, from_date, to_date, top_n, min_count_threshold, _user_id,
        )
    if t == "frequency_by_hour":
        return await frequency_by_hour_export(
            start_date, end_date, from_date, to_date, include_city_reports, include_pending, field, _user_id,
        )
    if t == "frequency_by_dow":
        return await frequency_by_dow_export(
            start_date, end_date, from_date, to_date, include_city_reports, include_pending, field, _user_id,
        )
    if t == "frequency_trending":
        return await frequency_trending_export(
            start_date, end_date, from_date, to_date, include_city_reports, include_pending, top_n, reporter_district, _user_id,
        )
    if t == "incidents_engagement":
        return await incidents_engagement_export(
            start_date=start_date,
            end_date=end_date,
            from_date=from_date,
            to_date=to_date,
            include_city_reports=include_city_reports,
            include_pending=include_pending,
            city_reports_only=city_reports_only,
            order_by=order_by,
            _user_id=_user_id,
        )
    if t == "incidents_feedback_by_category":
        return await incidents_feedback_by_category_export(
            start_date=start_date,
            end_date=end_date,
            from_date=from_date,
            to_date=to_date,
            include_city_reports=include_city_reports,
            include_pending=include_pending,
            city_reports_only=city_reports_only,
            _user_id=_user_id,
        )
    if t == "incidents_feedback_summary":
        return await incidents_feedback_summary_export(
            start_date=start_date,
            end_date=end_date,
            from_date=from_date,
            to_date=to_date,
            include_city_reports=include_city_reports,
            include_pending=include_pending,
            city_reports_only=city_reports_only,
            _user_id=_user_id,
        )
    raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Unknown export type: {type}")


@router.get("/incidents-by-category/export")
async def legacy_incidents_by_category_export(
    from_date: dt.datetime | None = Query(None),
    to_date: dt.datetime | None = Query(None),
    start_date: dt.date | None = Query(None),
    end_date: dt.date | None = Query(None),
    iscityreport: bool = Query(False),
    include_pending: bool = Query(False),
    _user_id: str = Depends(get_current_user_id),
):
    """Legacy path: same semantics as GET /incidents-by-category with CSV output (excludes city reports when iscityreport=false)."""
    if start_date is not None and end_date is not None:
        from_date = dt.datetime.combine(start_date, dt.time.min, tzinfo=dt.timezone.utc)
        to_date = dt.datetime.combine(end_date, dt.time.max, tzinfo=dt.timezone.utc)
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
    try:
        inc_an.ensure_export_row_cap(len(rows))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from e
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["category_id", "category_name", "count"])
    for r in rows:
        w.writerow([r["category_id"], r["category_name"], int(r["count"])])
    return _csv_attachment(buf.getvalue(), "incidents-by-category-legacy.csv")
