"""Concurrency safety and crash-recovery tests."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from fastapi.testclient import TestClient
from offlinecash_security.crypto.hashing import GENESIS_HASH
from offlinecash_security.schemas import SignedOfflineAllowance
from offlinecash_security.storage.base import StoredTransactionRecord

from conftest import (
    TEST_ADMIN_TOKEN,
    make_signed_offline_tx,
    post_signed_json,
    register_and_fund_user,
)
from offlinecash_backend.db.models import SyncBatchModel, WalletTransactionModel
from offlinecash_backend.schemas.wallets import ReserveAllowanceRequest
from offlinecash_backend.security_bridge import bind_security_session
from offlinecash_backend.services.allowance_service import AllowanceService
from offlinecash_backend.services.ledger_service import LedgerService


def test_concurrent_fund_reservations_prevent_overdraw(app, client: TestClient) -> None:
    alice = register_and_fund_user(client, email="alice_conc@example.com", deposit_minor=100_000)

    def _try_reserve(idx: int) -> bool:
        with app.state.session_factory() as db:
            from offlinecash_backend.db.models import UserModel

            user = db.get(UserModel, alice["user"]["id"])
            assert user is not None
            try:
                AllowanceService(app.state.settings, app.state.security_engine).reserve_and_issue_allowance(
                    db,
                    user,
                    ReserveAllowanceRequest(
                        wallet_id=alice["wallet"]["id"],
                        device_id=alice["device"]["device_id"],
                        max_total_minor=60_000,
                        max_tx_minor=30_000,
                        idempotency_key=f"conc-res-{idx:03d}",
                    ),
                )
                return True
            except Exception:
                db.rollback()
                return False

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(_try_reserve, range(4)))

    # At most 1 reservation of 60,000 can succeed out of 100,000 available
    assert outcomes.count(True) == 1

    bal = client.get(f"/api/v1/wallets/{alice['wallet']['id']}/balance", headers=alice["headers"]).json()
    assert bal["available_minor"] == 40_000
    assert bal["reserved_minor"] == 60_000
    assert bal["ledger_balance_minor"] == 100_000

    with app.state.session_factory() as db:
        LedgerService.assert_wallet_ledger_consistency(db, alice["wallet"]["id"])


def test_crash_recovery_reconciles_interrupted_sync_idempotently(app, client: TestClient) -> None:
    alice = register_and_fund_user(client, email="alice_rec@example.com", deposit_minor=50_000)
    bob = register_and_fund_user(client, email="bob_rec@example.com", deposit_minor=0)
    admin = register_and_fund_user(client, email="admin_rec@example.com", role="ADMIN", deposit_minor=0, with_device=False)

    res = post_signed_json(
        client,
        path="/api/v1/allowances/reserve",
        payload={
            "wallet_id": alice["wallet"]["id"],
            "device_id": alice["device"]["device_id"],
            "max_total_minor": 20_000,
            "max_tx_minor": 10_000,
            "ttl_seconds": 3600,
            "idempotency_key": "allow-rec-01",
        },
        jwt_headers=alice["headers"],
        keypair=alice["keypair"],
        device_id=alice["device"]["device_id"],
        wallet_id=alice["wallet"]["id"],
    )
    assert res.status_code == 201
    signed_allow = SignedOfflineAllowance.model_validate(res.json()["signed_allowance"])

    tx1 = make_signed_offline_tx(
        device_keypair=alice["keypair"],
        allowance=signed_allow,
        tx_id="off-tx-crash-001",
        recipient_id=bob["wallet"]["id"],
        spend_seq=1,
        amount_minor=7_500,
    )
    tx_hash = app.state.security_engine.compute_tx_hash(tx1.payload)

    # Simulate partial crash: SyncBatch IN_PROGRESS, security record committed, wallet tx still PENDING
    now = datetime.now(timezone.utc)
    with app.state.session_factory() as db:
        with bind_security_session(db):
            app.state.security_engine.store.commit_verified_transaction(
                StoredTransactionRecord(
                    tx_id=tx1.payload.tx_id,
                    wallet_id=tx1.payload.wallet_id,
                    device_id=tx1.payload.device_id,
                    recipient_id=tx1.payload.recipient_id,
                    allowance_id=tx1.payload.allowance_id,
                    allowance_epoch=tx1.payload.allowance_epoch,
                    spend_seq=tx1.payload.spend_seq,
                    amount_minor=tx1.payload.amount_minor,
                    nonce=tx1.payload.nonce,
                    prev_tx_hash=GENESIS_HASH,
                    tx_hash=tx_hash,
                    created_at=tx1.payload.created_at,
                    recorded_at=now,
                )
            )
        db.add(
            SyncBatchModel(
                batch_id="batch-crashed-1",
                wallet_id=alice["wallet"]["id"],
                idempotency_key="idemp-crashed-1",
                request_hash="a" * 64,
                status="IN_PROGRESS",
                submitted_at=now,
            )
        )
        db.add(
            WalletTransactionModel(
                tx_id=tx1.payload.tx_id,
                idempotency_key=f"offline:{tx1.payload.tx_id}",
                tx_type="OFFLINE_SYNC",
                sender_wallet_id=alice["wallet"]["id"],
                recipient_wallet_id=bob["wallet"]["id"],
                claimed_recipient_id=bob["wallet"]["id"],
                allowance_id=signed_allow.payload.allowance_id,
                device_id=alice["device"]["device_id"],
                amount_minor=7_500,
                currency="INR",
                status="PENDING",
                security_tx_hash=tx_hash,
                created_at=now,
                updated_at=now,
            )
        )
        db.commit()

    rec_res = client.post(
        "/api/v1/admin/sync/recover",
        headers={**admin["headers"], "X-Admin-Token": TEST_ADMIN_TOKEN},
    )
    assert rec_res.status_code == 200
    assert "off-tx-crash-001" in rec_res.json()

    # Running recovery again is idempotent (no double-settlement)
    rec_res_2 = client.post(
        "/api/v1/admin/sync/recover",
        headers={**admin["headers"], "X-Admin-Token": TEST_ADMIN_TOKEN},
    )
    assert rec_res_2.status_code == 200
    assert "off-tx-crash-001" not in rec_res_2.json()

    b_bal = client.get(f"/api/v1/wallets/{bob['wallet']['id']}/balance", headers=bob["headers"]).json()
    assert b_bal["available_minor"] == 7_500


def test_concurrent_idempotent_offline_sync_settles_once(app, client: TestClient) -> None:
    alice = register_and_fund_user(client, email="alice_csync@example.com", deposit_minor=50_000)
    bob = register_and_fund_user(client, email="bob_csync@example.com", deposit_minor=0)

    res = post_signed_json(
        client,
        path="/api/v1/allowances/reserve",
        payload={
            "wallet_id": alice["wallet"]["id"],
            "device_id": alice["device"]["device_id"],
            "max_total_minor": 20_000,
            "max_tx_minor": 10_000,
            "ttl_seconds": 3600,
            "idempotency_key": "allow-csync-01",
        },
        jwt_headers=alice["headers"],
        keypair=alice["keypair"],
        device_id=alice["device"]["device_id"],
        wallet_id=alice["wallet"]["id"],
    )
    assert res.status_code == 201
    signed_allow = SignedOfflineAllowance.model_validate(res.json()["signed_allowance"])

    tx1 = make_signed_offline_tx(
        device_keypair=alice["keypair"],
        allowance=signed_allow,
        tx_id="off-tx-csync-001",
        recipient_id=bob["wallet"]["id"],
        spend_seq=1,
        amount_minor=6_000,
    )

    from offlinecash_backend.db.models import UserModel
    from offlinecash_backend.services.sync_service import SyncService

    def _sync_worker(_i: int) -> bool:
        with app.state.session_factory() as db:
            user = db.get(UserModel, alice["user"]["id"])
            assert user is not None
            try:
                out = SyncService(app.state.settings, app.state.security_engine).process_single_offline_tx(
                    db,
                    user=user,
                    submitter_wallet_id=alice["wallet"]["id"],
                    signed_tx=tx1,
                )
                return out.settled
            except Exception:
                db.rollback()
                return False

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_sync_worker, range(4)))

    assert any(results)
    b_bal = client.get(f"/api/v1/wallets/{bob['wallet']['id']}/balance", headers=bob["headers"]).json()
    assert b_bal["available_minor"] == 6_000
    a_bal = client.get(f"/api/v1/wallets/{alice['wallet']['id']}/balance", headers=alice["headers"]).json()
    assert a_bal["reserved_minor"] == 14_000

