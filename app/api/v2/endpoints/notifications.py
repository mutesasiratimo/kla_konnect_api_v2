"""
Expose notifications service: email, SMS, FCM.
"""
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.services.email import send_email as _send_email
from app.services.notifications import send_fcm, send_sms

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
    Send an FCM push notification to a device token (legacy HTTP).
    Requires FCM_SERVER_KEY in config.
    """
    if not payload.token.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="FCM token is required.",
        )
    await send_fcm(payload.token, payload.title, payload.body, payload.data)
    return {"detail": "FCM send requested."}
