"""End-to-end offline sync tests using the real Person 4 SecurityEngine implementation."""

from fastapi.testclient import TestClient
from offlinecash_security.crypto.hashing import GENESIS_HASH
from offlinecash_security.schemas import SignedOfflineAllowance

from conftest import (
    TEST_ADMIN_TOKEN,
    make_signed_offline_tx,
    post_signed_json,
    register_and_fund_user,
)
from offlinecash_backend.main import create_app


def _reserve_allowance(client: TestClient, sender: dict, *, max_total: int = 40_000, max_tx: int = 20_000, idemp: str = "res-001"):
    res = post_signed_json(
        client,
        path="/api/v1/allowances/reserve",
        payload={
            "wallet_id": sender["wallet"]["id"],
            "device_id": sender["device"]["device_id"],
            "max_total_minor": max_total,
            "max_tx_minor": max_tx,
            "ttl_seconds": 3600,
            "idempotency_key": idemp,
        },
        jwt_headers=sender["headers"],
        keypair=sender["keypair"],
        device_id=sender["device"]["device_id"],
        wallet_id=sender["wallet"]["id"],
    )
    assert res.status_code == 201, res.text
    return res.json()


def test_offline_sync_chain_idempotency_and_allowance_release(app, client: TestClient) -> None:
    alice = register_and_fund_user(client, email="alice_off@example.com", deposit_minor=100_000)
    bob = register_and_fund_user(client, email="bob_off@example.com", deposit_minor=0)
    admin = register_and_fund_user(client, email="admin_off@example.com", role="ADMIN", deposit_minor=0, with_device=False)

    allow_data = _reserve_allowance(client, alice, max_total=40_000, max_tx=20_000, idemp="allow-idemp-01")
    signed_allow = SignedOfflineAllowance.model_validate(allow_data["signed_allowance"])

    # Check atomic reservation moved 40,000 available -> reserved
    bal = client.get(f"/api/v1/wallets/{alice['wallet']['id']}/balance", headers=alice["headers"]).json()
    assert bal["available_minor"] == 60_000
    assert bal["reserved_minor"] == 40_000
    assert bal["ledger_balance_minor"] == 100_000

    # Create 2 hash-chained offline payments
    tx1 = make_signed_offline_tx(
        device_keypair=alice["keypair"],
        allowance=signed_allow,
        tx_id="off-tx-chain-001",
        recipient_id=bob["wallet"]["id"],
        spend_seq=1,
        amount_minor=15_000,
        prev_tx_hash=GENESIS_HASH,
    )
    tx1_hash = app.state.security_engine.compute_tx_hash(tx1.payload)
    tx2 = make_signed_offline_tx(
        device_keypair=alice["keypair"],
        allowance=signed_allow,
        tx_id="off-tx-chain-002",
        recipient_id=bob["wallet"]["id"],
        spend_seq=2,
        amount_minor=10_000,
        prev_tx_hash=tx1_hash,
    )

    sync_payload = {
        "batch_id": "batch-chain-001",
        "wallet_id": alice["wallet"]["id"],
        "idempotency_key": "sync-idemp-001",
        "transactions": [tx1.model_dump(mode="json"), tx2.model_dump(mode="json")],
    }
    sync_res = post_signed_json(
        client,
        path="/api/v1/transactions/offline/sync",
        payload=sync_payload,
        jwt_headers=alice["headers"],
        keypair=alice["keypair"],
        device_id=alice["device"]["device_id"],
        wallet_id=alice["wallet"]["id"],
    )
    assert sync_res.status_code == 200, sync_res.text
    results = sync_res.json()["results"]
    assert len(results) == 2
    assert all(r["settled"] and r["accepted"] for r in results)

    # Idempotent retry of identical batch returns cached SETTLED results without double-crediting Bob
    retry_res = post_signed_json(
        client,
        path="/api/v1/transactions/offline/sync",
        payload=sync_payload,
        jwt_headers=alice["headers"],
        keypair=alice["keypair"],
        device_id=alice["device"]["device_id"],
        wallet_id=alice["wallet"]["id"],
    )
    assert retry_res.status_code == 200
    assert retry_res.json()["results"][0]["tx_id"] == "off-tx-chain-001"

    a_bal = client.get(f"/api/v1/wallets/{alice['wallet']['id']}/balance", headers=alice["headers"]).json()
    b_bal = client.get(f"/api/v1/wallets/{bob['wallet']['id']}/balance", headers=bob["headers"]).json()
    assert a_bal["reserved_minor"] == 15_000  # 40,000 - 25,000
    assert b_bal["available_minor"] == 25_000

    # Force release remaining unused 15,000 back to available balance
    rel_res = client.post(
        f"/api/v1/allowances/{allow_data['allowance_id']}/release?force=true",
        headers=alice["headers"],
    )
    assert rel_res.status_code == 200
    assert rel_res.json()["status"] == "RELEASED"
    a_bal_after = client.get(f"/api/v1/wallets/{alice['wallet']['id']}/balance", headers=alice["headers"]).json()
    assert a_bal_after["available_minor"] == 75_000
    assert a_bal_after["reserved_minor"] == 0

    # Verify tamper-evident security audit log chain
    audit_res = client.get(
        "/api/v1/admin/audit/security/verify",
        headers={**admin["headers"], "X-Admin-Token": TEST_ADMIN_TOKEN},
    )
    assert audit_res.status_code == 200
    assert audit_res.json()["valid"] is True


