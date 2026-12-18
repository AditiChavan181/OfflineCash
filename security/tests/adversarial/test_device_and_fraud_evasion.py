"""Adversarial tests: revoked devices, cloned hardware fingerprints, failure bursts, and API spoofing."""

import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient

from offlinecash_security import (
    SecurityEngine,
    SecuritySettings,
    create_security_app,
    require_signed_api_request,
)
from offlinecash_security.api.dependencies import API_REQUEST_DOMAIN
from offlinecash_security.crypto.hashing import GENESIS_HASH, sha256_hex
from offlinecash_security.crypto.signatures import generate_keypair, sign_payload
from offlinecash_security.exceptions import DeviceSecurityError, FraudBlockedError, SignatureVerificationError
from offlinecash_security.schemas import DeviceAttestationResponse, DeviceStatus
from offlinecash_security.trust.device import ATTESTATION_DOMAIN
from helpers import make_signed_tx


def test_cloning_with_mismatched_fingerprint_quarantines_device(provisioned_env: dict) -> None:
    env = provisioned_env
    engine = env["engine"]
    now = env["now"]
    kp = env["device_keypair"]

    challenge = engine.devices.issue_attestation_challenge("dev-001", now=now)
    wrong_fp_hash = engine.devices.compute_fingerprint_hash("cloned-emulator-fp-999")
    payload = {
        "challenge_id": challenge.challenge_id,
        "device_id": "dev-001",
        "nonce_b64": challenge.nonce_b64,
        "fingerprint_hash": wrong_fp_hash,
        "device_clock": now + timedelta(seconds=1),
        "is_rooted_or_tampered": False,
    }
    sig = sign_payload(
        kp.private_key_bytes,
        ATTESTATION_DOMAIN,
        payload,
        prefix=engine.settings.domain_prefix,
    )
    with pytest.raises(DeviceSecurityError):
        engine.devices.verify_attestation_response(
            DeviceAttestationResponse(**payload, signature_b64=sig),
            now=now + timedelta(seconds=1),
        )
    assert engine.store.get_device("dev-001").status == DeviceStatus.QUARANTINED


def test_repeated_signature_probing_triggers_fraud_block_and_quarantine(provisioned_env: dict) -> None:
    env = provisioned_env
    engine = env["engine"]
    now = env["now"]

    # Configure a larger allowance so a smurfing/failure-burst tx crosses block threshold
    allowance = engine.allowances.issue_allowance(
        allowance_id="allow-burst-1",
        wallet_id="wallet-001",
        device_id="dev-001",
        allowance_epoch=2,
        issuer_kid=env["issuer_meta"].kid,
        max_total_minor=200_000,
        max_tx_minor=20_000,
        now=now,
    )

    # 3 failed forged signature attempts populate failure burst counter
    for i in range(3):
        bad_tx = make_signed_tx(
            engine=engine,
            device_keypair=env["device_keypair"],
            allowance=allowance,
            tx_id=f"tx-probe-{i}",
            spend_seq=1,
            amount_minor=1000,
            nonce=f"nonce-probe-0000{i}",
            created_at=now + timedelta(seconds=i),
        )
        bad_tx = bad_tx.model_copy(
            update={"payload": bad_tx.payload.model_copy(update={"amount_minor": 9999})}
        )
        with pytest.raises(SignatureVerificationError):
            engine.verify_and_record_transaction(bad_tx, now=now + timedelta(seconds=i + 1))

    # Next, valid velocity/smurfing + failure burst pushes score >= 75 -> BLOCK_AND_QUARANTINE
    prev_hash = GENESIS_HASH
    for seq in (1, 2):
        tx = make_signed_tx(
            engine=engine,
            device_keypair=env["device_keypair"],
            allowance=allowance,
            tx_id=f"tx-burst-ok-{seq}",
            spend_seq=seq,
            amount_minor=18_500,
            nonce=f"nonce-burst-0000{seq}",
            prev_tx_hash=prev_hash,
            created_at=now + timedelta(seconds=10 + seq),
        )
        # Note: seq=1 already gets CHALLENGE (score 45 from failure burst), so use direct FraudDetector
        # or test 3rd near-limit tx with recent transactions recorded.
        assessment = engine.fraud.assess_transaction(
            tx.payload,
            allowance.payload,
            env["device"],
            cumulative_spent_minor=0,
            now=now + timedelta(seconds=11 + seq),
        )
        assert "REPEATED_SECURITY_FAILURES" in assessment.triggered_rules

    # Combine REPEATED_SECURITY_FAILURES (+45) + EXCESSIVE_OFFLINE_DURATION (+20) + SMURFING/VELOCITY
    # Record 2 near-limit transactions directly so SMURFING_STRUCTURING (+40) + FAILURE_BURST (+45) = 85 -> BLOCK
    for seq in (1, 2):
        valid_tx = make_signed_tx(
            engine=engine,
            device_keypair=env["device_keypair"],
            allowance=allowance,
            tx_id=f"tx-seed-smurf-{seq}",
            spend_seq=seq,
            amount_minor=18_500,
            nonce=f"nonce-seed-smurf-{seq}",
            prev_tx_hash=prev_hash,
            created_at=now + timedelta(seconds=15 + seq),
        )
        from offlinecash_security.storage.base import StoredTransactionRecord

        tx_hash = engine.compute_tx_hash(valid_tx.payload)
        engine.store.record_transaction(
            StoredTransactionRecord(
                tx_id=valid_tx.payload.tx_id,
                wallet_id=valid_tx.payload.wallet_id,
                device_id=valid_tx.payload.device_id,
                recipient_id=valid_tx.payload.recipient_id,
                allowance_id=valid_tx.payload.allowance_id,
                allowance_epoch=valid_tx.payload.allowance_epoch,
                spend_seq=valid_tx.payload.spend_seq,
                amount_minor=valid_tx.payload.amount_minor,
                nonce=valid_tx.payload.nonce,
                prev_tx_hash=valid_tx.payload.prev_tx_hash,
                tx_hash=tx_hash,
                created_at=valid_tx.payload.created_at,
                recorded_at=now + timedelta(seconds=16 + seq),
            )
        )
        engine.store.set_last_spend_seq("wallet-001", 2, seq)
        prev_hash = tx_hash

    tx3_blocked = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=allowance,
        tx_id="tx-trigger-block-3",
        spend_seq=3,
        amount_minor=18_500,
        nonce="nonce-trigger-blk-3",
        prev_tx_hash=prev_hash,
        created_at=now + timedelta(seconds=20),
    )
    with pytest.raises(FraudBlockedError):
        engine.verify_and_record_transaction(tx3_blocked, now=now + timedelta(seconds=21))

    assert engine.store.get_device("dev-001").status == DeviceStatus.QUARANTINED


