"""
Payment integrations: Zabure Pay (collect, send, transactions).

Persists a DMMP `transactions` row on successful collect/send (provider=zabure).
"""

import datetime as dt
import hmac
import logging
import uuid
from typing import Any, Optional

import sqlalchemy as sa
from fastapi import APIRouter, HTTPException, Query, Request, status

from app.core.config import get_settings
from app.db.database import database
from app.models.commute import trips_table
from app.models.transaction import transactions_table
from app.models.user import users_table
from app.models.wallet import wallets_table
from app.schemas.payment_integrations import (
    PaymentIntegrationResponse,
    ZabureCollectRequest,
    ZabureSendRequest,
    ZabureValidatePhoneRequest,
    ZabureValidatePhoneResponse,
    ZabureWebhookResponse,
)
from app.services.zabure_pay import ZaburePayService
from app.services.zabure_webhook import (
    extract_zabure_webhook_status_hint,
    extract_zabure_webhook_transaction_id,
    map_webhook_hint_to_internal_status,
)

router = APIRouter(prefix="/integrations/payments", tags=["payment-integrations"])
logger = logging.getLogger(__name__)


def _const_time_str_eq(expected: str, got: str) -> bool:
    try:
        return hmac.compare_digest(expected.encode("utf-8"), got.encode("utf-8"))
    except Exception:
        return False


def _verify_zabure_webhook_secret(request: Request) -> None:
    """If ZABURE_WEBHOOK_SECRET is set, require matching header or Bearer token."""
    settings = get_settings()
    secret = (settings.ZABURE_WEBHOOK_SECRET or "").strip()
    if not secret:
        return
    hdr = (request.headers.get("X-Zabure-Webhook-Secret") or request.headers.get("X-Webhook-Secret") or "").strip()
    auth = request.headers.get("Authorization") or ""
    bearer = ""
    if auth.strip().lower().startswith("bearer "):
        bearer = auth[7:].strip()
    ok = _const_time_str_eq(secret, hdr) or (bool(bearer) and _const_time_str_eq(secret, bearer))
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing webhook authentication. "
            "Send X-Zabure-Webhook-Secret or Authorization: Bearer <ZABURE_WEBHOOK_SECRET>.",
        )


def _get_zabure_service() -> ZaburePayService:
    settings = get_settings()
    if not (settings.ZABURE_API_KEY or "").strip():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Zabure Pay is not configured. Set ZABURE_API_KEY.",
        )
    return ZaburePayService()


def _zabure_status_to_internal(z: Optional[str]) -> str:
    if not z:
        return "pending"
    u = z.upper()
    if u == "SUCCESS":
        return "completed"
    if u == "FAILED":
        return "failed"
    if u in ("CANCELLED", "CANCELED"):
        return "cancelled"
    if u in ("PENDING", "PROCESSING"):
        return "pending"
    return z.lower()


async def _assert_user_exists(user_id: str) -> None:
    u = await database.fetch_one(
        users_table.select().where(sa.and_(users_table.c.id == user_id, users_table.c.datedeleted.is_(None)))
    )
    if not u:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown user_id.")


async def _assert_wallet_for_user(wallet_id: str, user_id: str) -> None:
    w = await database.fetch_one(
        wallets_table.select().where(
            sa.and_(
                wallets_table.c.id == wallet_id,
                wallets_table.c.user_id == user_id,
                wallets_table.c.datedeleted.is_(None),
            )
        )
    )
    if not w:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="wallet_id not found or does not belong to user_id.",
        )


async def _assert_trip_exists(trip_id: str) -> None:
    row = await database.fetch_one(
        trips_table.select().where(sa.and_(trips_table.c.id == trip_id, trips_table.c.datedeleted.is_(None)))
    )
    if not row:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown trip_id.")


def _optional_fk_str(v: Optional[str]) -> Optional[str]:
    """Treat empty string as NULL so FK columns are not set to ''."""
    if v is None:
        return None
    # Defensive: some clients may send empty arrays/tuples instead of null.
    # asyncpg will then insert stringified values like "()", which violates FK constraints.
    if isinstance(v, (tuple, list, set, dict)) and not v:
        return None
    s = str(v).strip()
    # Handle common stringified empty containers.
    if s in ("()", "[]", "{}"):
        return None
    return s if s else None


