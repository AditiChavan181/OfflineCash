"""Unit tests for tamper-evident AuditLogger and secret redaction."""

from offlinecash_security.crypto.hashing import GENESIS_HASH


def test_audit_chain_links_and_redacts_secrets(engine, fixed_now) -> None:
    e1 = engine.audit.log_event(
        event_type="KEY_OP",
        actor_id="issuer-1",
        outcome="SUCCESS",
        details={
            "kid": "ed25519_1234",
            "private_key": "raw-secret-must-redact",
            "nested": {"user_pin": "9999", "safe": "ok"},
        },
        now=fixed_now,
    )
    e2 = engine.audit.log_event(
        event_type="TX_VERIFY",
        actor_id="wallet-1",
        outcome="ACCEPTED",
        details={"tx_id": "tx-1"},
        now=fixed_now,
    )

    assert e1.seq == 1
    assert e1.prev_entry_hash == GENESIS_HASH
    assert e1.details["private_key"] == "[REDACTED]"
    assert e1.details["nested"]["user_pin"] == "[REDACTED]"
    assert e1.details["nested"]["safe"] == "ok"

    assert e2.seq == 2
    assert e2.prev_entry_hash == e1.entry_hash
    assert engine.audit.verify_chain() == 2