def test_signed_api_request_rejects_body_tampering_and_replay() -> None:
    settings = SecuritySettings(pbkdf2_iterations=100_000)
    engine = SecurityEngine(master_passphrase="api-sec-passphrase-1234", settings=settings)
    app = create_security_app(engine=engine)

    @app.post("/protected/transfer")
    def protected_transfer(device=Depends(require_signed_api_request)) -> dict:
        return {"ok": True, "device_id": device.device_id}

    kp = generate_keypair()
    engine.devices.register_device(
        device_id="dev-hdr-1",
        wallet_id="wallet-hdr-1",
        public_key_b64=kp.public_key_b64,
        device_fingerprint="fp-hdr-0001",
    )

    client = TestClient(app)
    req_ts = datetime.now(timezone.utc)
    req_nonce = "api-hdr-nonce-0001"
    orig_body = json.dumps({"amount": 100}).encode("utf-8")
    sig = sign_payload(
        kp.private_key_bytes,
        API_REQUEST_DOMAIN,
        {
            "method": "POST",
            "path": "/protected/transfer",
            "device_id": "dev-hdr-1",
            "wallet_id": "wallet-hdr-1",
            "timestamp": req_ts,
            "nonce": req_nonce,
            "body_sha256": sha256_hex(orig_body),
        },
        prefix=settings.domain_prefix,
    )
    headers = {
        "Content-Type": "application/json",
        "X-Device-Id": "dev-hdr-1",
        "X-Wallet-Id": "wallet-hdr-1",
        "X-Device-Key-Id": kp.kid,
        "X-Request-Timestamp": req_ts.isoformat(),
        "X-Request-Nonce": req_nonce,
        "X-Request-Signature": sig,
    }

    # Tampered body fails signature check -> 401
    tampered_body = json.dumps({"amount": 999999}).encode("utf-8")
    r_tamper = client.post("/protected/transfer", content=tampered_body, headers=headers)
    assert r_tamper.status_code == 401

    # Valid body succeeds -> 200
    r_ok = client.post("/protected/transfer", content=orig_body, headers=headers)
    assert r_ok.status_code == 200

    # Replay of same signed API request -> 409
    r_rep = client.post("/protected/transfer", content=orig_body, headers=headers)
    assert r_rep.status_code == 409
