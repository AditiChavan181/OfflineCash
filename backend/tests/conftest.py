"""Shared test fixtures and real Person 4 cryptographic test helpers."""

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
from typing import Any
import uuid

from fastapi.testclient import TestClient
from offlinecash_security.config import SecuritySettings
from offlinecash_security.crypto.hashing import GENESIS_HASH, sha256_hex
from offlinecash_security.crypto.signatures import Ed25519KeyPair, generate_keypair, sign_payload
from offlinecash_security.engine import SecurityEngine
from offlinecash_security.schemas import (
    OfflineTransactionPayload,
    SignedOfflineAllowance,
    SignedOfflineTransaction,
)
import pytest

from offlinecash_backend.banking.mock_provider import MockBankProvider
from offlinecash_backend.config import BackendSettings
from offlinecash_backend.db.base import Base
from offlinecash_backend.db.session import create_db_engine
from offlinecash_backend.main import create_app


TEST_JWT_SECRET = "test-jwt-secret-key-minimum-32-characters-long"
TEST_MASTER_PASSPHRASE = "test-master-passphrase-min-12-chars"
TEST_ADMIN_TOKEN = "test-admin-api-token-secret"


@pytest.fixture()
def test_db_url(tmp_path: Path) -> str:
    pg_url = os.getenv("OFFLINECASH_TEST_DATABASE_URL")
    if pg_url:
        return pg_url
    db_file = tmp_path / "backend_test.db"
    return f"sqlite+pysqlite:///{db_file.as_posix()}"


@pytest.fixture()
def backend_settings(test_db_url: str) -> BackendSettings:
    is_pg = test_db_url.startswith("postgresql")
    return BackendSettings(
        database_url=test_db_url,
        allow_non_postgres_for_tests=not is_pg,
        jwt_secret_key=TEST_JWT_SECRET,
    )


@pytest.fixture()
def security_settings() -> SecuritySettings:
    return SecuritySettings(
        master_passphrase=TEST_MASTER_PASSPHRASE,
        admin_api_token=TEST_ADMIN_TOKEN,
        pbkdf2_iterations=100_000,
    )


@pytest.fixture()
def mock_bank() -> MockBankProvider:
    return MockBankProvider()


@pytest.fixture()
def app(
    backend_settings: BackendSettings,
    security_settings: SecuritySettings,
    mock_bank: MockBankProvider,
):
    engine = create_db_engine(backend_settings)
    if backend_settings.database_url.startswith("postgresql"):
        Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    engine.dispose()

    application = create_app(
        settings=backend_settings,
        security_settings=security_settings,
        bank_provider=mock_bank,
        rehydrate_keys=True,
    )
    return application


@pytest.fixture()
def client(app):
    with TestClient(app) as c:
        yield c


def sign_api_headers(
    *,
    keypair: Ed25519KeyPair,
    device_id: str,
    wallet_id: str,
    method: str,
    path: str,
    body_bytes: bytes = b"",
    query: str = "",
    nonce: str | None = None,
) -> dict[str, str]:
    """Generate real Ed25519 X-Request-Signature headers matching Person 4 require_signed_api_request."""
    now = datetime.now(timezone.utc)
    req_nonce = nonce or f"req-{secrets.token_hex(16)}"
    canonical_req: dict[str, Any] = {
        "method": method.upper(),
        "path": path,
        "device_id": device_id,
        "wallet_id": wallet_id,
        "timestamp": now,
        "nonce": req_nonce,
        "body_sha256": sha256_hex(body_bytes),
    }
    if query:
        canonical_req["query"] = query
    sig = sign_payload(keypair.private_key_bytes, "API_REQUEST", canonical_req)
    return {
        "X-Device-Id": device_id,
        "X-Wallet-Id": wallet_id,
        "X-Device-Key-Id": keypair.kid,
        "X-Request-Timestamp": now.isoformat(),
        "X-Request-Nonce": req_nonce,
        "X-Request-Signature": sig,
    }


def make_signed_offline_tx(
    *,
    device_keypair: Ed25519KeyPair,
    allowance: SignedOfflineAllowance,
    tx_id: str,
    recipient_id: str,
    spend_seq: int,
    amount_minor: int,
    prev_tx_hash: str = GENESIS_HASH,
    nonce: str | None = None,
    created_at: datetime | None = None,
) -> SignedOfflineTransaction:
    payload = OfflineTransactionPayload(
        tx_id=tx_id,
        wallet_id=allowance.payload.wallet_id,
        device_id=allowance.payload.device_id,
        recipient_id=recipient_id,
        allowance_id=allowance.payload.allowance_id,
        allowance_epoch=allowance.payload.allowance_epoch,
        spend_seq=spend_seq,
        amount_minor=amount_minor,
        currency=allowance.payload.currency,
        nonce=nonce or f"nonce-{uuid.uuid4().hex}",
        prev_tx_hash=prev_tx_hash,
        created_at=created_at or datetime.now(timezone.utc),
        signer_kid=device_keypair.kid,
    )
    sig = SecurityEngine.sign_transaction(device_keypair.private_key_bytes, payload)
    return SignedOfflineTransaction(payload=payload, signature_b64=sig, allowance=allowance)