def test_replay_double_spend_suspect_hold_and_unknown_recipient(app, client: TestClient) -> None:
    alice = register_and_fund_user(client, email="alice_atk@example.com", deposit_minor=100_000)
    bob = register_and_fund_user(client, email="bob_atk@example.com", deposit_minor=0)
    carol = register_and_fund_user(client, email="carol_atk@example.com", deposit_minor=0)

    allow_data = _reserve_allowance(client, alice, max_total=50_000, max_tx=20_000, idemp="allow-atk-01")
    signed_allow = SignedOfflineAllowance.model_validate(allow_data["signed_allowance"])

    # 1. Unknown recipient must NEVER receive funds or consume allowance
    tx_unknown = make_signed_offline_tx(
        device_keypair=alice["keypair"],
        allowance=signed_allow,
        tx_id="off-tx-unknown-01",
        recipient_id="wal-does-not-exist",
        spend_seq=1,
        amount_minor=5_000,
        prev_tx_hash=GENESIS_HASH,
    )
    res_unknown = post_signed_json(
        client,
        path="/api/v1/transactions/offline/sync",
        payload={
            "batch_id": "batch-unk-01",
            "wallet_id": alice["wallet"]["id"],
            "idempotency_key": "sync-unk-01",
            "transactions": [tx_unknown.model_dump(mode="json")],
        },
        jwt_headers=alice["headers"],
        keypair=alice["keypair"],
        device_id=alice["device"]["device_id"],
        wallet_id=alice["wallet"]["id"],
    )
    assert res_unknown.status_code == 200
    assert res_unknown.json()["results"][0]["status"] == "REJECTED"
    assert res_unknown.json()["results"][0]["error_code"] == "UNKNOWN_OR_INACTIVE_RECIPIENT"

    # 2. Out-of-order spend_seq=2 before spend_seq=1 -> HELD_FOR_REVIEW (not settled, distinct from REJECTED)
    tx1 = make_signed_offline_tx(
        device_keypair=alice["keypair"],
        allowance=signed_allow,
        tx_id="off-tx-seq-001",
        recipient_id=bob["wallet"]["id"],
        spend_seq=1,
        amount_minor=10_000,
        prev_tx_hash=GENESIS_HASH,
    )
    tx1_hash = app.state.security_engine.compute_tx_hash(tx1.payload)
    tx2 = make_signed_offline_tx(
        device_keypair=alice["keypair"],
        allowance=signed_allow,
        tx_id="off-tx-seq-002",
        recipient_id=bob["wallet"]["id"],
        spend_seq=2,
        amount_minor=10_000,
        prev_tx_hash=tx1_hash,
    )
    res_gap = post_signed_json(
        client,
        path="/api/v1/transactions/offline/sync",
        payload={
            "batch_id": "batch-gap-01",
            "wallet_id": alice["wallet"]["id"],
            "idempotency_key": "sync-gap-01",
            "transactions": [tx2.model_dump(mode="json")],
        },
        jwt_headers=alice["headers"],
        keypair=alice["keypair"],
        device_id=alice["device"]["device_id"],
        wallet_id=alice["wallet"]["id"],
    )
    assert res_gap.status_code == 200
    assert res_gap.json()["results"][0]["status"] == "HELD_FOR_REVIEW"
    assert res_gap.json()["results"][0]["settled"] is False
    assert client.get(f"/api/v1/wallets/{bob['wallet']['id']}/balance", headers=bob["headers"]).json()["available_minor"] == 0

    # Sync tx1 then tx2 -> both settle
    res_seq = post_signed_json(
        client,
        path="/api/v1/transactions/offline/sync",
        payload={
            "batch_id": "batch-seq-01",
            "wallet_id": alice["wallet"]["id"],
            "idempotency_key": "sync-seq-01",
            "transactions": [tx1.model_dump(mode="json"), tx2.model_dump(mode="json")],
        },
        jwt_headers=alice["headers"],
        keypair=alice["keypair"],
        device_id=alice["device"]["device_id"],
        wallet_id=alice["wallet"]["id"],
    )
    assert all(r["settled"] for r in res_seq.json()["results"])

    # 3. Double-spend equivocation: new tx_id claiming spend_seq=2 to Carol
    tx2_double = make_signed_offline_tx(
        device_keypair=alice["keypair"],
        allowance=signed_allow,
        tx_id="off-tx-double-002",
        recipient_id=carol["wallet"]["id"],
        spend_seq=2,
        amount_minor=10_000,
        prev_tx_hash=tx1_hash,
    )
    res_ds = post_signed_json(
        client,
        path="/api/v1/transactions/offline/sync",
        payload={
            "batch_id": "batch-ds-01",
            "wallet_id": alice["wallet"]["id"],
            "idempotency_key": "sync-ds-01",
            "transactions": [tx2_double.model_dump(mode="json")],
        },
        jwt_headers=alice["headers"],
        keypair=alice["keypair"],
        device_id=alice["device"]["device_id"],
        wallet_id=alice["wallet"]["id"],
    )
    assert res_ds.status_code == 200
    assert res_ds.json()["results"][0]["status"] == "REJECTED"
    assert res_ds.json()["results"][0]["error_code"] == "DOUBLE_SPEND_DETECTED"
    assert client.get(f"/api/v1/wallets/{carol['wallet']['id']}/balance", headers=carol["headers"]).json()["available_minor"] == 0

    # 4. Replay attempt using tx1's nonce under a new tx_id at spend_seq=3
    tx2_hash = app.state.security_engine.compute_tx_hash(tx2.payload)
    tx_replay_nonce = make_signed_offline_tx(
        device_keypair=alice["keypair"],
        allowance=signed_allow,
        tx_id="off-tx-replay-003",
        recipient_id=carol["wallet"]["id"],
        spend_seq=3,
        amount_minor=5_000,
        prev_tx_hash=tx2_hash,
        nonce=tx1.payload.nonce,
    )
    res_rep = post_signed_json(
        client,
        path="/api/v1/transactions/offline/sync",
        payload={
            "batch_id": "batch-rep-01",
            "wallet_id": alice["wallet"]["id"],
            "idempotency_key": "sync-rep-01",
            "transactions": [tx_replay_nonce.model_dump(mode="json")],
        },
        jwt_headers=alice["headers"],
        keypair=alice["keypair"],
        device_id=alice["device"]["device_id"],
        wallet_id=alice["wallet"]["id"],
    )
    assert res_rep.status_code == 200
    assert res_rep.json()["results"][0]["status"] == "REJECTED"
    assert res_rep.json()["results"][0]["error_code"] == "REPLAY_DETECTED"


