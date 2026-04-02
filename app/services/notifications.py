"""
Notifications service: email, SMS, and FCM.
FCM: prefers HTTP v1 + service account (FCM_CREDENTIALS_PATH); falls back to legacy FCM_SERVER_KEY for device tokens only.
"""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

import httpx
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import service_account

from app.core.config import get_settings
from app.db.database import database
from app.models.user import users_table
from app.services.email import (
    send_incident_assigned_email,
    send_incident_status_change_email,
    send_onboard_revenue_stream_email,
)
from app.services.sms import send_sms as _send_sms

logger = logging.getLogger(__name__)

# Match drammp_api / kcca_kla_connect_api: cloud-platform scope is what those apps use for FCM v1.
# Include firebase.messaging as well for narrower IAM setups.
_FCM_OAUTH_SCOPES: tuple[str, ...] = (
    "https://www.googleapis.com/auth/cloud-platform",
    "https://www.googleapis.com/auth/firebase.messaging",
)

# Cache service account credentials (path + mtime + scopes) to avoid re-reading JSON on every send.
_fcm_sa_cache: dict[str, Any] = {}


def _fcm_data_payload(data: dict[str, Any] | None) -> dict[str, str] | None:
    """FCM v1 requires all `data` values to be strings."""
    if not data:
        return None
    out: dict[str, str] = {}
    for k, v in data.items():
        if v is None:
            continue
        if isinstance(v, str):
            out[str(k)] = v
        elif isinstance(v, (dict, list)):
            out[str(k)] = json.dumps(v)
        else:
            out[str(k)] = str(v)
    return out or None


def _load_fcm_service_account() -> tuple[service_account.Credentials, str] | None:
    """Load credentials and Firebase project id from JSON; None if not configured or file missing."""
    global _fcm_sa_cache
    path = (get_settings().FCM_CREDENTIALS_PATH or "").strip()
    if not path:
        _fcm_sa_cache.clear()
        return None
    p = Path(path)
    if not p.is_file():
        logger.warning("FCM_CREDENTIALS_PATH is set but file not found: %s", path)
        return None
    resolved = str(p.resolve())
    try:
        mtime = p.stat().st_mtime
    except OSError:
        return None
    if (
        _fcm_sa_cache.get("resolved") == resolved
        and _fcm_sa_cache.get("mtime") == mtime
        and _fcm_sa_cache.get("scope_key") == _FCM_OAUTH_SCOPES
        and _fcm_sa_cache.get("creds")
        and _fcm_sa_cache.get("project_id")
    ):
        return _fcm_sa_cache["creds"], _fcm_sa_cache["project_id"]

    creds = service_account.Credentials.from_service_account_file(
        resolved,
        scopes=list(_FCM_OAUTH_SCOPES),
    )
    project_id = creds.project_id
    if not project_id:
        logger.warning("Service account JSON missing project_id.")
        return None
    _fcm_sa_cache = {
        "resolved": resolved,
        "mtime": mtime,
        "scope_key": _FCM_OAUTH_SCOPES,
        "creds": creds,
        "project_id": project_id,
    }
    return creds, project_id


def is_fcm_v1_configured() -> bool:
    """True when FCM HTTP v1 can be used (service account JSON present and valid)."""
    return _load_fcm_service_account() is not None


async def _fcm_v1_access_token(creds: service_account.Credentials) -> str:
    """Refresh access token (same pattern as drammp_api get_access_token: refresh each send)."""

    def _refresh() -> None:
        creds.refresh(GoogleAuthRequest())

    await asyncio.to_thread(_refresh)
    return creds.token or ""


async def _send_fcm_v1_message(message: dict[str, Any]) -> bool:
    """POST a single message to FCM HTTP v1. Returns True on success."""
    loaded = _load_fcm_service_account()
    if not loaded:
        return False
    creds, project_id = loaded
    token = await _fcm_v1_access_token(creds)
    if not token:
        logger.warning("FCM v1: could not obtain access token.")
        return False
    url = f"https://fcm.googleapis.com/v1/projects/{project_id}/messages:send"
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.post(
                url,
                json={"message": message},
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                },
            )
            if r.status_code >= 400:
                logger.warning("FCM v1 send failed: %s %s", r.status_code, r.text)
                return False
            try:
                body = r.json()
                logger.info("FCM v1 send ok: %s", body.get("name", r.text[:120]))
            except Exception:
                logger.info("FCM v1 send ok (status %s)", r.status_code)
    except Exception as e:
        logger.warning("FCM v1 send failed: %s", e)
        return False
    return True


