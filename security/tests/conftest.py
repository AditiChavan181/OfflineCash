"""Shared fixtures and cryptographic test helpers for OfflineCash Security."""

from datetime import datetime, timezone

import pytest

from offlinecash_security import KeyRole, SecurityEngine, SecuritySettings
from offlinecash_security.crypto.signatures import Ed25519KeyPair, generate_keypair


@pytest.fixture()
def fixed_now() -> datetime:
    return datetime(2026, 12, 17, 10, 0, 0, tzinfo=timezone.utc)


@pytest.fixture()
def settings() -> SecuritySettings:
    return SecuritySettings(
        pbkdf2_iterations=100_000,
        default_max_allowance_minor=50_000,
        default_max_tx_minor=20_000,
        velocity_max_tx_count=6,
        fraud_challenge_score=40,
        fraud_block_score=75,
    )


@pytest.fixture()
def engine(settings: SecuritySettings) -> SecurityEngine:
    eng = SecurityEngine(
        master_passphrase="test-master-passphrase-12345",
        db_path=":memory:",
        settings=settings,
    )
    yield eng
    eng.close()


@pytest.fixture()
def device_keypair() -> Ed25519KeyPair:
    return generate_keypair()


@pytest.fixture()
def provisioned_env(
    engine: SecurityEngine,
    device_keypair: Ed25519KeyPair,
    fixed_now: datetime,
) -> dict:
    """Provision an issuer key, registered active device, and signed offline allowance."""
    issuer_meta = engine.keystore.create_key("central-issuer", KeyRole.ISSUER, now=fixed_now)
    device = engine.devices.register_device(
        device_id="dev-001",
        wallet_id="wallet-001",
        public_key_b64=device_keypair.public_key_b64,
        device_fingerprint="hw-serial-abc-987654",
        now=fixed_now,
    )
    allowance = engine.allowances.issue_allowance(
        allowance_id="allow-001",
        wallet_id="wallet-001",
        device_id="dev-001",
        allowance_epoch=1,
        issuer_kid=issuer_meta.kid,
        max_total_minor=50_000,
        max_tx_minor=20_000,
        now=fixed_now,
    )
    return {
        "engine": engine,
        "issuer_meta": issuer_meta,
        "device": device,
        "device_keypair": device_keypair,
        "allowance": allowance,
        "now": fixed_now,
    }
