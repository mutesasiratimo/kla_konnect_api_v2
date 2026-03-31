"""
Zabure Pay integration (aligned with savemo_api).

Docs:
- Payments: https://harakapay.gitbook.io/zabure-pay/payments
- Transactions: https://harakapay.gitbook.io/zabure-pay/transactions
"""

import logging
from typing import Any, Dict, Optional

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class ZaburePayService:
    """Zabure Pay client for collection, disbursement, and transaction queries."""

    def __init__(self, base_url: str | None = None, api_key: str | None = None):
        settings = get_settings()
        self.base_url = (base_url or settings.ZABURE_BASE_URL).rstrip("/")
        self.api_key = api_key or settings.ZABURE_API_KEY

    def _headers(self) -> Dict[str, str]:
        return {
            "X-API-Key": self.api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _normalize_phone(self, phone_number: str) -> str:
        return "".join(c for c in phone_number if c.isdigit())

    async def collect_payment(
        self,
        *,
        amount: int,
        currency: str,
        phone_number: str,
        description: str,
        customer_name: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        reference: Optional[str] = None,
    ) -> Dict[str, Any]:
        url = f"{self.base_url}/api/v1/payments/collect"
        body_metadata: Dict[str, Any] = dict(metadata or {})
        if reference:
            body_metadata.setdefault("externalReference", reference)

        payload: Dict[str, Any] = {
            "amount": amount,
            "currency": currency,
            "phoneNumber": self._normalize_phone(phone_number),
            "description": description,
        }
        if customer_name:
            payload["customerName"] = customer_name
        if body_metadata:
            payload["metadata"] = body_metadata

        logger.info("Zabure collect payment: url=%s", url)
        async with httpx.AsyncClient() as client:
            resp = await client.post(url, headers=self._headers(), json=payload)

        logger.info(
            "Zabure collect payment response: status=%s body=%s",
            resp.status_code,
            resp.text,
        )
        if resp.status_code not in (200, 201):
            raise Exception(f"Zabure collect payment failed: {resp.status_code} - {resp.text}")

        data = resp.json()
        return {
            "transaction_id": data.get("id"),
            "reference": data.get("externalReference") or reference,
            "status": data.get("status", "PENDING"),
            "amount": data.get("amount"),
            "currency": data.get("currency"),
            "created_at": data.get("createdAt"),
            "raw": data,
        }

    async def send_payment(
        self,
        *,
        amount: int,
        currency: str,
        phone_number: str,
        description: str,
        metadata: Optional[Dict[str, Any]] = None,
        reference: Optional[str] = None,
    ) -> Dict[str, Any]:
        url = f"{self.base_url}/api/v1/payments/send"
        body_metadata: Dict[str, Any] = dict(metadata or {})
        if reference:
            body_metadata.setdefault("externalReference", reference)

        payload: Dict[str, Any] = {
            "amount": amount,
            "currency": currency,
            "phoneNumber": self._normalize_phone(phone_number),
            "description": description,
        }
        if body_metadata:
            payload["metadata"] = body_metadata

        logger.info("Zabure send payment: url=%s", url)
        async with httpx.AsyncClient() as client:
            resp = await client.post(url, headers=self._headers(), json=payload)

        logger.info(
            "Zabure send payment response: status=%s body=%s",
            resp.status_code,
            resp.text,
        )
        if resp.status_code not in (200, 201):
            raise Exception(f"Zabure send payment failed: {resp.status_code} - {resp.text}")

        data = resp.json()
        return {
            "transaction_id": data.get("id"),
            "reference": data.get("externalReference") or reference,
            "status": data.get("status", "PENDING"),
            "amount": data.get("amount"),
            "currency": data.get("currency"),
            "created_at": data.get("createdAt"),
            "raw": data,
        }

    async def validate_phone(self, phone_number: str) -> bool:
        url = f"{self.base_url}/api/v1/payments/validate-phone"
        payload = {"phoneNumber": self._normalize_phone(phone_number)}

        async with httpx.AsyncClient() as client:
            resp = await client.post(url, headers=self._headers(), json=payload)

        if resp.status_code == 200:
            return True
        if resp.status_code == 400:
            return False
        raise Exception(f"Zabure validate phone failed: {resp.status_code} - {resp.text}")

    async def list_transactions(
        self,
        *,
        page: Optional[int] = None,
        limit: Optional[int] = None,
        status: Optional[str] = None,
        currency: Optional[str] = None,
        type: Optional[str] = None,
    ) -> Dict[str, Any]:
        url = f"{self.base_url}/api/v1/transactions"
        params: Dict[str, Any] = {}
        if page is not None:
            params["page"] = page
        if limit is not None:
            params["limit"] = limit
        if status:
            params["status"] = status
        if currency:
            params["currency"] = currency
        if type:
            params["type"] = type

        async with httpx.AsyncClient() as client:
            resp = await client.get(url, headers=self._headers(), params=params)

        if resp.status_code != 200:
            raise Exception(f"Zabure list transactions failed: {resp.status_code} - {resp.text}")

        return resp.json()

    async def get_transaction(self, transaction_id: str) -> Dict[str, Any]:
        url = f"{self.base_url}/api/v1/transactions/{transaction_id}"

        async with httpx.AsyncClient() as client:
            resp = await client.get(url, headers=self._headers())

        if resp.status_code != 200:
            raise Exception(f"Zabure get transaction failed: {resp.status_code} - {resp.text}")

        return resp.json()

    async def get_transaction_stats(self) -> Dict[str, Any]:
        url = f"{self.base_url}/api/v1/transactions/stats"

        async with httpx.AsyncClient() as client:
            resp = await client.get(url, headers=self._headers())

        if resp.status_code != 200:
            raise Exception(f"Zabure get transaction stats failed: {resp.status_code} - {resp.text}")

        return resp.json()
