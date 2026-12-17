"""Repository for offline transactions and immutable status audit history."""

import json
import sqlite3
from typing import Optional

from offline_wallet.database.repositories._helpers import dump_json, fmt_dt, fmt_money, parse_dt
from offline_wallet.exceptions import DuplicateTransactionError, TransactionNotFoundError
from offline_wallet.models._money import utc_now
from offline_wallet.models.transaction import (
    AllowanceAllocation,
    TransactionDirection,
    TransactionRecord,
    TransactionStatus,
    TransactionStatusHistoryEntry,
    TransportChannel,
)


class TransactionRepository:
    """Persistence operations for `transactions` and `transaction_status_history`."""

    @staticmethod
    def _row_to_transaction(row: sqlite3.Row) -> TransactionRecord:
        raw_allocs = json.loads(row["allowance_allocations_json"] or "[]")
        allocations = [AllowanceAllocation(**item) for item in raw_allocs]
        return TransactionRecord(
            transaction_id=row["transaction_id"],
            idempotency_key=row["idempotency_key"],
            wallet_id=row["wallet_id"],
            direction=TransactionDirection(row["direction"]),
            sender_wallet_id=row["sender_wallet_id"],
            receiver_wallet_id=row["receiver_wallet_id"],
            amount=row["amount"],
            currency=row["currency"],
            description=row["description"],
            status=TransactionStatus(row["status"]),
            allowance_id=row["allowance_id"],
            allowance_allocations=allocations,
            transport_channel=TransportChannel(row["transport_channel"]),
            payload_hash=row["payload_hash"],
            signature=row["signature"],
            signer_device_id=row["signer_device_id"],
            signed_at=parse_dt(row["signed_at"]),
            expires_at=parse_dt(row["expires_at"]),
            delivered_at=parse_dt(row["delivered_at"]),
            synced_at=parse_dt(row["synced_at"]),
            settled_at=parse_dt(row["settled_at"]),
            failure_reason=row["failure_reason"],
            backend_reference=row["backend_reference"],
            metadata=json.loads(row["metadata_json"] or "{}"),
            created_at=parse_dt(row["created_at"]),
            updated_at=parse_dt(row["updated_at"]),
        )

    @staticmethod
    def _row_to_history(row: sqlite3.Row) -> TransactionStatusHistoryEntry:
        return TransactionStatusHistoryEntry(
            history_id=row["history_id"],
            transaction_id=row["transaction_id"],
            from_status=TransactionStatus(row["from_status"]) if row["from_status"] else None,
            to_status=TransactionStatus(row["to_status"]),
            reason=row["reason"],
            actor=row["actor"],
            metadata=json.loads(row["metadata_json"] or "{}"),
            created_at=parse_dt(row["created_at"]),
        )

    def create(self, conn: sqlite3.Connection, txn: TransactionRecord) -> TransactionRecord:
        """Insert a new transaction record enforcing unique transaction_id and idempotency_key."""
        allocs_payload = [
            {"allowance_id": item.allowance_id, "amount": fmt_money(item.amount)}
            for item in txn.allowance_allocations
        ]
        try:
            conn.execute(
                """
                INSERT INTO transactions (
                    transaction_id, idempotency_key, wallet_id, direction,
                    sender_wallet_id, receiver_wallet_id, amount, currency,
                    description, status, allowance_id, allowance_allocations_json,
                    transport_channel, payload_hash, signature, signer_device_id,
                    signed_at, expires_at, delivered_at, synced_at, settled_at,
                    failure_reason, backend_reference, metadata_json,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    txn.transaction_id,
                    txn.idempotency_key,
                    txn.wallet_id,
                    txn.direction.value,
                    txn.sender_wallet_id,
                    txn.receiver_wallet_id,
                    fmt_money(txn.amount),
                    txn.currency,
                    txn.description,
                    txn.status.value,
                    txn.allowance_id,
                    dump_json(allocs_payload),
                    txn.transport_channel.value,
                    txn.payload_hash,
                    txn.signature,
                    txn.signer_device_id,
                    fmt_dt(txn.signed_at),
                    fmt_dt(txn.expires_at),
                    fmt_dt(txn.delivered_at),
                    fmt_dt(txn.synced_at),
                    fmt_dt(txn.settled_at),
                    txn.failure_reason,
                    txn.backend_reference,
                    dump_json(txn.metadata),
                    fmt_dt(txn.created_at),
                    fmt_dt(txn.updated_at),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise DuplicateTransactionError(
                f"Duplicate transaction detected for ID '{txn.transaction_id}'"
            ) from exc
        return txn

    def get(self, conn: sqlite3.Connection, transaction_id: str) -> Optional[TransactionRecord]:
        """Fetch a transaction by ID or return None."""
        row = conn.execute(
            "SELECT * FROM transactions WHERE transaction_id = ?",
            (transaction_id,),
        ).fetchone()
        return self._row_to_transaction(row) if row is not None else None

    def get_required(self, conn: sqlite3.Connection, transaction_id: str) -> TransactionRecord:
        """Fetch a transaction by ID or raise TransactionNotFoundError."""
        txn = self.get(conn, transaction_id)
        if txn is None:
            raise TransactionNotFoundError(f"Transaction '{transaction_id}' not found")
        return txn

    def get_by_idempotency_key(
        self, conn: sqlite3.Connection, idempotency_key: str
    ) -> Optional[TransactionRecord]:
        """Fetch a transaction by its caller-supplied idempotency key."""
        row = conn.execute(
            "SELECT * FROM transactions WHERE idempotency_key = ?",
            (idempotency_key,),
        ).fetchone()
        return self._row_to_transaction(row) if row is not None else None

    def update(self, conn: sqlite3.Connection, txn: TransactionRecord) -> TransactionRecord:
        """Persist updated transaction fields."""
        now = utc_now()
        allocs_payload = [
            {"allowance_id": item.allowance_id, "amount": fmt_money(item.amount)}
            for item in txn.allowance_allocations
        ]
        cursor = conn.execute(
            """
            UPDATE transactions
            SET status = ?,
                allowance_id = ?,
                allowance_allocations_json = ?,
                transport_channel = ?,
                payload_hash = ?,
                signature = ?,
                signer_device_id = ?,
                signed_at = ?,
                expires_at = ?,
                delivered_at = ?,
                synced_at = ?,
                settled_at = ?,
                failure_reason = ?,
                backend_reference = ?,
                metadata_json = ?,
                updated_at = ?
            WHERE transaction_id = ?
            """,
            (
                txn.status.value,
                txn.allowance_id,
                dump_json(allocs_payload),
                txn.transport_channel.value,
                txn.payload_hash,
                txn.signature,
                txn.signer_device_id,
                fmt_dt(txn.signed_at),
                fmt_dt(txn.expires_at),
                fmt_dt(txn.delivered_at),
                fmt_dt(txn.synced_at),
                fmt_dt(txn.settled_at),
                txn.failure_reason,
                txn.backend_reference,
                dump_json(txn.metadata),
                fmt_dt(now),
                txn.transaction_id,
            ),
        )
        if cursor.rowcount == 0:
            raise TransactionNotFoundError(f"Transaction '{txn.transaction_id}' not found")
        return txn.model_copy(update={"updated_at": now})

    def list_by_wallet(
        self,
        conn: sqlite3.Connection,
        wallet_id: str,
        *,
        statuses: Optional[set[TransactionStatus]] = None,
        direction: Optional[TransactionDirection] = None,
        limit: Optional[int] = None,
    ) -> list[TransactionRecord]:
        """List transactions for a wallet with optional status, direction, and limit filters."""
        clauses = ["wallet_id = ?"]
        params: list[object] = [wallet_id]

        if direction is not None:
            clauses.append("direction = ?")
            params.append(direction.value)

        if statuses:
            placeholders = ", ".join("?" for _ in statuses)
            clauses.append(f"status IN ({placeholders})")
            params.extend(sorted(s.value for s in statuses))

        sql = f"SELECT * FROM transactions WHERE {' AND '.join(clauses)} ORDER BY created_at DESC, transaction_id DESC"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)

        rows = conn.execute(sql, params).fetchall()
        return [self._row_to_transaction(row) for row in rows]

    def add_history(
        self,
        conn: sqlite3.Connection,
        entry: TransactionStatusHistoryEntry,
    ) -> TransactionStatusHistoryEntry:
        """Append an immutable status transition entry."""
        cursor = conn.execute(
            """
            INSERT INTO transaction_status_history (
                transaction_id, from_status, to_status, reason, actor, metadata_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                entry.transaction_id,
                entry.from_status.value if entry.from_status else None,
                entry.to_status.value,
                entry.reason,
                entry.actor,
                dump_json(entry.metadata),
                fmt_dt(entry.created_at),
            ),
        )
        return entry.model_copy(update={"history_id": cursor.lastrowid})

    def get_history(
        self, conn: sqlite3.Connection, transaction_id: str
    ) -> list[TransactionStatusHistoryEntry]:
        """Return ordered status transition history for a transaction."""
        rows = conn.execute(
            """
            SELECT * FROM transaction_status_history
            WHERE transaction_id = ?
            ORDER BY history_id ASC
            """,
            (transaction_id,),
        ).fetchall()
        return [self._row_to_history(row) for row in rows]
