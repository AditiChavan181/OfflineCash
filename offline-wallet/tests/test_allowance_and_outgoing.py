"""Tests for offline allowances, outgoing transactions, rollback, DB atomicity, and concurrency."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import sqlite3
import pytest

from offline_wallet import (
    AllowanceExpiredError,
    AllowanceStatus,
    AllowanceVerificationError,
    InsufficientAllowanceError,
    SigningError,
    TransactionStatus,
    TransportChannel,
    ValidationError,
    WalletEngine,
)
from offline_wallet.integrations import AuthorisedAllowancePayload
from tests.conftest import FakeCommunicationModule, FakeSecurityModule


def test_1_wallet_receives_authorised_offline_allowance(engine: WalletEngine) -> None:
    """Scenario 1: Wallet receives an authorised offline allowance."""
    engine.create_wallet("WALLET_ADITI", currency="INR", owner_id="aditi", device_id="DEV_ADITI")
    payload = AuthorisedAllowancePayload(
        allowance_id="ALW-001",
        wallet_id="WALLET_ADITI",
        currency="INR",
        authorised_amount=Decimal("800.00"),
        security_proof="VALID_BANK_PROOF",
        issuer_reference="BANK_AUTH_1000",
    )
    allowance = engine.grant_offline_allowance(payload)

    assert allowance.status == AllowanceStatus.ACTIVE
    assert allowance.authorised_amount == Decimal("800.00")
    assert allowance.remaining_amount == Decimal("800.00")

    state = engine.get_wallet_state("WALLET_ADITI")
    assert state.authorised_offline_allowance == Decimal("800.00")
    assert state.available_offline_balance == Decimal("800.00")
    assert state.total_offline_spending == Decimal("0.00")
    assert engine.get_available_allowance("WALLET_ADITI") == Decimal("800.00")
    assert engine.verify_wallet_consistency("WALLET_ADITI") == []

    # Idempotent re-application of the same allowance_id does not double-credit.
    engine.grant_offline_allowance(payload)
    assert engine.get_wallet_state("WALLET_ADITI").available_offline_balance == Decimal("800.00")


def test_allowance_verification_and_expiry_checks(
    engine: WalletEngine, security_double: FakeSecurityModule
) -> None:
    engine.create_wallet("WALLET_ADITI", currency="INR")

    with pytest.raises(AllowanceVerificationError):
        engine.grant_offline_allowance(
            AuthorisedAllowancePayload(
                allowance_id="ALW-BAD",
                wallet_id="WALLET_ADITI",
                currency="INR",
                authorised_amount=Decimal("500.00"),
                security_proof="INVALID_PROOF",
            )
        )

    past = datetime.now(timezone.utc) - timedelta(minutes=5)
    with pytest.raises(AllowanceExpiredError):
        engine.grant_simulated_allowance(
            "WALLET_ADITI", Decimal("100.00"), expires_at=past
        )
    assert engine.get_available_allowance("WALLET_ADITI") == Decimal("0.00")


def test_2_and_3_send_within_then_exceed_allowance(engine: WalletEngine) -> None:
    """Scenarios 2 & 3: Aditi sends 300 from 800 allowance (500 left), then 600 is rejected."""
    engine.create_wallet("WALLET_ADITI", currency="INR", device_id="DEV_ADITI")
    engine.grant_simulated_allowance("WALLET_ADITI", Decimal("800.00"))

    res = engine.create_outgoing_transaction(
        sender_wallet_id="WALLET_ADITI",
        receiver_wallet_id="WALLET_RAHUL",
        amount=Decimal("300.00"),
        currency="INR",
        description="Lunch split",
        transport_channel=TransportChannel.QR,
    )
    assert res.ready_for_delivery is True
    assert res.transaction.status == TransactionStatus.SIGNED
    assert res.transaction.signature is not None

    state = engine.get_wallet_state("WALLET_ADITI")
    assert state.authorised_offline_allowance == Decimal("800.00")
    assert state.available_offline_balance == Decimal("500.00")
    assert state.total_offline_spending == Decimal("300.00")
    assert state.total_outgoing_pending == Decimal("300.00")

    # Attempt to send 600 when only 500 remains.
    with pytest.raises(InsufficientAllowanceError):
        engine.create_outgoing_transaction(
            sender_wallet_id="WALLET_ADITI",
            receiver_wallet_id="WALLET_RAHUL",
            amount=Decimal("600.00"),
            currency="INR",
        )

    # Wallet balances must remain untouched at 500.00.
    state_after = engine.get_wallet_state("WALLET_ADITI")
    assert state_after.available_offline_balance == Decimal("500.00")
    assert state_after.total_outgoing_pending == Decimal("300.00")
    assert engine.verify_wallet_consistency("WALLET_ADITI") == []


def test_4_and_5_negative_and_zero_amounts_rejected(engine: WalletEngine) -> None:
    """Scenarios 4 & 5: Negative and zero outgoing amounts are rejected."""
    engine.create_wallet("WALLET_ADITI", currency="INR")
    engine.grant_simulated_allowance("WALLET_ADITI", Decimal("800.00"))

    with pytest.raises(ValidationError):
        engine.create_outgoing_transaction(
            "WALLET_ADITI", "WALLET_RAHUL", Decimal("-50.00"), currency="INR"
        )

    with pytest.raises(ValidationError):
        engine.create_outgoing_transaction(
            "WALLET_ADITI", "WALLET_RAHUL", Decimal("0.00"), currency="INR"
        )

    with pytest.raises(ValidationError):
        engine.create_outgoing_transaction(
            "WALLET_ADITI", "WALLET_ADITI", Decimal("10.00"), currency="INR"
        )

    assert engine.get_available_allowance("WALLET_ADITI") == Decimal("800.00")
    assert engine.get_transaction_history("WALLET_ADITI") == []


def test_10_signing_failure_rolls_back_allowance_atomically(
    engine: WalletEngine, security_double: FakeSecurityModule
) -> None:
    """Scenario 10: Signing failure rolls back reserved allowance without losing audit record."""
    engine.create_wallet("WALLET_ADITI", currency="INR")
    engine.grant_simulated_allowance("WALLET_ADITI", Decimal("800.00"))

    security_double.fail_signing = True
    with pytest.raises(SigningError):
        engine.create_outgoing_transaction(
            "WALLET_ADITI", "WALLET_RAHUL", Decimal("300.00"), currency="INR"
        )

    # Available allowance and pending balances must be fully restored.
    state = engine.get_wallet_state("WALLET_ADITI")
    assert state.available_offline_balance == Decimal("800.00")
    assert state.total_offline_spending == Decimal("0.00")
    assert state.total_outgoing_pending == Decimal("0.00")
    assert engine.verify_wallet_consistency("WALLET_ADITI") == []

    # Financial record is preserved as REJECTED with history (CREATED -> REJECTED).
    history_txns = engine.get_transaction_history("WALLET_ADITI")
    assert len(history_txns) == 1
    assert history_txns[0].status == TransactionStatus.REJECTED
    details = engine.get_transaction_details(history_txns[0].transaction_id)
    assert [h.to_status for h in details.status_history] == [
        TransactionStatus.CREATED,
        TransactionStatus.REJECTED,
    ]


def test_11_database_transaction_interrupted_rolls_back_cleanly(
    engine: WalletEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Scenario 11: Mid-transaction DB failure rolls back SQLite state completely."""
    engine.create_wallet("WALLET_ADITI", currency="INR")
    engine.grant_simulated_allowance("WALLET_ADITI", Decimal("800.00"))

    original_create = engine._txn_manager.create_with_initial_history

    def fail_mid_tx(*args, **kwargs):
        raise sqlite3.OperationalError("Simulated disk I/O interruption")

    monkeypatch.setattr(engine._txn_manager, "create_with_initial_history", fail_mid_tx)

    with pytest.raises(sqlite3.OperationalError):
        engine.create_outgoing_transaction(
            "WALLET_ADITI", "WALLET_RAHUL", Decimal("250.00"), currency="INR"
        )

    monkeypatch.setattr(engine._txn_manager, "create_with_initial_history", original_create)

    # Reservation inside the same SQLite BEGIN IMMEDIATE transaction must be rolled back.
    state = engine.get_wallet_state("WALLET_ADITI")
    assert state.available_offline_balance == Decimal("800.00")
    assert state.total_outgoing_pending == Decimal("0.00")
    assert engine.get_transaction_history("WALLET_ADITI") == []
    assert engine.verify_wallet_consistency("WALLET_ADITI") == []


