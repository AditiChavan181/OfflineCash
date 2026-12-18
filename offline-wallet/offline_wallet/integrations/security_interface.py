"""Security integration contract for the Security Developer.

The offline wallet engine delegates all digital signature generation, signature
verification, device identity verification, and allowance authenticity checks
through SecurityInterface. No cryptographic primitives are implemented here.
"""

from abc import ABC, abstractmethod
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator

from offline_wallet.models._money import ensure_utc, normalize_money, utc_now


class SignatureRequest(BaseModel):
    """Payload handed to the security module for signing an outgoing transaction."""

    transaction_id: str
    sender_wallet_id: str
    receiver_wallet_id: str
    amount: Decimal
    currency: str
    created_at: datetime
    expires_at: Optional[datetime] = None
    payload_hash: str
    allowance_id: Optional[str] = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("amount", mode="before")
    @classmethod
    def validate_amount(cls, v: Decimal | int | str) -> Decimal:
        return normalize_money(v, allow_zero=False)

    @field_validator("created_at", "expires_at", mode="before")
    @classmethod
    def validate_timestamps(cls, v: datetime | str | None) -> datetime | None:
        if isinstance(v, str):
            v = datetime.fromisoformat(v)
        return ensure_utc(v)


class SignedTransactionPayload(BaseModel):
    """Signature artifact returned by the security module."""

    transaction_id: str
    signature: str = Field(..., min_length=1)
    signer_device_id: str = Field(..., min_length=1)
    signed_at: datetime = Field(default_factory=utc_now)
    algorithm_hint: Optional[str] = None
    metadata_updates: dict[str, Any] = Field(default_factory=dict)

    @field_validator("signed_at", mode="before")
    @classmethod
    def validate_signed_at(cls, v: datetime | str) -> datetime:
        if isinstance(v, str):
            v = datetime.fromisoformat(v)
        result = ensure_utc(v)
        assert result is not None
        return result


class VerificationRequest(BaseModel):
    """Payload handed to the security module to verify an incoming transaction."""

    transaction_id: str
    sender_wallet_id: str
    receiver_wallet_id: str
    amount: Decimal
    currency: str
    created_at: datetime
    expires_at: Optional[datetime] = None
    signature: str
    signer_device_id: Optional[str] = None
    payload_hash: str
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("amount", mode="before")
    @classmethod
    def validate_amount(cls, v: Decimal | int | str) -> Decimal:
        return normalize_money(v, allow_zero=False)

    @field_validator("created_at", "expires_at", mode="before")
    @classmethod
    def validate_timestamps(cls, v: datetime | str | None) -> datetime | None:
        if isinstance(v, str):
            v = datetime.fromisoformat(v)
        return ensure_utc(v)


class VerificationResult(BaseModel):
    """Result of verifying an incoming transaction signature."""

    is_valid: bool
    reason: Optional[str] = None
    verified_device_id: Optional[str] = None


class AllowanceVerificationResult(BaseModel):
    """Result of verifying the authenticity of a backend-issued offline allowance."""

    is_valid: bool
    reason: Optional[str] = None


class SecurityInterface(ABC):
    """Abstract interface to be implemented by the Security Developer."""

    @abstractmethod
    def sign_transaction(self, request: SignatureRequest) -> SignedTransactionPayload:
        """Sign an outgoing transaction payload using the device's secure key."""

    @abstractmethod
    def verify_transaction_signature(self, request: VerificationRequest) -> VerificationResult:
        """Verify the cryptographic signature of an incoming transaction."""

    @abstractmethod
    def verify_device_identity(self, wallet_id: str, device_id: str) -> bool:
        """Verify that a device identifier is bound to and authorised for a wallet."""

    @abstractmethod
    def verify_allowance_authenticity(
        self,
        allowance_id: str,
        wallet_id: str,
        amount: Decimal,
        currency: str,
        security_proof: Optional[str],
    ) -> AllowanceVerificationResult:
        """Verify that an offline spending allowance originated from an authorised issuer."""