def register_and_fund_user(
    client: TestClient,
    *,
    email: str,
    role: str = "USER",
    deposit_minor: int = 100_000,
    with_device: bool = True,
) -> dict[str, Any]:
    """Provision user, wallet, optional bank deposit, and optional attested Ed25519 device."""
    if role == "ADMIN":
        from offlinecash_backend.services.auth_service import AuthService

        with client.app.state.session_factory() as db:
            tok = AuthService(client.app.state.settings).create_internal_user(
                db,
                email=email,
                full_name=email.split("@", 1)[0],
                password="StrongPassword123!",
                role="ADMIN",
            )
            tokens = tok.model_dump(mode="json")
    else:
        reg_res = client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "full_name": email.split("@", 1)[0],
                "password": "StrongPassword123!",
                "role": role,
            },
        )
        assert reg_res.status_code == 201, reg_res.text
        tokens = reg_res.json()
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    w_res = client.post("/api/v1/wallets", json={"currency": "INR"}, headers=headers)
    assert w_res.status_code == 201, w_res.text
    wallet = w_res.json()

    bank_account = None
    if deposit_minor > 0:
        link_res = client.post(
            "/api/v1/bank/accounts/link",
            json={
                "wallet_id": wallet["id"],
                "external_account_ref": f"ext-acct-{wallet['id']}",
                "account_number_last4": "4321",
                "bank_name": "Sandbox Bank",
                "routing_code": "SBIN0001",
            },
            headers=headers,
        )
        assert link_res.status_code == 201, link_res.text
        bank_account = link_res.json()

        dep_res = client.post(
            "/api/v1/bank/deposit",
            json={
                "linked_bank_account_id": bank_account["id"],
                "amount_minor": deposit_minor,
                "currency": "INR",
                "idempotency_key": f"dep-{uuid.uuid4().hex}",
            },
            headers=headers,
        )
        assert dep_res.status_code == 201, dep_res.text

    keypair = None
    device = None
    if with_device:
        keypair = generate_keypair()
        device_id = f"dev-{uuid.uuid4().hex[:10]}"
        fp = f"hw-fp-{device_id}-android-strongbox"
        d_res = client.post(
            "/api/v1/devices/register",
            json={
                "device_id": device_id,
                "wallet_id": wallet["id"],
                "public_key_b64": keypair.public_key_b64,
                "device_fingerprint": fp,
                "is_rooted_or_tampered": False,
            },
            headers=headers,
        )
        assert d_res.status_code == 201, d_res.text
        device = d_res.json()

        ch_res = client.post(f"/api/v1/devices/{device_id}/attestation/challenge", headers=headers)
        assert ch_res.status_code == 200, ch_res.text
        challenge = ch_res.json()
        fp_hash = hashlib.sha256(fp.encode("utf-8")).hexdigest()
        dev_clock = datetime.now(timezone.utc)
        attest_payload = {
            "challenge_id": challenge["challenge_id"],
            "device_id": device_id,
            "nonce_b64": challenge["nonce_b64"],
            "fingerprint_hash": fp_hash,
            "device_clock": dev_clock,
            "is_rooted_or_tampered": False,
        }
        attest_sig = sign_payload(keypair.private_key_bytes, "DEVICE_ATTESTATION", attest_payload)
        v_res = client.post(
            "/api/v1/devices/attestation/verify",
            json={
                "challenge_id": challenge["challenge_id"],
                "device_id": device_id,
                "nonce_b64": challenge["nonce_b64"],
                "fingerprint_hash": fp_hash,
                "device_clock": dev_clock.isoformat(),
                "is_rooted_or_tampered": False,
                "signature_b64": attest_sig,
            },
            headers=headers,
        )
        assert v_res.status_code == 200, v_res.text

    return {
        "user": tokens["user"],
        "headers": headers,
        "refresh_token": tokens["refresh_token"],
        "wallet": wallet,
        "bank_account": bank_account,
        "keypair": keypair,
        "device": device,
    }


def post_signed_json(
    client: TestClient,
    *,
    path: str,
    payload: dict[str, Any],
    jwt_headers: dict[str, str],
    keypair: Ed25519KeyPair,
    device_id: str,
    wallet_id: str,
):
    body_bytes = json.dumps(payload).encode("utf-8")
    sig_headers = sign_api_headers(
        keypair=keypair,
        device_id=device_id,
        wallet_id=wallet_id,
        method="POST",
        path=path,
        body_bytes=body_bytes,
    )
    merged = {**jwt_headers, **sig_headers, "Content-Type": "application/json"}
    return client.post(path, content=body_bytes, headers=merged)
