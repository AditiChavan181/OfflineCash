"""Pydantic models for local offline wallet state and creation."""

from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, field_validator

from offline_wallet.models._money import ensure_utc, normalize_money, utc_now


class WalletStatus(str, Enum):
    """Operational state of the local wallet."""

    ACTIVE = "ACTIVE"
    SUSPENDED = "SUSPENDED"
    LOCKED = "LOCKED"


class CreateWalletRequest(BaseModel):
    """Payload to initialize a local offline wallet."""

    wallet_id: str = Field(..., min_length=1, max_length=128)
    currency: str = Field(default="INR", min_length=3, max_length=10)
    owner_id: Optional[str] = Field(default=None, max_length=128)
    device_id: Optional[str] = Field(default=None, max_length=128)

    @field_validator("wallet_id", "currency")
    @classmethod
    def strip_non_empty(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank")
        return cleaned

    @field_validator("currency")
    @classmethod
    def uppercase_currency(cls, v: str) -> str:
        return v.upper()


class WalletState(BaseModel):
    """Full local wallet state distinguishing allowance, provisional, pending, and settled funds."""

    wallet_id: str
    owner_id: Optional[str] = None
    device_id: Optional[str] = None
    currency: str
    authorised_offline_allowance: Decimal = Field(default=Decimal("0.00"))
    available_offline_balance: Decimal = Field(default=Decimal("0.00"))
    total_offline_spending: Decimal = Field(default=Decimal("0.00"))
    total_incoming_provisional: Decimal = Field(default=Decimal("0.00"))
    total_outgoing_pending: Decimal = Field(default=Decimal("0.00"))
    settled_incoming_total: Decimal = Field(default=Decimal("0.00"))
    settled_outgoing_total: Decimal = Field(default=Decimal("0.00"))
    status: WalletStatus = WalletStatus.ACTIVE
    last_sync_at: Optional[datetime] = None
    version: int = 1
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @field_validator(
        "authorised_offline_allowance",
        "available_offline_balance",
        "total_offline_spending",
        "total_incoming_provisional",
        "total_outgoing_pending",
        "settled_incoming_total",
        "settled_outgoing_total",
        mode="before",
    )
    @classmethod
    def validate_money_fields(cls, v: Decimal | int | str) -> Decimal:
        return normalize_money(v, allow_zero=True)

    @field_validator("last_sync_at", "created_at", "updated_at", mode="before")
    @classmethod
    def validate_timestamps(cls, v: datetime | str | None) -> datetime | None:
        if isinstance(v, str):
            v = datetime.fromisoformat(v)
        return ensure_utc(v)
