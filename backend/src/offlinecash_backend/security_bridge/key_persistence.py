"""Persistent adapter over Person 4's EncryptedKeyStore backed by PostgreSQL."""

from contextlib import contextmanager
from datetime import datetime
from typing import Iterator

from offlinecash_security.crypto.keystore import EncryptedKeyStore, _EncryptedKeyEntry
from offlinecash_security.exceptions import KeyManagementError
from offlinecash_security.schemas import KeyMetadata, KeyRole, KeyStatus
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from offlinecash_backend.db.base import ensure_utc
from offlinecash_backend.db.models import SecurityKeyBlobModel
from offlinecash_backend.security_bridge.pg_store import get_bound_security_session


class PersistentKeyStore(EncryptedKeyStore):
    """Extends EncryptedKeyStore so issuer encrypted blobs and device public keys survive restarts."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        *,
        master_passphrase: str,
        pbkdf2_iterations: int = 600_000,
    ) -> None:
        super().__init__(master_passphrase=master_passphrase, pbkdf2_iterations=pbkdf2_iterations)
        self._session_factory = session_factory

    @contextmanager
    def _session_scope(self, *, write: bool = False) -> Iterator[Session]:
        bound = get_bound_security_session()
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
    def _row_to_metadata(row: SecurityKeyBlobModel) -> KeyMetadata:
        return KeyMetadata(
            kid=row.kid,
            owner_id=row.owner_id,
            role=KeyRole(row.role),
            public_key_b64=row.public_key_b64,
            status=KeyStatus(row.status),
            created_at=ensure_utc(row.created_at),
            expires_at=ensure_utc(row.expires_at) if row.expires_at else None,
            revoked_at=ensure_utc(row.revoked_at) if row.revoked_at else None,
            revocation_reason=row.revocation_reason,
            replaced_by_kid=row.replaced_by_kid,
        )

    def _load_row_into_memory(self, row: SecurityKeyBlobModel) -> KeyMetadata:
        meta = self._row_to_metadata(row)
        self._public_registry[meta.kid] = meta
        if row.salt_hex and row.nonce_hex and row.ciphertext_hex:
            self._entries[meta.kid] = _EncryptedKeyEntry(
                metadata=meta,
                salt=bytes.fromhex(row.salt_hex),
                nonce=bytes.fromhex(row.nonce_hex),
                ciphertext=bytes.fromhex(row.ciphertext_hex),
            )
        return meta

    def rehydrate_all(self) -> int:
        """Load all persisted key metadata and encrypted blobs from database into memory."""
        with self._lock, self._session_scope(write=False) as session:
            rows = session.execute(select(SecurityKeyBlobModel)).scalars().all()
            for row in rows:
                self._load_row_into_memory(row)
            return len(rows)

    def _persist_metadata(self, meta: KeyMetadata, entry: _EncryptedKeyEntry | None = None) -> None:
        with self._session_scope(write=True) as session:
            row = session.get(SecurityKeyBlobModel, meta.kid)
            if row is None:
                row = SecurityKeyBlobModel(
                    kid=meta.kid,
                    owner_id=meta.owner_id,
                    role=meta.role.value,
                    public_key_b64=meta.public_key_b64,
                    status=meta.status.value,
                    created_at=ensure_utc(meta.created_at),
                    expires_at=ensure_utc(meta.expires_at) if meta.expires_at else None,
                    revoked_at=ensure_utc(meta.revoked_at) if meta.revoked_at else None,
                    revocation_reason=meta.revocation_reason,
                    replaced_by_kid=meta.replaced_by_kid,
                    salt_hex=entry.salt.hex() if entry else None,
                    nonce_hex=entry.nonce.hex() if entry else None,
                    ciphertext_hex=entry.ciphertext.hex() if entry else None,
                )
                session.add(row)
            else:
                row.status = meta.status.value
                row.expires_at = ensure_utc(meta.expires_at) if meta.expires_at else None
                row.revoked_at = ensure_utc(meta.revoked_at) if meta.revoked_at else None
                row.revocation_reason = meta.revocation_reason
                row.replaced_by_kid = meta.replaced_by_kid

    def create_key(
        self,
        owner_id: str,
        role: KeyRole,
        *,
        ttl_seconds: int | None = None,
        now: datetime | None = None,
    ) -> KeyMetadata:
        with self._lock:
            meta = super().create_key(owner_id, role, ttl_seconds=ttl_seconds, now=now)
            self._persist_metadata(meta, self._entries.get(meta.kid))
            return meta

    def register_public_key(self, metadata: KeyMetadata) -> None:
        with self._lock:
            if metadata.kid not in self._public_registry:
                with self._session_scope(write=False) as session:
                    row = session.get(SecurityKeyBlobModel, metadata.kid)
                    if row is not None:
                        self._load_row_into_memory(row)
            super().register_public_key(metadata)
            self._persist_metadata(self._public_registry[metadata.kid], None)

    def get_public_metadata(self, kid: str) -> KeyMetadata:
        with self._lock:
            with self._session_scope(write=False) as session:
                row = session.get(SecurityKeyBlobModel, kid)
                if row is not None:
                    return self._load_row_into_memory(row)
                self._public_registry.pop(kid, None)
                self._entries.pop(kid, None)
            return super().get_public_metadata(kid)

    def _decrypt_private_key(self, kid: str, *, now: datetime | None = None) -> bytes:
        with self._lock:
            with self._session_scope(write=False) as session:
                row = session.get(SecurityKeyBlobModel, kid)
                if row is not None:
                    self._load_row_into_memory(row)
                else:
                    self._public_registry.pop(kid, None)
                    self._entries.pop(kid, None)
            return super()._decrypt_private_key(kid, now=now)

    def rotate_key(
        self,
        old_kid: str,
        *,
        ttl_seconds: int | None = None,
        now: datetime | None = None,
    ) -> KeyMetadata:
        with self._lock:
            with self._session_scope(write=False) as session:
                row = session.get(SecurityKeyBlobModel, old_kid)
                if row is not None:
                    self._load_row_into_memory(row)
            new_meta = super().rotate_key(old_kid, ttl_seconds=ttl_seconds, now=now)
            self._persist_metadata(self._public_registry[old_kid], self._entries.get(old_kid))
            self._persist_metadata(new_meta, self._entries.get(new_meta.kid))
            return new_meta

    def revoke_key(
        self,
        kid: str,
        reason: str = "compromised_or_administrative",
        *,
        now: datetime | None = None,
    ) -> KeyMetadata:
        with self._lock:
            with self._session_scope(write=False) as session:
                row = session.get(SecurityKeyBlobModel, kid)
                if row is not None:
                    self._load_row_into_memory(row)
            updated = super().revoke_key(kid, reason=reason, now=now)
            self._persist_metadata(updated, self._entries.get(kid))
            return updated

    def ensure_active_issuer_key(self, owner_id: str) -> KeyMetadata:
        """Return an active managed ISSUER key for owner_id, creating one only if none exists."""
        with self._lock:
            with self._session_scope(write=False) as session:
                stmt = (
                    select(SecurityKeyBlobModel)
                    .where(
                        SecurityKeyBlobModel.owner_id == owner_id,
                        SecurityKeyBlobModel.role == KeyRole.ISSUER.value,
                        SecurityKeyBlobModel.status == KeyStatus.ACTIVE.value,
                        SecurityKeyBlobModel.ciphertext_hex.is_not(None),
                    )
                    .order_by(SecurityKeyBlobModel.created_at.desc())
                    .limit(1)
                )
                row = session.execute(stmt).scalar_one_or_none()
                if row is not None:
                    return self._load_row_into_memory(row)
            return self.create_key(owner_id=owner_id, role=KeyRole.ISSUER)
