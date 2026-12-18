"""Unit tests for DoubleSpendDetector."""

from datetime import timedelta

import pytest

from offlinecash_security.exceptions import DoubleSpendError
from offlinecash_security.schemas import DoubleSpendVerdict
from helpers import make_signed_tx


def test_continuous_hash_chain_clears_and_gap_holds(provisioned_env: dict) -> None:
    env = provisioned_env
    engine = env["engine"]
    now = env["now"]

    tx1 = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-ds-seq-1",
        spend_seq=1,
        amount_minor=5000,
        nonce="nonce-ds-000000001",
        created_at=now + timedelta(seconds=1),
    )
    res1 = engine.verify_and_record_transaction(tx1, now=now + timedelta(seconds=2))
    assert res1.accepted is True
    assert res1.double_spend.verdict == DoubleSpendVerdict.CLEAR

    # Missing seq=2 -> seq=3 returns SUSPECT_HOLD (accepted=False)
    tx3 = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-ds-seq-3",
        spend_seq=3,
        amount_minor=5000,
        nonce="nonce-ds-000000003",
        prev_tx_hash=res1.tx_hash,
        created_at=now + timedelta(seconds=3),
    )
    res3 = engine.verify_and_record_transaction(tx3, now=now + timedelta(seconds=4))
    assert res3.accepted is False
    assert res3.double_spend.verdict == DoubleSpendVerdict.SUSPECT_HOLD


def test_seq_collision_raises_double_spend(provisioned_env: dict) -> None:
    env = provisioned_env
    engine = env["engine"]
    now = env["now"]

    tx1 = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-ds-orig-1",
        spend_seq=1,
        amount_minor=5000,
        nonce="nonce-ds-orig-0001",
        created_at=now + timedelta(seconds=1),
    )
    engine.verify_and_record_transaction(tx1, now=now + timedelta(seconds=2))

    tx1_fork = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-ds-fork-1",
        spend_seq=1,
        amount_minor=5000,
        nonce="nonce-ds-fork-0001",
        recipient_id="merchant-002",
        created_at=now + timedelta(seconds=3),
    )
    with pytest.raises(DoubleSpendError):
        engine.verify_and_record_transaction(tx1_fork, now=now + timedelta(seconds=4))
