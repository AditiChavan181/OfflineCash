"""PostgreSQL-compatible tests for bank deposit FK integrity, atomicity, rollback, and idempotency."""

import uuid

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from conftest import register_and_fund_user
from offlinecash_backend.db.models import (
    BankTransactionModel,
    JournalEntryModel,
    LedgerLineModel,
    WalletModel,
    WalletTransactionModel,
)
from offlinecash_backend.services import bank_service as bank_service_module
from offlinecash_backend.services.ledger_service import LedgerService


def test_bank_deposit_creates_wallet_tx_before_journal_entry_and_enforces_fk(
    app, client: TestClient
) -> None:
    alice = register_and_fund_user(
        client, email="alice_fk@example.com", deposit_minor=0, with_device=False
    )
    wallet_id = alice["wallet"]["id"]

    link_res = client.post(
        "/api/v1/bank/accounts/link",
        json={
            "wallet_id": wallet_id,
            "external_account_ref": f"ext-fk-{wallet_id}",
            "account_number_last4": "1111",
            "bank_name": "Integrity Bank",
            "routing_code": "INTG0001",
        },
        headers=alice["headers"],
    )
    assert link_res.status_code == 201, link_res.text
    bank_acct = link_res.json()

    idemp_key = f"dep-fk-{uuid.uuid4().hex}"
    dep_res = client.post(
        "/api/v1/bank/deposit",
        json={
            "linked_bank_account_id": bank_acct["id"],
            "amount_minor": 50_000,
            "currency": "INR",
            "idempotency_key": idemp_key,
        },
        headers=alice["headers"],
    )
    assert dep_res.status_code == 201, dep_res.text
    body = dep_res.json()
    tx_id = body["tx_id"]
    assert tx_id.startswith("bdep-")
    assert body["tx_type"] == "TOPUP_BANK"
    assert body["status"] == "SETTLED"
    assert body["amount_minor"] == 50_000

    with app.state.session_factory() as db:
        wtx = db.get(WalletTransactionModel, tx_id)
        assert wtx is not None
        assert wtx.idempotency_key == idemp_key
        assert wtx.recipient_wallet_id == wallet_id
        assert wtx.amount_minor == 50_000

        je = db.execute(
            select(JournalEntryModel).where(JournalEntryModel.tx_id == tx_id)
        ).scalar_one()
        assert je.entry_type == "BANK_DEPOSIT"
        assert je.idempotency_key == f"bank_dep:{idemp_key}"

        lines = (
            db.execute(select(LedgerLineModel).where(LedgerLineModel.journal_entry_id == je.id))
            .scalars()
            .all()
        )
        assert len(lines) == 2
        assert sum(l.amount_minor for l in lines if l.direction == "DEBIT") == 50_000
        assert sum(l.amount_minor for l in lines if l.direction == "CREDIT") == 50_000

        btx = db.execute(
            select(BankTransactionModel).where(BankTransactionModel.wallet_tx_id == tx_id)
        ).scalar_one()
        assert btx.direction == "DEPOSIT"
        assert btx.amount_minor == 50_000

        wallet = db.get(WalletModel, wallet_id)
        assert wallet is not None
        assert wallet.available_minor == 50_000
        LedgerService.assert_wallet_ledger_consistency(db, wallet_id)

        # Confirm the FK constraint on journal_entries.tx_id -> wallet_transactions.tx_id is active.
        bad_entry = JournalEntryModel(
            id=f"je-bad-{uuid.uuid4().hex[:12]}",
            idempotency_key=f"bad-fk-{uuid.uuid4().hex}",
            tx_id="bdep-92b94716e72be7ce",
            entry_type="BANK_DEPOSIT",
            description="Must fail FK violation",
        )
        db.add(bad_entry)
        with pytest.raises(IntegrityError) as exc_info:
            db.flush()
        if db.get_bind().dialect.name == "postgresql":
            assert "journal_entries_tx_id_fkey" in str(exc_info.value)
        db.rollback()


