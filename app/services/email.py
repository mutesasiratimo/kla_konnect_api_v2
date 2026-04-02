import logging
from pathlib import Path
from typing import Any, Dict

from fastapi_mail import ConnectionConfig, FastMail, MessageSchema, MessageType

from app.core.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

# Resolve template folder relative to project root so it works regardless of CWD (e.g. uvicorn/Docker)
_EMAIL_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _EMAIL_DIR.parent.parent
_TEMPLATE_FOLDER = _PROJECT_ROOT / "templates" / "email"

conf = ConnectionConfig(
    MAIL_USERNAME=settings.MAIL_USERNAME,
    MAIL_PASSWORD=settings.MAIL_PASSWORD,
    MAIL_FROM=settings.MAIL_FROM,
    MAIL_PORT=settings.MAIL_PORT,
    MAIL_SERVER=settings.MAIL_SERVER,
    MAIL_FROM_NAME=settings.MAIL_FROM_NAME,
    MAIL_SSL_TLS=False,
    MAIL_STARTTLS=True,
    USE_CREDENTIALS=True,
    TEMPLATE_FOLDER=str(_TEMPLATE_FOLDER),
)


def _mail_configured() -> bool:
    """True if mail server is set and not a placeholder (e.g. smtp.example.com)."""
    server = (settings.MAIL_SERVER or "").strip().lower()
    if not server:
        return False
    if "example.com" in server or server == "localhost":
        return False
    return True


async def _safe_send(send_fn) -> None:
    """Run send; log and swallow errors so missing SMTP doesn't fail the request."""
    if not _mail_configured():
        logger.info(
            "Mail not configured or MAIL_SERVER is placeholder (e.g. smtp.example.com); skipping send."
        )
        return
    try:
        await send_fn()
        logger.debug("Email sent successfully.")
    except Exception as e:
        logger.warning("Email send failed (SMTP unavailable or misconfigured): %s", e)


async def send_email(to: str, subject: str, body_html: str) -> None:
    """Send a single email (generic). Uses _safe_send so failures don't raise."""

    async def _do():
        message = MessageSchema(
            subject=subject,
            recipients=[to],
            body=body_html,
            subtype=MessageType.html,
        )
        fm = FastMail(conf)
        await fm.send_message(message)

    await _safe_send(_do)


async def send_verification_email(email: str, code: str) -> None:
    async def _do():
        message = MessageSchema(
            subject="Verify your Kla Konnect account",
            recipients=[email],
            template_body={"code": code},
            subtype=MessageType.html,
        )
        fm = FastMail(conf)
        await fm.send_message(message, template_name="verify_code.html")

    await _safe_send(_do)


async def send_password_reset_email(email: str, code: str) -> None:
    async def _do():
        message = MessageSchema(
            subject="Reset your Kla Konnect password",
            recipients=[email],
            template_body={"code": code},
            subtype=MessageType.html,
        )
        fm = FastMail(conf)
        await fm.send_message(message, template_name="password_reset.html")

    await _safe_send(_do)


async def send_welcome_email(email: str, full_name: str | None = None) -> None:
    """Send welcome email after registration is verified."""

    async def _do():
        message = MessageSchema(
            subject="Welcome to Kla Konnect",
            recipients=[email],
            template_body={"full_name": full_name or ""},
            subtype=MessageType.html,
        )
        fm = FastMail(conf)
        await fm.send_message(message, template_name="welcome.html")

    await _safe_send(_do)


async def send_onboard_revenue_stream_email(
    email: str, stream_name: str, message: str
) -> None:
    """Send revenue stream onboarding notification email."""

    async def _do():
        message_schema = MessageSchema(
            subject="Revenue stream onboarded",
            recipients=[email],
            template_body={"stream_name": stream_name, "message": message},
            subtype=MessageType.html,
        )
        fm = FastMail(conf)
        await fm.send_message(message_schema, template_name="onboard_revenue_stream.html")

    await _safe_send(_do)


async def send_trip_booking_email(
    email: str,
    from_text: str,
    to_text: str,
    booking_time_text: str,
    present_time_text: str,
) -> None:
    """Send an email confirmation for a successful trip booking."""

    async def _do():
        message_schema = MessageSchema(
            subject="Trip booked successfully",
            recipients=[email],
            template_body={
                "from_text": from_text,
                "to_text": to_text,
                "booking_time_text": booking_time_text,
                "present_time_text": present_time_text,
                "ignore_text": "You can safely ignore this message if you did not make a booking.",
            },
            subtype=MessageType.html,
        )
        fm = FastMail(conf)
        await fm.send_message(message_schema, template_name="trip_booking.html")

    await _safe_send(_do)


async def send_incident_assigned_email(
    email: str,
    *,
    recipient_name: str,
    category_name: str,
    address_text: str,
    incident_title: str,
    cta_url: str,
) -> None:
    """Notify a user that an incident was assigned to their role (HTML + optional CTA)."""

    async def _do():
        message_schema = MessageSchema(
            subject="Incident assigned to you (Kla Konnect)",
            recipients=[email],
            template_body={
                "recipient_name": recipient_name,
                "category_name": category_name,
                "address_text": address_text,
                "incident_title": incident_title,
                "cta_url": (cta_url or "").strip(),
            },
            subtype=MessageType.html,
        )
        fm = FastMail(conf)
        await fm.send_message(message_schema, template_name="incident_assigned.html")

    await _safe_send(_do)


async def send_incident_status_change_email(
    email: str,
    *,
    recipient_name: str,
    incident_title: str,
    incident_address: str,
    incident_date_text: str,
    new_status_label: str,
    cta_url: str,
) -> None:
    async def _do():
        message_schema = MessageSchema(
            subject="Incident status update (Kla Konnect)",
            recipients=[email],
            template_body={
                "recipient_name": recipient_name,
                "incident_title": incident_title,
                "incident_address": incident_address,
                "incident_date_text": incident_date_text,
                "new_status_label": new_status_label,
                "cta_url": (cta_url or "").strip(),
            },
            subtype=MessageType.html,
        )
        fm = FastMail(conf)
        await fm.send_message(message_schema, template_name="incident_status_changed.html")

    await _safe_send(_do)

