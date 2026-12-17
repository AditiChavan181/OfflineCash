"""Backend integration contract for the Backend Developer.

Defines the agreed payload formats for wallet registration, authorised offline
allowances, transaction synchronization batches, and authoritative backend
reconciliation responses. No HTTP/REST client or server logic is implemented here.
"""

from abc import ABC, abstractmethod
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator

from offline_wallet.models._money import ensure_utc, normalize_money, utc_now
from offline_wallet.models.transaction import TransactionDirection, TransactionStatus


class WalletRegistrationPayload(BaseModel):
    """Payload shared with backend when registering or syncing a wallet profile."""

    wallet_id: str
    owner_id: Optional[str] = None
    device_id: Optional[str] = None
    currency: str


class AuthorisedAllowancePayload(BaseModel):
    """Authorised offline spending allowance payload issued by the backend."""

    allowance_id: str
    wallet_id: str
    currency: str
    authorised_amount: Decimal
    issued_at: datetime = Field(default_factory=utc_now)
    expires_at: Optional[datetime] = None
    issuer_reference: Optional[str] = None
    security_proof: Optional[str] = None
    is_simulated: bool = False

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


class SyncTransactionItem(BaseModel):
    """Canonical transaction payload exported to the backend for synchronization."""

    transaction_id: str
    idempotency_key: Optional[str] = None
    direction: TransactionDirection
    sender_wallet_id: str
    receiver_wallet_id: str
    amount: Decimal
    currency: str
    status: TransactionStatus
    signature: Optional[str] = None
    signer_device_id: Optional[str] = None
    payload_hash: Optional[str] = None
    created_at: datetime
    signed_at: Optional[datetime] = None
    delivered_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("amount", mode="before")
    @classmethod
    def validate_amount(cls, v: Decimal | int | str) -> Decimal:
        return normalize_money(v, allow_zero=False)


class SyncBatchRequest(BaseModel):
    """Idempotent synchronization batch submitted to the backend."""

    batch_id: str
    wallet_id: str
    idempotency_key: str
    transactions: list[SyncTransactionItem]
    submitted_at: datetime = Field(default_factory=utc_now)

    @field_validator("submitted_at", mode="before")
    @classmethod
    def validate_submitted_at(cls, v: datetime | str) -> datetime:
        if isinstance(v, str):
            v = datetime.fromisoformat(v)
        result = ensure_utc(v)
        assert result is not None
        return result


class ReconciliationStatus(str, Enum):
    """Authoritative per-transaction decision returned by the backend."""

    VALIDATED = "VALIDATED"
    SETTLEMENT_PENDING = "SETTLEMENT_PENDING"
    SETTLED = "SETTLED"
    REJECTED = "REJECTED"
    DISPUTED = "DISPUTED"
    EXPIRED = "EXPIRED"


class ReconciliationItem(BaseModel):
    """Backend reconciliation outcome for a single transaction."""

    transaction_id: str
    status: ReconciliationStatus
    backend_reference: Optional[str] = None
    reason: Optional[str] = None
    release_allowance: bool = True
    settled_at: Optional[datetime] = None

    @field_validator("settled_at", mode="before")
    @classmethod
    def validate_settled_at(cls, v: datetime | str | None) -> datetime | None:
        if isinstance(v, str):
            v = datetime.fromisoformat(v)
        return ensure_utc(v)


class SyncBatchResponse(BaseModel):
    """Authoritative backend response for a synchronization batch."""

    batch_id: str
    wallet_id: str
    processed_at: datetime = Field(default_factory=utc_now)
    results: list[ReconciliationItem] = Field(default_factory=list)
    new_allowances: list[AuthorisedAllowancePayload] = Field(default_factory=list)

    @field_validator("processed_at", mode="before")
    @classmethod
    def validate_processed_at(cls, v: datetime | str) -> datetime:
        if isinstance(v, str):
            v = datetime.fromisoformat(v)
        result = ensure_utc(v)
        assert result is not None
        return result


class BackendInterface(ABC):
    """Abstract interface to be implemented by the Backend integration layer."""

    @abstractmethod
    def submit_sync_batch(self, batch: SyncBatchRequest) -> SyncBatchResponse:
        """Submit offline transactions to the backend using batch & transaction IDs for idempotency."""

    @abstractmethod
    def fetch_sync_status(self, wallet_id: str, batch_id: str) -> Optional[SyncBatchResponse]:
        """Retrieve an earlier batch response after a network drop during sync."""

    @abstractmethod
    def fetch_authorised_allowances(self, wallet_id: str) -> list[AuthorisedAllowancePayload]:
        """Fetch newly authorised offline spending allowances issued by the backend."""
