"""Concrete SecurityInterface implementation backed by offlinecash_security."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import secrets
import sqlite3
import threading
from typing import Any, Optional
import uuid

from offline_wallet.exceptions import SigningError
from offline_wallet.integrations.security_interface import (
    AllowanceVerificationResult,
    SecurityInterface,
    SignatureRequest,
    SignedTransactionPayload,
    VerificationRequest,
    VerificationResult,
)
from offlinecash_security.config import SecuritySettings
from offlinecash_security.crypto.hashing import GENESIS_HASH, domain_hash, sha256_hex
from offlinecash_security.crypto.keystore import EncryptedKeyStore, _EncryptedKeyEntry
from offlinecash_security.crypto.signatures import assert_valid_signature, sign_payload
from offlinecash_security.engine import TX_DOMAIN
from offlinecash_security.exceptions import SecurityError
from offlinecash_security.schemas import (
    DeviceAttestationChallenge,
    DeviceAttestationResponse,
    DeviceRecord,
    DeviceStatus,
    KeyMetadata,
    KeyRole,
    KeyStatus,
    OfflineTransactionPayload,
    SignedOfflineAllowance,
    SignedOfflineTransaction,
)
from offlinecash_security.trust.allowance import ALLOWANCE_DOMAIN, AllowanceManager

API_REQUEST_DOMAIN = "API_REQUEST"
ATTESTATION_DOMAIN = "DEVICE_ATTESTATION"


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class LocalPersistentKeyStore(EncryptedKeyStore):
    """EncryptedKeyStore persisted to SQLite (AES-256-GCM ciphertext only, never plaintext keys)."""

    def __init__(
        self,
        db_path: str | Path,
        *,
        master_passphrase: str,
        pbkdf2_iterations: int = 100_000,
    ) -> None:
        super().__init__(master_passphrase=master_passphrase, pbkdf2_iterations=pbkdf2_iterations)
        self._db_path = str(db_path)
        self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute("PRAGMA synchronous = FULL")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS local_security_keystore (
                kid TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL,
                role TEXT NOT NULL,
                public_key_b64 TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT,
                revoked_at TEXT,
                revocation_reason TEXT,
                replaced_by_kid TEXT,
                salt_hex TEXT,
                nonce_hex TEXT,
                ciphertext_hex TEXT
            )
            """
        )
        self._conn.commit()
        self.rehydrate_all()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @staticmethod
    def _row_to_metadata(row: sqlite3.Row) -> KeyMetadata:
        return KeyMetadata(
            kid=row["kid"],
            owner_id=row["owner_id"],
            role=KeyRole(row["role"]),
            public_key_b64=row["public_key_b64"],
            status=KeyStatus(row["status"]),
            created_at=datetime.fromisoformat(row["created_at"]),
            expires_at=datetime.fromisoformat(row["expires_at"]) if row["expires_at"] else None,
            revoked_at=datetime.fromisoformat(row["revoked_at"]) if row["revoked_at"] else None,
            revocation_reason=row["revocation_reason"],
            replaced_by_kid=row["replaced_by_kid"],
        )

    def rehydrate_all(self) -> int:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM local_security_keystore").fetchall()
            for row in rows:
                meta = self._row_to_metadata(row)
                self._public_registry[meta.kid] = meta
                if row["salt_hex"] and row["nonce_hex"] and row["ciphertext_hex"]:
                    self._entries[meta.kid] = _EncryptedKeyEntry(
                        metadata=meta,
                        salt=bytes.fromhex(row["salt_hex"]),
                        nonce=bytes.fromhex(row["nonce_hex"]),
                        ciphertext=bytes.fromhex(row["ciphertext_hex"]),
                    )
            return len(rows)

    def _persist(self, meta: KeyMetadata, entry: _EncryptedKeyEntry | None = None) -> None:
        self._conn.execute(
            """
            INSERT INTO local_security_keystore (
                kid, owner_id, role, public_key_b64, status,
                created_at, expires_at, revoked_at, revocation_reason, replaced_by_kid,
                salt_hex, nonce_hex, ciphertext_hex
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(kid) DO UPDATE SET
                status = excluded.status,
                expires_at = excluded.expires_at,
                revoked_at = excluded.revoked_at,
                revocation_reason = excluded.revocation_reason,
                replaced_by_kid = excluded.replaced_by_kid
            """,
            (
                meta.kid,
                meta.owner_id,
                meta.role.value,
                meta.public_key_b64,
                meta.status.value,
                _ensure_utc(meta.created_at).isoformat(),
                _ensure_utc(meta.expires_at).isoformat() if meta.expires_at else None,
                _ensure_utc(meta.revoked_at).isoformat() if meta.revoked_at else None,
                meta.revocation_reason,
                meta.replaced_by_kid,
                entry.salt.hex() if entry else None,
                entry.nonce.hex() if entry else None,
                entry.ciphertext.hex() if entry else None,
            ),
        )
        self._conn.commit()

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
            self._persist(meta, self._entries.get(meta.kid))
            return meta

    def register_public_key(self, metadata: KeyMetadata) -> None:
        with self._lock:
            super().register_public_key(metadata)
            self._persist(self._public_registry[metadata.kid], self._entries.get(metadata.kid))

    def rotate_key(
        self,
        old_kid: str,
        *,
        ttl_seconds: int | None = None,
        now: datetime | None = None,
    ) -> KeyMetadata:
        with self._lock:
            new_meta = super().rotate_key(old_kid, ttl_seconds=ttl_seconds, now=now)
            self._persist(self._public_registry[old_kid], self._entries.get(old_kid))
            self._persist(new_meta, self._entries.get(new_meta.kid))
            return new_meta

    def revoke_key(
        self,
        kid: str,
        reason: str = "compromised_or_administrative",
        *,
        now: datetime | None = None,
    ) -> KeyMetadata:
        with self._lock:
            updated = super().revoke_key(kid, reason=reason, now=now)
            self._persist(updated, self._entries.get(kid))
            return updated