async def _insert_transaction_for_zabure(
    *,
    user_id: str,
    wallet_id: Optional[str],
    trip_id: Optional[str],
    tx_type: str,
    amount: float,
    currency: str,
    description: str,
    zabure_result: dict,
    createdby: Optional[str],
) -> str:
    """Insert a transactions row; returns new transaction id."""
    wallet_id = _optional_fk_str(wallet_id)
    trip_id = _optional_fk_str(trip_id)
    tx_id = str(uuid.uuid4())
    now = dt.datetime.utcnow()
    ref = f"TX-ZAB-{uuid.uuid4().hex[:16].upper()}"
    zid = zabure_result.get("transaction_id")
    provider_ref: Optional[str] = None
    if zid is not None and str(zid).strip():
        provider_ref = str(zid).strip()
    st = _zabure_status_to_internal(zabure_result.get("status"))

    await database.execute(
        transactions_table.insert().values(
            id=tx_id,
            wallet_id=wallet_id,
            user_id=user_id,
            trip_id=trip_id,
            type=tx_type,
            amount=amount,
            currency=currency,
            payment_method="zabure",
            status=st,
            reference=ref,
            description=description,
            provider="zabure",
            provider_reference=provider_ref,
            datecreated=now,
            createdby=createdby,
            dateupdated=now,
            updatedby=createdby,
        )
    )
    return tx_id


@router.post("/zabure/collect", response_model=PaymentIntegrationResponse, status_code=status.HTTP_201_CREATED)
async def zabure_collect_payment(payload: ZabureCollectRequest) -> PaymentIntegrationResponse:
    """
    Collect payment from a mobile money subscriber using Zabure Pay.

    Calls Zabure `POST /api/v1/payments/collect`, then stores a DMMP transaction (credit).
    """
    await _assert_user_exists(payload.user_id)
    if payload.wallet_id:
        await _assert_wallet_for_user(payload.wallet_id, payload.user_id)
    if payload.trip_id:
        await _assert_trip_exists(payload.trip_id)

    service = _get_zabure_service()
    try:
        result = await service.collect_payment(
            amount=payload.amount,
            currency=payload.currency,
            phone_number=payload.phone_number,
            description=payload.description,
            customer_name=payload.customer_name,
            metadata=payload.metadata,
            reference=payload.reference,
        )
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e)) from e

    desc = f"{payload.description} [phone:{payload.phone_number}]"
    internal_id = await _insert_transaction_for_zabure(
        user_id=payload.user_id,
        wallet_id=payload.wallet_id,
        trip_id=payload.trip_id,
        tx_type="credit",
        amount=float(payload.amount),
        currency=payload.currency,
        description=desc,
        zabure_result=result,
        createdby=payload.createdby,
    )

    zabure_ref = result.get("transaction_id") or (payload.reference or "")
    return PaymentIntegrationResponse(
        provider="zabure",
        transaction_id=internal_id,
        reference_id=str(zabure_ref),
        external_id=result.get("reference"),
        status=_zabure_status_to_internal(result.get("status")),
        message="Zabure collect payment initiated; DMMP transaction recorded.",
    )


@router.post("/zabure/send", response_model=PaymentIntegrationResponse, status_code=status.HTTP_201_CREATED)
async def zabure_send_payment(payload: ZabureSendRequest) -> PaymentIntegrationResponse:
    """
    Disburse/send payment to a mobile money recipient using Zabure Pay.

    Calls Zabure `POST /api/v1/payments/send`, then stores a DMMP transaction (debit).
    """
    await _assert_user_exists(payload.user_id)
    if payload.wallet_id:
        await _assert_wallet_for_user(payload.wallet_id, payload.user_id)
    if payload.trip_id:
        await _assert_trip_exists(payload.trip_id)

    service = _get_zabure_service()
    try:
        result = await service.send_payment(
            amount=payload.amount,
            currency=payload.currency,
            phone_number=payload.phone_number,
            description=payload.description,
            metadata=payload.metadata,
            reference=payload.reference,
        )
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e)) from e

    desc = f"{payload.description} [phone:{payload.phone_number}]"
    internal_id = await _insert_transaction_for_zabure(
        user_id=payload.user_id,
        wallet_id=payload.wallet_id,
        trip_id=payload.trip_id,
        tx_type="debit",
        amount=float(payload.amount),
        currency=payload.currency,
        description=desc,
        zabure_result=result,
        createdby=payload.createdby,
    )

    zabure_ref = result.get("transaction_id") or (payload.reference or "")
    return PaymentIntegrationResponse(
        provider="zabure",
        transaction_id=internal_id,
        reference_id=str(zabure_ref),
        external_id=result.get("reference"),
        status=_zabure_status_to_internal(result.get("status")),
        message="Zabure send payment initiated; DMMP transaction recorded.",
    )


