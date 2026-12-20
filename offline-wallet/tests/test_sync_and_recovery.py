"""Tests for persistence across restarts, synchronization, retries, rejection, and crash recovery."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import pytest

from offline_wallet import (
    QueueStatus,
    QueueType,
    SyncError,
    TransactionStatus,
    WalletEngine,
)
from offline_wallet.core.transaction_manager import compute_payload_hash
from offline_wallet.integrations import (
    AuthorisedAllowancePayload,
    IncomingTransportPayload,
    ReconciliationItem,
    ReconciliationStatus,
    SyncBatchResponse,
)
from tests.conftest import FakeBackendModule, FakeCommunicationModule, FakeSecurityModule


def test_12_application_restarts_with_pending_transactions(
    db_file: Path,
    security_double: FakeSecurityModule,
    backend_double: FakeBackendModule,
    comm_double: FakeCommunicationModule,
) -> None:
    """Scenario 12: Pending transactions and queue survive closing and reopening the engine."""
    eng1 = WalletEngine(
        db_path=db_file,
        security=security_double,
        backend=backend_double,
        communication=comm_double,
    )
    eng1.create_wallet("WALLET_ADITI", currency="INR")
    eng1.grant_simulated_allowance("WALLET_ADITI", Decimal("800.00"))
    out = eng1.create_outgoing_transaction("WALLET_ADITI", "WALLET_RAHUL", Decimal("300.00"))
    txn_id = out.transaction.transaction_id
    eng1.close()

    # Simulate computer/application restart with a fresh WalletEngine instance.
    eng2 = WalletEngine(
        db_path=db_file,
        security=security_double,
        backend=backend_double,
        communication=comm_double,
    )
    try:
        report = eng2.recover_wallet("WALLET_ADITI")
        assert report.consistency_ok is True
        assert report.rolled_back_unsigned_transactions == []

        state = eng2.get_wallet_state("WALLET_ADITI")
        assert state.available_offline_balance == Decimal("500.00")
        assert state.total_outgoing_pending == Decimal("300.00")

        pending = eng2.get_pending_transactions("WALLET_ADITI")
        assert len(pending) == 1
        assert pending[0].transaction_id == txn_id
        assert pending[0].status == TransactionStatus.SIGNED

        sync_status = eng2.get_sync_status("WALLET_ADITI")
        assert sync_status.pending_sync_count == 1
    finally:
        eng2.close()


def test_crash_recovery_rolls_back_unsigned_created_transaction(
    engine: WalletEngine,
) -> None:
    """Scenario A: Crash after phase-1 reservation (CREATED) before signing rolls back cleanly."""
    engine.create_wallet("WALLET_ADITI", currency="INR")
    engine.grant_simulated_allowance("WALLET_ADITI", Decimal("800.00"))

    # Simulate an abrupt crash right after reserving funds and inserting CREATED record.
    with engine.db.atomic_transaction() as conn:
        _, allocs = engine._balance_manager.reserve_outgoing_funds(
            conn, "WALLET_ADITI", Decimal("250.00")
        )
        from offline_wallet.models.transaction import TransactionDirection, TransactionRecord

        now = datetime.now(timezone.utc)
        txn = TransactionRecord(
            transaction_id="TXN-CRASHED-1",
            wallet_id="WALLET_ADITI",
            direction=TransactionDirection.OUTGOING,
            sender_wallet_id="WALLET_ADITI",
            receiver_wallet_id="WALLET_RAHUL",
            amount=Decimal("250.00"),
            currency="INR",
            status=TransactionStatus.CREATED,
            allowance_id=allocs[0].allowance_id,
            allowance_allocations=allocs,
            created_at=now,
            updated_at=now,
        )
        engine._txn_manager.create_with_initial_history(
            conn, txn, reason="Created before simulated crash"
        )

    assert engine.get_wallet_state("WALLET_ADITI").available_offline_balance == Decimal("550.00")

    report = engine.recover_wallet("WALLET_ADITI")
    assert report.rolled_back_unsigned_transactions == ["TXN-CRASHED-1"]
    assert report.consistency_ok is True

    state = engine.get_wallet_state("WALLET_ADITI")
    assert state.available_offline_balance == Decimal("800.00")
    assert state.total_outgoing_pending == Decimal("0.00")
    assert engine.get_transaction_details("TXN-CRASHED-1").transaction.status == TransactionStatus.REJECTED


def test_13_and_14_sync_fails_then_succeeds(
    engine: WalletEngine, backend_double: FakeBackendModule
) -> None:
    """Scenarios 13 & 14: Failed sync preserves records & retries; successful sync settles."""
    engine.create_wallet("WALLET_ADITI", currency="INR")
    engine.grant_simulated_allowance("WALLET_ADITI", Decimal("800.00"))
    out = engine.create_outgoing_transaction("WALLET_ADITI", "WALLET_RAHUL", Decimal("300.00"))
    txn_id = out.transaction.transaction_id

    # Scenario 13: Network failure during sync.
    backend_double.fail_next_submit = True
    with pytest.raises(SyncError):
        engine.synchronize("WALLET_ADITI")

    # Transaction must NOT be marked SETTLED on failure; queue tracks retry.
    txn_after_fail = engine.get_transaction_details(txn_id).transaction
    assert txn_after_fail.status == TransactionStatus.SYNC_PENDING
    sync_status = engine.get_sync_status("WALLET_ADITI")
    assert sync_status.failed_sync_count == 1
    assert engine.get_wallet_state("WALLET_ADITI").last_sync_at is None

    # Scenario 14: Network restored; retry synchronization succeeds.
    backend_double.fail_next_submit = False
    resp = engine.synchronize("WALLET_ADITI")
    assert resp is not None
    assert len(resp.results) == 1

    txn_after_ok = engine.get_transaction_details(txn_id).transaction
    assert txn_after_ok.status == TransactionStatus.SETTLED
    state = engine.get_wallet_state("WALLET_ADITI")
    assert state.total_outgoing_pending == Decimal("0.00")
    assert state.settled_outgoing_total == Decimal("300.00")
    assert state.available_offline_balance == Decimal("500.00")
    assert state.last_sync_at is not None
    assert engine.verify_wallet_consistency("WALLET_ADITI") == []


def test_15_backend_rejects_transaction_releases_pending_and_allowance(
    engine: WalletEngine, backend_double: FakeBackendModule
) -> None:
    """Scenario 15: Backend rejects a previously submitted transaction cleanly."""
    engine.create_wallet("WALLET_ADITI", currency="INR")
    engine.grant_simulated_allowance("WALLET_ADITI", Decimal("800.00"))
    out = engine.create_outgoing_transaction("WALLET_ADITI", "WALLET_RAHUL", Decimal("300.00"))
    txn_id = out.transaction.transaction_id

    backend_double.reject_transaction_ids.add(txn_id)
    engine.synchronize("WALLET_ADITI")

    details = engine.get_transaction_details(txn_id)
    assert details.transaction.status == TransactionStatus.REJECTED
    assert details.transaction.failure_reason is not None

    state = engine.get_wallet_state("WALLET_ADITI")
    assert state.total_outgoing_pending == Decimal("0.00")
    assert state.available_offline_balance == Decimal("800.00")
    assert state.settled_outgoing_total == Decimal("0.00")
    assert engine.get_sync_status("WALLET_ADITI").failed_sync_count == 1
    assert engine.verify_wallet_consistency("WALLET_ADITI") == []


def test_17_retried_sync_after_dropped_response_is_idempotent(
    engine: WalletEngine, backend_double: FakeBackendModule
) -> None:
    """Scenario 17 & Scenario D: Network drops after backend processes batch; retry is idempotent."""
    engine.create_wallet("WALLET_ADITI", currency="INR")
    engine.grant_simulated_allowance("WALLET_ADITI", Decimal("800.00"))
    out = engine.create_outgoing_transaction("WALLET_ADITI", "WALLET_RAHUL", Decimal("300.00"))
    txn_id = out.transaction.transaction_id

    # Backend processes the batch, but connection resets before client receives the response.
    backend_double.drop_response_after_processing = True
    with pytest.raises(SyncError):
        engine.synchronize("WALLET_ADITI")

    assert engine.get_transaction_details(txn_id).transaction.status == TransactionStatus.SYNC_PENDING

    # Retry synchronization: engine recovers the prior batch status via fetch_sync_status.
    resp = engine.synchronize("WALLET_ADITI")
    assert resp is not None
    assert engine.get_transaction_details(txn_id).transaction.status == TransactionStatus.SETTLED
    assert backend_double.submitted_transaction_ids.count(txn_id) == 1

    # Replaying the exact same SyncBatchResponse again must also be idempotent.
    engine.reconcile_sync_response(resp)
    state = engine.get_wallet_state("WALLET_ADITI")
    assert state.settled_outgoing_total == Decimal("300.00")
    assert state.total_outgoing_pending == Decimal("0.00")
    assert engine.verify_wallet_consistency("WALLET_ADITI") == []


def test_incoming_settlement_and_disputed_resolution(
    engine: WalletEngine, backend_double: FakeBackendModule
) -> None:
    """Incoming provisional -> offline_accepted -> disputed -> settled, without auto-adding allowance."""
    engine.create_wallet("WALLET_RAHUL", currency="INR")
    now = datetime.now(timezone.utc)
    expires = now + timedelta(hours=6)
    payload_hash = compute_payload_hash(
        transaction_id="TXN-IN-500",
        sender_wallet_id="WALLET_ADITI",
        receiver_wallet_id="WALLET_RAHUL",
        amount=Decimal("500.00"),
        currency="INR",
        created_at=now,
        expires_at=expires,
    )
    engine.process_incoming_transaction(
        "WALLET_RAHUL",
        IncomingTransportPayload(
            transaction_id="TXN-IN-500",
            sender_wallet_id="WALLET_ADITI",
            receiver_wallet_id="WALLET_RAHUL",
            amount=Decimal("500.00"),
            currency="INR",
            signature=f"SIG:{payload_hash}",
            signer_device_id="DEV_ADITI",
            payload_hash=payload_hash,
            created_at=now,
            signed_at=now,
            expires_at=expires,
        ),
    )
    engine.confirm_incoming_transaction("WALLET_RAHUL", "TXN-IN-500")

    # Backend flags transaction as DISPUTED on initial sync.
    backend_double.dispute_transaction_ids.add("TXN-IN-500")
    engine.synchronize("WALLET_RAHUL")
    assert engine.get_transaction_details("TXN-IN-500").transaction.status == TransactionStatus.DISPUTED
    assert engine.get_sync_status("WALLET_RAHUL").disputed_count == 1
    assert engine.verify_wallet_consistency("WALLET_RAHUL") == []

    # Backend later resolves dispute in Rahul's favor as SETTLED.
    engine.reconcile_sync_response(
        SyncBatchResponse(
            batch_id="BATCH-RESOLVE",
            wallet_id="WALLET_RAHUL",
            results=[
                ReconciliationItem(
                    transaction_id="TXN-IN-500",
                    status=ReconciliationStatus.SETTLED,
                    backend_reference="DISPUTE-RESOLVED-OK",
                )
            ],
        )
    )
    state = engine.get_wallet_state("WALLET_RAHUL")
    assert state.total_incoming_provisional == Decimal("0.00")
    assert state.settled_incoming_total == Decimal("500.00")
    # Settled incoming funds still do NOT grant offline spending allowance automatically.
    assert state.available_offline_balance == Decimal("0.00")
    assert engine.verify_wallet_consistency("WALLET_RAHUL") == []

    # Only when backend pushes an authorised allowance does Rahul get offline spending balance.
    backend_double.pending_allowances["WALLET_RAHUL"] = [
        AuthorisedAllowancePayload(
            allowance_id="ALW-RAHUL-1",
            wallet_id="WALLET_RAHUL",
            currency="INR",
            authorised_amount=Decimal("400.00"),
            security_proof="VALID_PROOF",
        )
    ]
    engine.sync_allowances_from_backend("WALLET_RAHUL")
    assert engine.get_available_allowance("WALLET_RAHUL") == Decimal("400.00")
    assert engine.verify_wallet_consistency("WALLET_RAHUL") == []


def test_intermediate_validation_and_interrupted_sync_queue_recovery(
    engine: WalletEngine,
) -> None:
    """VALIDATED/SETTLEMENT_PENDING keep pending totals; interrupted IN_PROGRESS queue items reset."""
    engine.create_wallet("WALLET_ADITI", currency="INR")
    engine.grant_simulated_allowance("WALLET_ADITI", Decimal("600.00"))
    out = engine.create_outgoing_transaction("WALLET_ADITI", "WALLET_RAHUL", Decimal("200.00"))
    txn_id = out.transaction.transaction_id

    # Simulate interrupted prepare_sync_batch leaving queue item IN_PROGRESS.
    engine.prepare_sync_batch("WALLET_ADITI", batch_id="BATCH-INTERRUPTED")
    report = engine.recover_wallet("WALLET_ADITI")
    assert txn_id in report.reset_interrupted_sync_items
    assert report.consistency_ok is True

    # Backend first responds VALIDATED -> not SETTLED yet.
    engine.reconcile_sync_response(
        SyncBatchResponse(
            batch_id="BATCH-1",
            wallet_id="WALLET_ADITI",
            results=[
                ReconciliationItem(
                    transaction_id=txn_id,
                    status=ReconciliationStatus.VALIDATED,
                    backend_reference="BE-VAL-1",
                )
            ],
        )
    )
    assert engine.get_transaction_details(txn_id).transaction.status == TransactionStatus.VALIDATED
    assert engine.get_wallet_state("WALLET_ADITI").total_outgoing_pending == Decimal("200.00")
    assert engine.get_wallet_state("WALLET_ADITI").settled_outgoing_total == Decimal("0.00")
    assert engine.get_sync_status("WALLET_ADITI").awaiting_validation_count == 1

    # Backend moves to SETTLEMENT_PENDING, then SETTLED.
    engine.reconcile_sync_response(
        SyncBatchResponse(
            batch_id="BATCH-2",
            wallet_id="WALLET_ADITI",
            results=[
                ReconciliationItem(
                    transaction_id=txn_id,
                    status=ReconciliationStatus.SETTLED,
                    backend_reference="BE-SET-1",
                )
            ],
        )
    )
    assert engine.get_transaction_details(txn_id).transaction.status == TransactionStatus.SETTLED
    assert engine.get_wallet_state("WALLET_ADITI").total_outgoing_pending == Decimal("0.00")
    assert engine.get_wallet_state("WALLET_ADITI").settled_outgoing_total == Decimal("200.00")
    assert engine.get_sync_status("WALLET_ADITI").awaiting_validation_count == 0
    assert engine.verify_wallet_consistency("WALLET_ADITI") == []

