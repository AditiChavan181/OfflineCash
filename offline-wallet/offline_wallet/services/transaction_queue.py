"""Persistent offline transaction queue supporting delivery, sync, and retries."""

from datetime import datetime, timedelta
import sqlite3
from typing import Optional

from offline_wallet.database.repositories._helpers import dump_json
from offline_wallet.database.repositories.sync_queue_repository import SyncQueueRepository
from offline_wallet.models._money import utc_now
from offline_wallet.models.sync import QueueStatus, QueueType, SyncQueueItem
from offline_wallet.models.transaction import TransactionRecord


class TransactionQueue:
    """Manages durable delivery, sync, and validation queue items in SQLite."""

    def __init__(
        self,
        queue_repo: SyncQueueRepository,
        *,
        base_backoff_seconds: int = 5,
        max_backoff_seconds: int = 300,
    ) -> None:
        self._queue_repo = queue_repo
        self._base_backoff_seconds = base_backoff_seconds
        self._max_backoff_seconds = max_backoff_seconds

    def enqueue(
        self,
        conn: sqlite3.Connection,
        txn: TransactionRecord,
        queue_type: QueueType,
        *,
        priority: int = 100,
        max_retries: int = 10,
        snapshot: Optional[dict[str, object]] = None,
    ) -> SyncQueueItem:
        """Idempotently enqueue a transaction for delivery, sync, or backend validation."""
        now = utc_now()
        item = SyncQueueItem(
            transaction_id=txn.transaction_id,
            wallet_id=txn.wallet_id,
            queue_type=queue_type,
            queue_status=QueueStatus.PENDING,
            priority=priority,
            retry_count=0,
            max_retries=max_retries,
            payload_snapshot_json=dump_json(snapshot) if snapshot is not None else None,
            created_at=now,
            updated_at=now,
        )
        return self._queue_repo.upsert(conn, item)

    def get_due_items(
        self,
        conn: sqlite3.Connection,
        wallet_id: str,
        queue_type: QueueType,
        *,
        now: Optional[datetime] = None,
        include_failed: bool = True,
        ignore_backoff: bool = False,
        limit: Optional[int] = None,
    ) -> list[SyncQueueItem]:
        """Return queue items ready for processing (PENDING and optionally retryable FAILED)."""
        current_time = now or utc_now()
        statuses = {QueueStatus.PENDING}
        if include_failed:
            statuses.add(QueueStatus.FAILED)
        return self._queue_repo.list_by_wallet(
            conn,
            wallet_id,
            queue_type=queue_type,
            statuses=statuses,
            due_before=None if ignore_backoff else current_time,
            limit=limit,
        )

    def list_items(
        self,
        conn: sqlite3.Connection,
        wallet_id: str,
        *,
        queue_type: Optional[QueueType] = None,
        statuses: Optional[set[QueueStatus]] = None,
    ) -> list[SyncQueueItem]:
        """List queue items for inspection or status reporting."""
        return self._queue_repo.list_by_wallet(
            conn, wallet_id, queue_type=queue_type, statuses=statuses
        )

    def list_by_batch_id(
        self, conn: sqlite3.Connection, wallet_id: str, batch_id: str
    ) -> list[SyncQueueItem]:
        """Return queue items associated with a given batch ID."""
        return self._queue_repo.list_by_batch_id(conn, wallet_id, batch_id)

    def mark_in_progress(
        self,
        conn: sqlite3.Connection,
        transaction_id: str,
        queue_type: QueueType,
        *,
        batch_id: Optional[str] = None,
        now: Optional[datetime] = None,
    ) -> Optional[SyncQueueItem]:
        """Mark an existing queue entry as IN_PROGRESS."""
        item = self._queue_repo.get_by_txn_and_type(conn, transaction_id, queue_type)
        if item is None:
            return None
        current_time = now or utc_now()
        updated = item.model_copy(
            update={
                "queue_status": QueueStatus.IN_PROGRESS,
                "last_attempt_at": current_time,
                "submission_batch_id": batch_id or item.submission_batch_id,
            }
        )
        return self._queue_repo.update(conn, updated)

    def mark_submitted(
        self,
        conn: sqlite3.Connection,
        transaction_id: str,
        queue_type: QueueType,
        batch_id: str,
        *,
        now: Optional[datetime] = None,
    ) -> Optional[SyncQueueItem]:
        """Mark a queue item as SUBMITTED to backend and awaiting authoritative reconciliation."""
        item = self._queue_repo.get_by_txn_and_type(conn, transaction_id, queue_type)
        if item is None:
            return None
        current_time = now or utc_now()
        updated = item.model_copy(
            update={
                "queue_status": QueueStatus.SUBMITTED,
                "submission_batch_id": batch_id,
                "last_attempt_at": current_time,
                "last_error": None,
            }
        )
        return self._queue_repo.update(conn, updated)

    def mark_failed(
        self,
        conn: sqlite3.Connection,
        transaction_id: str,
        queue_type: QueueType,
        error_message: str,
        *,
        now: Optional[datetime] = None,
        retry_immediately: bool = False,
    ) -> Optional[SyncQueueItem]:
        """Record a failed attempt, increment retry counter, and schedule backoff."""
        item = self._queue_repo.get_by_txn_and_type(conn, transaction_id, queue_type)
        if item is None:
            return None
        current_time = now or utc_now()
        next_retry_count = item.retry_count + 1
        if next_retry_count >= item.max_retries:
            new_status = QueueStatus.DEAD_LETTER
            next_retry_at = None
        else:
            new_status = QueueStatus.FAILED
            if retry_immediately:
                next_retry_at = current_time
            else:
                delay = min(
                    self._max_backoff_seconds,
                    self._base_backoff_seconds * (2 ** min(next_retry_count - 1, 10)),
                )
                next_retry_at = current_time + timedelta(seconds=delay)

        updated = item.model_copy(
            update={
                "queue_status": new_status,
                "retry_count": next_retry_count,
                "last_attempt_at": current_time,
                "next_retry_at": next_retry_at,
                "last_error": error_message[:1000],
            }
        )
        return self._queue_repo.update(conn, updated)

    def mark_completed(
        self,
        conn: sqlite3.Connection,
        transaction_id: str,
        queue_type: QueueType,
    ) -> Optional[SyncQueueItem]:
        """Mark a queue entry COMPLETED without deleting underlying financial records."""
        item = self._queue_repo.get_by_txn_and_type(conn, transaction_id, queue_type)
        if item is None:
            return None
        updated = item.model_copy(
            update={
                "queue_status": QueueStatus.COMPLETED,
                "last_error": None,
                "next_retry_at": None,
            }
        )
        return self._queue_repo.update(conn, updated)

    def reset_interrupted_in_progress(
        self,
        conn: sqlite3.Connection,
        wallet_id: str,
        *,
        now: Optional[datetime] = None,
    ) -> list[str]:
        """Reset IN_PROGRESS queue items back to PENDING after an interrupted run/crash."""
        current_time = now or utc_now()
        stuck = self._queue_repo.list_by_wallet(
            conn, wallet_id, statuses={QueueStatus.IN_PROGRESS}
        )
        reset_ids: list[str] = []
        for item in stuck:
            self._queue_repo.update(
                conn,
                item.model_copy(
                    update={
                        "queue_status": QueueStatus.PENDING,
                        "next_retry_at": current_time,
                        "last_error": "Recovered from interrupted operation",
                    }
                ),
            )
            reset_ids.append(item.transaction_id)
        return reset_ids