def test_keystore_persistence_across_app_restart(
    backend_settings, security_settings, mock_bank, client: TestClient
) -> None:
    alice = register_and_fund_user(client, email="alice_rst@example.com", deposit_minor=50_000)
    bob = register_and_fund_user(client, email="bob_rst@example.com", deposit_minor=0)

    allow_data = _reserve_allowance(client, alice, max_total=20_000, max_tx=10_000, idemp="allow-rst-01")
    signed_allow = SignedOfflineAllowance.model_validate(allow_data["signed_allowance"])
    tx1 = make_signed_offline_tx(
        device_keypair=alice["keypair"],
        allowance=signed_allow,
        tx_id="off-tx-rst-001",
        recipient_id=bob["wallet"]["id"],
        spend_seq=1,
        amount_minor=8_000,
        prev_tx_hash=GENESIS_HASH,
    )

    # Simulate backend process restart: construct brand-new app & FastAPI lifespan on same DB
    restarted_app = create_app(
        settings=backend_settings,
        security_settings=security_settings,
        bank_provider=mock_bank,
        rehydrate_keys=True,
    )
    with TestClient(restarted_app) as restarted_client:
        res = post_signed_json(
            restarted_client,
            path="/api/v1/transactions/offline/sync",
            payload={
                "batch_id": "batch-rst-01",
                "wallet_id": alice["wallet"]["id"],
                "idempotency_key": "sync-rst-01",
                "transactions": [tx1.model_dump(mode="json")],
            },
            jwt_headers=alice["headers"],
            keypair=alice["keypair"],
            device_id=alice["device"]["device_id"],
            wallet_id=alice["wallet"]["id"],
        )
        assert res.status_code == 200, res.text
        assert res.json()["results"][0]["settled"] is True


