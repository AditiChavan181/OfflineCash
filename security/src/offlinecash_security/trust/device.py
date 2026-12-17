"""Device security: key-binding, challenge-response attestation, quarantine & revocation."""

import base64
import secrets
from datetime import datetime, timedelta, timezone

from offlinecash_security.config import SecuritySettings
from offlinecash_security.crypto.hashing import constant_time_equals, sha256_hex
from offlinecash_security.crypto.keystore import EncryptedKeyStore
from offlinecash_security.crypto.signatures import assert_valid_signature, derive_key_id
from offlinecash_security.exceptions import DeviceSecurityError, SignatureVerificationError
from offlinecash_security.schemas import (
    DeviceAttestationChallenge,
    DeviceAttestationResponse,
    DeviceRecord,
    DeviceStatus,
    KeyMetadata,
    KeyRole,
    KeyStatus,
)
from offlinecash_security.storage.base import SecurityStore

ATTESTATION_DOMAIN = "DEVICE_ATTESTATION"


class DeviceSecurityManager:
    """Enforces device key binding, challenge-response attestation, and tamper controls."""

    def __init__(
        self,
        store: SecurityStore,
        keystore: EncryptedKeyStore,
        settings: SecuritySettings | None = None,
    ) -> None:
        self._store = store
        self._keystore = keystore
        self._settings = settings or SecuritySettings()

    @staticmethod
    def compute_fingerprint_hash(device_fingerprint: str) -> str:
        """Hash raw hardware/platform fingerprint so raw attributes are never stored."""
        if not device_fingerprint or len(device_fingerprint) < 4:
            raise DeviceSecurityError("Device fingerprint is too short to bind safely")
        return sha256_hex(device_fingerprint.encode("utf-8"))

    def register_device(
        self,
        *,
        device_id: str,
        wallet_id: str,
        public_key_b64: str,
        device_fingerprint: str,
        is_rooted_or_tampered: bool = False,
        now: datetime | None = None,
    ) -> DeviceRecord:
        """Bind a new device ID and wallet ID to an Ed25519 public key and fingerprint hash."""
        existing = self._store.get_device(device_id)
        if existing is not None:
            raise DeviceSecurityError(
                f"Device {device_id} is already registered (status={existing.status.value}); "
                "cannot overwrite existing or revoked device"
            )

        ts = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        kid = derive_key_id(public_key_b64)
        fp_hash = self.compute_fingerprint_hash(device_fingerprint)

        status = DeviceStatus.QUARANTINED if is_rooted_or_tampered else DeviceStatus.ACTIVE
        quarantine_reason = "rooted_or_tampered_device" if is_rooted_or_tampered else None

        try:
            self._keystore.register_public_key(
                KeyMetadata(
                    kid=kid,
                    owner_id=device_id,
                    role=KeyRole.DEVICE,
                    public_key_b64=public_key_b64,
                    status=KeyStatus.ACTIVE,
                    created_at=ts,
                )
            )
        except Exception as exc:
            raise DeviceSecurityError(str(exc)) from exc
        record = DeviceRecord(
            device_id=device_id,
            wallet_id=wallet_id,
            public_key_b64=public_key_b64,
            kid=kid,
            fingerprint_hash=fp_hash,
            status=status,
            registered_at=ts,
            last_seen_at=ts,
            quarantine_reason=quarantine_reason,
            is_rooted_or_tampered=is_rooted_or_tampered,
        )
        self._store.save_device(record)
        return record

    def issue_attestation_challenge(
        self,
        device_id: str,
        *,
        now: datetime | None = None,
    ) -> DeviceAttestationChallenge:
        """Issue a single-use cryptographic challenge for device possession attestation."""
        device = self.get_active_device(device_id, now=now)
        issued_at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        challenge = DeviceAttestationChallenge(
            challenge_id=secrets.token_urlsafe(18),
            device_id=device.device_id,
            nonce_b64=base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii"),
            issued_at=issued_at,
            expires_at=issued_at + timedelta(seconds=self._settings.attestation_challenge_ttl_seconds),
        )
        self._store.save_challenge(challenge)
        return challenge

    def verify_attestation_response(
        self,
        response: DeviceAttestationResponse,
        *,
        now: datetime | None = None,
    ) -> DeviceRecord:
        """Validate a signed device attestation proof and update device trust state."""
        check_time = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        challenge = self._store.pop_challenge(response.challenge_id)
        if challenge is None:
            raise DeviceSecurityError("Unknown or already consumed attestation challenge")
        if challenge.device_id != response.device_id:
            raise DeviceSecurityError("Attestation challenge device_id mismatch")
        if check_time > challenge.expires_at:
            raise DeviceSecurityError("Attestation challenge has expired")
        if not constant_time_equals(challenge.nonce_b64, response.nonce_b64):
            raise DeviceSecurityError("Attestation challenge nonce mismatch")

        device = self.get_active_device(response.device_id, now=check_time)

        if not constant_time_equals(device.fingerprint_hash, response.fingerprint_hash):
            self.quarantine_device(device.device_id, "hardware_fingerprint_mismatch", now=check_time)
            raise DeviceSecurityError("Device hardware fingerprint mismatch; device quarantined")

        skew_delta = (response.device_clock - check_time).total_seconds()
        if (
            skew_delta > self._settings.max_future_skew_seconds
            or skew_delta < -self._settings.max_past_skew_seconds
        ):
            raise DeviceSecurityError("Device clock drift exceeds allowed tolerance")

        signed_payload = {
            "challenge_id": response.challenge_id,
            "device_id": response.device_id,
            "nonce_b64": response.nonce_b64,
            "fingerprint_hash": response.fingerprint_hash,
            "device_clock": response.device_clock,
            "is_rooted_or_tampered": response.is_rooted_or_tampered,
        }
        try:
            assert_valid_signature(
                device.public_key_b64,
                ATTESTATION_DOMAIN,
                signed_payload,
                response.signature_b64,
                prefix=self._settings.domain_prefix,
                context="device attestation signature",
            )
        except SignatureVerificationError as exc:
            self._store.record_security_failure(device.device_id, "ATTESTATION_INVALID_SIG", check_time)
            self._store.record_security_failure(device.wallet_id, "ATTESTATION_INVALID_SIG", check_time)
            raise DeviceSecurityError("Device attestation signature verification failed") from exc

        if response.is_rooted_or_tampered:
            self.quarantine_device(device.device_id, "rooted_or_tampered_reported", now=check_time)
            raise DeviceSecurityError("Rooted or tampered device blocked from offline cash operations")

        updated = device.model_copy(
            update={
                "last_seen_at": check_time,
                "attestation_verified_at": check_time,
            }
        )
        self._store.save_device(updated)
        return updated

    def get_active_device(
        self,
        device_id: str,
        *,
        expected_wallet_id: str | None = None,
        expected_kid: str | None = None,
        now: datetime | None = None,
    ) -> DeviceRecord:
        """Verify device exists, is ACTIVE, key is unrevoked, and matches wallet/key binding."""
        device = self._store.get_device(device_id)
        if device is None:
            raise DeviceSecurityError(f"Unregistered device: {device_id}")
        if device.status == DeviceStatus.REVOKED:
            raise DeviceSecurityError(f"Device {device_id} is revoked")
        if device.status == DeviceStatus.QUARANTINED:
            raise DeviceSecurityError(
                f"Device {device_id} is quarantined: {device.quarantine_reason or 'security_policy'}"
            )
        if device.is_rooted_or_tampered:
            raise DeviceSecurityError(f"Device {device_id} flagged as rooted/tampered")
        if expected_wallet_id is not None and device.wallet_id != expected_wallet_id:
            raise DeviceSecurityError(f"Device {device_id} is not bound to wallet {expected_wallet_id}")
        if expected_kid is not None and device.kid != expected_kid:
            raise DeviceSecurityError(f"Key ID {expected_kid} is not bound to device {device_id}")

        self._keystore.assert_key_usable_for_verification(
            device.kid,
            expected_role=KeyRole.DEVICE,
            now=now,
        )
        return device

    def quarantine_device(
        self,
        device_id: str,
        reason: str,
        *,
        now: datetime | None = None,
    ) -> DeviceRecord:
        """Place a suspicious device in QUARANTINED state."""
        device = self._store.get_device(device_id)
        if device is None:
            raise DeviceSecurityError(f"Unregistered device: {device_id}")
        ts = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        updated = device.model_copy(
            update={
                "status": DeviceStatus.QUARANTINED,
                "quarantine_reason": reason,
                "last_seen_at": ts,
            }
        )
        self._store.save_device(updated)
        return updated

    def revoke_device(
        self,
        device_id: str,
        reason: str = "lost_or_compromised",
        *,
        now: datetime | None = None,
    ) -> DeviceRecord:
        """Permanently revoke a device and its bound Ed25519 key."""
        device = self._store.get_device(device_id)
        if device is None:
            raise DeviceSecurityError(f"Unregistered device: {device_id}")
        ts = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        self._keystore.revoke_key(device.kid, reason=reason, now=ts)
        updated = device.model_copy(
            update={
                "status": DeviceStatus.REVOKED,
                "quarantine_reason": reason,
                "last_seen_at": ts,
            }
        )
        self._store.save_device(updated)
        return updated
