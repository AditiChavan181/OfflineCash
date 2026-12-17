"""Adversarial tests: audit log tampering, deletion, reordering, and secret leakage."""

import json

import pytest

from offlinecash_security.exceptions import AuditIntegrityError, SignatureVerificationError
from helpers import make_signed_tx


def test_audit_log_detects_field_mutation(engine, fixed_now) -> None:
    engine.audit.log_event(
        event_type="TX_VERIFY",
        actor_id="wallet-1",
        outcome="ACCEPTED",
        details={"amount_minor": 500},
        now=fixed_now,
    )
    engine.audit.log_event(
        event_type="TX_VERIFY",
        actor_id="wallet-1",
        outcome="ACCEPTED",
        details={"amount_minor": 800},
        now=fixed_now,
    )
    assert engine.audit.verify_chain() == 2

    # Attacker modifies outcome directly in SQLite
    with engine.store._conn:
        engine.store._conn.execute("UPDATE audit_log SET outcome = 'REJECTED' WHERE seq = 1")

    with pytest.raises(AuditIntegrityError):
        engine.audit.verify_chain()


def test_audit_log_detects_entry_deletion(engine, fixed_now) -> None:
    for i in range(3):
        engine.audit.log_event(
            event_type="OP",
            actor_id=f"actor-{i}",
            outcome="OK",
            details={"step": i},
            now=fixed_now,
        )
    assert engine.audit.verify_chain() == 3

    # Attacker deletes middle audit record
    with engine.store._conn:
        engine.store._conn.execute("DELETE FROM audit_log WHERE seq = 2")

    with pytest.raises(AuditIntegrityError):
        engine.audit.verify_chain()


def test_no_private_key_or_passphrase_leaks_on_failures(provisioned_env: dict) -> None:
    env = provisioned_env
    engine = env["engine"]
    kp = env["device_keypair"]
    priv_hex = kp.private_key_bytes.hex()

    bad_tx = make_signed_tx(
        engine=engine,
        device_keypair=kp,
        allowance=env["allowance"],
        tx_id="tx-leak-check-1",
        spend_seq=1,
        amount_minor=1000,
        nonce="nonce-leak-check-1",
        created_at=env["now"],
    )
    bad_tx = bad_tx.model_copy(
        update={"payload": bad_tx.payload.model_copy(update={"amount_minor": 2000})}
    )

    with pytest.raises(SignatureVerificationError) as exc_info:
        engine.verify_and_record_transaction(bad_tx, now=env["now"])

    assert priv_hex not in str(exc_info.value)
    assert "test-master-passphrase-12345" not in str(exc_info.value)

    dumped_audit = json.dumps([e.model_dump(mode="json") for e in engine.audit.list_entries()])
    assert priv_hex not in dumped_audit
    assert "test-master-passphrase-12345" not in dumped_audit
