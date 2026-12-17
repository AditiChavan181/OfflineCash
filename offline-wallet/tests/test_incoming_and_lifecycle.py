"""Tests for incoming transactions, deduplication, expiry, signature failure, and lifecycle rules."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import pytest

from offline_wallet import (
    InvalidStatusTransitionError,
    TransactionStatus,
    TransportChannel,
    ValidationError,
    WalletEngine,
)
from offline_wallet.core.transaction_manager import compute_payload_hash
from offline_wallet.integrations import IncomingTransportPayload
from tests.conftest import FakeSecurityModule


def _build_valid_incoming_payload(
    *,
    txn_id: str = "TXN123",
    sender: str = "WALLET_ADITI",
    receiver: str = "WALLET_RAHUL",
    amount: Decimal = Decimal("300.00"),
    currency: str = "INR",
    channel: TransportChannel = TransportChannel.QR,
    expires_at: datetime | None = None,
    signature_override: str | None = None,
) -> IncomingTransportPayload:
    created_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    if expires_at is None:
        expires_at = datetime.now(timezone.utc) + timedelta(hours=12)
    payload_hash = compute_payload_hash(
        transaction_id=txn_id,
        sender_wallet_id=sender,
        receiver_wallet_id=receiver,
        amount=amount,
        currency=currency,
        created_at=created_at,
        expires_at=expires_at,
    )
    return IncomingTransportPayload(
        transaction_id=txn_id,
        sender_wallet_id=sender,
        receiver_wallet_id=receiver,
        amount=amount,
        currency=currency,
        signature=signature_override or f"SIG:{payload_hash}",
        signer_device_id="DEV_ADITI",
        payload_hash=payload_hash,
        created_at=created_at,
        signed_at=created_at,
        expires_at=expires_at,
        channel=channel,
    )


def test_6_duplicate_incoming_transaction_does_not_double_credit(engine: WalletEngine) -> None:
    """Scenario 6: Rahul receives TXN123 via QR and again via SMS; credited only once as provisional."""
    engine.create_wallet("WALLET_RAHUL", currency="INR", owner_id="rahul", device_id="DEV_RAHUL")

    qr_payload = _build_valid_incoming_payload(txn_id="TXN123", channel=TransportChannel.QR)
    first = engine.process_incoming_transaction("WALLET_RAHUL", qr_payload)
    assert first.accepted is True
    assert first.is_duplicate is False
    assert first.status == TransactionStatus.PROVISIONAL

    # Unverified/provisional incoming funds MUST NOT become spendable offline allowance.
    state = engine.get_wallet_state("WALLET_RAHUL")
    assert state.total_incoming_provisional == Decimal("300.00")
    assert state.available_offline_balance == Decimal("0.00")

    # Same transaction arrives again over SMS.
    sms_payload = qr_payload.model_copy(update={"channel": TransportChannel.SMS})
    second = engine.process_incoming_transaction("WALLET_RAHUL", sms_payload)
    assert second.is_duplicate is True
    assert second.transaction is not None
    assert second.transaction.transaction_id == "TXN123"

    state_after = engine.get_wallet_state("WALLET_RAHUL")
    assert state_after.total_incoming_provisional == Decimal("300.00")
    assert state_after.available_offline_balance == Decimal("0.00")
    assert engine.verify_wallet_consistency("WALLET_RAHUL") == []

    # Local confirmation transitions PROVISIONAL -> OFFLINE_ACCEPTED, still non-spendable.
    accepted_txn = engine.confirm_incoming_transaction("WALLET_RAHUL", "TXN123")
    assert accepted_txn.status == TransactionStatus.OFFLINE_ACCEPTED
    assert engine.get_wallet_state("WALLET_RAHUL").available_offline_balance == Decimal("0.00")


def test_7_invalid_incoming_transaction_rejected(engine: WalletEngine) -> None:
    """Scenario 7: Malformed, zero/negative, wrong-currency, or tampered incoming transactions fail."""
    engine.create_wallet("WALLET_RAHUL", currency="INR")

    # Missing required fields / negative amount.
    with pytest.raises(ValidationError):
        engine.process_incoming_transaction(
            "WALLET_RAHUL",
            {
                "transaction_id": "TXN_NEG",
                "sender_wallet_id": "WALLET_ADITI",
                "receiver_wallet_id": "WALLET_RAHUL",
                "amount": "-10.00",
                "currency": "INR",
                "signature": "SIG:123",
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
        )

    # Wrong currency.
    usd_payload = _build_valid_incoming_payload(txn_id="TXN_USD", currency="USD")
    with pytest.raises(ValidationError):
        engine.process_incoming_transaction("WALLET_RAHUL", usd_payload)

    # Wrong receiver wallet.
    other_receiver = _build_valid_incoming_payload(
        txn_id="TXN_OTHER", receiver="WALLET_SOMEONE_ELSE"
    )
    with pytest.raises(ValidationError):
        engine.process_incoming_transaction("WALLET_RAHUL", other_receiver)

    # Tampered payload hash.
    valid = _build_valid_incoming_payload(txn_id="TXN_TAMPER")
    tampered = valid.model_copy(update={"amount": Decimal("999.00")})
    with pytest.raises(ValidationError):
        engine.process_incoming_transaction("WALLET_RAHUL", tampered)

    assert engine.get_wallet_state("WALLET_RAHUL").total_incoming_provisional == Decimal("0.00")


def test_8_signature_verification_failure_rejects_incoming_funds(
    engine: WalletEngine, security_double: FakeSecurityModule
) -> None:
    """Scenario 8: Signature verification fails; incoming funds are not credited."""
    engine.create_wallet("WALLET_RAHUL", currency="INR")
    payload = _build_valid_incoming_payload(
        txn_id="TXN_BAD_SIG", signature_override="FORGED_SIGNATURE"
    )

    result = engine.process_incoming_transaction("WALLET_RAHUL", payload)
    assert result.accepted is False
    assert result.status == TransactionStatus.REJECTED

    state = engine.get_wallet_state("WALLET_RAHUL")
    assert state.total_incoming_provisional == Decimal("0.00")
    assert state.available_offline_balance == Decimal("0.00")
    assert engine.verify_wallet_consistency("WALLET_RAHUL") == []

    # Replaying the rejected transaction returns duplicate without crediting.
    replay = engine.process_incoming_transaction("WALLET_RAHUL", payload)
    assert replay.is_duplicate is True
    assert replay.accepted is False
    assert replay.status == TransactionStatus.REJECTED


def test_9_expired_incoming_and_outgoing_transactions(engine: WalletEngine) -> None:
    """Scenario 9: Expired transactions cannot be delivered or accepted."""
    engine.create_wallet("WALLET_ADITI", currency="INR")
    engine.create_wallet("WALLET_RAHUL", currency="INR")
    engine.grant_simulated_allowance("WALLET_ADITI", Decimal("500.00"))

    past = datetime.now(timezone.utc) - timedelta(minutes=10)
    expired_incoming = _build_valid_incoming_payload(txn_id="TXN_EXP_IN", expires_at=past)
    res = engine.process_incoming_transaction("WALLET_RAHUL", expired_incoming)
    assert res.accepted is False
    assert res.status == TransactionStatus.EXPIRED
    assert engine.get_wallet_state("WALLET_RAHUL").total_incoming_provisional == Decimal("0.00")

    # Outgoing transaction created with valid TTL, then time advances past expiry before delivery.
    out = engine.create_outgoing_transaction(
        "WALLET_ADITI",
        "WALLET_RAHUL",
        Decimal("100.00"),
        ttl_seconds=60,
    )
    future_after_expiry = out.transaction.expires_at + timedelta(seconds=1)
    with pytest.raises(Exception):
        engine.prepare_outgoing_envelope(
            out.transaction.transaction_id, now=future_after_expiry
        )


def test_18_invalid_transaction_status_transitions_rejected(
    engine: WalletEngine,
) -> None:
    """Scenario 18: Invalid lifecycle transitions raise InvalidStatusTransitionError."""
    engine.create_wallet("WALLET_ADITI", currency="INR")
    engine.create_wallet("WALLET_RAHUL", currency="INR")
    engine.grant_simulated_allowance("WALLET_ADITI", Decimal("500.00"))

    out = engine.create_outgoing_transaction(
        "WALLET_ADITI", "WALLET_RAHUL", Decimal("100.00")
    )
    txn_id = out.transaction.transaction_id

    # Cannot jump directly from SIGNED to SETTLED without sync/backend validation or valid path?
    # Wait: SIGNED -> VALIDATED is invalid (must go through DELIVERED or SYNC_PENDING).
    with pytest.raises(InvalidStatusTransitionError):
        engine.transition_transaction_status(txn_id, TransactionStatus.VALIDATED)

    # Settle via synchronization, then verify SETTLED cannot transition back to CREATED.
    engine.synchronize("WALLET_ADITI")
    settled_detail = engine.get_transaction_details(txn_id)
    assert settled_detail.transaction.status == TransactionStatus.SETTLED

    with pytest.raises(InvalidStatusTransitionError):
        engine.transition_transaction_status(txn_id, TransactionStatus.CREATED)

    # REJECTED transaction cannot become SETTLED.
    bad_in = _build_valid_incoming_payload(
        txn_id="TXN_REJ_CHECK", signature_override="BAD"
    )
    engine.process_incoming_transaction("WALLET_RAHUL", bad_in)
    with pytest.raises(InvalidStatusTransitionError):
        engine.transition_transaction_status("TXN_REJ_CHECK", TransactionStatus.SETTLED)
