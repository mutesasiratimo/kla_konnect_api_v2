from urllib.parse import urlencode

import httpx

from app.core.config import get_settings


settings = get_settings()


async def send_sms(phone_number: str, message: str) -> None:
    """
    Send an SMS using the DMark gateway style used in the legacy app.

    Credentials and sender configuration should be provided via environment:
    - SMS_USERNAME
    - SMS_PASSWORD
    - SMS_SENDER (optional)
    """
    username = getattr(settings, "SMS_USERNAME", None) or "spesho@dmarkmobile.com"
    password = getattr(settings, "SMS_PASSWORD", None) or "changeme"
    sender = getattr(settings, "SMS_SENDER", None)

    base_url = "https://sms.dmarkmobile.com/v2/api/send_sms/"
    params = {
        "spname": username,
        "sppass": password,
        "numbers": phone_number,
        "msg": message,
        "type": "json",
    }
    if sender:
        params["sender"] = sender

    url = f"{base_url}?{urlencode(params)}"

    async with httpx.AsyncClient(timeout=10) as client:
        try:
            await client.get(url)
        except Exception:
            # For scaffolding we swallow errors; production code should log these.
            return

