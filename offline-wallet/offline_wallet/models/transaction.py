"""Pydantic models for offline transactions, lifecycle statuses, and audit history."""

from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from offline_wallet.models._money import ensure_utc, normalize_money, utc_now


class TransactionStatus(str, Enum):
    """Project-wide shared offline transaction statuses."""

    CREATED = "CREATED"
    SIGNED = "SIGNED"
    DELIVERED = "DELIVERED"
    PROVISIONAL = "PROVISIONAL"
    OFFLINE_ACCEPTED = "OFFLINE_ACCEPTED"
    SYNC_PENDING = "SYNC_PENDING"
    VALIDATED = "VALIDATED"
    SETTLEMENT_PENDING = "SETTLEMENT_PENDING"
    SETTLED = "SETTLED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    DISPUTED = "DISPUTED"


class TransactionDirection(str, Enum):
    """Direction of the transaction relative to the local wallet."""

    OUTGOING = "OUTGOING"
    INCOMING = "INCOMING"


class TransportChannel(str, Enum):
    """Offline communication transport channels (managed by communication module)."""

    QR = "QR"
    BLUETOOTH = "BLUETOOTH"
    NFC = "NFC"
    SMS = "SMS"
    UNKNOWN = "UNKNOWN"


class AllowanceAllocation(BaseModel):
    """Tracks how much an outgoing transaction reserved from a specific allowance."""

    allowance_id: str
    amount: Decimal

    @field_validator("amount", mode="before")
    @classmethod
    def validate_amount(cls, v: Decimal | int | str) -> Decimal:
        return normalize_money(v, allow_zero=False)


class CreateOutgoingTransactionRequest(BaseModel):
    """Validated input to initiate an outgoing offline transaction."""

    sender_wallet_id: str = Field(..., min_length=1, max_length=128)
    receiver_wallet_id: str = Field(..., min_length=1, max_length=128)
    amount: Decimal
    currency: str = Field(default="INR", min_length=3, max_length=10)
    description: Optional[str] = Field(default=None, max_length=512)
    expires_at: Optional[datetime] = None
    ttl_seconds: Optional[int] = Field(default=None, gt=0, le=31536000)
    transport_channel: TransportChannel = TransportChannel.UNKNOWN
    idempotency_key: Optional[str] = Field(default=None, max_length=128)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("sender_wallet_id", "receiver_wallet_id")
    @classmethod
    def strip_wallet_ids(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Wallet identifier cannot be blank")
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
    def validate_positive_amount(cls, v: Decimal | int | str) -> Decimal:
        return normalize_money(v, allow_zero=False)

    @field_validator("expires_at", mode="before")
    @classmethod
    def validate_expires_at(cls, v: datetime | str | None) -> datetime | None:
        if isinstance(v, str):
            v = datetime.fromisoformat(v)
        return ensure_utc(v)

    @model_validator(mode="after")
    def check_distinct_wallets(self) -> "CreateOutgoingTransactionRequest":
        if self.sender_wallet_id == self.receiver_wallet_id:
            raise ValueError("Sender and receiver wallet IDs must be different")
        return self


class TransactionRecord(BaseModel):
    """Persistent offline transaction entity."""

    transaction_id: str
    idempotency_key: Optional[str] = None
    wallet_id: str
    direction: TransactionDirection
    sender_wallet_id: str
    receiver_wallet_id: str
    amount: Decimal
    currency: str
    description: Optional[str] = None
    status: TransactionStatus
    allowance_id: Optional[str] = None
    allowance_allocations: list[AllowanceAllocation] = Field(default_factory=list)
    transport_channel: TransportChannel = TransportChannel.UNKNOWN
    payload_hash: Optional[str] = None
    signature: Optional[str] = None
    signer_device_id: Optional[str] = None
    signed_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    delivered_at: Optional[datetime] = None
    synced_at: Optional[datetime] = None
    settled_at: Optional[datetime] = None
    failure_reason: Optional[str] = None
    backend_reference: Optional[str] = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @field_validator("amount", mode="before")
    @classmethod
    def validate_amount(cls, v: Decimal | int | str) -> Decimal:
        return normalize_money(v, allow_zero=False)

    @field_validator(
        "signed_at",
        "expires_at",
        "delivered_at",
        "synced_at",
        "settled_at",
        "created_at",
        "updated_at",
        mode="before",
    )
    @classmethod
    def validate_timestamps(cls, v: datetime | str | None) -> datetime | None:
        if isinstance(v, str):
            v = datetime.fromisoformat(v)
        return ensure_utc(v)


class TransactionStatusHistoryEntry(BaseModel):
    """Audit trail entry for every transaction status transition."""

    history_id: Optional[int] = None
    transaction_id: str
    from_status: Optional[TransactionStatus] = None
    to_status: TransactionStatus
    reason: Optional[str] = None
    actor: str = "WALLET_ENGINE"
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)

    @field_validator("created_at", mode="before")
    @classmethod
    def validate_created_at(cls, v: datetime | str) -> datetime:
        if isinstance(v, str):
            v = datetime.fromisoformat(v)
        result = ensure_utc(v)
        assert result is not None
        return result


class TransactionDetail(BaseModel):
    """Transaction record paired with its complete status transition history."""

    transaction: TransactionRecord
    status_history: list[TransactionStatusHistoryEntry] = Field(default_factory=list)


class OutgoingTransactionResult(BaseModel):
    """Result returned when initiating an outgoing transaction."""

    transaction: TransactionRecord
    is_duplicate: bool = False
    ready_for_delivery: bool = False


class IncomingTransactionResult(BaseModel):
    """Result returned when processing an incoming transaction payload."""

    transaction: Optional[TransactionRecord] = None
    accepted: bool
    is_duplicate: bool = False
    status: TransactionStatus
    reason: Optional[str] = None