def test_bank_deposit_duplicate_idempotency_key_does_not_double_credit(
    app, client: TestClient
) -> None:
    alice = register_and_fund_user(
        client, email="alice_idemp@example.com", deposit_minor=0, with_device=False
    )
    wallet_id = alice["wallet"]["id"]

    link_res = client.post(
        "/api/v1/bank/accounts/link",
        json={
            "wallet_id": wallet_id,
            "external_account_ref": f"ext-idemp-{wallet_id}",
            "account_number_last4": "2222",
            "bank_name": "Idemp Bank",
            "routing_code": "IDMP0001",
        },
        headers=alice["headers"],
    )
    assert link_res.status_code == 201
    bank_acct = link_res.json()

    idemp_key = f"dep-idemp-{uuid.uuid4().hex}"
    payload = {
        "linked_bank_account_id": bank_acct["id"],
        "amount_minor": 25_000,
        "currency": "INR",
        "idempotency_key": idemp_key,
    }

    r1 = client.post("/api/v1/bank/deposit", json=payload, headers=alice["headers"])
    r2 = client.post("/api/v1/bank/deposit", json=payload, headers=alice["headers"])
    assert r1.status_code == 201, r1.text
    assert r2.status_code == 201, r2.text
    assert r1.json()["tx_id"] == r2.json()["tx_id"]

    tx_id = r1.json()["tx_id"]

    # Reusing the same key with different amount must raise 409 conflict without crediting
    conflict = client.post(
        "/api/v1/bank/deposit",
        json={**payload, "amount_minor": 30_000},
        headers=alice["headers"],
    )
    assert conflict.status_code == 409

    with app.state.session_factory() as db:
        wtxs = (
            db.execute(select(WalletTransactionModel).where(WalletTransactionModel.tx_id == tx_id))
            .scalars()
            .all()
        )
        jes = (
            db.execute(select(JournalEntryModel).where(JournalEntryModel.tx_id == tx_id))
            .scalars()
            .all()
        )
        btxs = (
            db.execute(
                select(BankTransactionModel).where(BankTransactionModel.wallet_tx_id == tx_id)
            )
            .scalars()
            .all()
        )
        assert len(wtxs) == 1
        assert len(jes) == 1
        assert len(btxs) == 1

        wallet = db.get(WalletModel, wallet_id)
        assert wallet is not None
        assert wallet.available_minor == 25_000
        LedgerService.assert_wallet_ledger_consistency(db, wallet_id)


def test_bank_deposit_rollback_on_failure_and_safe_retry_with_same_idempotency_key(
    app, client: TestClient, monkeypatch
) -> None:
    alice = register_and_fund_user(
        client, email="alice_rb@example.com", deposit_minor=0, with_device=False
    )
    wallet_id = alice["wallet"]["id"]

    # 1. External provider failure leaves DB untouched
    fail_link = client.post(
        "/api/v1/bank/accounts/link",
        json={
            "wallet_id": wallet_id,
            "external_account_ref": f"FAIL_DEPOSIT_{wallet_id}",
            "account_number_last4": "3333",
            "bank_name": "Fail Provider Bank",
            "routing_code": "FAIL0001",
        },
        headers=alice["headers"],
    )
    assert fail_link.status_code == 201
    provider_fail_res = client.post(
        "/api/v1/bank/deposit",
        json={
            "linked_bank_account_id": fail_link.json()["id"],
            "amount_minor": 15_000,
            "currency": "INR",
            "idempotency_key": f"dep-prov-fail-{uuid.uuid4().hex}",
        },
        headers=alice["headers"],
    )
    assert provider_fail_res.status_code == 502

    # 2. Failure mid-transaction AFTER flushing wallet_tx & journal_entry rolls back everything cleanly
    ok_link = client.post(
        "/api/v1/bank/accounts/link",
        json={
            "wallet_id": wallet_id,
            "external_account_ref": f"ext-rb-{wallet_id}",
            "account_number_last4": "4444",
            "bank_name": "Rollback Bank",
            "routing_code": "RLBK0001",
        },
        headers=alice["headers"],
    )
    assert ok_link.status_code == 201
    acct_id = ok_link.json()["id"]

    original_audit = bank_service_module.record_backend_audit

    def _boom(*args, **kwargs):
        raise RuntimeError("Simulated DB/audit error before commit")

    monkeypatch.setattr(bank_service_module, "record_backend_audit", _boom)

    retry_idemp_key = f"dep-retry-after-fail-{uuid.uuid4().hex}"
    with TestClient(app, raise_server_exceptions=False) as no_raise_client:
        mid_fail_res = no_raise_client.post(
            "/api/v1/bank/deposit",
            json={
                "linked_bank_account_id": acct_id,
                "amount_minor": 20_000,
                "currency": "INR",
                "idempotency_key": retry_idemp_key,
            },
            headers=alice["headers"],
        )
        assert mid_fail_res.status_code == 500

    # Verify zero partial records were committed on rollback
    with app.state.session_factory() as db:
        assert (
            db.execute(
                select(WalletTransactionModel).where(
                    WalletTransactionModel.recipient_wallet_id == wallet_id
                )
            )
            .scalars()
            .all()
            == []
        )
        assert db.execute(select(JournalEntryModel)).scalars().all() == []
        assert db.execute(select(LedgerLineModel)).scalars().all() == []
        assert db.execute(select(BankTransactionModel)).scalars().all() == []
        wallet = db.get(WalletModel, wallet_id)
        assert wallet is not None
        assert wallet.available_minor == 0
        LedgerService.assert_wallet_ledger_consistency(db, wallet_id)

    # Restore audit function and retry with the EXACT SAME idempotency_key -> succeeds cleanly once
    monkeypatch.setattr(bank_service_module, "record_backend_audit", original_audit)
    retry_ok = client.post(
        "/api/v1/bank/deposit",
        json={
            "linked_bank_account_id": acct_id,
            "amount_minor": 20_000,
            "currency": "INR",
            "idempotency_key": retry_idemp_key,
        },
        headers=alice["headers"],
    )
    assert retry_ok.status_code == 201, retry_ok.text
    assert retry_ok.json()["status"] == "SETTLED"

    with app.state.session_factory() as db:
        wallet = db.get(WalletModel, wallet_id)
        assert wallet is not None
        assert wallet.available_minor == 20_000
        LedgerService.assert_wallet_ledger_consistency(db, wallet_id)