@router.post("/zabure/webhook", response_model=ZabureWebhookResponse)
async def zabure_payment_webhook(request: Request) -> ZabureWebhookResponse:
    """
    Receive asynchronous payment status updates from Zabure Pay.

    Register this URL in the Zabure dashboard (full URL includes API prefix), e.g.:
    `https://your-host/api/v2/integrations/payments/zabure/webhook`

    Set `ZABURE_WEBHOOK_SECRET` and send the same value as `X-Zabure-Webhook-Secret`
    (or `Authorization: Bearer …`) so only Zabure/your proxy can call this endpoint.

    Payload parsing accepts common shapes: top-level `id`/`status`, or nested `data`,
    or `event` / `type` (e.g. TRANSACTION_SUCCESS). We match our row by `provider_reference`
    and update `transactions.status`.
    """
    _verify_zabure_webhook_secret(request)
    try:
        body: Any = await request.json()
    except Exception:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON body.") from None
    if not isinstance(body, dict):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Body must be a JSON object.")

    zid = extract_zabure_webhook_transaction_id(body)
    if not zid:
        logger.warning("Zabure webhook: no transaction id in payload keys=%s", list(body.keys())[:25])
        return ZabureWebhookResponse(
            ok=True,
            updated=False,
            message="No Zabure transaction id found in payload; nothing updated.",
        )

    hint = extract_zabure_webhook_status_hint(body)
    internal_status = map_webhook_hint_to_internal_status(hint)

    row = await database.fetch_one(
        transactions_table.select().where(
            sa.and_(
                transactions_table.c.provider == "zabure",
                transactions_table.c.provider_reference == zid,
                transactions_table.c.datedeleted.is_(None),
            )
        )
    )
    if not row:
        return ZabureWebhookResponse(
            ok=True,
            updated=False,
            message=f"No DMMP transaction with provider_reference={zid}.",
        )

    dmmp_id = row["id"]
    now = dt.datetime.utcnow()
    await database.execute(
        transactions_table.update()
        .where(transactions_table.c.id == dmmp_id)
        .values(status=internal_status, dateupdated=now, updatedby="zabure_webhook")
    )
    return ZabureWebhookResponse(
        ok=True,
        updated=True,
        dmmp_transaction_id=dmmp_id,
        message=f"Status set to {internal_status}.",
    )


@router.post("/zabure/validate-phone", response_model=ZabureValidatePhoneResponse)
async def zabure_validate_phone(payload: ZabureValidatePhoneRequest) -> ZabureValidatePhoneResponse:
    """Validate MSISDN via Zabure `POST /api/v1/payments/validate-phone`."""
    service = _get_zabure_service()
    try:
        ok = await service.validate_phone(payload.phone_number)
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e)) from e
    return ZabureValidatePhoneResponse(valid=ok)


@router.get("/zabure/transactions")
async def zabure_list_transactions(
    page: int | None = Query(None),
    limit: int | None = Query(None),
    status_filter: str | None = Query(None, alias="status"),
    currency: str | None = Query(None),
    type_filter: str | None = Query(None, alias="type"),
) -> dict:
    """Proxy to Zabure `GET /api/v1/transactions`."""
    service = _get_zabure_service()
    try:
        return await service.list_transactions(
            page=page,
            limit=limit,
            status=status_filter,
            currency=currency,
            type=type_filter,
        )
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e)) from e


@router.get("/zabure/transactions/stats")
async def zabure_transaction_stats() -> dict:
    """Proxy to Zabure `GET /api/v1/transactions/stats`."""
    service = _get_zabure_service()
    try:
        return await service.get_transaction_stats()
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e)) from e


@router.get("/zabure/transactions/{transaction_id}")
async def zabure_get_transaction(transaction_id: str) -> dict:
    """Proxy to Zabure `GET /api/v1/transactions/{id}`."""
    service = _get_zabure_service()
    try:
        return await service.get_transaction(transaction_id)
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e)) from e
