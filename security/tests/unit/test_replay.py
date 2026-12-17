"""Unit tests for ReplayGuard nonce, TTL/skew, and sequence checks."""

from datetime import timedelta

import pytest

from offlinecash_security.exceptions import ReplayDetectedError
from helpers import make_signed_tx


def test_replay_guard_accepts_fresh_and_commits(provisioned_env: dict) -> None:
    env = provisioned_env
    engine = env["engine"]
    now = env["now"]

    tx = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-replay-ok-1",
        spend_seq=1,
        amount_minor=1000,
        nonce="nonce-unique-00001",
        created_at=now,
    )
    engine.replay.validate_freshness_and_nonce(tx.payload, now=now + timedelta(seconds=5))
    engine.replay.validate_monotonic_sequence(tx.payload)
    engine.replay.commit_replay_markers(tx.payload, now=now + timedelta(seconds=5))

    with pytest.raises(ReplayDetectedError):
        engine.replay.validate_freshness_and_nonce(tx.payload, now=now + timedelta(seconds=6))


def test_replay_guard_rejects_future_skew_and_stale(provisioned_env: dict) -> None:
    env = provisioned_env
    engine = env["engine"]
    now = env["now"]

    future_tx = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-future-1",
        spend_seq=1,
        amount_minor=1000,
        nonce="nonce-future-00001",
        created_at=now + timedelta(seconds=120),
    )
    with pytest.raises(ReplayDetectedError):
        engine.replay.validate_freshness_and_nonce(future_tx.payload, now=now)

    stale_tx = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-stale-1",
        spend_seq=1,
        amount_minor=1000,
        nonce="nonce-stale-00001",
        created_at=now,
    )
    with pytest.raises(ReplayDetectedError):
        engine.replay.validate_freshness_and_nonce(
            stale_tx.payload,
            now=now + timedelta(seconds=engine.settings.max_offline_tx_ttl_seconds + 1000),
        )
