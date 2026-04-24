import datetime as dt
import uuid
from typing import List, Optional

import sqlalchemy as sa
from fastapi import APIRouter, HTTPException, Query

from app.db.database import database
from app.core.datetime_utils import to_utc_aware, to_utc_naive
from app.models.user import users_table
from app.services.email import send_trip_booking_email
from app.models.commute import (
    TripCreate,
    TripDetailRead,
    TripRead,
    TripSeatRead,
    TripSetStatusPayload,
    TripStatusPayload,
    TripUpdate,
    trip_seats_table,
    trips_table,
)
from app.models.pagination import PaginatedResponse, build_paginated_response

# Import revenue_subcategories table to validate can_hail
from app.models.revenue import revenue_subcategories_table

router = APIRouter(prefix="/commute", tags=["commute"])


# ── Helpers ───────────────────────────────────────────────────────────────────

async def _get_trip_or_404(trip_id: str) -> dict:
    query = trips_table.select().where(
        sa.and_(
            trips_table.c.id == trip_id,
            trips_table.c.datedeleted.is_(None),
        )
    )
    row = await database.fetch_one(query)
    if not row:
        raise HTTPException(status_code=404, detail="Trip not found")
    return dict(row)


async def _validate_can_hail(subcategory_id: str) -> None:
    """Ensure the referenced subcategory has can_hail=True."""
    query = revenue_subcategories_table.select().where(
        sa.and_(
            revenue_subcategories_table.c.id == subcategory_id,
            revenue_subcategories_table.c.can_hail == True,  # noqa: E712
        )
    )
    row = await database.fetch_one(query)
    if not row:
        raise HTTPException(
            status_code=400,
            detail="revenue_subcategory_id must reference a subcategory "
                   "where can_hail is true.",
        )


async def _fetch_seats(trip_id: str) -> list[dict]:
    query = trip_seats_table.select().where(
        sa.and_(
            trip_seats_table.c.trip_id == trip_id,
            trip_seats_table.c.datedeleted.is_(None),
        )
    )
    rows = await database.fetch_all(query)
    return [dict(r) for r in rows]


async def _hydrate(row: dict) -> dict:
    row["seats"] = await _fetch_seats(row["id"])
    return row


# ── Trip endpoints ─────────────────────────────────────────────────────────────