class OfflineSecurityAdapter(SecurityInterface):
    """Bridges offline-wallet's SecurityInterface to offlinecash_security primitives."""

    def __init__(
        self,
        *,
        db_path: str | Path,
        master_passphrase: str,
        settings: SecuritySettings | None = None,
    ) -> None:
        self._settings = settings or SecuritySettings(master_passphrase=master_passphrase)
        self._db_path = str(db_path)
        self._lock = threading.RLock()
        self._keystore = LocalPersistentKeyStore(
            db_path=self._db_path,
            master_passphrase=master_passphrase,
            pbkdf2_iterations=self._settings.pbkdf2_iterations,
        )
        self._allowances = AllowanceManager(self._keystore, self._settings)
        self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute("PRAGMA synchronous = FULL")
        self._init_tables()

    def _init_tables(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS local_device_bindings (
                wallet_id TEXT PRIMARY KEY,
                device_id TEXT NOT NULL UNIQUE,
                kid TEXT NOT NULL UNIQUE,
                public_key_b64 TEXT NOT NULL,
                fingerprint_hash TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'ACTIVE',
                registered_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS local_peer_devices (
                device_id TEXT PRIMARY KEY,
                wallet_id TEXT NOT NULL,
                kid TEXT NOT NULL,
                public_key_b64 TEXT NOT NULL,
                status TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS local_signed_allowances (
                allowance_id TEXT PRIMARY KEY,
                wallet_id TEXT NOT NULL,
                device_id TEXT NOT NULL,
                allowance_epoch INTEGER NOT NULL,
                currency TEXT NOT NULL,
                max_total_minor INTEGER NOT NULL,
                max_tx_minor INTEGER NOT NULL,
                issued_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                signed_allowance_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS local_spend_chains (
                wallet_id TEXT NOT NULL,
                allowance_epoch INTEGER NOT NULL,
                last_seq INTEGER NOT NULL,
                last_tx_hash TEXT NOT NULL,
                PRIMARY KEY (wallet_id, allowance_epoch)
            );
            """
        )
        self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._keystore.close()
            self._conn.close()

    @property
    def keystore(self) -> LocalPersistentKeyStore:
        return self._keystore

    # --- Device & Key Provisioning (Private keys never leave LocalPersistentKeyStore) ---

    def provision_local_device(
        self,
        *,
        wallet_id: str,
        device_id: str,
        device_fingerprint: str,
        now: datetime | None = None,
    ) -> dict[str, str]:
        """Generate an encrypted Ed25519 device keypair locally and bind it to wallet_id."""
        with self._lock:
            existing = self._conn.execute(
                "SELECT * FROM local_device_bindings WHERE wallet_id = ?",
                (wallet_id,),
            ).fetchone()
            if existing is not None:
                return {
                    "device_id": existing["device_id"],
                    "wallet_id": existing["wallet_id"],
                    "kid": existing["kid"],
                    "public_key_b64": existing["public_key_b64"],
                    "fingerprint_hash": existing["fingerprint_hash"],
                }

            ts = _ensure_utc(now or datetime.now(timezone.utc))
            fp_hash = hashlib.sha256(device_fingerprint.encode("utf-8")).hexdigest()
            key_meta = self._keystore.create_key(owner_id=device_id, role=KeyRole.DEVICE, now=ts)
            self._conn.execute(
                """
                INSERT INTO local_device_bindings (
                    wallet_id, device_id, kid, public_key_b64, fingerprint_hash, status, registered_at
                ) VALUES (?, ?, ?, ?, ?, 'ACTIVE', ?)
                """,
                (wallet_id, device_id, key_meta.kid, key_meta.public_key_b64, fp_hash, ts.isoformat()),
            )
            self._conn.execute(
                """
                INSERT INTO local_peer_devices (
                    device_id, wallet_id, kid, public_key_b64, status, updated_at
                ) VALUES (?, ?, ?, ?, 'ACTIVE', ?)
                ON CONFLICT(device_id) DO UPDATE SET
                    wallet_id = excluded.wallet_id,
                    kid = excluded.kid,
                    public_key_b64 = excluded.public_key_b64,
                    status = excluded.status,
                    updated_at = excluded.updated_at
                """,
                (device_id, wallet_id, key_meta.kid, key_meta.public_key_b64, ts.isoformat()),
            )
            self._conn.commit()
            return {
                "device_id": device_id,
                "wallet_id": wallet_id,
                "kid": key_meta.kid,
                "public_key_b64": key_meta.public_key_b64,
                "fingerprint_hash": fp_hash,
            }

    def get_local_device_binding(self, wallet_id: str) -> dict[str, str] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM local_device_bindings WHERE wallet_id = ?",
                (wallet_id,),
            ).fetchone()
            if row is None:
                return None
            return {
                "device_id": row["device_id"],
                "wallet_id": row["wallet_id"],
                "kid": row["kid"],
                "public_key_b64": row["public_key_b64"],
                "fingerprint_hash": row["fingerprint_hash"],
                "status": row["status"],
            }

    def sign_attestation_challenge(
        self,
        *,
        wallet_id: str,
        challenge: DeviceAttestationChallenge,
        is_rooted_or_tampered: bool = False,
        now: datetime | None = None,
    ) -> DeviceAttestationResponse:
        with self._lock:
            binding = self.get_local_device_binding(wallet_id)
            if binding is None or binding["device_id"] != challenge.device_id:
                raise SecurityError(f"No local device key bound to wallet {wallet_id} / {challenge.device_id}")
            dev_clock = _ensure_utc(now or datetime.now(timezone.utc))
            payload = {
                "challenge_id": challenge.challenge_id,
                "device_id": challenge.device_id,
                "nonce_b64": challenge.nonce_b64,
                "fingerprint_hash": binding["fingerprint_hash"],
                "device_clock": dev_clock,
                "is_rooted_or_tampered": is_rooted_or_tampered,
            }
            priv = self._keystore._decrypt_private_key(binding["kid"], now=dev_clock)
            sig = sign_payload(
                priv,
                ATTESTATION_DOMAIN,
                payload,
                prefix=self._settings.domain_prefix,
            )
            return DeviceAttestationResponse(
                challenge_id=challenge.challenge_id,
                device_id=challenge.device_id,
                nonce_b64=challenge.nonce_b64,
                fingerprint_hash=binding["fingerprint_hash"],
                device_clock=dev_clock,
                is_rooted_or_tampered=is_rooted_or_tampered,
                signature_b64=sig,
            )

    def sign_api_headers(
        self,
        *,
        wallet_id: str,
        method: str,
        path: str,
        body_bytes: bytes = b"",
        query: str = "",
        now: datetime | None = None,
    ) -> dict[str, str]:
        """Sign an outgoing backend HTTP request with the encrypted device key."""
        with self._lock:
            binding = self.get_local_device_binding(wallet_id)
            if binding is None:
                raise SecurityError(f"No local device provisioned for wallet {wallet_id}")
            ts = _ensure_utc(now or datetime.now(timezone.utc))
            req_nonce = f"req-{secrets.token_hex(16)}"
            canonical_req: dict[str, Any] = {
                "method": method.upper(),
                "path": path,
                "device_id": binding["device_id"],
                "wallet_id": wallet_id,
                "timestamp": ts,
                "nonce": req_nonce,
                "body_sha256": sha256_hex(body_bytes),
            }
            if query:
                canonical_req["query"] = query
            priv = self._keystore._decrypt_private_key(binding["kid"], now=ts)
            sig = sign_payload(
                priv,
                API_REQUEST_DOMAIN,
                canonical_req,
                prefix=self._settings.domain_prefix,
            )
            return {
                "X-Device-Id": binding["device_id"],
                "X-Wallet-Id": wallet_id,
                "X-Device-Key-Id": binding["kid"],
                "X-Request-Timestamp": ts.isoformat(),
                "X-Request-Nonce": req_nonce,
                "X-Request-Signature": sig,
            }

    def register_issuer_public_keys(self, keys: list[KeyMetadata]) -> None:
        with self._lock:
            for meta in keys:
                if meta.role != KeyRole.ISSUER:
                    continue
                if meta.status == KeyStatus.REVOKED:
                    try:
                        existing = self._keystore.get_public_metadata(meta.kid)
                        if existing.status != KeyStatus.REVOKED:
                            self._keystore.revoke_key(
                                meta.kid,
                                reason=meta.revocation_reason or "revoked_by_backend",
                            )
                    except SecurityError:
                        self._keystore.register_public_key(meta)
                else:
                    self._keystore.register_public_key(meta)

    def register_peer_device(self, device: DeviceRecord) -> None:
        with self._lock:
            ts = _ensure_utc(datetime.now(timezone.utc))
            if device.status == DeviceStatus.REVOKED:
                try:
                    self._keystore.revoke_key(device.kid, reason=device.quarantine_reason or "device_revoked")
                except SecurityError:
                    self._keystore.register_public_key(
                        KeyMetadata(
                            kid=device.kid,
                            owner_id=device.device_id,
                            role=KeyRole.DEVICE,
                            public_key_b64=device.public_key_b64,
                            status=KeyStatus.REVOKED,
                            created_at=device.registered_at,
                            revoked_at=ts,
                        )
                    )
            else:
                self._keystore.register_public_key(
                    KeyMetadata(
                        kid=device.kid,
                        owner_id=device.device_id,
                        role=KeyRole.DEVICE,
                        public_key_b64=device.public_key_b64,
                        status=KeyStatus.ACTIVE,
                        created_at=device.registered_at,
                    )
                )
            self._conn.execute(
                """
                INSERT INTO local_peer_devices (
                    device_id, wallet_id, kid, public_key_b64, status, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(device_id) DO UPDATE SET
                    wallet_id = excluded.wallet_id,
                    kid = excluded.kid,
                    public_key_b64 = excluded.public_key_b64,
                    status = excluded.status,
                    updated_at = excluded.updated_at
                """,
                (
                    device.device_id,
                    device.wallet_id,
                    device.kid,
                    device.public_key_b64,
                    device.status.value,
                    ts.isoformat(),
                ),
            )
            self._conn.commit()

    def revoke_local_device(self, wallet_id: str, reason: str = "revoked") -> None:
        with self._lock:
            binding = self.get_local_device_binding(wallet_id)
            if binding is None:
                return
            self._keystore.revoke_key(binding["kid"], reason=reason)
            self._conn.execute(
                "UPDATE local_device_bindings SET status = 'REVOKED' WHERE wallet_id = ?",
                (wallet_id,),
            )
            self._conn.execute(
                "UPDATE local_peer_devices SET status = 'REVOKED' WHERE device_id = ?",
                (binding["device_id"],),
            )
            self._conn.commit()

    # --- SecurityInterface implementation ---

    @staticmethod
    def _to_minor(amount: Decimal) -> int:
        return int((amount * Decimal("100")).to_integral_value())

    def verify_allowance_authenticity(
        self,
        allowance_id: str,
        wallet_id: str,
        amount: Decimal,
        currency: str,
        security_proof: Optional[str],
    ) -> AllowanceVerificationResult:
        if not security_proof or not security_proof.strip():
            return AllowanceVerificationResult(
                is_valid=False,
                reason="Missing cryptographic SignedOfflineAllowance security_proof",
            )
        try:
            signed_allow = SignedOfflineAllowance.model_validate_json(security_proof)
        except Exception as exc:
            return AllowanceVerificationResult(
                is_valid=False,
                reason=f"Malformed SignedOfflineAllowance proof: {exc}",
            )

        payload = signed_allow.payload
        expected_minor = self._to_minor(amount)
        if payload.allowance_id != allowance_id:
            return AllowanceVerificationResult(is_valid=False, reason="Allowance ID mismatch")
        if payload.wallet_id != wallet_id:
            return AllowanceVerificationResult(is_valid=False, reason="Allowance wallet_id mismatch")
        if payload.currency != currency.upper():
            return AllowanceVerificationResult(is_valid=False, reason="Allowance currency mismatch")
        if payload.max_total_minor != expected_minor:
            return AllowanceVerificationResult(
                is_valid=False,
                reason=f"Allowance amount mismatch: expected {expected_minor}, got {payload.max_total_minor}",
            )

        try:
            self._allowances.verify_allowance(signed_allow)
        except SecurityError as exc:
            return AllowanceVerificationResult(is_valid=False, reason=str(exc))

        with self._lock:
            self._conn.execute(
                """
                INSERT INTO local_signed_allowances (
                    allowance_id, wallet_id, device_id, allowance_epoch, currency,
                    max_total_minor, max_tx_minor, issued_at, expires_at, signed_allowance_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(allowance_id) DO UPDATE SET
                    signed_allowance_json = excluded.signed_allowance_json
                """,
                (
                    payload.allowance_id,
                    payload.wallet_id,
                    payload.device_id,
                    payload.allowance_epoch,
                    payload.currency,
                    payload.max_total_minor,
                    payload.max_tx_minor,
                    _ensure_utc(payload.issued_at).isoformat(),
                    _ensure_utc(payload.expires_at).isoformat(),
                    signed_allow.model_dump_json(),
                ),
            )
            self._conn.commit()
        return AllowanceVerificationResult(is_valid=True)

    def sign_transaction(self, request: SignatureRequest) -> SignedTransactionPayload:
        with self._lock:
            binding = self.get_local_device_binding(request.sender_wallet_id)
            if binding is None:
                raise SigningError(f"No local device key bound to wallet '{request.sender_wallet_id}'")
            if binding["status"] != "ACTIVE":
                raise SigningError(f"Local device '{binding['device_id']}' is {binding['status']}")

            if not request.allowance_id:
                raise SigningError("Missing allowance_id on SignatureRequest for cryptographic binding")

            allow_row = self._conn.execute(
                "SELECT signed_allowance_json FROM local_signed_allowances WHERE allowance_id = ?",
                (request.allowance_id,),
            ).fetchone()
            if allow_row is None:
                raise SigningError(
                    f"SignedOfflineAllowance proof for '{request.allowance_id}' is not registered locally"
                )
            signed_allow = SignedOfflineAllowance.model_validate_json(allow_row["signed_allowance_json"])
            allow_payload = signed_allow.payload

            if allow_payload.device_id != binding["device_id"]:
                raise SigningError("Allowance device_id does not match local device")

            amount_minor = self._to_minor(request.amount)
            chain_row = self._conn.execute(
                "SELECT last_seq, last_tx_hash FROM local_spend_chains WHERE wallet_id = ? AND allowance_epoch = ?",
                (request.sender_wallet_id, allow_payload.allowance_epoch),
            ).fetchone()
            last_seq = int(chain_row["last_seq"]) if chain_row else 0
            last_hash = str(chain_row["last_tx_hash"]) if chain_row else GENESIS_HASH
            next_seq = last_seq + 1

            created_at = _ensure_utc(request.created_at)
            tx_payload = OfflineTransactionPayload(
                tx_id=request.transaction_id,
                wallet_id=request.sender_wallet_id,
                device_id=binding["device_id"],
                recipient_id=request.receiver_wallet_id,
                allowance_id=allow_payload.allowance_id,
                allowance_epoch=allow_payload.allowance_epoch,
                spend_seq=next_seq,
                amount_minor=amount_minor,
                currency=request.currency.upper(),
                nonce=f"nonce-{secrets.token_hex(16)}",
                prev_tx_hash=last_hash,
                created_at=created_at,
                signer_kid=binding["kid"],
            )

            try:
                self._allowances.verify_tx_allowance_binding(
                    tx_payload,
                    signed_allow,
                    now=created_at,
                )
                priv = self._keystore._decrypt_private_key(binding["kid"], now=created_at)
                sig_b64 = sign_payload(
                    priv,
                    TX_DOMAIN,
                    tx_payload,
                    prefix=self._settings.domain_prefix,
                )
            except SecurityError as exc:
                raise SigningError(str(exc)) from exc

            tx_hash = domain_hash(TX_DOMAIN, tx_payload, prefix=self._settings.domain_prefix)
            self._conn.execute(
                """
                INSERT INTO local_spend_chains (wallet_id, allowance_epoch, last_seq, last_tx_hash)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(wallet_id, allowance_epoch) DO UPDATE SET
                    last_seq = excluded.last_seq,
                    last_tx_hash = excluded.last_tx_hash
                """,
                (request.sender_wallet_id, allow_payload.allowance_epoch, next_seq, tx_hash),
            )
            self._conn.commit()

            signed_tx = SignedOfflineTransaction(
                payload=tx_payload,
                signature_b64=sig_b64,
                allowance=signed_allow,
            )
            return SignedTransactionPayload(
                transaction_id=request.transaction_id,
                signature=sig_b64,
                signer_device_id=binding["device_id"],
                signed_at=_ensure_utc(datetime.now(timezone.utc)),
                algorithm_hint="Ed25519",
                metadata_updates={"signed_tx": signed_tx.model_dump(mode="json")},
            )

    def verify_transaction_signature(self, request: VerificationRequest) -> VerificationResult:
        raw_signed = request.metadata.get("signed_tx")
        if not raw_signed:
            return VerificationResult(
                is_valid=False,
                reason="Missing signed_tx cryptographic voucher in payload metadata",
            )
        try:
            signed_tx = SignedOfflineTransaction.model_validate(raw_signed)
        except Exception as exc:
            return VerificationResult(
                is_valid=False,
                reason=f"Malformed signed_tx cryptographic voucher: {exc}",
            )

        tx = signed_tx.payload
        expected_minor = self._to_minor(request.amount)
        if (
            tx.tx_id != request.transaction_id
            or tx.wallet_id != request.sender_wallet_id
            or tx.recipient_id != request.receiver_wallet_id
            or tx.amount_minor != expected_minor
            or tx.currency != request.currency.upper()
            or _ensure_utc(tx.created_at) != _ensure_utc(request.created_at)
        ):
            return VerificationResult(
                is_valid=False,
                reason="Envelope fields do not match signed cryptographic transaction payload",
            )

        if request.signer_device_id and request.signer_device_id != tx.device_id:
            return VerificationResult(
                is_valid=False,
                reason="Envelope signer_device_id does not match signed transaction device_id",
            )

        try:
            self._allowances.verify_tx_allowance_binding(tx, signed_tx.allowance)
        except SecurityError as exc:
            return VerificationResult(is_valid=False, reason=str(exc))

        with self._lock:
            peer_row = self._conn.execute(
                "SELECT * FROM local_peer_devices WHERE device_id = ?",
                (tx.device_id,),
            ).fetchone()
            if peer_row is None:
                return VerificationResult(
                    is_valid=False,
                    reason=f"Sender device '{tx.device_id}' public key is not registered in local trust store",
                )
            if peer_row["wallet_id"] != tx.wallet_id:
                return VerificationResult(
                    is_valid=False,
                    reason=f"Sender device '{tx.device_id}' is not bound to wallet '{tx.wallet_id}'",
                )
            if peer_row["kid"] != tx.signer_kid:
                return VerificationResult(
                    is_valid=False,
                    reason=f"Signer key ID '{tx.signer_kid}' does not match registered device key",
                )
            if peer_row["status"] != "ACTIVE":
                return VerificationResult(
                    is_valid=False,
                    reason=f"Sender device '{tx.device_id}' is {peer_row['status']}",
                )
            try:
                key_meta = self._keystore.assert_key_usable_for_verification(
                    tx.signer_kid, expected_role=KeyRole.DEVICE
                )
                assert_valid_signature(
                    key_meta.public_key_b64,
                    TX_DOMAIN,
                    tx,
                    signed_tx.signature_b64,
                    prefix=self._settings.domain_prefix,
                    context="offline transaction signature",
                )
            except SecurityError as exc:
                return VerificationResult(is_valid=False, reason=str(exc))

        return VerificationResult(is_valid=True, verified_device_id=tx.device_id)

    def verify_device_identity(self, wallet_id: str, device_id: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT status FROM local_peer_devices WHERE wallet_id = ? AND device_id = ?",
                (wallet_id, device_id),
            ).fetchone()
            if row is not None:
                return row["status"] == "ACTIVE"
            binding = self.get_local_device_binding(wallet_id)
            return (
                binding is not None
                and binding["device_id"] == device_id
                and binding["status"] == "ACTIVE"
            )
