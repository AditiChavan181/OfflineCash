"""Regression tests for vulnerabilities discovered during deep security audit."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from pydantic import ValidationError

from helpers import make_signed_tx
from offlinecash_security import (
    AllowanceValidationError,
    CryptographyError,
    DeviceSecurityError,
    DoubleSpendError,
    KeyManagementError,
    KeyRole,
    OfflineAllowancePayload,
    OfflineTransactionPayload,
    ReplayDetectedError,
    SecurityEngine,
    SecuritySettings,
    create_security_app,
    require_signed_api_request,
)
from offlinecash_security.api.dependencies import API_REQUEST_DOMAIN
from offlinecash_security.crypto.hashing import GENESIS_HASH, sha256_hex
from offlinecash_security.crypto.signatures import generate_keypair, sign_payload, verify_signature


def test_revoked_device_cannot_be_overwritten_by_reregistration(provisioned_env: dict) -> None:
    env = provisioned_env
    engine = env["engine"]
    engine.devices.revoke_device("dev-001", reason="stolen_device", now=env["now"])

    attacker_kp = generate_keypair()
    with pytest.raises(DeviceSecurityError):
        engine.devices.register_device(
            device_id="dev-001",
            wallet_id="wallet-001",
            public_key_b64=attacker_kp.public_key_b64,
            device_fingerprint="attacker-fp-1234",
            now=env["now"] + timedelta(seconds=5),
        )


def test_device_key_cannot_be_hijacked_by_second_device(provisioned_env: dict) -> None:
    env = provisioned_env
    engine = env["engine"]
    with pytest.raises(DeviceSecurityError):
        engine.devices.register_device(
            device_id="dev-hijack-2",
            wallet_id="wallet-002",
            public_key_b64=env["device_keypair"].public_key_b64,
            device_fingerprint="other-fp-1234",
            now=env["now"],
        )


def test_concurrent_duplicate_tx_verification_is_race_safe(provisioned_env: dict) -> None:
    env = provisioned_env
    engine = env["engine"]
    tx = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-race-dup-001",
        spend_seq=1,
        amount_minor=5000,
        nonce="nonce-race-dup-0001",
        created_at=env["now"],
    )

    def submit() -> str:
        try:
            res = engine.verify_and_record_transaction(tx, now=env["now"] + timedelta(seconds=1))
            return "ACCEPTED" if res.accepted else "HELD"
        except ReplayDetectedError:
            return "REPLAY"

    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(lambda _: submit(), range(6)))

    assert outcomes.count("ACCEPTED") == 1
    assert outcomes.count("REPLAY") == 5


def test_concurrent_conflicting_spend_seq_race_blocked(provisioned_env: dict) -> None:
    env = provisioned_env
    engine = env["engine"]
    tx_a = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-race-fork-a1",
        spend_seq=1,
        amount_minor=5000,
        nonce="nonce-race-fork-a1",
        recipient_id="merchant-A",
        created_at=env["now"],
    )
    tx_b = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-race-fork-b1",
        spend_seq=1,
        amount_minor=5000,
        nonce="nonce-race-fork-b1",
        recipient_id="merchant-B",
        created_at=env["now"],
    )

    def submit(tx) -> str:
        try:
            engine.verify_and_record_transaction(tx, now=env["now"] + timedelta(seconds=1))
            return "ACCEPTED"
        except DoubleSpendError:
            return "DOUBLE_SPEND"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(submit, [tx_a, tx_b]))

    assert sorted(outcomes) == ["ACCEPTED", "DOUBLE_SPEND"]


def test_create_security_app_fails_closed_without_passphrase() -> None:
    with pytest.raises(CryptographyError):
        create_security_app()


def test_admin_token_enforced_and_query_string_bound_in_api() -> None:
    settings = SecuritySettings(
        pbkdf2_iterations=100_000,
        admin_api_token="super-admin-token-xyz-99",
    )
    engine = SecurityEngine(master_passphrase="admin-test-passphrase-123", settings=settings)
    app = create_security_app(engine=engine)

    @app.get("/protected/query")
    def protected_query(amount: int, device=Depends(require_signed_api_request)) -> dict:
        return {"device": device.device_id, "amount": amount}

    client = TestClient(app)

    # Admin route rejects missing or wrong X-Admin-Token
    r_no_hdr = client.post("/security/v1/keys", json={"owner_id": "issuer-1", "role": "ISSUER"})
    assert r_no_hdr.status_code == 403
    r_bad_hdr = client.post(
        "/security/v1/keys",
        json={"owner_id": "issuer-1", "role": "ISSUER"},
        headers={"X-Admin-Token": "wrong-token"},
    )
    assert r_bad_hdr.status_code == 403

    r_ok_hdr = client.post(
        "/security/v1/keys",
        json={"owner_id": "issuer-1", "role": "ISSUER"},
        headers={"X-Admin-Token": "super-admin-token-xyz-99"},
    )
    assert r_ok_hdr.status_code == 200

    # Query string tampering rejected by require_signed_api_request
    kp = generate_keypair()
    engine.devices.register_device(
        device_id="dev-q-1",
        wallet_id="wallet-q-1",
        public_key_b64=kp.public_key_b64,
        device_fingerprint="fp-query-1234",
    )
    req_ts = datetime.now(timezone.utc)
    req_nonce = "query-nonce-0001"
    sig = sign_payload(
        kp.private_key_bytes,
        API_REQUEST_DOMAIN,
        {
            "method": "GET",
            "path": "/protected/query",
            "query": "amount=100",
            "device_id": "dev-q-1",
            "wallet_id": "wallet-q-1",
            "timestamp": req_ts,
            "nonce": req_nonce,
            "body_sha256": sha256_hex(b""),
        },
        prefix=settings.domain_prefix,
    )
    headers = {
        "X-Device-Id": "dev-q-1",
        "X-Wallet-Id": "wallet-q-1",
        "X-Device-Key-Id": kp.kid,
        "X-Request-Timestamp": req_ts.isoformat(),
        "X-Request-Nonce": req_nonce,
        "X-Request-Signature": sig,
    }
    assert client.get("/protected/query?amount=999", headers=headers).status_code == 401
    assert client.get("/protected/query?amount=100", headers=headers).status_code == 200
    assert client.get("/protected/query?amount=100", headers=headers).status_code == 409


def test_strict_schema_rejects_bool_float_whitespace_and_noncanonical_b64(provisioned_env: dict) -> None:
    env = provisioned_env
    kp = env["device_keypair"]

    # Reject bool coercion into StrictInt amount_minor
    with pytest.raises(ValidationError):
        OfflineTransactionPayload(
            tx_id="tx-strict-001",
            wallet_id="wallet-001",
            device_id="dev-001",
            recipient_id="merchant-1",
            allowance_id="allow-001",
            allowance_epoch=1,
            spend_seq=1,
            amount_minor=True,  # type: ignore[arg-type]
            nonce="nonce-strict-00001",
            prev_tx_hash=GENESIS_HASH,
            created_at=env["now"],
            signer_kid=kp.kid,
        )

    # Reject float coercion into StrictInt max_total_minor
    with pytest.raises(ValidationError):
        OfflineAllowancePayload(
            allowance_id="allow-strict-1",
            wallet_id="wallet-001",
            device_id="dev-001",
            allowance_epoch=1,
            max_total_minor=1000.0,  # type: ignore[arg-type]
            max_tx_minor=500,
            issued_at=env["now"],
            expires_at=env["now"] + timedelta(hours=1),
            issuer_kid=env["issuer_meta"].kid,
        )

    # Reject whitespace-padded nonce
    with pytest.raises(ValidationError):
        OfflineTransactionPayload(
            tx_id="tx-strict-002",
            wallet_id="wallet-001",
            device_id="dev-001",
            recipient_id="merchant-1",
            allowance_id="allow-001",
            allowance_epoch=1,
            spend_seq=1,
            amount_minor=500,
            nonce="                ",
            prev_tx_hash=GENESIS_HASH,
            created_at=env["now"],
            signer_kid=kp.kid,
        )

    # Non-canonical base64url signature with trailing newline must fail
    sig = sign_payload(kp.private_key_bytes, "OFFLINE_TX", {"a": 1})
    assert not verify_signature(kp.public_key_b64, "OFFLINE_TX", {"a": 1}, sig + "\n")


def test_zero_or_negative_ttl_fails_closed(provisioned_env: dict) -> None:
    env = provisioned_env
    engine = env["engine"]

    with pytest.raises(KeyManagementError):
        engine.keystore.create_key("issuer-ttl", KeyRole.ISSUER, ttl_seconds=0, now=env["now"])

    with pytest.raises(AllowanceValidationError):
        engine.allowances.issue_allowance(
            allowance_id="allow-ttl-0",
            wallet_id="wallet-001",
            device_id="dev-001",
            allowance_epoch=9,
            issuer_kid=env["issuer_meta"].kid,
            ttl_seconds=0,
            now=env["now"],
        )


def test_conflicting_allowance_id_in_same_epoch_detected(provisioned_env: dict) -> None:
    env = provisioned_env
    engine = env["engine"]
    now = env["now"]

    tx1 = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-ep-allow-1",
        spend_seq=1,
        amount_minor=5000,
        nonce="nonce-ep-allow-01",
        created_at=now,
    )
    res1 = engine.verify_and_record_transaction(tx1, now=now + timedelta(seconds=1))

    second_allowance = engine.allowances.issue_allowance(
        allowance_id="allow-002-rogue",
        wallet_id="wallet-001",
        device_id="dev-001",
        allowance_epoch=1,  # same epoch as allow-001!
        issuer_kid=env["issuer_meta"].kid,
        max_total_minor=50_000,
        max_tx_minor=20_000,
        now=now,
    )
    tx2 = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=second_allowance,
        tx_id="tx-ep-allow-2",
        spend_seq=2,
        amount_minor=5000,
        nonce="nonce-ep-allow-02",
        prev_tx_hash=res1.tx_hash,
        created_at=now + timedelta(seconds=2),
    )
    with pytest.raises(DoubleSpendError):
        engine.verify_and_record_transaction(tx2, now=now + timedelta(seconds=3))


def test_person1_and_person3_integration_interfaces(provisioned_env: dict) -> None:
    env = provisioned_env
    engine = env["engine"]
    now = env["now"]

    tx1 = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-int-chain-1",
        spend_seq=1,
        amount_minor=4000,
        nonce="nonce-int-chain-01",
        prev_tx_hash=GENESIS_HASH,
        created_at=now,
    )
    # Person 3 offline pre-sync stateless validation
    tx1_hash, rem1 = engine.validate_offline_transaction(
        tx1, already_spent_minor=0, expected_prev_tx_hash=GENESIS_HASH, now=now + timedelta(seconds=1)
    )
    assert rem1 == 46_000

    tx2 = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-int-chain-2",
        spend_seq=2,
        amount_minor=6000,
        nonce="nonce-int-chain-02",
        prev_tx_hash=tx1_hash,
        created_at=now + timedelta(seconds=2),
    )
    # Person 1 & Person 3 batch chain synchronization
    results = engine.verify_transaction_chain([tx1, tx2], now=now + timedelta(seconds=5))
    assert len(results) == 2
    assert all(r.accepted for r in results)
    assert results[1].remaining_allowance_minor == 40_000