@router.post("", response_model=TripDetailRead, status_code=201)
async def create_trip(body: TripCreate) -> TripDetailRead:
    """
    Book a trip. Validates that the subcategory supports hailing.
    Creates `seat_count` seat rows automatically; pass optional `seats`
    for named/labelled seats.
    """
    if body.revenue_subcategory_id is not None:
        await _validate_can_hail(body.revenue_subcategory_id)

    now = dt.datetime.utcnow()
    trip_id = str(uuid.uuid4())

    # DB columns are TIMESTAMP (without TZ). Normalize any client-provided aware
    # datetimes into naive UTC to avoid asyncpg "can't subtract offset-naive and offset-aware".
    starttime = to_utc_naive(to_utc_aware(body.starttime))
    endtime = (
        to_utc_naive(to_utc_aware(body.endtime))
        if body.endtime is not None
        else None
    )

    trip_values = {
        "id": trip_id,
        "user_id": body.user_id,
        "start_address": body.start_address,
        "start_lat": body.start_lat,
        "start_long": body.start_long,
        "start_station": body.start_station,
        "end_address": body.end_address,
        "end_lat": body.end_lat,
        "end_long": body.end_long,
        "end_station": body.end_station,
        "starttime": starttime,
        "endtime": endtime,
        "duration": body.duration,
        "seat_count": body.seat_count,
        "revenue_subcategory_id": body.revenue_subcategory_id,
        "stream_id": body.stream_id,
        "operator_id": body.operator_id,
        "route_chart_id": body.route_chart_id,
        "estimate": body.estimate,
        "estimate_cost": body.estimate_cost,
        "cost": body.cost,
        "payment_method": body.payment_method,
        "currency": body.currency,
        "status": "1",  # pending
        "datecreated": now,
        "createdby": body.createdby,
        "dateupdated": now,
        "updatedby": None,
        "datedeleted": None,
    }
    await database.execute(trips_table.insert(), trip_values)

    # Build seat rows
    named_seats = body.seats or []
    seat_rows: list[dict] = []

    for i in range(body.seat_count):
        seat_detail = named_seats[i] if i < len(named_seats) else None
        seat_rows.append({
            "id": str(uuid.uuid4()),
            "trip_id": trip_id,
            "passenger_id": seat_detail.passenger_id if seat_detail else None,
            "seat_label": seat_detail.seat_label if seat_detail else None,
            "status": "1",  # reserved
            "datecreated": now,
            "createdby": body.createdby,
            "dateupdated": now,
            "updatedby": None,
            "datedeleted": None,
        })

    if seat_rows:
        await database.execute_many(trip_seats_table.insert(), seat_rows)

    # Send booking confirmation email (errors are logged/swallowed by email service).
    user_row = await database.fetch_one(
        users_table.select().where(
            sa.and_(users_table.c.id == body.user_id, users_table.c.datedeleted.is_(None))
        )
    )
    user_dict = dict(user_row) if user_row else None
    if user_dict and user_dict.get("email"):
        from_text = body.start_station or body.start_address or "—"
        to_text = body.end_station or body.end_address or "—"
        booking_time_text = starttime.strftime("%Y-%m-%d %H:%M")
        present_time_text = (starttime - dt.timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M")
        await send_trip_booking_email(
            email=str(user_dict["email"]),
            from_text=str(from_text),
            to_text=str(to_text),
            booking_time_text=booking_time_text,
            present_time_text=present_time_text,
        )

    row = await _get_trip_or_404(trip_id)
    return TripDetailRead(**await _hydrate(row))


@router.get("", response_model=List[TripRead])
async def list_trips(
    user_id: Optional[str] = Query(None),
    operator_id: Optional[str] = Query(None),
    stream_id: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    from_date: Optional[dt.datetime] = Query(None),
    to_date: Optional[dt.datetime] = Query(None),
) -> List[TripRead]:
    """
    List trips with optional filters. Returns upcoming + recent trips.
    """
    conditions = [trips_table.c.datedeleted.is_(None)]

    if user_id:
        conditions.append(trips_table.c.user_id == user_id)
    if operator_id:
        conditions.append(trips_table.c.operator_id == operator_id)
    if stream_id:
        conditions.append(trips_table.c.stream_id == stream_id)
    if status:
        conditions.append(trips_table.c.status == status)
    if from_date:
        conditions.append(trips_table.c.starttime >= to_utc_naive(to_utc_aware(from_date)))
    if to_date:
        conditions.append(trips_table.c.starttime <= to_utc_naive(to_utc_aware(to_date)))

    query = (
        trips_table.select()
        .where(sa.and_(*conditions))
        .order_by(sa.asc(trips_table.c.starttime))
    )
    rows = await database.fetch_all(query)
    return [TripRead(**dict(r)) for r in rows]


@router.get("/paginated", response_model=PaginatedResponse[TripRead])
async def list_trips_paginated(
    user_id: Optional[str] = Query(None),
    operator_id: Optional[str] = Query(None),
    stream_id: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    from_date: Optional[dt.datetime] = Query(None),
    to_date: Optional[dt.datetime] = Query(None),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
) -> PaginatedResponse[TripRead]:
    conditions = [trips_table.c.datedeleted.is_(None)]
    if user_id:
        conditions.append(trips_table.c.user_id == user_id)
    if operator_id:
        conditions.append(trips_table.c.operator_id == operator_id)
    if stream_id:
        conditions.append(trips_table.c.stream_id == stream_id)
    if status_filter:
        conditions.append(trips_table.c.status == status_filter)
    if from_date:
        conditions.append(trips_table.c.starttime >= to_utc_naive(to_utc_aware(from_date)))
    if to_date:
        conditions.append(trips_table.c.starttime <= to_utc_naive(to_utc_aware(to_date)))

    where_clause = sa.and_(*conditions)
    total_row = await database.fetch_one(
        sa.select(sa.func.count()).select_from(trips_table).where(where_clause)
    )
    total = int(total_row[0]) if total_row and total_row[0] is not None else 0
    offset = (page - 1) * size
    rows = await database.fetch_all(
        trips_table.select()
        .where(where_clause)
        .order_by(sa.asc(trips_table.c.starttime))
        .limit(size)
        .offset(offset)
    )
    items = [TripRead(**dict(r)) for r in rows]
    return build_paginated_response(items=items, total=total, page=page, size=size)


@router.get("/upcoming", response_model=List[TripRead])
async def list_upcoming_trips(
    user_id: Optional[str] = Query(None),
    operator_id: Optional[str] = Query(None),
    stream_id: Optional[str] = Query(None),
) -> List[TripRead]:
    """
    Shorthand — trips with starttime in the future and status not cancelled/completed.
    """
    now = dt.datetime.utcnow()
    conditions = [
        trips_table.c.datedeleted.is_(None),
        trips_table.c.starttime > now,
        trips_table.c.status.notin_(["0", "4"]),  # not cancelled / completed
    ]
    if user_id:
        conditions.append(trips_table.c.user_id == user_id)
    if operator_id:
        conditions.append(trips_table.c.operator_id == operator_id)
    if stream_id:
        conditions.append(trips_table.c.stream_id == stream_id)

    query = (
        trips_table.select()
        .where(sa.and_(*conditions))
        .order_by(sa.asc(trips_table.c.starttime))
    )
    rows = await database.fetch_all(query)
    return [TripRead(**dict(r)) for r in rows]


@router.get("/user/{user_id}", response_model=List[TripRead])
async def list_trips_by_user(
    user_id: str,
    status: Optional[str] = Query(None),
) -> List[TripRead]:
    conditions = [
        trips_table.c.user_id == user_id,
        trips_table.c.datedeleted.is_(None),
    ]
    if status:
        conditions.append(trips_table.c.status == status)

    query = (
        trips_table.select()
        .where(sa.and_(*conditions))
        .order_by(sa.desc(trips_table.c.starttime))
    )
    rows = await database.fetch_all(query)
    return [TripRead(**dict(r)) for r in rows]


@router.get("/operator/{operator_id}", response_model=List[TripRead])
async def list_trips_by_operator(
    operator_id: str,
    status: Optional[str] = Query(None),
) -> List[TripRead]:
    conditions = [
        trips_table.c.operator_id == operator_id,
        trips_table.c.datedeleted.is_(None),
    ]
    if status:
        conditions.append(trips_table.c.status == status)

    query = (
        trips_table.select()
        .where(sa.and_(*conditions))
        .order_by(sa.desc(trips_table.c.starttime))
    )
    rows = await database.fetch_all(query)
    return [TripRead(**dict(r)) for r in rows]


@router.get("/count", response_model=dict)
async def count_trips(
    user_id: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
) -> dict:
    conditions = [trips_table.c.datedeleted.is_(None)]
    if user_id:
        conditions.append(trips_table.c.user_id == user_id)
    if status:
        conditions.append(trips_table.c.status == status)

    query = sa.select(sa.func.count()).select_from(
        trips_table.select().where(sa.and_(*conditions)).subquery()
    )
    count = await database.fetch_val(query)
    return {"count": count}


@router.get("/{trip_id}", response_model=TripDetailRead)
async def get_trip(trip_id: str) -> TripDetailRead:
    row = await _get_trip_or_404(trip_id)
    return TripDetailRead(**await _hydrate(row))


@router.patch("/{trip_id}", response_model=TripRead)
async def update_trip(trip_id: str, body: TripUpdate) -> TripRead:
    await _get_trip_or_404(trip_id)

    if body.revenue_subcategory_id if hasattr(body, "revenue_subcategory_id") else False:
        await _validate_can_hail(body.revenue_subcategory_id)  # type: ignore

    values = {k: v for k, v in body.model_dump().items() if v is not None and k != "updatedby"}
    # Normalize any datetime updates into naive UTC.
    if "starttime" in values and values["starttime"] is not None:
        values["starttime"] = to_utc_naive(to_utc_aware(values["starttime"]))
    if "endtime" in values and values["endtime"] is not None:
        values["endtime"] = to_utc_naive(to_utc_aware(values["endtime"]))
    values["dateupdated"] = dt.datetime.utcnow()
    values["updatedby"] = body.updatedby

    await database.execute(
        trips_table.update()
        .where(trips_table.c.id == trip_id)
        .values(**values)
    )
    row = await _get_trip_or_404(trip_id)
    return TripRead(**row)


@router.delete("/{trip_id}", response_model=dict)
async def delete_trip(
    trip_id: str,
    hard: bool = Query(False, description="Permanently delete row"),
) -> dict:
    await _get_trip_or_404(trip_id)
    now = dt.datetime.utcnow()

    if hard:
        await database.execute(
            trip_seats_table.delete().where(trip_seats_table.c.trip_id == trip_id)
        )
        await database.execute(
            trips_table.delete().where(trips_table.c.id == trip_id)
        )
    else:
        await database.execute(
            trip_seats_table.update()
            .where(trip_seats_table.c.trip_id == trip_id)
            .values(datedeleted=now)
        )
        await database.execute(
            trips_table.update()
            .where(trips_table.c.id == trip_id)
            .values(datedeleted=now, dateupdated=now, status="0")
        )
    return {"status": True, "message": "Trip deleted."}


# ── Workflow state changes ─────────────────────────────────────────────────────

@router.post("/confirm", response_model=TripRead)
async def confirm_trip(body: TripStatusPayload) -> TripRead:
    """Operator confirms the booking."""
    await _get_trip_or_404(body.id)
    now = dt.datetime.utcnow()
    await database.execute(
        trips_table.update()
        .where(trips_table.c.id == body.id)
        .values(status="2", dateupdated=now, updatedby=body.updatedby)
    )
    return TripRead(**await _get_trip_or_404(body.id))


@router.post("/start", response_model=TripRead)
async def start_trip(body: TripStatusPayload) -> TripRead:
    """Mark the trip as in-progress."""
    await _get_trip_or_404(body.id)
    now = dt.datetime.utcnow()
    await database.execute(
        trips_table.update()
        .where(trips_table.c.id == body.id)
        .values(status="3", starttime=now, dateupdated=now, updatedby=body.updatedby)
    )
    return TripRead(**await _get_trip_or_404(body.id))


@router.post("/complete", response_model=TripRead)
async def complete_trip(body: TripStatusPayload) -> TripRead:
    """Mark the trip as completed and stamp endtime."""
    await _get_trip_or_404(body.id)
    now = dt.datetime.utcnow()
    await database.execute(
        trips_table.update()
        .where(trips_table.c.id == body.id)
        .values(status="4", endtime=now, dateupdated=now, updatedby=body.updatedby)
    )
    return TripRead(**await _get_trip_or_404(body.id))


@router.post("/cancel", response_model=TripRead)
async def cancel_trip(body: TripStatusPayload) -> TripRead:
    """Cancel a trip and all its seats."""
    await _get_trip_or_404(body.id)
    now = dt.datetime.utcnow()
    await database.execute(
        trip_seats_table.update()
        .where(trip_seats_table.c.trip_id == body.id)
        .values(status="0", dateupdated=now, updatedby=body.updatedby)
    )
    await database.execute(
        trips_table.update()
        .where(trips_table.c.id == body.id)
        .values(status="0", dateupdated=now, updatedby=body.updatedby)
    )
    return TripRead(**await _get_trip_or_404(body.id))


@router.post("/no-show", response_model=TripRead)
async def no_show_trip(body: TripStatusPayload) -> TripRead:
    """Mark as no-show."""
    await _get_trip_or_404(body.id)
    now = dt.datetime.utcnow()
    await database.execute(
        trips_table.update()
        .where(trips_table.c.id == body.id)
        .values(status="5", dateupdated=now, updatedby=body.updatedby)
    )
    return TripRead(**await _get_trip_or_404(body.id))


@router.post("/state", response_model=TripRead)
async def set_trip_state(body: TripSetStatusPayload) -> TripRead:
    """Set trip to an arbitrary status code."""
    await _get_trip_or_404(body.id)
    now = dt.datetime.utcnow()
    await database.execute(
        trips_table.update()
        .where(trips_table.c.id == body.id)
        .values(status=body.status, dateupdated=now, updatedby=body.updatedby)
    )
    return TripRead(**await _get_trip_or_404(body.id))


# ── Seat endpoints ─────────────────────────────────────────────────────────────

@router.get("/{trip_id}/seats", response_model=List[TripSeatRead])
async def list_seats(trip_id: str) -> List[TripSeatRead]:
    await _get_trip_or_404(trip_id)
    seats = await _fetch_seats(trip_id)
    return [TripSeatRead(**s) for s in seats]


@router.patch("/{trip_id}/seats/{seat_id}", response_model=TripSeatRead)
async def update_seat(
    trip_id: str,
    seat_id: str,
    passenger_id: Optional[str] = None,
    seat_label: Optional[str] = None,
    status: Optional[str] = None,
    updatedby: Optional[str] = None,
) -> TripSeatRead:
    """Assign a passenger to a seat or update its label/status."""
    await _get_trip_or_404(trip_id)

    seat_query = trip_seats_table.select().where(
        sa.and_(
            trip_seats_table.c.id == seat_id,
            trip_seats_table.c.trip_id == trip_id,
            trip_seats_table.c.datedeleted.is_(None),
        )
    )
    seat = await database.fetch_one(seat_query)
    if not seat:
        raise HTTPException(status_code=404, detail="Seat not found")

    values: dict = {"dateupdated": dt.datetime.utcnow(), "updatedby": updatedby}
    if passenger_id is not None:
        values["passenger_id"] = passenger_id
    if seat_label is not None:
        values["seat_label"] = seat_label
    if status is not None:
        values["status"] = status

    await database.execute(
        trip_seats_table.update()
        .where(trip_seats_table.c.id == seat_id)
        .values(**values)
    )
    updated = await database.fetch_one(
        trip_seats_table.select().where(trip_seats_table.c.id == seat_id)
    )
    return TripSeatRead(**dict(updated))


@router.delete("/{trip_id}/seats/{seat_id}", response_model=dict)
async def cancel_seat(
    trip_id: str,
    seat_id: str,
    updatedby: Optional[str] = None,
) -> dict:
    """Cancel a single seat without cancelling the whole trip."""
    await _get_trip_or_404(trip_id)
    now = dt.datetime.utcnow()
    await database.execute(
        trip_seats_table.update()
        .where(
            sa.and_(
                trip_seats_table.c.id == seat_id,
                trip_seats_table.c.trip_id == trip_id,
            )
        )
        .values(status="0", datedeleted=now, dateupdated=now, updatedby=updatedby)
    )
    return {"status": True, "message": "Seat cancelled."}