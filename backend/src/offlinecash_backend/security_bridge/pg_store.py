"""SQLAlchemy/PostgreSQL implementation of Person 4's SecurityStore protocol."""

import json
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from typing import Iterator

from offlinecash_security.schemas import (
    AuditLogEntry,
    DeviceAttestationChallenge,
    DeviceRecord,
    DeviceStatus,
)
from offlinecash_security.storage.base import StoredTransactionRecord
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from offlinecash_backend.db.base import ensure_utc
from offlinecash_backend.db.models import (
    SecAttestationChallengeModel,
    SecAuditLogModel,
    SecDeviceModel,
    SecOfflineTransactionModel,
    SecSecurityFailureModel,
    SecSeenNonceModel,
    SecSpendSequenceModel,
)

_AUDIT_ADVISORY_LOCK_KEY = 74829103
_active_security_session: ContextVar[Session | None] = ContextVar("active_security_session", default=None)


def get_bound_security_session() -> Session | None:
    """Return the active request/service SQLAlchemy Session bound to this execution context."""
    return _active_security_session.get()


@contextmanager
def bind_security_session(session: Session) -> Iterator[Session]:
    """Bind an active SQLAlchemy Session so security store calls participate in the same ACID tx."""
    token = _active_security_session.set(session)
    try:
        yield session
    finally:
        _active_security_session.reset(token)


