"""Transaction, offline synchronization, and review resolution schemas."""

from datetime import datetime
from typing import Any

from offlinecash_security.schemas import SignedOfflineTransaction
from pydantic import BaseModel, ConfigDict, Field, StrictInt


class OnlineTransferRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sender_wallet_id: str = Field(min_length=3, max_length=128)
    recipient_wallet_id: str = Field(min_length=3, max_length=128)
    amount_minor: StrictInt = Field(gt=0)
    currency: str = Field(default="INR", min_length=3, max_length=6)
    idempotency_key: str = Field(min_length=8, max_length=128)
    note: str | None = Field(default=None, max_length=256)


class OfflineSyncBatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batch_id: str = Field(min_length=6, max_length=128)
    wallet_id: str = Field(min_length=3, max_length=128)
    idempotency_key: str = Field(min_length=8, max_length=128)
    transactions: list[SignedOfflineTransaction] = Field(min_length=1, max_length=100)


class OfflineSyncItemResult(BaseModel):
    tx_id: str
    status: str
    accepted: bool
    settled: bool
    security_tx_hash: str | None = None
    double_spend_verdict: str | None = None
    fraud_score: int | None = None
    remaining_allowance_minor: StrictInt | None = None
    error_code: str | None = None
    reason: str | None = None
    audit_entry_hash: str | None = None


class OfflineSyncResponse(BaseModel):
    batch_id: str
    wallet_id: str
    processed_at: datetime
    results: list[OfflineSyncItemResult]


class WalletTransactionResponse(BaseModel):
    tx_id: str
    tx_type: str
    sender_wallet_id: str | None
    recipient_wallet_id: str | None
    claimed_recipient_id: str | None
    allowance_id: str | None
    device_id: str | None
    amount_minor: StrictInt
    currency: str
    status: str
    failure_code: str | None
    failure_reason: str | None
    security_tx_hash: str | None
    fraud_score: int | None
    double_spend_verdict: str | None
    audit_entry_hash: str | None
    created_at: datetime
    settled_at: datetime | None


class WalletHistoryItem(BaseModel):
    tx_id: str
    tx_type: str
    direction: str  # DEBIT | CREDIT | INTERNAL
    counterparty_wallet_id: str | None
    amount_minor: StrictInt
    currency: str
    status: str
    failure_code: str | None = None
    failure_reason: str | None = None
    created_at: datetime
    settled_at: datetime | None


class ReviewResolutionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: str = Field(pattern="^(APPROVE_AND_SETTLE|REJECT)$")
    reason: str = Field(min_length=3, max_length=256)


# --- Compatibility DTOs aligned with Person 3 offline_wallet.integrations.backend_interface ---


class P3SyncTransactionItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    transaction_id: str
    idempotency_key: str | None = None
    sender_wallet_id: str
    receiver_wallet_id: str
    currency: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class P3SyncBatchRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    batch_id: str
    wallet_id: str
    idempotency_key: str
    transactions: list[P3SyncTransactionItem] = Field(min_length=1, max_length=100)


class P3ReconciliationItem(BaseModel):
    transaction_id: str
    status: str
    backend_reference: str | None = None
    reason: str | None = None
    release_allowance: bool = True
    settled_at: datetime | None = None


class P3SyncBatchResponse(BaseModel):
    batch_id: str
    wallet_id: str
    processed_at: datetime
    results: list[P3ReconciliationItem]
    new_allowances: list[dict[str, Any]] = Field(default_factory=list)
