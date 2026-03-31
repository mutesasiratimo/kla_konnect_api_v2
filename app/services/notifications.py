"""
Notifications service: email, SMS, and FCM.
Use for revenue stream onboarding and other alerts.
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from app.core.config import get_settings
from app.db.database import database
from app.models.user import users_table
from app.services.email import send_onboard_revenue_stream_email
from app.services.sms import send_sms as _send_sms

logger = logging.getLogger(__name__)


async def send_sms(phone: str, message: str) -> None:
    """Send SMS via existing gateway."""
    if not phone or not phone.strip():
        return
    try:
        await _send_sms(phone.strip(), message)
    except Exception as e:
        logger.warning("SMS send failed: %s", e)


async def send_fcm(token: str, title: str, body: str, data: dict[str, Any] | None = None) -> None:
    """Send FCM push notification to a device token (legacy HTTP)."""
    settings = get_settings()
    key = getattr(settings, "FCM_SERVER_KEY", None)
    if not key or not token:
        return
    try:
        payload: dict[str, Any] = {
            "to": token,
            "notification": {"title": title, "body": body},
        }
        if data:
            payload["data"] = data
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
                logger.warning("FCM send failed: %s %s", r.status_code, r.text)
    except Exception as e:
        logger.warning("FCM send failed: %s", e)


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
) -> None:
    """
    Notify the reporter when an incident workflow status changes
    (archived, resolved, rejected, or restored to open).
    """
    if not reporter_user_id:
        return
    label_map = {
        "0": "archived",
        "1": "open",
        "2": "resolved",
        "3": "rejected",
    }
    label = label_map.get(str(new_status), str(new_status))
    title = "Incident update"
    short_id = incident_id[:8] if len(incident_id) >= 8 else incident_id
    body = f'Your report "{incident_name}" ({short_id}…) is now {label}.'

    contact = await _get_user_contact(reporter_user_id)
    if contact["email"]:
        try:
            from app.services.email import send_email

            await send_email(contact["email"], title, f"<p>{body}</p>")
        except Exception as e:
            logger.warning("Incident status email failed: %s", e)
    if contact["phone"]:
        await send_sms(contact["phone"], body)
    if contact.get("fcm_token"):
        await send_fcm(contact["fcm_token"], title, body, data={"incident_id": incident_id, "status": str(new_status)})