def _notification_block(title: str, body: str) -> dict[str, str]:
    return {"title": title, "body": body}


async def send_fcm_v1_to_token(
    token: str,
    title: str,
    body: str,
    data: dict[str, Any] | None = None,
    *,
    include_notification: bool = True,
) -> bool:
    """Send FCM HTTP v1 to a registration token. Returns False if not configured or send failed."""
    if not (token or "").strip():
        return False
    msg: dict[str, Any] = {
        "token": token.strip(),
    }
    if include_notification:
        msg["notification"] = _notification_block(title, body)
    dp = _fcm_data_payload(data)
    if dp:
        msg["data"] = dp
    return await _send_fcm_v1_message(msg)


async def send_fcm_v1_to_topic(
    topic: str,
    title: str,
    body: str,
    data: dict[str, Any] | None = None,
    *,
    include_notification: bool = True,
) -> bool:
    """
    Send FCM HTTP v1 to a topic name (no '/topics/' prefix — FCM v1 expects the plain topic id).
    """
    t = (topic or "").strip()
    if not t:
        return False
    if t.startswith("/topics/"):
        t = t[len("/topics/") :]
    msg: dict[str, Any] = {
        "topic": t,
    }
    if include_notification:
        msg["notification"] = _notification_block(title, body)
    dp = _fcm_data_payload(data)
    if dp:
        msg["data"] = dp
    return await _send_fcm_v1_message(msg)


async def _send_fcm_legacy(token: str, title: str, body: str, data: dict[str, Any] | None = None) -> bool:
    settings = get_settings()
    key = getattr(settings, "FCM_SERVER_KEY", None)
    if not key or not token:
        return False
    payload: dict[str, Any] = {
        "to": token,
        "notification": {"title": title, "body": body},
    }
    if data:
        payload["data"] = {str(k): str(v) if not isinstance(v, str) else v for k, v in data.items()}
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.post(
                "https://fcm.googleapis.com/fcm/send",
                json=payload,
                headers={
                    "Authorization": f"key={key}",
                    "Content-Type": "application/json",
                },
            )
            if r.status_code >= 400:
                logger.warning("FCM legacy send failed: %s %s", r.status_code, r.text)
                return False
            logger.info("FCM legacy send ok (status %s)", r.status_code)
            return True
    except Exception as e:
        logger.warning("FCM legacy send failed: %s", e)
        return False


async def send_sms(phone: str, message: str) -> None:
    """Send SMS via existing gateway."""
    if not phone or not phone.strip():
        return
    try:
        await _send_sms(phone.strip(), message)
    except Exception as e:
        logger.warning("SMS send failed: %s", e)


async def send_fcm(token: str, title: str, body: str, data: dict[str, Any] | None = None) -> bool:
    """
    Send FCM to a device token: uses HTTP v1 + service account when FCM_CREDENTIALS_PATH is set,
    otherwise legacy server key (FCM_SERVER_KEY).

    Returns True if FCM accepted the message; False if misconfigured, invalid token path, or HTTP error.
    """
    if not (token or "").strip():
        return False
    if _load_fcm_service_account():
        return await send_fcm_v1_to_token(token, title, body, data)
    return await _send_fcm_legacy(token, title, body, data)


async def _get_user_contact(user_id: str) -> dict[str, str | None]:
    """Fetch email, phone, fcm_token for a user."""
    row = await database.fetch_one(users_table.select().where(users_table.c.id == user_id))
    if not row:
        return {"email": None, "phone": None, "fcm_token": None}
    d = dict(row)
    return {
        "email": d.get("email"),
        "phone": d.get("phone"),
        "fcm_token": d.get("fcm_token"),
    }


async def notify_revenue_stream_onboard(
    owner_id: str,
    operator_id: str,
    stream_name: str,
    is_same_person: bool,
) -> None:
    """
    Send onboarding notifications to owner and operator.
    If owner and operator are the same person, send one consolidated message.
    """
    title = "Revenue stream onboarded"
    body_same = (
        f"Your revenue stream \"{stream_name}\" has been onboarded. "
        "You are registered as both owner and operator."
    )
    body_owner = f"You have been registered as owner of the revenue stream \"{stream_name}\"."
    body_operator = f"You have been registered as operator of the revenue stream \"{stream_name}\"."

    if is_same_person:
        contact = await _get_user_contact(owner_id)
        if contact["email"]:
            await send_onboard_revenue_stream_email(
                contact["email"], stream_name, body_same
            )
        if contact["phone"]:
            await send_sms(contact["phone"], body_same)
        if contact.get("fcm_token"):
            await send_fcm(contact["fcm_token"], title, body_same)
        return

    owner_contact = await _get_user_contact(owner_id)
    if owner_contact["email"]:
        await send_onboard_revenue_stream_email(
            owner_contact["email"], stream_name, body_owner
        )
    if owner_contact["phone"]:
        await send_sms(owner_contact["phone"], body_owner)
    if owner_contact.get("fcm_token"):
        await send_fcm(owner_contact["fcm_token"], title, body_owner)

    operator_contact = await _get_user_contact(operator_id)
    if operator_contact["email"]:
        await send_onboard_revenue_stream_email(
            operator_contact["email"], stream_name, body_operator
        )
    if operator_contact["phone"]:
        await send_sms(operator_contact["phone"], body_operator)
    if operator_contact.get("fcm_token"):
        await send_fcm(operator_contact["fcm_token"], title, body_operator)


