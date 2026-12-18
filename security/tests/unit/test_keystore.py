"""Unit tests for EncryptedKeyStore lifecycle, rotation, and revocation."""

from datetime import datetime, timedelta, timezone

import pytest

from offlinecash_security.crypto.keystore import EncryptedKeyStore
from offlinecash_security.crypto.signatures import verify_signature
from offlinecash_security.exceptions import CryptographyError, KeyManagementError
from offlinecash_security.schemas import KeyRole, KeyStatus


def test_keystore_encrypts_and_signs(fixed_now: datetime) -> None:
    ks = EncryptedKeyStore("super-secret-passphrase", pbkdf2_iterations=100_000)
    meta = ks.create_key("issuer-1", KeyRole.ISSUER, now=fixed_now)
    sig = ks.sign(meta.kid, "OFFLINE_ALLOWANCE", {"cap": 1000}, now=fixed_now)
    assert verify_signature(meta.public_key_b64, "OFFLINE_ALLOWANCE", {"cap": 1000}, sig)

    blob = ks.export_encrypted_blob(meta.kid)
    assert "private_key" not in blob
    assert "ciphertext_hex" in blob


def test_keystore_rejects_short_passphrase() -> None:
    with pytest.raises(CryptographyError):
        EncryptedKeyStore("short", pbkdf2_iterations=100_000)


def test_key_rotation_and_revocation(fixed_now: datetime) -> None:
    ks = EncryptedKeyStore("super-secret-passphrase", pbkdf2_iterations=100_000)
    old_meta = ks.create_key("issuer-1", KeyRole.ISSUER, now=fixed_now)
    sig_before = ks.sign(old_meta.kid, "OFFLINE_ALLOWANCE", {"x": 1}, now=fixed_now)

    new_meta = ks.rotate_key(old_meta.kid, now=fixed_now + timedelta(minutes=1))
    assert new_meta.kid != old_meta.kid
    assert ks.get_public_metadata(old_meta.kid).status == KeyStatus.ROTATED

    # Rotated key cannot sign new payloads, but still verifies historical signatures
    with pytest.raises(KeyManagementError):
        ks.sign(old_meta.kid, "OFFLINE_ALLOWANCE", {"x": 2}, now=fixed_now + timedelta(minutes=2))
    ks.assert_key_usable_for_verification(old_meta.kid, now=fixed_now + timedelta(minutes=2))
    assert verify_signature(old_meta.public_key_b64, "OFFLINE_ALLOWANCE", {"x": 1}, sig_before)

    # Revoked key cannot sign or verify
    ks.revoke_key(new_meta.kid, reason="key_compromise", now=fixed_now + timedelta(minutes=3))
    with pytest.raises(KeyManagementError):
        ks.assert_key_usable_for_verification(new_meta.kid, now=fixed_now + timedelta(minutes=4))
    with pytest.raises(KeyManagementError):
        ks.sign(new_meta.kid, "OFFLINE_ALLOWANCE", {"x": 3}, now=fixed_now + timedelta(minutes=4))


def test_expired_key_rejected(fixed_now: datetime) -> None:
    ks = EncryptedKeyStore("super-secret-passphrase", pbkdf2_iterations=100_000)
    meta = ks.create_key("issuer-1", KeyRole.ISSUER, ttl_seconds=60, now=fixed_now)
    with pytest.raises(KeyManagementError):
        ks.sign(meta.kid, "OFFLINE_ALLOWANCE", {"x": 1}, now=fixed_now + timedelta(seconds=61))