def test_person3_sync_compat_rejects_unsigned_and_settles_signed(client: TestClient) -> None:
    alice = register_and_fund_user(client, email="alice_p3@example.com", deposit_minor=50_000)
    bob = register_and_fund_user(client, email="bob_p3@example.com", deposit_minor=0)
    allow_data = _reserve_allowance(client, alice, max_total=20_000, max_tx=10_000, idemp="allow-p3-01")
    signed_allow = SignedOfflineAllowance.model_validate(allow_data["signed_allowance"])
    tx1 = make_signed_offline_tx(
        device_keypair=alice["keypair"],
        allowance=signed_allow,
        tx_id="off-tx-p3-001",
        recipient_id=bob["wallet"]["id"],
        spend_seq=1,
        amount_minor=5_000,
    )

    compat_payload = {
        "batch_id": "p3-batch-1",
        "wallet_id": alice["wallet"]["id"],
        "idempotency_key": "p3-idemp-1",
        "transactions": [
            {
                "transaction_id": "fake-unverified-tx",
                "sender_wallet_id": alice["wallet"]["id"],
                "receiver_wallet_id": bob["wallet"]["id"],
                "currency": "INR",
                "metadata": {},  # Missing signed_tx proof
            },
            {
                "transaction_id": tx1.payload.tx_id,
                "sender_wallet_id": alice["wallet"]["id"],
                "receiver_wallet_id": bob["wallet"]["id"],
                "currency": "INR",
                "metadata": {"signed_tx": tx1.model_dump(mode="json")},
            },
        ],
    }
    res = post_signed_json(
        client,
        path="/api/v1/transactions/offline/sync-compat",
        payload=compat_payload,
        jwt_headers=alice["headers"],
        keypair=alice["keypair"],
        device_id=alice["device"]["device_id"],
        wallet_id=alice["wallet"]["id"],
    )
    assert res.status_code == 200, res.text
    items = {r["transaction_id"]: r for r in res.json()["results"]}
    assert items["fake-unverified-tx"]["status"] == "REJECTED"
    assert items[tx1.payload.tx_id]["status"] == "SETTLED"


