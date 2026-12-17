"""Pydantic models for authorised offline spending allowances."""

from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, field_validator

from offline_wallet.models._money import ensure_utc, normalize_money, utc_now


class AllowanceStatus(str, Enum):
    """Lifecycle states of an authorised offline spending allowance."""

    ACTIVE = "ACTIVE"
    EXHAUSTED = "EXHAUSTED"
    EXPIRED = "EXPIRED"
    REVOKED = "REVOKED"


class OfflineAllowance(BaseModel):
    """Represents an authorised offline spending allowance issued for a wallet."""

    allowance_id: str = Field(..., min_length=1, max_length=128)
    wallet_id: str = Field(..., min_length=1, max_length=128)
    currency: str = Field(..., min_length=3, max_length=10)
    authorised_amount: Decimal
    remaining_amount: Decimal
    status: AllowanceStatus = AllowanceStatus.ACTIVE
    issuer_reference: Optional[str] = None
    security_proof: Optional[str] = None
    is_simulated: bool = False
    issued_at: datetime = Field(default_factory=utc_now)
    expires_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @property
    def spent_amount(self) -> Decimal:
        """Amount already spent or reserved against this allowance."""
        return self.authorised_amount - self.remaining_amount

    @field_validator("currency")
    @classmethod
    def uppercase_currency(cls, v: str) -> str:
        cleaned = v.strip().upper()
        if not cleaned:
            raise ValueError("Currency cannot be blank")
        return cleaned

    @field_validator("authorised_amount", mode="before")
    @classmethod
    def validate_authorised(cls, v: Decimal | int | str) -> Decimal:
        return normalize_money(v, allow_zero=False)

    @field_validator("remaining_amount", mode="before")
    @classmethod
    def validate_remaining(cls, v: Decimal | int | str) -> Decimal:
        return normalize_money(v, allow_zero=True)

    @field_validator("issued_at", "expires_at", "created_at", "updated_at", mode="before")
    @classmethod
    def validate_timestamps(cls, v: datetime | str | None) -> datetime | None:
        if isinstance(v, str):
            v = datetime.fromisoformat(v)
        return ensure_utc(v)


class GrantAllowanceRequest(BaseModel):
    """Request to register an authorised offline allowance on a local wallet."""

    allowance_id: str = Field(..., min_length=1, max_length=128)
    wallet_id: str = Field(..., min_length=1, max_length=128)
    currency: str = Field(..., min_length=3, max_length=10)
    authorised_amount: Decimal
    issued_at: datetime = Field(default_factory=utc_now)
    expires_at: Optional[datetime] = None
    issuer_reference: Optional[str] = None
    security_proof: Optional[str] = None
    is_simulated: bool = False

    @field_validator("allowance_id", "wallet_id")
    @classmethod
    def strip_ids(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Identifier cannot be blank")
        return cleaned

    @field_validator("currency")
    @classmethod
    def uppercase_currency(cls, v: str) -> str:
        cleaned = v.strip().upper()
        if not cleaned:
            raise ValueError("Currency cannot be blank")
        return cleaned

    @field_validator("authorised_amount", mode="before")
    @classmethod
    def validate_amount(cls, v: Decimal | int | str) -> Decimal:
        return normalize_money(v, allow_zero=False)

    @field_validator("issued_at", "expires_at", mode="before")
    @classmethod
    def validate_timestamps(cls, v: datetime | str | None) -> datetime | None:
        if isinstance(v, str):
            v = datetime.fromisoformat(v)
        return ensure_utc(v)
