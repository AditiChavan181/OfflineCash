"""Encrypted Ed25519 keystore with PBKDF2-HMAC-SHA256 + AES-256-GCM, rotation, and revocation."""

import os
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from offlinecash_security.crypto.signatures import generate_keypair, sign_payload
from offlinecash_security.exceptions import CryptographyError, KeyManagementError
from offlinecash_security.schemas import KeyMetadata, KeyRole, KeyStatus


@dataclass(slots=True)
class _EncryptedKeyEntry:
    metadata: KeyMetadata
    salt: bytes
    nonce: bytes
    ciphertext: bytes

    def __repr__(self) -> str:
        return f"_EncryptedKeyEntry(kid={self.metadata.kid!r}, role={self.metadata.role.value!r}, ciphertext=<REDACTED>)"


class EncryptedKeyStore:
    """Manages Ed25519 keys encrypted at rest with PBKDF2-HMAC-SHA256 and AES-256-GCM."""

    def __init__(self, master_passphrase: str, *, pbkdf2_iterations: int = 600_000) -> None:
        if not master_passphrase or len(master_passphrase.strip()) < 12:
            raise CryptographyError("Master passphrase must have at least 12 non-whitespace characters")
        if pbkdf2_iterations < 100_000:
            raise CryptographyError("PBKDF2 iterations must be at least 100,000")
        self._passphrase_bytes = master_passphrase.encode("utf-8")
        self._iterations = pbkdf2_iterations
        self._entries: dict[str, _EncryptedKeyEntry] = {}
        self._public_registry: dict[str, KeyMetadata] = {}
        self._lock = threading.RLock()

    def __repr__(self) -> str:
        return f"EncryptedKeyStore(managed_keys={len(self._entries)}, public_keys={len(self._public_registry)})"

    def _derive_kek(self, salt: bytes) -> bytes:
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=self._iterations,
        )
        return kdf.derive(self._passphrase_bytes)

    @staticmethod
    def _aad(meta: KeyMetadata) -> bytes:
        return f"{meta.kid}|{meta.owner_id}|{meta.role.value}".encode("utf-8")

    def create_key(
        self,
        owner_id: str,
        role: KeyRole,
        *,
        ttl_seconds: int | None = None,
        now: datetime | None = None,
    ) -> KeyMetadata:
        """Generate a new Ed25519 keypair, encrypt its private key, and register its metadata."""
        if ttl_seconds is not None and ttl_seconds <= 0:
            raise KeyManagementError("ttl_seconds must be strictly positive when specified")
        created_at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        expires_at = created_at + timedelta(seconds=ttl_seconds) if ttl_seconds is not None else None
        pair = generate_keypair()
        meta = KeyMetadata(
            kid=pair.kid,
            owner_id=owner_id,
            role=role,
            public_key_b64=pair.public_key_b64,
            status=KeyStatus.ACTIVE,
            created_at=created_at,
            expires_at=expires_at,
        )
        salt = os.urandom(16)
        nonce = os.urandom(12)
        kek = self._derive_kek(salt)
        ciphertext = AESGCM(kek).encrypt(nonce, pair.private_key_bytes, self._aad(meta))

        with self._lock:
            self._entries[meta.kid] = _EncryptedKeyEntry(
                metadata=meta,
                salt=salt,
                nonce=nonce,
                ciphertext=ciphertext,
            )
            self._public_registry[meta.kid] = meta
        return meta

    def register_public_key(self, metadata: KeyMetadata) -> None:
        """Register an external public key (preventing hijack or un-revocation of existing kids)."""
        with self._lock:
            existing = self._public_registry.get(metadata.kid)
            if existing is not None:
                if existing.status == KeyStatus.REVOKED:
                    raise KeyManagementError(f"Cannot re-register revoked key ID: {metadata.kid}")
                if existing.owner_id != metadata.owner_id or existing.public_key_b64 != metadata.public_key_b64:
                    raise KeyManagementError(f"Key ID {metadata.kid} is already bound to another owner/key")
                return
            self._public_registry[metadata.kid] = metadata

    def get_public_metadata(self, kid: str) -> KeyMetadata:
        """Retrieve public metadata for a registered key ID."""
        with self._lock:
            meta = self._public_registry.get(kid)
            if meta is None:
                raise KeyManagementError(f"Unknown key ID: {kid}")
            return meta

    def assert_key_usable_for_verification(
        self,
        kid: str,
        *,
        expected_role: KeyRole | None = None,
        now: datetime | None = None,
    ) -> KeyMetadata:
        """Verify that a key exists, matches expected role, is not revoked, and is unexpired."""
        meta = self.get_public_metadata(kid)
        check_time = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        if expected_role is not None and meta.role != expected_role:
            raise KeyManagementError(f"Key {kid} has role {meta.role.value}, expected {expected_role.value}")
        if meta.status == KeyStatus.REVOKED:
            raise KeyManagementError(f"Key {kid} is revoked: {meta.revocation_reason or 'unspecified'}")
        if meta.expires_at is not None and check_time > meta.expires_at:
            raise KeyManagementError(f"Key {kid} expired at {meta.expires_at.isoformat()}")
        return meta

    def _decrypt_private_key(self, kid: str, *, now: datetime | None = None) -> bytes:
        with self._lock:
            entry = self._entries.get(kid)
            if entry is None:
                raise KeyManagementError(f"Private key for {kid} is not managed by this keystore")
            meta = entry.metadata
            check_time = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
            if meta.status != KeyStatus.ACTIVE:
                raise KeyManagementError(f"Key {kid} is {meta.status.value} and cannot sign new payloads")
            if meta.expires_at is not None and check_time > meta.expires_at:
                raise KeyManagementError(f"Key {kid} expired at {meta.expires_at.isoformat()}")
            kek = self._derive_kek(entry.salt)
            try:
                return AESGCM(kek).decrypt(entry.nonce, entry.ciphertext, self._aad(meta))
            except Exception as exc:
                raise CryptographyError(f"Failed to decrypt private key {kid}") from exc

    def sign(
        self,
        kid: str,
        domain: str,
        payload: Any,
        *,
        prefix: str = "OFFLINECASH:V1",
        now: datetime | None = None,
    ) -> str:
        """Decrypt the active private key momentarily to sign a domain-separated payload."""
        priv_bytes = self._decrypt_private_key(kid, now=now)
        return sign_payload(priv_bytes, domain, payload, prefix=prefix)

    def rotate_key(
        self,
        old_kid: str,
        *,
        ttl_seconds: int | None = None,
        now: datetime | None = None,
    ) -> KeyMetadata:
        """Create a replacement ACTIVE key and mark the old key ROTATED (still valid for verification)."""
        with self._lock:
            entry = self._entries.get(old_kid)
            if entry is None:
                raise KeyManagementError(f"Cannot rotate unknown private key: {old_kid}")
            old_meta = entry.metadata
            if old_meta.status == KeyStatus.REVOKED:
                raise KeyManagementError(f"Cannot rotate revoked key: {old_kid}")
            new_meta = self.create_key(
                old_meta.owner_id,
                old_meta.role,
                ttl_seconds=ttl_seconds,
                now=now,
            )
            updated_old = old_meta.model_copy(
                update={
                    "status": KeyStatus.ROTATED,
                    "replaced_by_kid": new_meta.kid,
                }
            )
            entry.metadata = updated_old
            self._public_registry[old_kid] = updated_old
            return new_meta

    def revoke_key(
        self,
        kid: str,
        reason: str = "compromised_or_administrative",
        *,
        now: datetime | None = None,
    ) -> KeyMetadata:
        """Revoke a managed or external public key immediately."""
        revoked_at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        with self._lock:
            meta = self._public_registry.get(kid)
            if meta is None:
                raise KeyManagementError(f"Unknown key ID: {kid}")
            updated = meta.model_copy(
                update={
                    "status": KeyStatus.REVOKED,
                    "revoked_at": revoked_at,
                    "revocation_reason": reason,
                }
            )
            self._public_registry[kid] = updated
            if kid in self._entries:
                self._entries[kid].metadata = updated
            return updated

    def export_encrypted_blob(self, kid: str) -> dict[str, str]:
        """Export encrypted key material (never plaintext) for backup."""
        with self._lock:
            entry = self._entries.get(kid)
            if entry is None:
                raise KeyManagementError(f"Unknown managed key: {kid}")
            return {
                "kid": entry.metadata.kid,
                "owner_id": entry.metadata.owner_id,
                "role": entry.metadata.role.value,
                "public_key_b64": entry.metadata.public_key_b64,
                "salt_hex": entry.salt.hex(),
                "nonce_hex": entry.nonce.hex(),
                "ciphertext_hex": entry.ciphertext.hex(),
            }
