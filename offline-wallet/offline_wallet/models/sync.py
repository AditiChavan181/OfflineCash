"""Pydantic models for persistent transaction queue, synchronization status, and recovery."""

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, field_validator

from offline_wallet.models._money import ensure_utc, utc_now


class QueueType(str, Enum):
    """Purpose of a persistent queue item."""

    DELIVERY = "DELIVERY"
    SYNC = "SYNC"
    BACKEND_VALIDATION = "BACKEND_VALIDATION"


class QueueStatus(str, Enum):
    """Operational state of an item in the persistent queue."""

    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    SUBMITTED = "SUBMITTED"
    FAILED = "FAILED"
    COMPLETED = "COMPLETED"
    DEAD_LETTER = "DEAD_LETTER"


class SyncQueueItem(BaseModel):
    """Persistent queue entry surviving restarts, disconnects, and retries."""

    queue_id: Optional[int] = None
    transaction_id: str
    wallet_id: str
    queue_type: QueueType
    queue_status: QueueStatus = QueueStatus.PENDING
    priority: int = 100
    retry_count: int = 0
    max_retries: int = 10
    next_retry_at: Optional[datetime] = None
    last_attempt_at: Optional[datetime] = None
    last_error: Optional[str] = None
    submission_batch_id: Optional[str] = None
    payload_snapshot_json: Optional[str] = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @field_validator("next_retry_at", "last_attempt_at", "created_at", "updated_at", mode="before")
    @classmethod
    def validate_timestamps(cls, v: datetime | str | None) -> datetime | None:
        if isinstance(v, str):
            v = datetime.fromisoformat(v)
        return ensure_utc(v)


class SyncStatusSummary(BaseModel):
    """Frontend-friendly snapshot of wallet synchronization and queue health."""

    wallet_id: str
    last_sync_at: Optional[datetime] = None
    pending_delivery_count: int = 0
    pending_sync_count: int = 0
    submitted_count: int = 0
    failed_sync_count: int = 0
    awaiting_validation_count: int = 0
    incoming_provisional_count: int = 0
    disputed_count: int = 0


class RecoveryReport(BaseModel):
    """Summary of actions performed during crash/restart recovery."""

    wallet_id: str
    rolled_back_unsigned_transactions: list[str] = Field(default_factory=list)
    reset_interrupted_sync_items: list[str] = Field(default_factory=list)
    expired_allowances: list[str] = Field(default_factory=list)
    expired_transactions: list[str] = Field(default_factory=list)
    consistency_ok: bool = True
    consistency_warnings: list[str] = Field(default_factory=list)
    recovered_at: datetime = Field(default_factory=utc_now)
