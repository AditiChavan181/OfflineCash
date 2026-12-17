"""Comprehensive validation suite covering Phases 2 through 7."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import sqlite3
import pytest

from offline_wallet import (
    AllowanceVerificationError,
    ConflictError,
    InsufficientAllowanceError,
    InvalidStatusTransitionError,
    SyncError,
    TransactionDirection,
    TransactionStatus,
    TransportChannel,
    ValidationError,
    WalletEngine,
    WalletInactiveError,
    WalletStatus,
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


# ---------------------------------------------------------------------------
# PHASE 2: WALLET FUNCTIONAL TESTING (missing coverage)
# ---------------------------------------------------------------------------


def test_phase2_wallet_persistence_currency_mismatch_and_invalid_recipient(
    db_file: Path,
    security_double: FakeSecurityModule,
    backend_double: FakeBackendModule,
    comm_double: FakeCommunicationModule,
) -> None:
    """Verify wallet persistence across reopen, blank recipient rejection, and currency mismatches."""
    eng1 = WalletEngine(
        db_path=db_file,
        security=security_double,
        backend=backend_double,
        communication=comm_double,
    )
    created = eng1.create_wallet(
        "WALLET_PERSIST", currency="INR", owner_id="aditi", device_id="DEV_ADITI"
    )
    assert created.currency == "INR"
    assert created.status == WalletStatus.ACTIVE

    # Currency mismatch on allowance grant must fail cleanly.
    with pytest.raises(ValidationError):
        eng1.grant_simulated_allowance("WALLET_PERSIST", Decimal("200.00"), currency="USD")

    eng1.grant_simulated_allowance("WALLET_PERSIST", Decimal("500.00"), currency="INR")

    # Blank / whitespace-only recipient ID must be rejected.
    with pytest.raises(ValidationError):
        eng1.create_outgoing_transaction("WALLET_PERSIST", "   ", Decimal("50.00"), currency="INR")

    # Currency mismatch on outgoing transaction must be rejected.
    with pytest.raises(ValidationError):
        eng1.create_outgoing_transaction(
            "WALLET_PERSIST", "WALLET_RAHUL", Decimal("50.00"), currency="USD"
        )

    assert eng1.verify_wallet_consistency("WALLET_PERSIST") == []
    eng1.close()

    # Reopen DB and confirm wallet metadata and allowance persisted accurately.
    eng2 = WalletEngine(
        db_path=db_file,
        security=security_double,
        backend=backend_double,
        communication=comm_double,
    )
    try:
        reloaded = eng2.get_wallet_state("WALLET_PERSIST")
        assert reloaded.wallet_id == "WALLET_PERSIST"
        assert reloaded.owner_id == "aditi"
        assert reloaded.device_id == "DEV_ADITI"
        assert reloaded.currency == "INR"
        assert reloaded.available_offline_balance == Decimal("500.00")
        assert eng2.verify_wallet_consistency("WALLET_PERSIST") == []
    finally:
        eng2.close()


def test_phase2_inactive_wallet_rejects_transactions(engine: WalletEngine) -> None:
    """Suspended or locked wallets must reject allowances and outgoing/incoming transactions."""
    wallet = engine.create_wallet("WALLET_LOCKED", currency="INR")
    with engine.db.atomic_transaction() as conn:
        engine._wallet_repo.update(conn, wallet.model_copy(update={"status": WalletStatus.LOCKED}))

    with pytest.raises(WalletInactiveError):
        engine.grant_simulated_allowance("WALLET_LOCKED", Decimal("100.00"))

    with pytest.raises(WalletInactiveError):
        engine.create_outgoing_transaction("WALLET_LOCKED", "WALLET_RAHUL", Decimal("10.00"))


# ---------------------------------------------------------------------------
# PHASE 3: COMPLETE TWO-WALLET TRANSACTION SIMULATION
# ---------------------------------------------------------------------------


def test_phase3_complete_two_wallet_offline_transfer_simulation(
    tmp_path: Path,
    security_double: FakeSecurityModule,
    backend_double: FakeBackendModule,
    comm_double: FakeCommunicationModule,
) -> None:
    """Aditi (WALLET001, ₹1000) sends ₹300 to Rahul (WALLET002, ₹500); neither marks SETTLED."""
    aditi_engine = WalletEngine(
        db_path=tmp_path / "aditi.db",
        security=security_double,
        backend=backend_double,
        communication=comm_double,
    )
    rahul_engine = WalletEngine(
        db_path=tmp_path / "rahul.db",
        security=security_double,
        backend=backend_double,
        communication=comm_double,
    )
    try:
        aditi_engine.create_wallet("WALLET001", currency="INR", owner_id="Aditi", device_id="DEV_ADITI")
        aditi_engine.grant_simulated_allowance("WALLET001", Decimal("1000.00"))

        rahul_engine.create_wallet("WALLET002", currency="INR", owner_id="Rahul", device_id="DEV_RAHUL")
        rahul_engine.grant_simulated_allowance("WALLET002", Decimal("500.00"))

        # 1. Aditi initiates ₹300 transfer to Rahul and prepares transport envelope.
        outgoing_res = aditi_engine.create_outgoing_transaction(
            sender_wallet_id="WALLET001",
            receiver_wallet_id="WALLET002",
            amount=Decimal("300.00"),
            currency="INR",
            description="Offline dinner payment",
            transport_channel=TransportChannel.QR,
        )
        txn_id = outgoing_res.transaction.transaction_id
        delivered_txn = aditi_engine.deliver_outgoing_transaction(txn_id, channel=TransportChannel.QR)
        assert delivered_txn.status == TransactionStatus.DELIVERED
        envelope = aditi_engine.prepare_outgoing_envelope(txn_id, channel=TransportChannel.QR)

        # 2-4. Rahul receives, verifies via mocked security interface, and stores as PROVISIONAL.
        incoming_payload = IncomingTransportPayload(
            transaction_id=envelope.transaction_id,
            sender_wallet_id=envelope.sender_wallet_id,
            receiver_wallet_id=envelope.receiver_wallet_id,
            amount=envelope.amount,
            currency=envelope.currency,
            description=envelope.description,
            signature=envelope.signature,
            signer_device_id=envelope.signer_device_id,
            payload_hash=envelope.payload_hash,
            created_at=envelope.created_at,
            signed_at=envelope.signed_at,
            expires_at=envelope.expires_at,
            channel=envelope.channel,
            metadata=envelope.metadata,
        )
        recv_res = rahul_engine.process_incoming_transaction("WALLET002", incoming_payload)
        assert recv_res.accepted is True
        assert recv_res.status == TransactionStatus.PROVISIONAL

        rahul_provisional = rahul_engine.get_wallet_state("WALLET002")
        assert rahul_provisional.total_incoming_provisional == Decimal("300.00")
        assert rahul_provisional.available_offline_balance == Decimal("500.00")

        # 5. Rahul confirms receipt locally (OFFLINE_ACCEPTED).
        accepted_txn = rahul_engine.confirm_incoming_transaction("WALLET002", txn_id)
        assert accepted_txn.status == TransactionStatus.OFFLINE_ACCEPTED

        # 6-7. Verify balances, histories, and that NEITHER wallet marked SETTLED.
        aditi_state = aditi_engine.get_wallet_state("WALLET001")
        assert aditi_state.authorised_offline_allowance == Decimal("1000.00")
        assert aditi_state.available_offline_balance == Decimal("700.00")
        assert aditi_state.total_offline_spending == Decimal("300.00")
        assert aditi_state.total_outgoing_pending == Decimal("300.00")
        assert aditi_state.settled_outgoing_total == Decimal("0.00")

        rahul_state = rahul_engine.get_wallet_state("WALLET002")
        assert rahul_state.authorised_offline_allowance == Decimal("500.00")
        assert rahul_state.available_offline_balance == Decimal("500.00")
        assert rahul_state.total_incoming_provisional == Decimal("300.00")
        assert rahul_state.settled_incoming_total == Decimal("0.00")

        aditi_history = aditi_engine.get_transaction_history("WALLET001")
        rahul_history = rahul_engine.get_transaction_history("WALLET002")
        assert len(aditi_history) == 1
        assert aditi_history[0].direction == TransactionDirection.OUTGOING
        assert aditi_history[0].status == TransactionStatus.DELIVERED
        assert len(rahul_history) == 1
        assert rahul_history[0].direction == TransactionDirection.INCOMING
        assert rahul_history[0].status == TransactionStatus.OFFLINE_ACCEPTED

        assert aditi_engine.verify_wallet_consistency("WALLET001") == []
        assert rahul_engine.verify_wallet_consistency("WALLET002") == []
    finally:
        aditi_engine.close()
        rahul_engine.close()


# ---------------------------------------------------------------------------
# PHASE 4: DUPLICATE AND FRAUD TESTING
# ---------------------------------------------------------------------------


def test_phase4_duplicate_idempotency_conflict_and_replay_tampering(
    engine: WalletEngine,
) -> None:
    """Conflicting idempotency key and replayed transaction with modified amount/receiver fail."""
    engine.create_wallet("WALLET001", currency="INR")
    engine.create_wallet("WALLET002", currency="INR")
    engine.grant_simulated_allowance("WALLET001", Decimal("1000.00"))

    # Outgoing idempotency key reused with DIFFERENT amount raises ConflictError.
    engine.create_outgoing_transaction(
        "WALLET001", "WALLET002", Decimal("200.00"), idempotency_key="IDEM-UNIQUE-1"
    )
    with pytest.raises(ConflictError):
        engine.create_outgoing_transaction(
            "WALLET001", "WALLET002", Decimal("350.00"), idempotency_key="IDEM-UNIQUE-1"
        )
    assert engine.get_available_allowance("WALLET001") == Decimal("800.00")

    # Incoming transaction accepted once, then replayed with modified amount -> ConflictError.
    now = datetime.now(timezone.utc)
    expires = now + timedelta(hours=6)
    p_hash = compute_payload_hash(
        transaction_id="TXN-REPLAY-1",
        sender_wallet_id="WALLET001",
        receiver_wallet_id="WALLET002",
        amount=Decimal("150.00"),
        currency="INR",
        created_at=now,
        expires_at=expires,
    )
    payload = IncomingTransportPayload(
        transaction_id="TXN-REPLAY-1",
        sender_wallet_id="WALLET001",
        receiver_wallet_id="WALLET002",
        amount=Decimal("150.00"),
        currency="INR",
        signature=f"SIG:{p_hash}",
        payload_hash=p_hash,
        created_at=now,
        signed_at=now,
        expires_at=expires,
        channel=TransportChannel.NFC,
    )
    first = engine.process_incoming_transaction("WALLET002", payload)
    assert first.accepted is True

    # Modified amount without payload_hash on replay -> ConflictError, no double credit.
    tampered_replay = payload.model_copy(
        update={"amount": Decimal("950.00"), "payload_hash": None}
    )
    with pytest.raises(ConflictError):
        engine.process_incoming_transaction("WALLET002", tampered_replay)

    # Modified receiver wallet ID on incoming payload -> ValidationError.
    wrong_receiver = payload.model_copy(
        update={"transaction_id": "TXN-MOD-REC", "receiver_wallet_id": "WALLET_ATTACKER"}
    )
    with pytest.raises(ValidationError):
        engine.process_incoming_transaction("WALLET002", wrong_receiver)

    assert engine.get_wallet_state("WALLET002").total_incoming_provisional == Decimal("150.00")
    assert engine.verify_wallet_consistency("WALLET002") == []


def test_phase4_unauthorized_allowance_and_conflicting_status_transitions(
    tmp_path: Path, security_double: FakeSecurityModule
) -> None:
    """Reject simulated allowances when disabled and block invalid status transitions."""
    strict_engine = WalletEngine(
        db_path=tmp_path / "strict.db",
        security=security_double,
        allow_simulated_allowances=False,
    )
    try:
        strict_engine.create_wallet("WALLET001", currency="INR")
        with pytest.raises(AllowanceVerificationError):
            strict_engine.grant_simulated_allowance("WALLET001", Decimal("500.00"))

        security_double.fail_allowance_verification = True
        with pytest.raises(AllowanceVerificationError):
            strict_engine.grant_offline_allowance(
                AuthorisedAllowancePayload(
                    allowance_id="ALW-UNAUTH",
                    wallet_id="WALLET001",
                    currency="INR",
                    authorised_amount=Decimal("500.00"),
                    security_proof="TAMPERED",
                )
            )
        security_double.fail_allowance_verification = False
        assert strict_engine.get_available_allowance("WALLET001") == Decimal("0.00")

        # Expired incoming transaction cannot later transition to SETTLED or OFFLINE_ACCEPTED.
        strict_engine.create_wallet("WALLET002", currency="INR")
        past = datetime.now(timezone.utc) - timedelta(minutes=5)
        h = compute_payload_hash(
            transaction_id="TXN-EXP-STAT",
            sender_wallet_id="WALLET001",
            receiver_wallet_id="WALLET002",
            amount=Decimal("100.00"),
            currency="INR",
            created_at=past - timedelta(minutes=1),
            expires_at=past,
        )
        res = strict_engine.process_incoming_transaction(
            "WALLET002",
            IncomingTransportPayload(
                transaction_id="TXN-EXP-STAT",
                sender_wallet_id="WALLET001",
                receiver_wallet_id="WALLET002",
                amount=Decimal("100.00"),
                currency="INR",
                signature=f"SIG:{h}",
                payload_hash=h,
                created_at=past - timedelta(minutes=1),
                expires_at=past,
            ),
        )
        assert res.status == TransactionStatus.EXPIRED
        with pytest.raises(InvalidStatusTransitionError):
            strict_engine.transition_transaction_status("TXN-EXP-STAT", TransactionStatus.SETTLED)
    finally:
        strict_engine.close()


# ---------------------------------------------------------------------------
# PHASE 5 & 6: CRASH DURING INCOMING/SYNC, TIMEOUTS, AND BATCH-ID MIXING
# ---------------------------------------------------------------------------


def test_phase5_crash_during_incoming_processing_rolls_back(
    engine: WalletEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Interrupted DB transaction while crediting incoming provisional funds leaves zero residue."""
    engine.create_wallet("WALLET002", currency="INR")

    def abort_credit(*args, **kwargs):
        raise sqlite3.OperationalError("Simulated power loss during incoming credit")

    monkeypatch.setattr(engine._balance_manager, "credit_incoming_provisional", abort_credit)

    now = datetime.now(timezone.utc)
    expires = now + timedelta(hours=4)
    h = compute_payload_hash(
        transaction_id="TXN-IN-CRASH",
        sender_wallet_id="WALLET001",
        receiver_wallet_id="WALLET002",
        amount=Decimal("225.00"),
        currency="INR",
        created_at=now,
        expires_at=expires,
    )
    with pytest.raises(sqlite3.OperationalError):
        engine.process_incoming_transaction(
            "WALLET002",
            IncomingTransportPayload(
                transaction_id="TXN-IN-CRASH",
                sender_wallet_id="WALLET001",
                receiver_wallet_id="WALLET002",
                amount=Decimal("225.00"),
                currency="INR",
                signature=f"SIG:{h}",
                payload_hash=h,
                created_at=now,
                expires_at=expires,
            ),
        )

    assert engine.get_wallet_state("WALLET002").total_incoming_provisional == Decimal("0.00")
    assert engine.get_transaction_history("WALLET002") == []
    assert engine.verify_wallet_consistency("WALLET002") == []


