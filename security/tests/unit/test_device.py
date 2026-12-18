"""Unit tests for DeviceSecurityManager registration, attestation, and revocation."""

from datetime import datetime, timedelta, timezone

import pytest

from offlinecash_security.crypto.signatures import generate_keypair, sign_payload
from offlinecash_security.exceptions import DeviceSecurityError
from offlinecash_security.schemas import DeviceAttestationResponse, DeviceStatus
from offlinecash_security.trust.device import ATTESTATION_DOMAIN


def test_device_registration_and_challenge_attestation(engine, fixed_now: datetime) -> None:
    kp = generate_keypair()
    fp = "android-keystore-fp-xyz"
    reg = engine.devices.register_device(
        device_id="dev-attest-1",
        wallet_id="wallet-attest-1",
        public_key_b64=kp.public_key_b64,
        device_fingerprint=fp,
        now=fixed_now,
    )
    assert reg.status == DeviceStatus.ACTIVE

    challenge = engine.devices.issue_attestation_challenge("dev-attest-1", now=fixed_now)
    fp_hash = engine.devices.compute_fingerprint_hash(fp)
    attest_time = fixed_now + timedelta(seconds=5)
    signed_payload = {
        "challenge_id": challenge.challenge_id,
        "device_id": "dev-attest-1",
        "nonce_b64": challenge.nonce_b64,
        "fingerprint_hash": fp_hash,
        "device_clock": attest_time,
        "is_rooted_or_tampered": False,
    }
    sig = sign_payload(
        kp.private_key_bytes,
        ATTESTATION_DOMAIN,
        signed_payload,
        prefix=engine.settings.domain_prefix,
    )
    verified = engine.devices.verify_attestation_response(
        DeviceAttestationResponse(**signed_payload, signature_b64=sig),
        now=attest_time,
    )
    assert verified.attestation_verified_at == attest_time


def test_rooted_device_auto_quarantined(engine, fixed_now: datetime) -> None:
    kp = generate_keypair()
    reg = engine.devices.register_device(
        device_id="dev-rooted",
        wallet_id="wallet-r",
        public_key_b64=kp.public_key_b64,
        device_fingerprint="rooted-hw-1234",
        is_rooted_or_tampered=True,
        now=fixed_now,
    )
    assert reg.status == DeviceStatus.QUARANTINED
    with pytest.raises(DeviceSecurityError):
        engine.devices.get_active_device("dev-rooted", now=fixed_now)


def test_device_revocation_blocks_usage(engine, fixed_now: datetime) -> None:
    kp = generate_keypair()
    engine.devices.register_device(
        device_id="dev-rev",
        wallet_id="wallet-rev",
        public_key_b64=kp.public_key_b64,
        device_fingerprint="hw-rev-1234",
        now=fixed_now,
    )
    revoked = engine.devices.revoke_device("dev-rev", reason="stolen", now=fixed_now)
    assert revoked.status == DeviceStatus.REVOKED
    with pytest.raises(DeviceSecurityError):
        engine.devices.get_active_device("dev-rev", now=fixed_now)
