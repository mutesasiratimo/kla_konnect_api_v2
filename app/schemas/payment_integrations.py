"""Pydantic schemas for payment integrations (Zabure Pay)."""

from typing import Any, Dict, Optional

from pydantic import BaseModel, Field, field_validator


class ZabureCollectRequest(BaseModel):
    """Collect payment from customer via Zabure Pay."""

    user_id: str = Field(..., description="DMMP user to attach this transaction to")
    wallet_id: Optional[str] = Field(None, description="Optional wallet id (must belong to user_id)")
    trip_id: Optional[str] = Field(None, description="Optional related trip id")
    createdby: Optional[str] = Field(None, description="Audit user id or label")

    @field_validator("wallet_id", "trip_id", "createdby", mode="before")
    @classmethod
    def _empty_optional_str_to_none(cls, v: object) -> object:
        if v is None:
            return None
        # Defensive: accept empty containers as "missing" so we store NULL for FK columns.
        if isinstance(v, (tuple, list, set, dict)) and not v:
            return None
        if isinstance(v, str) and not v.strip():
            return None
        return v

    amount: int = Field(
        ...,
        ge=500,
        description="Amount in smallest currency unit (e.g. 10000 = 10,000 UGX)",
    )
    currency: str = Field(..., description="Currency code: UGX, KES, TZS, USD")
    phone_number: str = Field(
        ...,
        description="Customer phone number with country code (no +, 10–15 digits)",
    )
    description: str = Field(..., min_length=3, description="Transaction description/reason")
    customer_name: Optional[str] = Field(None, description="Customer name (optional)")
    metadata: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Optional metadata key-value pairs forwarded to Zabure",
    )
    reference: Optional[str] = Field(
        default=None,
        description="Optional external reference; stored in metadata when provided",
    )


class ZabureSendRequest(BaseModel):
    """Send/disburse payment to recipient via Zabure Pay."""

    user_id: str = Field(..., description="DMMP user initiating the payout (transaction owner)")
    wallet_id: Optional[str] = Field(None, description="Optional wallet id (must belong to user_id)")
    trip_id: Optional[str] = Field(None, description="Optional related trip id")
    createdby: Optional[str] = Field(None, description="Audit user id or label")

    @field_validator("wallet_id", "trip_id", "createdby", mode="before")
    @classmethod
    def _empty_optional_str_to_none(cls, v: object) -> object:
        if v is None:
            return None
        # Defensive: accept empty containers as "missing" so we store NULL for FK columns.
        if isinstance(v, (tuple, list, set, dict)) and not v:
            return None
        if isinstance(v, str) and not v.strip():
            return None
        return v

    amount: int = Field(
        ...,
        ge=500,
        description="Amount in smallest currency unit (e.g. 10000 = 10,000 UGX)",
    )
    currency: str = Field(..., description="Currency code: UGX, KES, TZS, USD")
    phone_number: str = Field(
        ...,
        description="Recipient phone number with country code (no +, 10–15 digits)",
    )
    description: str = Field(..., min_length=3, description="Payout description/reason")
    metadata: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Optional metadata key-value pairs forwarded to Zabure",
    )
    reference: Optional[str] = Field(
        default=None,
        description="Optional external reference; stored in metadata when provided",
    )


class ZabureValidatePhoneRequest(BaseModel):
    phone_number: str = Field(..., description="MSISDN to validate")


class PaymentIntegrationResponse(BaseModel):
    """Response from Zabure collect/send."""

    provider: str = Field(default="zabure")
    transaction_id: str = Field(..., description="DMMP transactions.id row created for this payment")
    reference_id: str = Field(
        ...,
        description="Zabure transaction id (use with GET .../zabure/transactions/{id})",
    )
    external_id: Optional[str] = Field(None, description="External reference if returned by Zabure")
    status: str = Field(default="pending", description="Normalized DMMP transaction status")
    message: str = Field(default="Payment initiated")


class ZabureValidatePhoneResponse(BaseModel):
    valid: bool


class ZabureWebhookResponse(BaseModel):
    """Acknowledgement from POST …/zabure/webhook."""

    ok: bool = True
    updated: bool = False
    dmmp_transaction_id: Optional[str] = Field(
        None, description="Our transactions.id row when a match was updated"
    )
    message: Optional[str] = None