def test_phase6_timeout_settlement_pending_and_new_item_batch_id_safety(
    engine: WalletEngine, backend_double: FakeBackendModule, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify TimeoutError handling, SETTLEMENT_PENDING non-finality, and fresh batch ID when adding new txns."""
    engine.create_wallet("WALLET001", currency="INR")
    engine.grant_simulated_allowance("WALLET001", Decimal("1000.00"))

    t1 = engine.create_outgoing_transaction("WALLET001", "WALLET002", Decimal("200.00")).transaction

    # Simulate timeout on first sync attempt.
    def timeout_submit(batch):
        raise TimeoutError("Backend gateway timed out")

    monkeypatch.setattr(backend_double, "submit_sync_batch", timeout_submit)
    with pytest.raises(SyncError):
        engine.synchronize("WALLET001")
    monkeypatch.undo()

    # Add a second transaction while t1 is FAILED with an earlier submission_batch_id.
    t2 = engine.create_outgoing_transaction("WALLET001", "WALLET002", Decimal("150.00")).transaction
    batch = engine.prepare_sync_batch("WALLET001", ignore_backoff=True)
    assert batch is not None
    assert {item.transaction_id for item in batch.transactions} == {t1.transaction_id, t2.transaction_id}

    # Recover queue and test SETTLEMENT_PENDING does NOT mark SETTLED yet.
    engine.recover_wallet("WALLET001")
    engine.reconcile_sync_response(
        SyncBatchResponse(
            batch_id=batch.batch_id,
            wallet_id="WALLET001",
            results=[
                ReconciliationItem(
                    transaction_id=t1.transaction_id,
                    status=ReconciliationStatus.SETTLEMENT_PENDING,
                ),
                ReconciliationItem(
                    transaction_id=t2.transaction_id,
                    status=ReconciliationStatus.SETTLED,
                ),
            ],
        )
    )
    assert engine.get_transaction_details(t1.transaction_id).transaction.status == TransactionStatus.SETTLEMENT_PENDING
    assert engine.get_transaction_details(t2.transaction_id).transaction.status == TransactionStatus.SETTLED
    state = engine.get_wallet_state("WALLET001")
    assert state.total_outgoing_pending == Decimal("200.00")
    assert state.settled_outgoing_total == Decimal("150.00")
    assert engine.verify_wallet_consistency("WALLET001") == []


# ---------------------------------------------------------------------------
# PHASE 7: CONCURRENCY TESTING (₹1000 allowance, ₹700 vs ₹600 race)
# ---------------------------------------------------------------------------


def test_phase7_concurrent_700_and_600_against_1000_allowance(engine: WalletEngine) -> None:
    """Simultaneous ₹700 and ₹600 outgoing transactions against ₹1,000 must allow only one."""
    engine.create_wallet("WALLET001", currency="INR")
    engine.grant_simulated_allowance("WALLET001", Decimal("1000.00"))

    amounts = [Decimal("700.00"), Decimal("600.00")]

    def send_amount(amt: Decimal) -> Decimal:
        res = engine.create_outgoing_transaction(
            "WALLET001", "WALLET002", amt, currency="INR"
        )
        return res.transaction.amount

    succeeded: list[Decimal] = []
    failed: list[Exception] = []

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(send_amount, amt) for amt in amounts]
        for fut in futures:
            try:
                succeeded.append(fut.result())
            except Exception as exc:
                failed.append(exc)

    assert len(succeeded) == 1
    assert len(failed) == 1
    assert isinstance(failed[0], InsufficientAllowanceError)
    assert succeeded[0] in {Decimal("700.00"), Decimal("600.00")}

    state = engine.get_wallet_state("WALLET001")
    assert state.total_offline_spending == succeeded[0]
    assert state.available_offline_balance == Decimal("1000.00") - succeeded[0]
    assert state.total_outgoing_pending == succeeded[0]
    assert engine.verify_wallet_consistency("WALLET001") == []