def test_16_concurrent_outgoing_transactions_prevent_overspending(engine: WalletEngine) -> None:
    """Scenario 16: Two concurrent outgoing transactions competing for same allowance."""
    engine.create_wallet("WALLET_ADITI", currency="INR")
    engine.grant_simulated_allowance("WALLET_ADITI", Decimal("800.00"))

    def attempt_send(idx: int) -> str:
        res = engine.create_outgoing_transaction(
            "WALLET_ADITI",
            f"WALLET_PEER_{idx}",
            Decimal("500.00"),
            currency="INR",
        )
        return res.transaction.transaction_id

    outcomes: list[str] = []
    errors: list[Exception] = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(attempt_send, i) for i in range(2)]
        for fut in futures:
            try:
                outcomes.append(fut.result())
            except Exception as exc:
                errors.append(exc)

    assert len(outcomes) == 1
    assert len(errors) == 1
    assert isinstance(errors[0], InsufficientAllowanceError)

    state = engine.get_wallet_state("WALLET_ADITI")
    assert state.available_offline_balance == Decimal("300.00")
    assert state.total_offline_spending == Decimal("500.00")
    assert state.total_outgoing_pending == Decimal("500.00")
    assert engine.verify_wallet_consistency("WALLET_ADITI") == []


def test_delivery_flow_and_failed_delivery_retains_queue(
    engine: WalletEngine, comm_double: FakeCommunicationModule
) -> None:
    engine.create_wallet("WALLET_ADITI", currency="INR")
    engine.grant_simulated_allowance("WALLET_ADITI", Decimal("500.00"))

    res = engine.create_outgoing_transaction(
        "WALLET_ADITI",
        "WALLET_RAHUL",
        Decimal("200.00"),
        transport_channel=TransportChannel.BLUETOOTH,
        idempotency_key="IDEM-KEY-1",
    )
    # Duplicate outgoing call with same idempotency_key does not double-debit.
    dup = engine.create_outgoing_transaction(
        "WALLET_ADITI",
        "WALLET_RAHUL",
        Decimal("200.00"),
        idempotency_key="IDEM-KEY-1",
    )
    assert dup.is_duplicate is True
    assert dup.transaction.transaction_id == res.transaction.transaction_id
    assert engine.get_available_allowance("WALLET_ADITI") == Decimal("300.00")

    comm_double.fail_delivery = True
    after_fail = engine.deliver_outgoing_transaction(res.transaction.transaction_id)
    assert after_fail.status == TransactionStatus.SIGNED
    assert engine.get_sync_status("WALLET_ADITI").pending_delivery_count == 1

    comm_double.fail_delivery = False
    after_ok = engine.deliver_outgoing_transaction(res.transaction.transaction_id)
    assert after_ok.status == TransactionStatus.DELIVERED
    assert engine.get_sync_status("WALLET_ADITI").pending_delivery_count == 0


