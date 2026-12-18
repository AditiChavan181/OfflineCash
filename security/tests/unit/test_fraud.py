"""Unit tests for FraudDetector risk scoring and actions."""

from datetime import timedelta

from offlinecash_security.schemas import FraudAction, RiskLevel
from helpers import make_signed_tx


def test_normal_transaction_low_risk(provisioned_env: dict) -> None:
    env = provisioned_env
    engine = env["engine"]
    now = env["now"]

    tx = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-fraud-low-1",
        spend_seq=1,
        amount_minor=2500,
        nonce="nonce-fraud-low-001",
        created_at=now + timedelta(seconds=1),
    )
    res = engine.verify_and_record_transaction(tx, now=now + timedelta(seconds=2))
    assert res.accepted is True
    assert res.fraud.risk_level == RiskLevel.LOW
    assert res.fraud.action == FraudAction.ALLOW
    assert res.fraud.score == 0


def test_structuring_triggers_high_risk_challenge(provisioned_env: dict) -> None:
    env = provisioned_env
    engine = env["engine"]
    now = env["now"]

    prev_hash = "0" * 64
    for seq in (1, 2):
        tx = make_signed_tx(
            engine=engine,
            device_keypair=env["device_keypair"],
            allowance=env["allowance"],
            tx_id=f"tx-smurf-{seq}",
            spend_seq=seq,
            amount_minor=18_000,  # 90% of 20,000 max_tx_minor
            nonce=f"nonce-smurf-000000{seq}",
            prev_tx_hash=prev_hash,
            created_at=now + timedelta(seconds=seq),
        )
        res = engine.verify_and_record_transaction(tx, now=now + timedelta(seconds=seq + 1))
        assert res.accepted is True
        prev_hash = res.tx_hash

    # 3rd near-limit tx triggers SMURFING_STRUCTURING (score >= 40 -> CHALLENGE)
    # Note: 18k + 18k + 14k = 50k, wait 14k is below 85% (17k). Let's test FraudDetector directly with 18k
    # against a 60k allowance or 14k? Wait: let's issue an allowance with 100k cap or check 3rd tx of 18k
    # with FraudDetector directly:
    tx3 = make_signed_tx(
        engine=engine,
        device_keypair=env["device_keypair"],
        allowance=env["allowance"],
        tx_id="tx-smurf-3",
        spend_seq=3,
        amount_minor=18_000,
        nonce="nonce-smurf-0000003",
        prev_tx_hash=prev_hash,
        created_at=now + timedelta(seconds=4),
    )
    assessment = engine.fraud.assess_transaction(
        tx3.payload,
        env["allowance"].payload,
        env["device"],
        cumulative_spent_minor=36_000,
        now=now + timedelta(seconds=5),
    )
    assert "SMURFING_STRUCTURING" in assessment.triggered_rules
    assert assessment.score >= engine.settings.fraud_challenge_score
    assert assessment.action in (FraudAction.CHALLENGE, FraudAction.BLOCK_AND_QUARANTINE)
