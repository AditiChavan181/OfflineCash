"""Wallet, device registration proxy, and offline allowance schemas."""

from datetime import datetime

from offlinecash_security.schemas import SignedOfflineAllowance
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator


class CreateWalletRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    wallet_id: str | None = Field(default=None, min_length=3, max_length=128)
    currency: str = Field(default="INR", min_length=3, max_length=6)

    @field_validator("currency", mode="after")
    @classmethod
    def _upper_currency(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned.isalpha():
            raise ValueError("Currency code must be alphabetic ISO-4217 style")
        return cleaned


class WalletBalanceResponse(BaseModel):
    wallet_id: str
    currency: str
    available_minor: StrictInt
    reserved_minor: StrictInt
    ledger_balance_minor: StrictInt
    status: str
    updated_at: datetime


class WalletResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str
    currency: str
    status: str
    available_minor: StrictInt
    reserved_minor: StrictInt
    ledger_balance_minor: StrictInt
    next_allowance_epoch: int
    created_at: datetime
    updated_at: datetime


class RegisterWalletDeviceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_id: str = Field(min_length=3, max_length=128)
    wallet_id: str = Field(min_length=3, max_length=128)
    public_key_b64: str = Field(min_length=32, max_length=128)
    device_fingerprint: str = Field(min_length=4, max_length=512)
    is_rooted_or_tampered: bool = False


class ReserveAllowanceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    wallet_id: str = Field(min_length=3, max_length=128)
    device_id: str = Field(min_length=3, max_length=128)
    max_total_minor: StrictInt = Field(gt=0)
    max_tx_minor: StrictInt = Field(gt=0)
    ttl_seconds: StrictInt | None = Field(default=None, gt=0)
    idempotency_key: str = Field(min_length=8, max_length=128)


class AllowanceResponse(BaseModel):
    allowance_id: str
    wallet_id: str
    device_id: str
    allowance_epoch: int
    currency: str
    max_total_minor: StrictInt
    max_tx_minor: StrictInt
    consumed_minor: StrictInt
    reserved_remaining_minor: StrictInt
    status: str
    issued_at: datetime
    expires_at: datetime
    signed_allowance: SignedOfflineAllowance
