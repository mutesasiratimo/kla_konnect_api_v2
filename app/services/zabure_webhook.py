"""
Parse Zabure Pay webhook callbacks.

Official payload shapes vary; we accept several common layouts and map status/events
to DMMP transaction `status` values.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger(__name__)


def _first_str(d: Dict[str, Any], keys: tuple[str, ...]) -> Optional[str]:
    for k in keys:
        v = d.get(k)
        if v is not None and str(v).strip():
            return str(v).strip()
    return None


def extract_zabure_webhook_transaction_id(body: Dict[str, Any]) -> Optional[str]:
    """Resolve Zabure transaction id from webhook JSON."""
    tid = _first_str(body, ("id", "transactionId", "transaction_id"))
    if tid:
        return tid
    data = body.get("data")
    if isinstance(data, dict):
        tid = _first_str(data, ("id", "transactionId", "transaction_id"))
        if tid:
            return tid
    tx = body.get("transaction")
    if isinstance(tx, dict):
        tid = _first_str(tx, ("id", "transactionId", "transaction_id"))
        if tid:
            return tid
    return None


def extract_zabure_webhook_status_hint(body: Dict[str, Any]) -> Optional[str]:
    """
    Return a status or event string we can map (e.g. SUCCESS, TRANSACTION_FAILED).
    """
    s = _first_str(body, ("status",))
    if s:
        return s
    data = body.get("data")
    if isinstance(data, dict):
        s = _first_str(data, ("status",))
        if s:
            return s
    ev = body.get("event") or body.get("type")
    if ev is not None and str(ev).strip():
        return str(ev).strip()
    return None


def map_webhook_hint_to_internal_status(hint: Optional[str]) -> str:
    """Map Zabure event/status strings to DMMP transaction status."""
    if not hint:
        return "pending"
    u = hint.upper()
    if "SUCCESS" in u or u in ("TRANSACTION_SUCCESS", "PAYMENT_RECEIVED", "COMPLETED"):
        return "completed"
    if "FAIL" in u or u == "TRANSACTION_FAILED":
        return "failed"
    if "CANCEL" in u:
        return "cancelled"
    if u in ("PENDING", "PROCESSING") or "PENDING" in u or "PROCESS" in u:
        return "pending"
    # Fallback: lowercase single-word statuses
    return hint.lower()
