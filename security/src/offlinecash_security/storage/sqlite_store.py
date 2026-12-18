"""Thread-safe SQLite implementation of SecurityStore."""

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from offlinecash_security.schemas import (
    AuditLogEntry,
    DeviceAttestationChallenge,
    DeviceRecord,
    DeviceStatus,
)
from offlinecash_security.storage.base import StoredTransactionRecord


def _to_iso(dt: datetime) -> str:
    utc = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    return utc.isoformat()


def _from_iso(raw: str) -> datetime:
    dt = datetime.fromisoformat(raw)
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


class SQLiteSecurityStore:
    """Self-contained SQLite persistence store for security state and audit logs."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self._db_path = str(db_path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        with self._lock:
            self._conn.close()

    def _init_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(
                """
                PRAGMA journal_mode=WAL;
                PRAGMA foreign_keys=ON;

                CREATE TABLE IF NOT EXISTS devices (
                    device_id TEXT PRIMARY KEY,
                    wallet_id TEXT NOT NULL,
                    public_key_b64 TEXT NOT NULL,
                    kid TEXT NOT NULL,
                    fingerprint_hash TEXT NOT NULL,
                    status TEXT NOT NULL,
                    registered_at TEXT NOT NULL,
                    last_seen_at TEXT,
                    attestation_verified_at TEXT,
                    quarantine_reason TEXT,
                    is_rooted_or_tampered INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS attestation_challenges (
                    challenge_id TEXT PRIMARY KEY,
                    device_id TEXT NOT NULL,
                    nonce_b64 TEXT NOT NULL,
                    issued_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS seen_nonces (
                    wallet_id TEXT NOT NULL,
                    nonce TEXT NOT NULL,
                    tx_id TEXT NOT NULL,
                    seen_at TEXT NOT NULL,
                    PRIMARY KEY (wallet_id, nonce)
                );

                CREATE TABLE IF NOT EXISTS spend_sequences (
                    wallet_id TEXT NOT NULL,
                    allowance_epoch INTEGER NOT NULL,
                    last_seq INTEGER NOT NULL,
                    PRIMARY KEY (wallet_id, allowance_epoch)
                );

                CREATE TABLE IF NOT EXISTS offline_transactions (
                    tx_id TEXT PRIMARY KEY,
                    wallet_id TEXT NOT NULL,
                    device_id TEXT NOT NULL,
                    recipient_id TEXT NOT NULL,
                    allowance_id TEXT NOT NULL,
                    allowance_epoch INTEGER NOT NULL,
                    spend_seq INTEGER NOT NULL,
                    amount_minor INTEGER NOT NULL,
                    nonce TEXT NOT NULL,
                    prev_tx_hash TEXT NOT NULL,
                    tx_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    recorded_at TEXT NOT NULL,
                    UNIQUE (wallet_id, allowance_epoch, spend_seq)
                );

                CREATE INDEX IF NOT EXISTS idx_tx_wallet_epoch
                    ON offline_transactions (wallet_id, allowance_epoch, spend_seq);

                CREATE TABLE IF NOT EXISTS security_failures (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    actor_id TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    occurred_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_failures_actor_time
                    ON security_failures (actor_id, occurred_at);

                CREATE TABLE IF NOT EXISTS audit_log (
                    seq INTEGER PRIMARY KEY,
                    timestamp TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    details_json TEXT NOT NULL,
                    prev_entry_hash TEXT NOT NULL,
                    entry_hash TEXT NOT NULL
                );
                """
            )

    # --- Devices & Attestation Challenges ---

    def save_device(self, device: DeviceRecord) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO devices (
                    device_id, wallet_id, public_key_b64, kid, fingerprint_hash,
                    status, registered_at, last_seen_at, attestation_verified_at,
                    quarantine_reason, is_rooted_or_tampered
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(device_id) DO UPDATE SET
                    wallet_id=excluded.wallet_id,
                    public_key_b64=excluded.public_key_b64,
                    kid=excluded.kid,
                    fingerprint_hash=excluded.fingerprint_hash,
                    status=excluded.status,
                    last_seen_at=excluded.last_seen_at,
                    attestation_verified_at=excluded.attestation_verified_at,
                    quarantine_reason=excluded.quarantine_reason,
                    is_rooted_or_tampered=excluded.is_rooted_or_tampered
                """,
                (
                    device.device_id,
                    device.wallet_id,
                    device.public_key_b64,
                    device.kid,
                    device.fingerprint_hash,
                    device.status.value,
                    _to_iso(device.registered_at),
                    _to_iso(device.last_seen_at) if device.last_seen_at else None,
                    _to_iso(device.attestation_verified_at) if device.attestation_verified_at else None,
                    device.quarantine_reason,
                    1 if device.is_rooted_or_tampered else 0,
                ),
            )

    def get_device(self, device_id: str) -> DeviceRecord | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM devices WHERE device_id = ?", (device_id,)
            ).fetchone()
        if row is None:
            return None
        return DeviceRecord(
            device_id=row["device_id"],
            wallet_id=row["wallet_id"],
            public_key_b64=row["public_key_b64"],
            kid=row["kid"],
            fingerprint_hash=row["fingerprint_hash"],
            status=DeviceStatus(row["status"]),
            registered_at=_from_iso(row["registered_at"]),
            last_seen_at=_from_iso(row["last_seen_at"]) if row["last_seen_at"] else None,
            attestation_verified_at=(
                _from_iso(row["attestation_verified_at"]) if row["attestation_verified_at"] else None
            ),
            quarantine_reason=row["quarantine_reason"],
            is_rooted_or_tampered=bool(row["is_rooted_or_tampered"]),
        )

    def save_challenge(self, challenge: DeviceAttestationChallenge) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO attestation_challenges (challenge_id, device_id, nonce_b64, issued_at, expires_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    challenge.challenge_id,
                    challenge.device_id,
                    challenge.nonce_b64,
                    _to_iso(challenge.issued_at),
                    _to_iso(challenge.expires_at),
                ),
            )

    def pop_challenge(self, challenge_id: str) -> DeviceAttestationChallenge | None:
        with self._lock, self._conn:
            row = self._conn.execute(
                "SELECT * FROM attestation_challenges WHERE challenge_id = ?",
                (challenge_id,),
            ).fetchone()
            if row is None:
                return None
            self._conn.execute(
                "DELETE FROM attestation_challenges WHERE challenge_id = ?",
                (challenge_id,),
            )
        return DeviceAttestationChallenge(
            challenge_id=row["challenge_id"],
            device_id=row["device_id"],
            nonce_b64=row["nonce_b64"],
            issued_at=_from_iso(row["issued_at"]),
            expires_at=_from_iso(row["expires_at"]),
        )

    # --- Replay Protection ---

    def has_seen_nonce(self, wallet_id: str, nonce: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM seen_nonces WHERE wallet_id = ? AND nonce = ?",
                (wallet_id, nonce),
            ).fetchone()
        return row is not None

    def record_nonce(self, wallet_id: str, nonce: str, tx_id: str, seen_at: datetime) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO seen_nonces (wallet_id, nonce, tx_id, seen_at) VALUES (?, ?, ?, ?)",
                (wallet_id, nonce, tx_id, _to_iso(seen_at)),
            )

    def try_record_nonce(self, wallet_id: str, nonce: str, tx_id: str, seen_at: datetime) -> bool:
        """Atomically record a nonce if unseen; returns False if already present."""
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "INSERT OR IGNORE INTO seen_nonces (wallet_id, nonce, tx_id, seen_at) VALUES (?, ?, ?, ?)",
                (wallet_id, nonce, tx_id, _to_iso(seen_at)),
            )
            return cursor.rowcount == 1

    def get_last_spend_seq(self, wallet_id: str, allowance_epoch: int) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT last_seq FROM spend_sequences WHERE wallet_id = ? AND allowance_epoch = ?",
                (wallet_id, allowance_epoch),
            ).fetchone()
        return int(row["last_seq"]) if row is not None else 0

    def set_last_spend_seq(self, wallet_id: str, allowance_epoch: int, seq: int) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO spend_sequences (wallet_id, allowance_epoch, last_seq)
                VALUES (?, ?, ?)
                ON CONFLICT(wallet_id, allowance_epoch) DO UPDATE SET last_seq = excluded.last_seq
                """,
                (wallet_id, allowance_epoch, seq),
            )

    # --- Offline Transaction Ledger & Security Failures ---

    @staticmethod
    def _row_to_tx(row: sqlite3.Row) -> StoredTransactionRecord:
        return StoredTransactionRecord(
            tx_id=row["tx_id"],
            wallet_id=row["wallet_id"],
            device_id=row["device_id"],
            recipient_id=row["recipient_id"],
            allowance_id=row["allowance_id"],
            allowance_epoch=int(row["allowance_epoch"]),
            spend_seq=int(row["spend_seq"]),
            amount_minor=int(row["amount_minor"]),
            nonce=row["nonce"],
            prev_tx_hash=row["prev_tx_hash"],
            tx_hash=row["tx_hash"],
            created_at=_from_iso(row["created_at"]),
            recorded_at=_from_iso(row["recorded_at"]),
        )

    def list_epoch_transactions(self, wallet_id: str, allowance_epoch: int) -> list[StoredTransactionRecord]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM offline_transactions
                WHERE wallet_id = ? AND allowance_epoch = ?
                ORDER BY spend_seq ASC, recorded_at ASC
                """,
                (wallet_id, allowance_epoch),
            ).fetchall()
        return [self._row_to_tx(r) for r in rows]

    def get_transaction_by_id(self, tx_id: str) -> StoredTransactionRecord | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM offline_transactions WHERE tx_id = ?", (tx_id,)
            ).fetchone()
        return self._row_to_tx(row) if row is not None else None

    def record_transaction(self, record: StoredTransactionRecord) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO offline_transactions (
                    tx_id, wallet_id, device_id, recipient_id, allowance_id,
                    allowance_epoch, spend_seq, amount_minor, nonce,
                    prev_tx_hash, tx_hash, created_at, recorded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.tx_id,
                    record.wallet_id,
                    record.device_id,
                    record.recipient_id,
                    record.allowance_id,
                    record.allowance_epoch,
                    record.spend_seq,
                    record.amount_minor,
                    record.nonce,
                    record.prev_tx_hash,
                    record.tx_hash,
                    _to_iso(record.created_at),
                    _to_iso(record.recorded_at),
                ),
            )

    def commit_verified_transaction(self, record: StoredTransactionRecord) -> None:
        """Atomically persist replay nonce, monotonic sequence, and verified transaction."""
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO seen_nonces (wallet_id, nonce, tx_id, seen_at) VALUES (?, ?, ?, ?)",
                (record.wallet_id, record.nonce, record.tx_id, _to_iso(record.recorded_at)),
            )
            self._conn.execute(
                """
                INSERT INTO spend_sequences (wallet_id, allowance_epoch, last_seq)
                VALUES (?, ?, ?)
                ON CONFLICT(wallet_id, allowance_epoch) DO UPDATE SET
                    last_seq = MAX(spend_sequences.last_seq, excluded.last_seq)
                """,
                (record.wallet_id, record.allowance_epoch, record.spend_seq),
            )
            self._conn.execute(
                """
                INSERT INTO offline_transactions (
                    tx_id, wallet_id, device_id, recipient_id, allowance_id,
                    allowance_epoch, spend_seq, amount_minor, nonce,
                    prev_tx_hash, tx_hash, created_at, recorded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.tx_id,
                    record.wallet_id,
                    record.device_id,
                    record.recipient_id,
                    record.allowance_id,
                    record.allowance_epoch,
                    record.spend_seq,
                    record.amount_minor,
                    record.nonce,
                    record.prev_tx_hash,
                    record.tx_hash,
                    _to_iso(record.created_at),
                    _to_iso(record.recorded_at),
                ),
            )

    def list_recent_wallet_transactions(self, wallet_id: str, since: datetime) -> list[StoredTransactionRecord]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM offline_transactions
                WHERE wallet_id = ? AND created_at >= ?
                ORDER BY created_at ASC
                """,
                (wallet_id, _to_iso(since)),
            ).fetchall()
        return [self._row_to_tx(r) for r in rows]

    def record_security_failure(self, actor_id: str, reason: str, occurred_at: datetime) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO security_failures (actor_id, reason, occurred_at) VALUES (?, ?, ?)",
                (actor_id, reason, _to_iso(occurred_at)),
            )

    def count_recent_security_failures(self, actor_id: str, since: datetime) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS cnt FROM security_failures WHERE actor_id = ? AND occurred_at >= ?",
                (actor_id, _to_iso(since)),
            ).fetchone()
        return int(row["cnt"]) if row is not None else 0

    # --- Tamper-Evident Audit Log ---

    def get_last_audit_entry(self) -> AuditLogEntry | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM audit_log ORDER BY seq DESC LIMIT 1"
            ).fetchone()
        if row is None:
            return None
        return AuditLogEntry(
            seq=int(row["seq"]),
            timestamp=_from_iso(row["timestamp"]),
            event_type=row["event_type"],
            actor_id=row["actor_id"],
            outcome=row["outcome"],
            details=json.loads(row["details_json"]),
            prev_entry_hash=row["prev_entry_hash"],
            entry_hash=row["entry_hash"],
        )

    def append_audit_entry(self, entry: AuditLogEntry) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO audit_log (
                    seq, timestamp, event_type, actor_id, outcome,
                    details_json, prev_entry_hash, entry_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry.seq,
                    _to_iso(entry.timestamp),
                    entry.event_type,
                    entry.actor_id,
                    entry.outcome,
                    json.dumps(entry.details, sort_keys=True, separators=(",", ":")),
                    entry.prev_entry_hash,
                    entry.entry_hash,
                ),
            )

    def list_audit_entries(self, limit: int | None = None) -> list[AuditLogEntry]:
        query = "SELECT * FROM audit_log ORDER BY seq ASC"
        params: tuple[int, ...] = ()
        if limit is not None:
            query += " LIMIT ?"
            params = (limit,)
        with self._lock:
            rows = self._conn.execute(query, params).fetchall()
        return [
            AuditLogEntry(
                seq=int(r["seq"]),
                timestamp=_from_iso(r["timestamp"]),
                event_type=r["event_type"],
                actor_id=r["actor_id"],
                outcome=r["outcome"],
                details=json.loads(r["details_json"]),
                prev_entry_hash=r["prev_entry_hash"],
                entry_hash=r["entry_hash"],
            )
            for r in rows
        ]
