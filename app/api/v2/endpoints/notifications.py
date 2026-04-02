"""
Expose notifications service: email, SMS, FCM.
"""
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.services.email import send_email as _send_email
from app.services.notifications import (
    is_fcm_v1_configured,
    send_fcm,
    send_fcm_v1_to_topic,
    send_sms,
)

router = APIRouter(prefix="/notifications", tags=["notifications"])


class SendEmailRequest(BaseModel):
    to: str = Field(..., description="Recipient email address")
    subject: str = Field(..., description="Email subject")
    body_html: str = Field(..., description="HTML body of the email")


class SendSmsRequest(BaseModel):
    phone: str = Field(..., description="Recipient phone number")
    message: str = Field(..., description="SMS body")


class SendFcmRequest(BaseModel):
    token: str = Field(..., description="FCM device token")
    title: str = Field(..., description="Notification title")
    body: str = Field(..., description="Notification body")
    data: dict[str, Any] | None = Field(None, description="Optional key-value data payload")


class SendFcmTopicRequest(BaseModel):
    topic: str = Field(
        ...,
        description="FCM topic name (plain id, e.g. 'alerts'; not '/topics/alerts')",
    )
    title: str = Field(..., description="Notification title")
    body: str = Field(..., description="Notification body")
    data: dict[str, Any] | None = Field(None, description="Optional key-value data payload (values become strings)")


@router.post("/email", status_code=status.HTTP_202_ACCEPTED)
async def send_email(payload: SendEmailRequest) -> dict:
    """
    Send an email. Uses app mail config; may be skipped if SMTP is not configured.
    """
    await _send_email(payload.to, payload.subject, payload.body_html)
    return {"detail": "Email send requested."}


@router.post("/sms", status_code=status.HTTP_202_ACCEPTED)
async def send_sms_endpoint(payload: SendSmsRequest) -> dict:
    """
    Send an SMS via the configured gateway (e.g. DMark).
    """
    if not payload.phone or not payload.phone.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Phone number is required.",
        )
    await send_sms(payload.phone.strip(), payload.message)
    return {"detail": "SMS send requested."}


@router.post("/fcm", status_code=status.HTTP_202_ACCEPTED)
async def send_fcm_endpoint(payload: SendFcmRequest) -> dict:
    """
    Send an FCM push to a device registration token.

    Uses **Firebase Cloud Messaging HTTP v1** + service account when `FCM_CREDENTIALS_PATH` is set;
    otherwise falls back to legacy **FCM_SERVER_KEY** (`https://fcm.googleapis.com/fcm/send`).
    """
    if not payload.token.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="FCM token is required.",
        )
    if not is_fcm_v1_configured() and not _legacy_fcm_server_key_set():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="FCM is not configured: set FCM_CREDENTIALS_PATH (v1) or FCM_SERVER_KEY (legacy).",
        )
    ok = await send_fcm(payload.token, payload.title, payload.body, payload.data)
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                "FCM send failed or was not accepted. Check server logs, device token, and that the "
                "Firebase Android/iOS app matches the same project as FCM_CREDENTIALS_PATH."
            ),
        )
    return {"detail": "FCM send completed."}


def _legacy_fcm_server_key_set() -> bool:
    from app.core.config import get_settings

    key = getattr(get_settings(), "FCM_SERVER_KEY", None)
    return bool(key and str(key).strip())


@router.post("/fcm/topic", status_code=status.HTTP_202_ACCEPTED)
async def send_fcm_topic_endpoint(payload: SendFcmTopicRequest) -> dict:
    """
    Send an FCM push to a **topic** (HTTP v1 only). Requires `FCM_CREDENTIALS_PATH` and a valid
    service account with Firebase Cloud Messaging API enabled.
    """
    if not payload.topic.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Topic is required.",
        )
    if not is_fcm_v1_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Topic messaging requires FCM HTTP v1: set FCM_CREDENTIALS_PATH to your Firebase service account JSON.",
        )
    ok = await send_fcm_v1_to_topic(
        payload.topic, payload.title, payload.body, payload.data
    )
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="FCM topic send failed; check server logs and Firebase project/API settings.",
        )
    return {"detail": "FCM topic send completed."}