def test_bank_withdrawal_failure_rolls_back_wallet_tx_and_ledger(
    app, client: TestClient
) -> None:
    alice = register_and_fund_user(
        client, email="alice_wdr_rb@example.com", deposit_minor=30_000, with_device=False
    )
    wallet_id = alice["wallet"]["id"]

    fail_wdr_link = client.post(
        "/api/v1/bank/accounts/link",
        json={
            "wallet_id": wallet_id,
            "external_account_ref": f"FAIL_PAYOUT_{wallet_id}",
            "account_number_last4": "5555",
            "bank_name": "Payout Fail Bank",
            "routing_code": "POUT0001",
        },
        headers=alice["headers"],
    )
    assert fail_wdr_link.status_code == 201

    wdr_res = client.post(
        "/api/v1/bank/withdraw",
        json={
            "linked_bank_account_id": fail_wdr_link.json()["id"],
            "amount_minor": 10_000,
            "currency": "INR",
            "idempotency_key": f"wdr-fail-{uuid.uuid4().hex}",
        },
        headers=alice["headers"],
    )
    assert wdr_res.status_code == 502

    with app.state.session_factory() as db:
        wallet = db.get(WalletModel, wallet_id)
        assert wallet is not None
        assert wallet.available_minor == 30_000
        wdr_rows = (
            db.execute(
                select(WalletTransactionModel).where(
                    WalletTransactionModel.tx_type == "WITHDRAW_BANK",
                    WalletTransactionModel.sender_wallet_id == wallet_id,
                )
            )
            .scalars()
            .all()
        )
        assert wdr_rows == []
        LedgerService.assert_wallet_ledger_consistency(db, wallet_id)


def test_concurrent_duplicate_bank_deposits_credit_once(app, client: TestClient) -> None:
    from concurrent.futures import ThreadPoolExecutor

    from offlinecash_backend.db.models import UserModel
    from offlinecash_backend.schemas.banking import BankDepositRequest
    from offlinecash_backend.services.bank_service import BankService

    alice = register_and_fund_user(
        client, email="alice_conc_dep@example.com", deposit_minor=0, with_device=False
    )
    wallet_id = alice["wallet"]["id"]

    link_res = client.post(
        "/api/v1/bank/accounts/link",
        json={
            "wallet_id": wallet_id,
            "external_account_ref": f"ext-conc-dep-{wallet_id}",
            "account_number_last4": "6666",
            "bank_name": "Concurrency Bank",
            "routing_code": "CONC0001",
        },
        headers=alice["headers"],
    )
    assert link_res.status_code == 201
    acct_id = link_res.json()["id"]
    shared_key = f"dep-conc-{uuid.uuid4().hex}"

    def _deposit_worker(_i: int) -> str:
        with app.state.session_factory() as db:
            user = db.get(UserModel, alice["user"]["id"])
            assert user is not None
            res = BankService(app.state.bank_provider).deposit_from_bank(
                db,
                user,
                BankDepositRequest(
                    linked_bank_account_id=acct_id,
                    amount_minor=40_000,
                    currency="INR",
                    idempotency_key=shared_key,
                ),
            )
            return res.tx_id

    with ThreadPoolExecutor(max_workers=4) as pool:
        tx_ids = list(pool.map(_deposit_worker, range(4)))

    assert len(set(tx_ids)) == 1
    with app.state.session_factory() as db:
        wallet = db.get(WalletModel, wallet_id)
        assert wallet is not None
        assert wallet.available_minor == 40_000
        LedgerService.assert_wallet_ledger_consistency(db, wallet_id)