def test_multi_allowance_split_allocation_and_expiry(
    engine: WalletEngine, security_double: FakeSecurityModule
) -> None:
    """Outgoing transactions split across multiple allowances and restore cleanly on failure."""
    engine.create_wallet("WALLET_ADITI", currency="INR")
    now = datetime.now(timezone.utc)
    engine.grant_simulated_allowance(
        "WALLET_ADITI",
        Decimal("200.00"),
        allowance_id="ALW-EARLY",
        expires_at=now + timedelta(hours=1),
        now=now,
    )
    engine.grant_simulated_allowance(
        "WALLET_ADITI",
        Decimal("300.00"),
        allowance_id="ALW-LATE",
        expires_at=now + timedelta(hours=5),
        now=now,
    )

    # Fail signing on a 350.00 split payment -> both allowances must roll back cleanly.
    security_double.fail_signing = True
    with pytest.raises(SigningError):
        engine.create_outgoing_transaction(
            "WALLET_ADITI", "WALLET_RAHUL", Decimal("350.00"), now=now
        )
    security_double.fail_signing = False

    allowances = {a.allowance_id: a for a in engine.list_allowances("WALLET_ADITI")}
    assert allowances["ALW-EARLY"].remaining_amount == Decimal("200.00")
    assert allowances["ALW-EARLY"].status == AllowanceStatus.ACTIVE
    assert allowances["ALW-LATE"].remaining_amount == Decimal("300.00")
    assert allowances["ALW-LATE"].status == AllowanceStatus.ACTIVE

    # Advance past ALW-EARLY expiry: only ALW-LATE (300.00) remains spendable.
    after_early_expiry = now + timedelta(hours=2)
    assert engine.get_available_allowance("WALLET_ADITI", now=after_early_expiry) == Decimal("300.00")
    with pytest.raises(InsufficientAllowanceError):
        engine.create_outgoing_transaction(
            "WALLET_ADITI",
            "WALLET_RAHUL",
            Decimal("350.00"),
            now=after_early_expiry,
        )
    assert engine.verify_wallet_consistency("WALLET_ADITI") == []