def test_admin_review_resolution_and_device_revocation(app, client: TestClient) -> None:
    alice = register_and_fund_user(client, email="alice_rev@example.com", deposit_minor=60_000)
    bob = register_and_fund_user(client, email="bob_rev@example.com", deposit_minor=0)
    admin = register_and_fund_user(client, email="admin_rev@example.com", role="ADMIN", deposit_minor=0, with_device=False)

    allow_data = _reserve_allowance(client, alice, max_total=30_000, max_tx=15_000, idemp="allow-rev-01")
    signed_allow = SignedOfflineAllowance.model_validate(allow_data["signed_allowance"])

    # Submit spend_seq=2 out of order -> HELD_FOR_REVIEW
    tx1 = make_signed_offline_tx(
        device_keypair=alice["keypair"],
        allowance=signed_allow,
        tx_id="off-tx-rev-001",
        recipient_id=bob["wallet"]["id"],
        spend_seq=1,
        amount_minor=5_000,
    )
    tx1_hash = app.state.security_engine.compute_tx_hash(tx1.payload)
    tx2 = make_signed_offline_tx(
        device_keypair=alice["keypair"],
        allowance=signed_allow,
        tx_id="off-tx-rev-002",
        recipient_id=bob["wallet"]["id"],
        spend_seq=2,
        amount_minor=5_000,
        prev_tx_hash=tx1_hash,
    )
    hold_res = post_signed_json(
        client,
        path="/api/v1/transactions/offline/sync",
        payload={
            "batch_id": "batch-rev-hold",
            "wallet_id": alice["wallet"]["id"],
            "idempotency_key": "sync-rev-hold",
            "transactions": [tx2.model_dump(mode="json")],
        },
        jwt_headers=alice["headers"],
        keypair=alice["keypair"],
        device_id=alice["device"]["device_id"],
        wallet_id=alice["wallet"]["id"],
    )
    assert hold_res.json()["results"][0]["status"] == "HELD_FOR_REVIEW"

    # Admin rejects the held transaction explicitly
    rej_res = client.post(
        "/api/v1/admin/transactions/off-tx-rev-002/resolve-review",
        json={"decision": "REJECT", "reason": "Confirmed missing sequence investigation"},
        headers={**admin["headers"], "X-Admin-Token": TEST_ADMIN_TOKEN},
    )
    assert rej_res.status_code == 200
    assert rej_res.json()["status"] == "REJECTED"

    # Admin revokes Alice's device -> subsequent signed API requests fail with 403
    revoke_res = client.post(
        f"/api/v1/admin/devices/{alice['device']['device_id']}/revoke",
        json={"reason": "Device reported lost"},
        headers={**admin["headers"], "X-Admin-Token": TEST_ADMIN_TOKEN},
    )
    assert revoke_res.status_code == 200
    assert revoke_res.json()["status"] == "REVOKED"

    blocked = post_signed_json(
        client,
        path="/api/v1/transactions/offline/sync",
        payload={
            "batch_id": "batch-rev-after",
            "wallet_id": alice["wallet"]["id"],
            "idempotency_key": "sync-rev-after",
            "transactions": [tx1.model_dump(mode="json")],
        },
        jwt_headers=alice["headers"],
        keypair=alice["keypair"],
        device_id=alice["device"]["device_id"],
        wallet_id=alice["wallet"]["id"],
    )
    assert blocked.status_code == 403