class SQLAlchemySecurityStore:
    """PostgreSQL-compatible SecurityStore sharing the active SQLAlchemy Session when bound."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory
        self._lock = threading.RLock()

    @contextmanager
    def _session_scope(self, *, write: bool = False) -> Iterator[Session]:
        bound = _active_security_session.get()
        if bound is not None:
            yield bound
            if write:
                bound.flush()
            return

        session = self._session_factory()
        try:
            yield session
            if write:
                session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    @staticmethod
    def _acquire_audit_lock(session: Session) -> None:
        bind = session.get_bind()
        if bind is not None and bind.dialect.name == "postgresql":
            session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _AUDIT_ADVISORY_LOCK_KEY})

    # --- Devices & Attestation Challenges ---

    def save_device(self, device: DeviceRecord) -> None:
        with self._lock, self._session_scope(write=True) as session:
            existing = session.get(SecDeviceModel, device.device_id)
            if existing is None:
                session.add(
                    SecDeviceModel(
                        device_id=device.device_id,
                        wallet_id=device.wallet_id,
                        public_key_b64=device.public_key_b64,
                        kid=device.kid,
                        fingerprint_hash=device.fingerprint_hash,
                        status=device.status.value,
                        registered_at=ensure_utc(device.registered_at),
                        last_seen_at=ensure_utc(device.last_seen_at) if device.last_seen_at else None,
                        attestation_verified_at=(
                            ensure_utc(device.attestation_verified_at)
                            if device.attestation_verified_at
                            else None
                        ),
                        quarantine_reason=device.quarantine_reason,
                        is_rooted_or_tampered=device.is_rooted_or_tampered,
                    )
                )
            else:
                existing.wallet_id = device.wallet_id
                existing.public_key_b64 = device.public_key_b64
                existing.kid = device.kid
                existing.fingerprint_hash = device.fingerprint_hash
                existing.status = device.status.value
                existing.last_seen_at = ensure_utc(device.last_seen_at) if device.last_seen_at else None
                existing.attestation_verified_at = (
                    ensure_utc(device.attestation_verified_at)
                    if device.attestation_verified_at
                    else None
                )
                existing.quarantine_reason = device.quarantine_reason
                existing.is_rooted_or_tampered = device.is_rooted_or_tampered

    def get_device(self, device_id: str) -> DeviceRecord | None:
        with self._lock, self._session_scope(write=False) as session:
            row = session.get(SecDeviceModel, device_id)
            if row is None:
                return None
            return DeviceRecord(
                device_id=row.device_id,
                wallet_id=row.wallet_id,
                public_key_b64=row.public_key_b64,
                kid=row.kid,
                fingerprint_hash=row.fingerprint_hash,
                status=DeviceStatus(row.status),
                registered_at=ensure_utc(row.registered_at),
                last_seen_at=ensure_utc(row.last_seen_at) if row.last_seen_at else None,
                attestation_verified_at=(
                    ensure_utc(row.attestation_verified_at) if row.attestation_verified_at else None
                ),
                quarantine_reason=row.quarantine_reason,
                is_rooted_or_tampered=bool(row.is_rooted_or_tampered),
            )

    def save_challenge(self, challenge: DeviceAttestationChallenge) -> None:
        with self._lock, self._session_scope(write=True) as session:
            session.add(
                SecAttestationChallengeModel(
                    challenge_id=challenge.challenge_id,
                    device_id=challenge.device_id,
                    nonce_b64=challenge.nonce_b64,
                    issued_at=ensure_utc(challenge.issued_at),
                    expires_at=ensure_utc(challenge.expires_at),
                )
            )

    def pop_challenge(self, challenge_id: str) -> DeviceAttestationChallenge | None:
        with self._lock, self._session_scope(write=True) as session:
            stmt = select(SecAttestationChallengeModel).where(
                SecAttestationChallengeModel.challenge_id == challenge_id
            )
            bind = session.get_bind()
            if bind is not None and bind.dialect.name == "postgresql":
                stmt = stmt.with_for_update()
            row = session.execute(stmt).scalar_one_or_none()
            if row is None:
                return None
            challenge = DeviceAttestationChallenge(
                challenge_id=row.challenge_id,
                device_id=row.device_id,
                nonce_b64=row.nonce_b64,
                issued_at=ensure_utc(row.issued_at),
                expires_at=ensure_utc(row.expires_at),
            )
            session.delete(row)
            return challenge

    # --- Replay Protection ---

    def has_seen_nonce(self, wallet_id: str, nonce: str) -> bool:
        with self._lock, self._session_scope(write=False) as session:
            row = session.get(SecSeenNonceModel, (wallet_id, nonce))
            return row is not None

    def record_nonce(self, wallet_id: str, nonce: str, tx_id: str, seen_at: datetime) -> None:
        with self._lock, self._session_scope(write=True) as session:
            session.add(
                SecSeenNonceModel(
                    wallet_id=wallet_id,
                    nonce=nonce,
                    tx_id=tx_id,
                    seen_at=ensure_utc(seen_at),
                )
            )

    def try_record_nonce(self, wallet_id: str, nonce: str, tx_id: str, seen_at: datetime) -> bool:
        with self._lock, self._session_scope(write=True) as session:
            bind = session.get_bind()
            if bind is not None and bind.dialect.name == "postgresql":
                stmt = (
                    pg_insert(SecSeenNonceModel)
                    .values(
                        wallet_id=wallet_id,
                        nonce=nonce,
                        tx_id=tx_id,
                        seen_at=ensure_utc(seen_at),
                    )
                    .on_conflict_do_nothing(index_elements=["wallet_id", "nonce"])
                    .returning(SecSeenNonceModel.nonce)
                )
                inserted_nonce = session.execute(stmt).scalar_one_or_none()
                return inserted_nonce is not None

            try:
                with session.begin_nested():
                    session.add(
                        SecSeenNonceModel(
                            wallet_id=wallet_id,
                            nonce=nonce,
                            tx_id=tx_id,
                            seen_at=ensure_utc(seen_at),
                        )
                    )
                    session.flush()
                return True
            except IntegrityError:
                return False

    def get_last_spend_seq(self, wallet_id: str, allowance_epoch: int) -> int:
        with self._lock, self._session_scope(write=False) as session:
            row = session.get(SecSpendSequenceModel, (wallet_id, allowance_epoch))
            return int(row.last_seq) if row is not None else 0

    def set_last_spend_seq(self, wallet_id: str, allowance_epoch: int, seq: int) -> None:
        with self._lock, self._session_scope(write=True) as session:
            row = session.get(SecSpendSequenceModel, (wallet_id, allowance_epoch))
            if row is None:
                session.add(
                    SecSpendSequenceModel(
                        wallet_id=wallet_id,
                        allowance_epoch=allowance_epoch,
                        last_seq=seq,
                    )
                )
            else:
                row.last_seq = seq

    # --- Offline Transaction Ledger & Security Failures ---

    @staticmethod
    def _row_to_tx(row: SecOfflineTransactionModel) -> StoredTransactionRecord:
        return StoredTransactionRecord(
            tx_id=row.tx_id,
            wallet_id=row.wallet_id,
            device_id=row.device_id,
            recipient_id=row.recipient_id,
            allowance_id=row.allowance_id,
            allowance_epoch=int(row.allowance_epoch),
            spend_seq=int(row.spend_seq),
            amount_minor=int(row.amount_minor),
            nonce=row.nonce,
            prev_tx_hash=row.prev_tx_hash,
            tx_hash=row.tx_hash,
            created_at=ensure_utc(row.created_at),
            recorded_at=ensure_utc(row.recorded_at),
        )

    def list_epoch_transactions(self, wallet_id: str, allowance_epoch: int) -> list[StoredTransactionRecord]:
        with self._lock, self._session_scope(write=False) as session:
            bind = session.get_bind()
            if bind is not None and bind.dialect.name == "postgresql":
                session.execute(
                    text("SELECT pg_advisory_xact_lock(hashtext(:epoch_key))"),
                    {"epoch_key": f"{wallet_id}:{allowance_epoch}"},
                )
            stmt = (
                select(SecOfflineTransactionModel)
                .where(
                    SecOfflineTransactionModel.wallet_id == wallet_id,
                    SecOfflineTransactionModel.allowance_epoch == allowance_epoch,
                )
                .order_by(SecOfflineTransactionModel.spend_seq.asc(), SecOfflineTransactionModel.recorded_at.asc())
            )
            rows = session.execute(stmt).scalars().all()
            return [self._row_to_tx(r) for r in rows]

    def get_transaction_by_id(self, tx_id: str) -> StoredTransactionRecord | None:
        with self._lock, self._session_scope(write=False) as session:
            row = session.get(SecOfflineTransactionModel, tx_id)
            return self._row_to_tx(row) if row is not None else None

    def record_transaction(self, record: StoredTransactionRecord) -> None:
        with self._lock, self._session_scope(write=True) as session:
            session.add(
                SecOfflineTransactionModel(
                    tx_id=record.tx_id,
                    wallet_id=record.wallet_id,
                    device_id=record.device_id,
                    recipient_id=record.recipient_id,
                    allowance_id=record.allowance_id,
                    allowance_epoch=record.allowance_epoch,
                    spend_seq=record.spend_seq,
                    amount_minor=record.amount_minor,
                    nonce=record.nonce,
                    prev_tx_hash=record.prev_tx_hash,
                    tx_hash=record.tx_hash,
                    created_at=ensure_utc(record.created_at),
                    recorded_at=ensure_utc(record.recorded_at),
                )
            )

    def commit_verified_transaction(self, record: StoredTransactionRecord) -> None:
        with self._lock, self._session_scope(write=True) as session:
            session.add(
                SecSeenNonceModel(
                    wallet_id=record.wallet_id,
                    nonce=record.nonce,
                    tx_id=record.tx_id,
                    seen_at=ensure_utc(record.recorded_at),
                )
            )
            seq_row = session.get(SecSpendSequenceModel, (record.wallet_id, record.allowance_epoch))
            if seq_row is None:
                session.add(
                    SecSpendSequenceModel(
                        wallet_id=record.wallet_id,
                        allowance_epoch=record.allowance_epoch,
                        last_seq=record.spend_seq,
                    )
                )
            else:
                seq_row.last_seq = max(seq_row.last_seq, record.spend_seq)

            session.add(
                SecOfflineTransactionModel(
                    tx_id=record.tx_id,
                    wallet_id=record.wallet_id,
                    device_id=record.device_id,
                    recipient_id=record.recipient_id,
                    allowance_id=record.allowance_id,
                    allowance_epoch=record.allowance_epoch,
                    spend_seq=record.spend_seq,
                    amount_minor=record.amount_minor,
                    nonce=record.nonce,
                    prev_tx_hash=record.prev_tx_hash,
                    tx_hash=record.tx_hash,
                    created_at=ensure_utc(record.created_at),
                    recorded_at=ensure_utc(record.recorded_at),
                )
            )

    def list_recent_wallet_transactions(self, wallet_id: str, since: datetime) -> list[StoredTransactionRecord]:
        with self._lock, self._session_scope(write=False) as session:
            stmt = (
                select(SecOfflineTransactionModel)
                .where(
                    SecOfflineTransactionModel.wallet_id == wallet_id,
                    SecOfflineTransactionModel.created_at >= ensure_utc(since),
                )
                .order_by(SecOfflineTransactionModel.created_at.asc())
            )
            rows = session.execute(stmt).scalars().all()
            return [self._row_to_tx(r) for r in rows]

    def record_security_failure(self, actor_id: str, reason: str, occurred_at: datetime) -> None:
        with self._lock, self._session_scope(write=True) as session:
            session.add(
                SecSecurityFailureModel(
                    actor_id=actor_id,
                    reason=reason,
                    occurred_at=ensure_utc(occurred_at),
                )
            )

    def count_recent_security_failures(self, actor_id: str, since: datetime) -> int:
        with self._lock, self._session_scope(write=False) as session:
            stmt = select(func.count(SecSecurityFailureModel.id)).where(
                SecSecurityFailureModel.actor_id == actor_id,
                SecSecurityFailureModel.occurred_at >= ensure_utc(since),
            )
            return int(session.execute(stmt).scalar_one())

    # --- Tamper-Evident Audit Log ---

    def get_last_audit_entry(self) -> AuditLogEntry | None:
        with self._lock, self._session_scope(write=False) as session:
            self._acquire_audit_lock(session)
            stmt = select(SecAuditLogModel).order_by(SecAuditLogModel.seq.desc()).limit(1)
            row = session.execute(stmt).scalar_one_or_none()
            if row is None:
                return None
            return AuditLogEntry(
                seq=int(row.seq),
                timestamp=ensure_utc(row.timestamp),
                event_type=row.event_type,
                actor_id=row.actor_id,
                outcome=row.outcome,
                details=json.loads(row.details_json),
                prev_entry_hash=row.prev_entry_hash,
                entry_hash=row.entry_hash,
            )

    def append_audit_entry(self, entry: AuditLogEntry) -> None:
        with self._lock, self._session_scope(write=True) as session:
            self._acquire_audit_lock(session)
            session.add(
                SecAuditLogModel(
                    seq=entry.seq,
                    timestamp=ensure_utc(entry.timestamp),
                    event_type=entry.event_type,
                    actor_id=entry.actor_id,
                    outcome=entry.outcome,
                    details_json=json.dumps(entry.details, sort_keys=True, separators=(",", ":")),
                    prev_entry_hash=entry.prev_entry_hash,
                    entry_hash=entry.entry_hash,
                )
            )

    def list_audit_entries(self, limit: int | None = None) -> list[AuditLogEntry]:
        with self._lock, self._session_scope(write=False) as session:
            stmt = select(SecAuditLogModel).order_by(SecAuditLogModel.seq.asc())
            if limit is not None:
                stmt = stmt.limit(limit)
            rows = session.execute(stmt).scalars().all()
            return [
                AuditLogEntry(
                    seq=int(r.seq),
                    timestamp=ensure_utc(r.timestamp),
                    event_type=r.event_type,
                    actor_id=r.actor_id,
                    outcome=r.outcome,
                    details=json.loads(r.details_json),
                    prev_entry_hash=r.prev_entry_hash,
                    entry_hash=r.entry_hash,
                )
                for r in rows
            ]
