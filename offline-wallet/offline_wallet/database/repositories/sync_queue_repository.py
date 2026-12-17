"""Repository for persistent offline delivery and synchronization queues."""

from datetime import datetime
import sqlite3
from typing import Optional

from offline_wallet.database.repositories._helpers import fmt_dt, parse_dt
from offline_wallet.models._money import utc_now
from offline_wallet.models.sync import QueueStatus, QueueType, SyncQueueItem


class SyncQueueRepository:
    """Persistence operations for `synchronization_queue`."""

    @staticmethod
    def _row_to_model(row: sqlite3.Row) -> SyncQueueItem:
        return SyncQueueItem(
            queue_id=row["queue_id"],
            transaction_id=row["transaction_id"],
            wallet_id=row["wallet_id"],
            queue_type=QueueType(row["queue_type"]),
            queue_status=QueueStatus(row["queue_status"]),
            priority=row["priority"],
            retry_count=row["retry_count"],
            max_retries=row["max_retries"],
            next_retry_at=parse_dt(row["next_retry_at"]),
            last_attempt_at=parse_dt(row["last_attempt_at"]),
            last_error=row["last_error"],
            submission_batch_id=row["submission_batch_id"],
            payload_snapshot_json=row["payload_snapshot_json"],
            created_at=parse_dt(row["created_at"]),
            updated_at=parse_dt(row["updated_at"]),
        )

    def upsert(self, conn: sqlite3.Connection, item: SyncQueueItem) -> SyncQueueItem:
        """Insert a queue item idempotently for (transaction_id, queue_type)."""
        existing = self.get_by_txn_and_type(conn, item.transaction_id, item.queue_type)
        if existing is not None:
            return existing

        cursor = conn.execute(
            """
            INSERT INTO synchronization_queue (
                transaction_id, wallet_id, queue_type, queue_status,
                priority, retry_count, max_retries, next_retry_at,
                last_attempt_at, last_error, submission_batch_id,
                payload_snapshot_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item.transaction_id,
                item.wallet_id,
                item.queue_type.value,
                item.queue_status.value,
                item.priority,
                item.retry_count,
                item.max_retries,
                fmt_dt(item.next_retry_at),
                fmt_dt(item.last_attempt_at),
                item.last_error,
                item.submission_batch_id,
                item.payload_snapshot_json,
                fmt_dt(item.created_at),
                fmt_dt(item.updated_at),
            ),
        )
        return item.model_copy(update={"queue_id": cursor.lastrowid})

    def get_by_txn_and_type(
        self, conn: sqlite3.Connection, transaction_id: str, queue_type: QueueType
    ) -> Optional[SyncQueueItem]:
        """Fetch a queue item by (transaction_id, queue_type)."""
        row = conn.execute(
            """
            SELECT * FROM synchronization_queue
            WHERE transaction_id = ? AND queue_type = ?
            """,
            (transaction_id, queue_type.value),
        ).fetchone()
        return self._row_to_model(row) if row is not None else None

    def list_by_wallet(
        self,
        conn: sqlite3.Connection,
        wallet_id: str,
        *,
        queue_type: Optional[QueueType] = None,
        statuses: Optional[set[QueueStatus]] = None,
        due_before: Optional[datetime] = None,
        limit: Optional[int] = None,
    ) -> list[SyncQueueItem]:
        """List queue items filtered by wallet, queue type, status, and readiness."""
        clauses = ["wallet_id = ?"]
        params: list[object] = [wallet_id]

        if queue_type is not None:
            clauses.append("queue_type = ?")
            params.append(queue_type.value)

        if statuses:
            placeholders = ", ".join("?" for _ in statuses)
            clauses.append(f"queue_status IN ({placeholders})")
            params.extend(sorted(s.value for s in statuses))

        if due_before is not None:
            clauses.append("(next_retry_at IS NULL OR next_retry_at <= ?)")
            params.append(fmt_dt(due_before))

        sql = (
            f"SELECT * FROM synchronization_queue WHERE {' AND '.join(clauses)} "
            "ORDER BY priority ASC, created_at ASC, queue_id ASC"
        )
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)

        rows = conn.execute(sql, params).fetchall()
        return [self._row_to_model(row) for row in rows]

    def list_by_batch_id(
        self, conn: sqlite3.Connection, wallet_id: str, batch_id: str
    ) -> list[SyncQueueItem]:
        """Return queue items tagged with a specific synchronization batch ID."""
        rows = conn.execute(
            """
            SELECT * FROM synchronization_queue
            WHERE wallet_id = ? AND submission_batch_id = ?
            ORDER BY queue_id ASC
            """,
            (wallet_id, batch_id),
        ).fetchall()
        return [self._row_to_model(row) for row in rows]

    def update(self, conn: sqlite3.Connection, item: SyncQueueItem) -> SyncQueueItem:
        """Persist updated queue state, retry counters, and batch tracking."""
        now = utc_now()
        conn.execute(
            """
            UPDATE synchronization_queue
            SET queue_type = ?,
                queue_status = ?,
                priority = ?,
                retry_count = ?,
                max_retries = ?,
                next_retry_at = ?,
                last_attempt_at = ?,
                last_error = ?,
                submission_batch_id = ?,
                payload_snapshot_json = ?,
                updated_at = ?
            WHERE transaction_id = ? AND queue_type = ?
            """,
            (
                item.queue_type.value,
                item.queue_status.value,
                item.priority,
                item.retry_count,
                item.max_retries,
                fmt_dt(item.next_retry_at),
                fmt_dt(item.last_attempt_at),
                item.last_error,
                item.submission_batch_id,
                item.payload_snapshot_json,
                fmt_dt(now),
                item.transaction_id,
                item.queue_type.value,
            ),
        )
        return item.model_copy(update={"updated_at": now})
