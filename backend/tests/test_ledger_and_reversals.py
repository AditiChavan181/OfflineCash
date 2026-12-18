"""Double-entry ledger invariants, immutable journal entries, and reversals."""

from fastapi.testclient import TestClient
from sqlalchemy import select

from conftest import TEST_ADMIN_TOKEN, register_and_fund_user
from offlinecash_backend.db.models import JournalEntryModel, LedgerLineModel
from offlinecash_backend.services.ledger_service import LedgerService


def test_double_entry_balancing_and_admin_reversal(app, client: TestClient) -> None:
    alice = register_and_fund_user(client, email="alice_led@example.com", deposit_minor=80_000, with_device=False)
    bob = register_and_fund_user(client, email="bob_led@example.com", deposit_minor=0, with_device=False)
    admin = register_and_fund_user(
        client, email="admin_led@example.com", role="ADMIN", deposit_minor=0, with_device=False
    )

    # Insufficient funds blocked
    over = client.post(
        "/api/v1/transactions/online",
        json={
            "sender_wallet_id": alice["wallet"]["id"],
            "recipient_wallet_id": bob["wallet"]["id"],
            "amount_minor": 90_000,
            "currency": "INR",
            "idempotency_key": "idemp-over-001",
        },
        headers=alice["headers"],
    )
    assert over.status_code == 409

    # Valid transfer
    tx_res = client.post(
        "/api/v1/transactions/online",
        json={
            "sender_wallet_id": alice["wallet"]["id"],
            "recipient_wallet_id": bob["wallet"]["id"],
            "amount_minor": 25_000,
            "currency": "INR",
            "idempotency_key": "idemp-led-001",
        },
        headers=alice["headers"],
    )
    assert tx_res.status_code == 201
    tx_id = tx_res.json()["tx_id"]

    # Reverse settled transfer via admin endpoint
    rev_res = client.post(
        f"/api/v1/admin/transactions/{tx_id}/reverse",
        json={"reason": "Customer dispute reversal"},
        headers={**admin["headers"], "X-Admin-Token": TEST_ADMIN_TOKEN},
    )
    assert rev_res.status_code == 200
    assert rev_res.json()["status"] == "REVERSED"

    # Balances restored
    a_bal = client.get(f"/api/v1/wallets/{alice['wallet']['id']}/balance", headers=alice["headers"]).json()
    b_bal = client.get(f"/api/v1/wallets/{bob['wallet']['id']}/balance", headers=bob["headers"]).json()
    assert a_bal["available_minor"] == 80_000
    assert b_bal["available_minor"] == 0

    # Verify every journal entry balances (DEBITS == CREDITS) and matches materialized wallet balances
    with app.state.session_factory() as db:
        entries = db.execute(select(JournalEntryModel)).scalars().all()
        assert len(entries) >= 3  # deposit, transfer, reversal
        for entry in entries:
            lines = (
                db.execute(select(LedgerLineModel).where(LedgerLineModel.journal_entry_id == entry.id))
                .scalars()
                .all()
            )
            debits = sum(l.amount_minor for l in lines if l.direction == "DEBIT")
            credits = sum(l.amount_minor for l in lines if l.direction == "CREDIT")
            assert debits == credits and debits > 0

        LedgerService.assert_wallet_ledger_consistency(db, alice["wallet"]["id"])
        LedgerService.assert_wallet_ledger_consistency(db, bob["wallet"]["id"])
