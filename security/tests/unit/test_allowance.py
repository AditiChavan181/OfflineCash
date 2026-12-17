"""Unit tests for signed offline allowance issuance and validation."""

from datetime import datetime, timedelta

import pytest

from offlinecash_security.exceptions import AllowanceValidationError
from offlinecash_security.schemas import OfflineTransactionPayload
from helpers import make_signed_tx


def test_allowance_exact_boundary_spend(provisioned_env: dict) -> None:
    env = provisioned_env
    engine = env["engine"]
    allowance = env["allowance"]
    now = env["now"]

    tx = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=allowance,
        tx_id="tx-boundary-1",
        spend_seq=1,
        amount_minor=20_000,  # exact max_tx_minor
        nonce="nonce-boundary-0001",
        created_at=now + timedelta(seconds=10),
    )
    remaining = engine.allowances.validate_spend_against_allowance(
        tx.payload,
        allowance,
        already_spent_minor=30_000,  # 30k + 20k == 50k exact max_total_minor
        now=now + timedelta(seconds=10),
    )
    assert remaining == 0


def test_allowance_rejects_expired_and_over_cap(provisioned_env: dict) -> None:
    env = provisioned_env
    engine = env["engine"]
    allowance = env["allowance"]
    now = env["now"]

    with pytest.raises(AllowanceValidationError):
        engine.allowances.verify_allowance(
            allowance,
            now=allowance.payload.expires_at + timedelta(seconds=1),
        )

    over_tx = OfflineTransactionPayload(
        tx_id="tx-over-cap-1",
        wallet_id="wallet-001",
        device_id="dev-001",
        recipient_id="merchant-1",
        allowance_id="allow-001",
        allowance_epoch=1,
        spend_seq=1,
        amount_minor=20_001,  # exceeds 20,000 max_tx_minor
        nonce="nonce-over-cap-0001",
        prev_tx_hash="0" * 64,
        created_at=now + timedelta(seconds=5),
        signer_kid=env["device_keypair"].kid,
    )
    with pytest.raises(AllowanceValidationError):
        engine.allowances.validate_spend_against_allowance(
            over_tx, allowance, already_spent_minor=0, now=now + timedelta(seconds=5)
        )
