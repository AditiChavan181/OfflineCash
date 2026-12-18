"""Banking integration, separate wallet/bank histories, and reconciliation exception tests."""

from datetime import datetime, timezone

from fastapi.testclient import TestClient

from conftest import register_and_fund_user
from offlinecash_backend.banking.base import ExternalBankStatementEntry


def test_bank_history_separation_and_reconciliation(client: TestClient, mock_bank) -> None:
    alice = register_and_fund_user(client, email="alice_bnk@example.com", deposit_minor=40_000, with_device=False)
    bob = register_and_fund_user(client, email="bob_bnk@example.com", deposit_minor=0, with_device=False)
    admin = register_and_fund_user(client, email="admin_bnk@example.com", role="ADMIN", deposit_minor=0, with_device=False)

    # Wallet-to-wallet transfer must appear in wallet history ONLY, not bank history
    p2p = client.post(
        "/api/v1/transactions/online",
        json={
            "sender_wallet_id": alice["wallet"]["id"],
            "recipient_wallet_id": bob["wallet"]["id"],
            "amount_minor": 10_000,
            "currency": "INR",
            "idempotency_key": "bnk-p2p-001",
        },
        headers=alice["headers"],
    )
    assert p2p.status_code == 201

    # Withdraw 5,000 to linked bank account
    wdr = client.post(
        "/api/v1/bank/withdraw",
        json={
            "linked_bank_account_id": alice["bank_account"]["id"],
            "amount_minor": 5_000,
            "currency": "INR",
            "idempotency_key": "bnk-wdr-001",
        },
        headers=alice["headers"],
    )
    assert wdr.status_code == 201

    wallet_hist = client.get(f"/api/v1/wallets/{alice['wallet']['id']}/history", headers=alice["headers"]).json()
    bank_hist = client.get(f"/api/v1/bank/history?wallet_id={alice['wallet']['id']}", headers=alice["headers"]).json()
    assert len(wallet_hist) == 3  # deposit, online P2P, withdrawal
    assert len(bank_hist) == 2    # deposit, withdrawal ONLY

    # Clean reconciliation
    rec_clean = client.post("/api/v1/bank/reconcile", headers=admin["headers"]).json()
    assert rec_clean["status"] == "COMPLETED_CLEAN"
    assert rec_clean["matched_count"] == 2
    assert rec_clean["mismatch_count"] == 0
    assert rec_clean["orphan_bank_count"] == 0

    # Inject an orphan external bank entry into MockBankProvider and sync statement
    mock_bank.inject_statement_entry(
        ExternalBankStatementEntry(
            external_bank_tx_id="mbank-orphan-999",
            external_account_ref=alice["bank_account"]["external_account_ref"],
            direction="DEPOSIT",
            amount_minor=12_345,
            currency="INR",
            status="POSTED",
            occurred_at=datetime.now(timezone.utc),
            wallet_tx_reference=None,
        )
    )
    sync_res = client.post(
        f"/api/v1/bank/accounts/{alice['bank_account']['id']}/sync",
        headers=alice["headers"],
    )
    assert sync_res.status_code == 200
    assert sync_res.json()["imported_count"] == 1

    rec_exc = client.post("/api/v1/bank/reconcile", headers=admin["headers"]).json()
    assert rec_exc["status"] == "COMPLETED_WITH_EXCEPTIONS"
    assert rec_exc["orphan_bank_count"] == 1
    assert rec_exc["exceptions"][0]["outcome"] == "ORPHAN_BANK"
    assert rec_exc["exceptions"][0]["discrepancy_minor"] == 12_345

    # Also test MISMATCH_AMOUNT detection when external bank settlement amount disagrees
    from offlinecash_backend.db.models import BankTransactionModel
    from sqlalchemy import select

    with client.app.state.session_factory() as db:
        btx = db.execute(
            select(BankTransactionModel).where(BankTransactionModel.direction == "WITHDRAWAL")
        ).scalar_one()
        btx.amount_minor = 4_500  # wallet recorded 5_000 -> -500 discrepancy
        db.commit()

    rec_mis = client.post("/api/v1/bank/reconcile", headers=admin["headers"]).json()
    assert rec_mis["status"] == "COMPLETED_WITH_EXCEPTIONS"
    assert rec_mis["mismatch_count"] == 1
    outcomes = {e["outcome"]: e for e in rec_mis["exceptions"]}
    assert "MISMATCH_AMOUNT" in outcomes
    assert outcomes["MISMATCH_AMOUNT"]["discrepancy_minor"] == -500

