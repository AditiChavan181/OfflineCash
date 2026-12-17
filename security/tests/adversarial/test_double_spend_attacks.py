"""Adversarial tests: double-spending attacks, forked chains, and allowance overdraws."""

from datetime import timedelta

import pytest

from offlinecash_security.crypto.hashing import GENESIS_HASH
from offlinecash_security.exceptions import DoubleSpendError
from offlinecash_security.schemas import DoubleSpendVerdict
from helpers import make_signed_tx


def test_dual_merchant_offline_double_spend_detected(provisioned_env: dict) -> None:
    """Attacker spends seq=1 -> seq=2 at Merchant A and forks seq=2' at Merchant B."""
    env = provisioned_env
    engine = env["engine"]
    now = env["now"]

    tx1 = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-chain-1",
        spend_seq=1,
        amount_minor=15_000,
        nonce="nonce-chain-00001",
        created_at=now + timedelta(seconds=1),
    )
    res1 = engine.verify_and_record_transaction(tx1, now=now + timedelta(seconds=2))
    assert res1.accepted is True

    tx2_merchant_a = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-chain-2a",
        spend_seq=2,
        amount_minor=20_000,
        nonce="nonce-chain-0002a",
        prev_tx_hash=res1.tx_hash,
        recipient_id="merchant-A",
        created_at=now + timedelta(seconds=3),
    )
    res2 = engine.verify_and_record_transaction(tx2_merchant_a, now=now + timedelta(seconds=4))
    assert res2.accepted is True

    # Merchant B syncs conflicting offline spend at seq=2
    tx2_merchant_b = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-chain-2b",
        spend_seq=2,
        amount_minor=20_000,
        nonce="nonce-chain-0002b",
        prev_tx_hash=res1.tx_hash,
        recipient_id="merchant-B",
        created_at=now + timedelta(seconds=5),
    )
    with pytest.raises(DoubleSpendError):
        engine.verify_and_record_transaction(tx2_merchant_b, now=now + timedelta(seconds=6))


def test_hash_chain_fork_at_next_sequence_detected(provisioned_env: dict) -> None:
    """Attacker submits seq=2 pointing to a forged/forked prev_tx_hash instead of tx1."""
    env = provisioned_env
    engine = env["engine"]
    now = env["now"]

    tx1 = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-fork-base-1",
        spend_seq=1,
        amount_minor=10_000,
        nonce="nonce-fork-base-1",
        created_at=now + timedelta(seconds=1),
    )
    res1 = engine.verify_and_record_transaction(tx1, now=now + timedelta(seconds=2))
    assert res1.accepted is True

    # Forked seq=2 references GENESIS_HASH or an unknown hidden tx hash instead of res1.tx_hash
    tx2_forked = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-fork-branch-2",
        spend_seq=2,
        amount_minor=10_000,
        nonce="nonce-fork-branch-2",
        prev_tx_hash="f" * 64,
        created_at=now + timedelta(seconds=3),
    )
    with pytest.raises(DoubleSpendError):
        engine.verify_and_record_transaction(tx2_forked, now=now + timedelta(seconds=4))


def test_cumulative_allowance_overdraw_across_spends_blocked(provisioned_env: dict) -> None:
    """Each tx is <= max_tx_minor (20k), but total exceeds max_total_minor (50k)."""
    env = provisioned_env
    engine = env["engine"]
    now = env["now"]

    prev_hash = GENESIS_HASH
    for seq, amt in ((1, 20_000), (2, 20_000), (3, 10_000)):
        tx = make_signed_tx(
            engine=engine,
            device_keypair=env["device_keypair"],
            allowance=env["allowance"],
            tx_id=f"tx-drain-{seq}",
            spend_seq=seq,
            amount_minor=amt,
            nonce=f"nonce-drain-0000{seq}",
            prev_tx_hash=prev_hash,
            created_at=now + timedelta(seconds=seq),
        )
        res = engine.verify_and_record_transaction(tx, now=now + timedelta(seconds=seq + 1))
        prev_hash = res.tx_hash

    # 4th tx tries to spend 1 more minor unit beyond 50,000 cap
    tx_overdraw = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-drain-4",
        spend_seq=4,
        amount_minor=1,
        nonce="nonce-drain-00004",
        prev_tx_hash=prev_hash,
        created_at=now + timedelta(seconds=10),
    )
    with pytest.raises(DoubleSpendError):
        engine.verify_and_record_transaction(tx_overdraw, now=now + timedelta(seconds=11))


def test_out_of_order_sync_held_as_suspect(provisioned_env: dict) -> None:
    """Merchant syncs seq=2 while seq=1 is missing -> SUSPECT_HOLD (accepted=False)."""
    env = provisioned_env
    engine = env["engine"]
    now = env["now"]

    tx2 = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-gap-2",
        spend_seq=2,
        amount_minor=5000,
        nonce="nonce-gap-0000002",
        prev_tx_hash="a" * 64,
        created_at=now + timedelta(seconds=5),
    )
    res = engine.verify_and_record_transaction(tx2, now=now + timedelta(seconds=6))
    assert res.accepted is False
    assert res.double_spend.verdict == DoubleSpendVerdict.SUSPECT_HOLD
