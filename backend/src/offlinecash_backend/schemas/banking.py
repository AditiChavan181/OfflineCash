"""Banking integration, bank transaction history, and reconciliation schemas."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, StrictInt


class LinkBankAccountRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    wallet_id: str = Field(min_length=3, max_length=128)
    external_account_ref: str = Field(min_length=4, max_length=128)
    account_number_last4: str = Field(min_length=4, max_length=4, pattern=r"^\d{4}$")
    bank_name: str = Field(min_length=2, max_length=128)
    routing_code: str = Field(min_length=4, max_length=32)


class LinkedBankAccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    wallet_id: str
    provider_code: str
    external_account_ref: str
    masked_account: str
    bank_name: str
    routing_code: str
    status: str
    last_synced_at: datetime | None
    created_at: datetime


class BankDepositRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    linked_bank_account_id: str = Field(min_length=6, max_length=64)
    amount_minor: StrictInt = Field(gt=0)
    currency: str = Field(default="INR", min_length=3, max_length=6)
    idempotency_key: str = Field(min_length=8, max_length=128)


class BankWithdrawalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    linked_bank_account_id: str = Field(min_length=6, max_length=64)
    amount_minor: StrictInt = Field(gt=0)
    currency: str = Field(default="INR", min_length=3, max_length=6)
    idempotency_key: str = Field(min_length=8, max_length=128)


class BankHistoryItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    linked_bank_account_id: str
    wallet_id: str
    wallet_tx_id: str | None
    provider_code: str
    external_bank_tx_id: str
    direction: str
    amount_minor: StrictInt
    currency: str
    bank_status: str
    reconciliation_status: str
    occurred_at: datetime
    imported_at: datetime


class BankSyncResponse(BaseModel):
    linked_bank_account_id: str
    provider_code: str
    imported_count: int
    synced_at: datetime


class ReconciliationExceptionItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    run_id: str
    bank_tx_id: str | None
    wallet_tx_id: str | None
    outcome: str
    discrepancy_minor: StrictInt
    notes: str | None
    resolved: bool
    created_at: datetime


class ReconciliationRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    provider_code: str
    status: str
    matched_count: int
    mismatch_count: int
    orphan_bank_count: int
    orphan_wallet_count: int
    started_at: datetime
    completed_at: datetime | None
    exceptions: list[ReconciliationExceptionItem] = Field(default_factory=list)
