"""Communication integration contract for QR, Bluetooth, NFC, and SMS transports.

The wallet engine prepares signed outgoing envelopes and ingests incoming
transaction payloads through these contracts without implementing transport
protocols directly.
"""

from abc import ABC, abstractmethod
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator

from offline_wallet.models._money import ensure_utc, normalize_money
from offline_wallet.models.transaction import TransportChannel


class OutgoingTransportEnvelope(BaseModel):
    """Transport-agnostic signed transaction envelope ready for QR/BLE/NFC/SMS."""

    transaction_id: str
    sender_wallet_id: str
    receiver_wallet_id: str
    amount: Decimal
    currency: str
    description: Optional[str] = None
    signature: str
    signer_device_id: Optional[str] = None
    payload_hash: str
    created_at: datetime
    signed_at: datetime
    expires_at: Optional[datetime] = None
    channel: TransportChannel = TransportChannel.UNKNOWN
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("amount", mode="before")
    @classmethod
    def validate_amount(cls, v: Decimal | int | str) -> Decimal:
        return normalize_money(v, allow_zero=False)


class IncomingTransportPayload(BaseModel):
    """Transaction payload imported from QR, Bluetooth, NFC, or SMS transport."""

    transaction_id: str = Field(..., min_length=1, max_length=128)
    sender_wallet_id: str = Field(..., min_length=1, max_length=128)
    receiver_wallet_id: str = Field(..., min_length=1, max_length=128)
    amount: Decimal
    currency: str = Field(..., min_length=3, max_length=10)
    description: Optional[str] = Field(default=None, max_length=512)
    signature: str = Field(..., min_length=1)
    signer_device_id: Optional[str] = None
    payload_hash: Optional[str] = None
    created_at: datetime
    signed_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    channel: TransportChannel = TransportChannel.UNKNOWN
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("transaction_id", "sender_wallet_id", "receiver_wallet_id", "signature")
    @classmethod
    def strip_non_empty(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Required field cannot be blank")
        return cleaned

    @field_validator("currency")
    @classmethod
    def uppercase_currency(cls, v: str) -> str:
        cleaned = v.strip().upper()
        if not cleaned:
            raise ValueError("Currency cannot be blank")
        return cleaned

    @field_validator("amount", mode="before")
    @classmethod
    def validate_amount(cls, v: Decimal | int | str) -> Decimal:
        return normalize_money(v, allow_zero=False)

    @field_validator("created_at", "signed_at", "expires_at", mode="before")
    @classmethod
    def validate_timestamps(cls, v: datetime | str | None) -> datetime | None:
        if isinstance(v, str):
            v = datetime.fromisoformat(v)
        return ensure_utc(v)


class DeliveryReceipt(BaseModel):
    """Delivery outcome reported back by the communication module."""

    transaction_id: str
    channel: TransportChannel = TransportChannel.UNKNOWN
    delivered: bool
    delivered_at: Optional[datetime] = None
    failure_reason: Optional[str] = None

    @field_validator("delivered_at", mode="before")
    @classmethod
    def validate_delivered_at(cls, v: datetime | str | None) -> datetime | None:
        if isinstance(v, str):
            v = datetime.fromisoformat(v)
        return ensure_utc(v)


class CommunicationInterface(ABC):
    """Abstract transport adapter implemented by the Communication Developer."""

    @abstractmethod
    def send_transaction(self, envelope: OutgoingTransportEnvelope) -> DeliveryReceipt:
        """Transmit a signed outgoing transaction over QR, Bluetooth, NFC, or SMS."""
