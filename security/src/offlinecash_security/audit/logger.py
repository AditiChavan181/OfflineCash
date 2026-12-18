"""Append-only SHA-256 hash-chained audit logger with automatic secret redaction."""

import threading
from datetime import datetime, timezone
from typing import Any

from offlinecash_security.config import SecuritySettings
from offlinecash_security.crypto.hashing import GENESIS_HASH, constant_time_equals, domain_hash
from offlinecash_security.exceptions import AuditIntegrityError
from offlinecash_security.schemas import AuditLogEntry
from offlinecash_security.storage.base import SecurityStore

AUDIT_DOMAIN = "AUDIT_ENTRY"


class AuditLogger:
    """Writes immutable, hash-chained audit records and verifies chain integrity."""

    def __init__(
        self,
        store: SecurityStore,
        settings: SecuritySettings | None = None,
    ) -> None:
        self._store = store
        self._settings = settings or SecuritySettings()
        self._lock = threading.RLock()

    def _redact(self, value: Any) -> Any:
        if isinstance(value, dict):
            redacted: dict[str, Any] = {}
            for k, v in value.items():
                key_lower = str(k).lower()
                if any(sensitive in key_lower for sensitive in self._settings.redacted_fields):
                    redacted[str(k)] = "[REDACTED]"
                else:
                    redacted[str(k)] = self._redact(v)
            return redacted
        if isinstance(value, (list, tuple)):
            return [self._redact(item) for item in value]
        return value

    def _compute_entry_hash(
        self,
        *,
        seq: int,
        timestamp: datetime,
        event_type: str,
        actor_id: str,
        outcome: str,
        details: dict[str, Any],
        prev_entry_hash: str,
    ) -> str:
        body = {
            "seq": seq,
            "timestamp": timestamp,
            "event_type": event_type,
            "actor_id": actor_id,
            "outcome": outcome,
            "details": details,
            "prev_entry_hash": prev_entry_hash,
        }
        return domain_hash(AUDIT_DOMAIN, body, prefix=self._settings.domain_prefix)

    def log_event(
        self,
        *,
        event_type: str,
        actor_id: str,
        outcome: str,
        details: dict[str, Any] | None = None,
        now: datetime | None = None,
    ) -> AuditLogEntry:
        """Append a redacted, hash-chained audit entry."""
        ts = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        clean_details = self._redact(details or {})

        with self._lock:
            last = self._store.get_last_audit_entry()
            seq = (last.seq + 1) if last is not None else 1
            prev_hash = last.entry_hash if last is not None else GENESIS_HASH
            entry_hash = self._compute_entry_hash(
                seq=seq,
                timestamp=ts,
                event_type=event_type,
                actor_id=actor_id,
                outcome=outcome,
                details=clean_details,
                prev_entry_hash=prev_hash,
            )
            entry = AuditLogEntry(
                seq=seq,
                timestamp=ts,
                event_type=event_type,
                actor_id=actor_id,
                outcome=outcome,
                details=clean_details,
                prev_entry_hash=prev_hash,
                entry_hash=entry_hash,
            )
            self._store.append_audit_entry(entry)
            return entry

    def verify_chain(self) -> int:
        """Verify every link in the audit chain; returns count verified or raises AuditIntegrityError."""
        with self._lock:
            entries = self._store.list_audit_entries()
        expected_prev = GENESIS_HASH
        expected_seq = 1

        for entry in entries:
            if entry.seq != expected_seq:
                raise AuditIntegrityError(
                    f"Audit sequence gap or reordering: expected seq={expected_seq}, got {entry.seq}"
                )
            if not constant_time_equals(entry.prev_entry_hash, expected_prev):
                raise AuditIntegrityError(
                    f"Audit prev_entry_hash mismatch at seq={entry.seq}"
                )
            recomputed = self._compute_entry_hash(
                seq=entry.seq,
                timestamp=entry.timestamp,
                event_type=entry.event_type,
                actor_id=entry.actor_id,
                outcome=entry.outcome,
                details=entry.details,
                prev_entry_hash=entry.prev_entry_hash,
            )
            if not constant_time_equals(entry.entry_hash, recomputed):
                raise AuditIntegrityError(
                    f"Audit entry tampering detected at seq={entry.seq}"
                )
            expected_prev = entry.entry_hash
            expected_seq += 1

        return len(entries)

    def list_entries(self, limit: int | None = None) -> list[AuditLogEntry]:
        """Return ordered audit entries."""
        return self._store.list_audit_entries(limit=limit)