async def notify_incident_status_change(
    *,
    reporter_user_id: str | None,
    incident_name: str,
    incident_id: str,
    new_status: str,
    incident_address: str | None = None,
    incident_datecreated: Any | None = None,
) -> None:
    """
    Notify the reporter when an incident workflow status changes
    (archived, resolved, rejected, or restored to open).
    """
    if not reporter_user_id:
        return
    label_map = {
        "0": "pending",
        "1": "live",
        "2": "resolved",
        "3": "rejected",
        "4": "archived",
    }
    label = label_map.get(str(new_status), str(new_status))
    title = "Incident update"
    short_id = incident_id[:8] if len(incident_id) >= 8 else incident_id
    address_text = (incident_address or "").strip() or "Location not specified"
    date_text = ""
    try:
        if incident_datecreated is not None:
            # best-effort display; the value is typically naive UTC from DB
            date_text = str(incident_datecreated)
    except Exception:
        date_text = ""
    body = f'Your incident "{incident_name}" ({short_id}…) is now {label}.'

    contact = await _get_user_contact(reporter_user_id)
    if contact["email"]:
        try:
            row = await database.fetch_one(users_table.select().where(users_table.c.id == reporter_user_id))
            d = dict(row) if row else {}
            recipient_name = (
                (d.get("full_name") or "").strip()
                or (d.get("firstname") or "").strip()
                or "there"
            )
            settings = get_settings()
            base = (getattr(settings, "FRONTEND_APP_URL", None) or "").strip().rstrip("/")
            cta_url = f"{base}/incidents/{incident_id}" if base else ""
            await send_incident_status_change_email(
                contact["email"],
                recipient_name=recipient_name,
                incident_title=incident_name or "Incident",
                incident_address=address_text,
                incident_date_text=(date_text or "—"),
                new_status_label=label,
                cta_url=cta_url,
            )
        except Exception as e:
            logger.warning("Incident status email failed: %s", e)
    if contact["phone"]:
        sms_body = f'{body} Address: {address_text}' + (f' Date: {date_text}' if date_text else "")
        await send_sms(contact["phone"], sms_body)
    if contact.get("fcm_token"):
        await send_fcm(
            contact["fcm_token"],
            title,
            body,
            data={
                "incident_id": incident_id,
                "status": str(new_status),
                "incident_title": incident_name or "",
                "address": address_text,
                "datecreated": date_text,
            },
        )


async def notify_incident_assigned_to_users(
    *,
    user_ids: list[str],
    category_name: str,
    address: str | None,
    incident_id: str,
    incident_name: str,
) -> None:
    """
    Email + FCM each user: new category incident at address assigned to their role.
    """
    settings = get_settings()
    base = (getattr(settings, "FRONTEND_APP_URL", None) or "").strip().rstrip("/")
    cta_url = f"{base}/incidents/{incident_id}" if base else ""
    addr_display = (address or "").strip() or "Location not specified"
    title = "Incident assigned"
    body = f"A new {category_name} incident at {addr_display} has been assigned to you."

    for uid in user_ids:
        contact = await _get_user_contact(uid)
        row = await database.fetch_one(users_table.select().where(users_table.c.id == uid))
        d = dict(row) if row else {}
        display = (
            (d.get("full_name") or "").strip()
            or (d.get("firstname") or "").strip()
            or "there"
        )
        if contact.get("email"):
            await send_incident_assigned_email(
                contact["email"],
                recipient_name=display,
                category_name=category_name,
                address_text=addr_display,
                incident_title=incident_name or "Incident",
                cta_url=cta_url,
            )
        if contact.get("fcm_token"):
            await send_fcm(
                contact["fcm_token"],
                title,
                body,
                data={"incident_id": incident_id, "type": "incident_assigned"},
            )
