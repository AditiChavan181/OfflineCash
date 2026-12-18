"""Adversarial tests: replay attacks, sequence rollback, clock-skew abuse, and challenge reuse."""

from datetime import timedelta

import pytest

from offlinecash_security.crypto.signatures import sign_payload
from offlinecash_security.exceptions import DeviceSecurityError, ReplayDetectedError
from offlinecash_security.schemas import DeviceAttestationResponse
from offlinecash_security.trust.device import ATTESTATION_DOMAIN
from helpers import make_signed_tx


def test_exact_tx_replay_and_nonce_reuse_blocked(provisioned_env: dict) -> None:
    env = provisioned_env
    engine = env["engine"]
    now = env["now"]

    tx1 = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-rep-1",
        spend_seq=1,
        amount_minor=2000,
        nonce="nonce-rep-shared-001",
        created_at=now,
    )
    res = engine.verify_and_record_transaction(tx1, now=now + timedelta(seconds=1))
    assert res.accepted is True

    # 1. Exact replay of tx1
    with pytest.raises(ReplayDetectedError):
        engine.verify_and_record_transaction(tx1, now=now + timedelta(seconds=2))

    # 2. Attacker creates a new tx_id & seq=2, but reuses the same nonce
    tx2_reused_nonce = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-rep-2",
        spend_seq=2,
        amount_minor=2000,
        nonce="nonce-rep-shared-001",
        prev_tx_hash=res.tx_hash,
        created_at=now + timedelta(seconds=2),
    )
    with pytest.raises(ReplayDetectedError):
        engine.verify_and_record_transaction(tx2_reused_nonce, now=now + timedelta(seconds=3))


def test_monotonic_sequence_rollback_blocked(provisioned_env: dict) -> None:
    env = provisioned_env
    engine = env["engine"]
    now = env["now"]

    # Commit seq=1 and simulate committed seq=2 marker while attempting rollback to seq=2 or seq=1
    tx1 = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-rb-0001",
        spend_seq=1,
        amount_minor=1000,
        nonce="nonce-rb-00000001",
        created_at=now,
    )
    res1 = engine.verify_and_record_transaction(tx1, now=now + timedelta(seconds=1))
    engine.store.set_last_spend_seq("wallet-001", 1, 5)

    tx_rollback = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-rb-0002",
        spend_seq=2,
        amount_minor=1000,
        nonce="nonce-rb-00000002",
        prev_tx_hash=res1.tx_hash,
        created_at=now + timedelta(seconds=2),
    )
    with pytest.raises(ReplayDetectedError):
        engine.verify_and_record_transaction(tx_rollback, now=now + timedelta(seconds=3))


def test_attestation_challenge_cannot_be_replayed(provisioned_env: dict) -> None:
    env = provisioned_env
    engine = env["engine"]
    now = env["now"]
    kp = env["device_keypair"]

    challenge = engine.devices.issue_attestation_challenge("dev-001", now=now)
    fp_hash = engine.devices.compute_fingerprint_hash("hw-serial-abc-987654")
    payload = {
        "challenge_id": challenge.challenge_id,
        "device_id": "dev-001",
        "nonce_b64": challenge.nonce_b64,
        "fingerprint_hash": fp_hash,
        "device_clock": now + timedelta(seconds=2),
        "is_rooted_or_tampered": False,
    }
    sig = sign_payload(
        kp.private_key_bytes,
        ATTESTATION_DOMAIN,
        payload,
        prefix=engine.settings.domain_prefix,
    )
    resp = DeviceAttestationResponse(**payload, signature_b64=sig)

    engine.devices.verify_attestation_response(resp, now=now + timedelta(seconds=2))
    # Second attempt using same challenge must fail
    with pytest.raises(DeviceSecurityError):
        engine.devices.verify_attestation_response(resp, now=now + timedelta(seconds=3))
