"""Unit/integration tests for FastAPI security router and signed request dependencies."""

import json
from datetime import datetime, timedelta, timezone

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
from offlinecash_security.schemas import (
    OfflineTransactionPayload,
    SignedOfflineAllowance,
    SignedOfflineTransaction,
)
from offlinecash_security.trust.device import ATTESTATION_DOMAIN


def test_fastapi_full_security_workflow() -> None:
    settings = SecuritySettings(pbkdf2_iterations=100_000)
    engine = SecurityEngine(master_passphrase="fastapi-test-passphrase-123", settings=settings)
    app = create_security_app(engine=engine)

    @app.post("/protected/ping")
    def protected_ping(device=Depends(require_signed_api_request)) -> dict:
        return {"device_id": device.device_id, "wallet_id": device.wallet_id}

    client = TestClient(app)

    # 1. Create issuer key
    r_key = client.post("/security/v1/keys", json={"owner_id": "issuer-api", "role": "ISSUER"})
    assert r_key.status_code == 200
    issuer_kid = r_key.json()["kid"]

    # 2. Register device
    dev_kp = generate_keypair()
    fp = "ios-enclave-fp-001"
    r_dev = client.post(
        "/security/v1/devices/register",
        json={
            "device_id": "dev-api-1",
            "wallet_id": "wallet-api-1",
            "public_key_b64": dev_kp.public_key_b64,
            "device_fingerprint": fp,
        },
    )
    assert r_dev.status_code == 200

    # 3. Challenge-response device attestation
    r_chal = client.post("/security/v1/devices/dev-api-1/attestation/challenge")
    assert r_chal.status_code == 200
    chal = r_chal.json()
    now_dt = datetime.now(timezone.utc)
    fp_hash = engine.devices.compute_fingerprint_hash(fp)
    attest_payload = {
        "challenge_id": chal["challenge_id"],
        "device_id": "dev-api-1",
        "nonce_b64": chal["nonce_b64"],
        "fingerprint_hash": fp_hash,
        "device_clock": now_dt,
        "is_rooted_or_tampered": False,
    }
    attest_sig = sign_payload(
        dev_kp.private_key_bytes,
        ATTESTATION_DOMAIN,
        attest_payload,
        prefix=settings.domain_prefix,
    )
    r_att = client.post(
        "/security/v1/devices/attestation/verify",
        json={
            "challenge_id": chal["challenge_id"],
            "device_id": "dev-api-1",
            "nonce_b64": chal["nonce_b64"],
            "fingerprint_hash": fp_hash,
            "device_clock": now_dt.isoformat(),
            "is_rooted_or_tampered": False,
            "signature_b64": attest_sig,
        },
    )
    assert r_att.status_code == 200

    # 4. Issue signed offline allowance
    r_allow = client.post(
        "/security/v1/allowances/issue",
        json={
            "allowance_id": "allow-api-001",
            "wallet_id": "wallet-api-1",
            "device_id": "dev-api-1",
            "allowance_epoch": 1,
            "issuer_kid": issuer_kid,
            "max_total_minor": 25_000,
            "max_tx_minor": 10_000,
        },
    )
    assert r_allow.status_code == 200
    allowance = SignedOfflineAllowance.model_validate(r_allow.json())

    # 5. Verify signed offline transaction via API
    tx_payload = OfflineTransactionPayload(
        tx_id="tx-api-0001",
        wallet_id="wallet-api-1",
        device_id="dev-api-1",
        recipient_id="merchant-api-1",
        allowance_id="allow-api-001",
        allowance_epoch=1,
        spend_seq=1,
        amount_minor=4000,
        nonce="nonce-api-00000001",
        prev_tx_hash=GENESIS_HASH,
        created_at=datetime.now(timezone.utc),
        signer_kid=dev_kp.kid,
    )
    tx_sig = engine.sign_transaction(dev_kp.private_key_bytes, tx_payload)
    signed_tx = SignedOfflineTransaction(payload=tx_payload, signature_b64=tx_sig, allowance=allowance)

    r_tx = client.post("/security/v1/transactions/verify", json=signed_tx.model_dump(mode="json"))
    assert r_tx.status_code == 200
    assert r_tx.json()["accepted"] is True
    assert r_tx.json()["remaining_allowance_minor"] == 21_000

    # 6. Duplicate replay via API returns 409 Conflict
    r_replay = client.post("/security/v1/transactions/verify", json=signed_tx.model_dump(mode="json"))
    assert r_replay.status_code == 409
    assert r_replay.json()["error_code"] == "REPLAY_DETECTED"

    # 7. Call signed API dependency route
    req_ts = datetime.now(timezone.utc)
    req_nonce = "api-nonce-000001"
    body_bytes = json.dumps({"ping": True}).encode("utf-8")
    req_sig = sign_payload(
        dev_kp.private_key_bytes,
        API_REQUEST_DOMAIN,
        {
            "method": "POST",
            "path": "/protected/ping",
            "device_id": "dev-api-1",
            "wallet_id": "wallet-api-1",
            "timestamp": req_ts,
            "nonce": req_nonce,
            "body_sha256": sha256_hex(body_bytes),
        },
        prefix=settings.domain_prefix,
    )
    r_ping = client.post(
        "/protected/ping",
        content=body_bytes,
        headers={
            "Content-Type": "application/json",
            "X-Device-Id": "dev-api-1",
            "X-Wallet-Id": "wallet-api-1",
            "X-Device-Key-Id": dev_kp.kid,
            "X-Request-Timestamp": req_ts.isoformat(),
            "X-Request-Nonce": req_nonce,
            "X-Request-Signature": req_sig,
        },
    )
    assert r_ping.status_code == 200
    assert r_ping.json()["device_id"] == "dev-api-1"

    # 8. Verify audit chain endpoint
    r_audit = client.get("/security/v1/audit/verify")
    assert r_audit.status_code == 200
    assert r_audit.json()["valid"] is True
    assert r_audit.json()["verified_entries"] >= 5
