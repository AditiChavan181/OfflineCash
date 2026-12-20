"""Full-stack integration tests across backend/, offline-wallet/, security/, and integration/.

All 18 scenarios run against the real Backend FastAPI app, real SecurityEngine,
real WalletEngine (SQLite), and real Ed25519 cryptography (no security/backend mocks).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import sys
import uuid

from fastapi.testclient import TestClient
import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
for p in (
    ROOT_DIR,
    ROOT_DIR / "backend" / "src",
    ROOT_DIR / "offline-wallet",
    ROOT_DIR / "security" / "src",
):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from offline_wallet import WalletEngine  # noqa: E402
from offline_wallet.exceptions import (  # noqa: E402
    AllowanceExpiredError,
    InsufficientAllowanceError,
    SigningError,
    SyncError,
    ValidationError,
)
from offline_wallet.integrations.communication_interface import (  # noqa: E402
    IncomingTransportPayload,
)
from offline_wallet.models.transaction import TransactionStatus, TransportChannel  # noqa: E402
from offlinecash_security.config import SecuritySettings  # noqa: E402
from offlinecash_security.crypto.signatures import generate_keypair, sign_payload  # noqa: E402
from offlinecash_security.schemas import SignedOfflineAllowance  # noqa: E402

from offlinecash_backend.banking.mock_provider import MockBankProvider  # noqa: E402
from offlinecash_backend.config import BackendSettings  # noqa: E402
from offlinecash_backend.db.base import Base  # noqa: E402
from offlinecash_backend.db.session import create_db_engine  # noqa: E402
from offlinecash_backend.main import create_app  # noqa: E402
from offlinecash_backend.services.auth_service import AuthService  # noqa: E402

from integration.backend_adapter import HttpBackendAdapter  # noqa: E402
from integration.communication_adapter import WebCommunicationAdapter  # noqa: E402
from integration.security_adapter import OfflineSecurityAdapter  # noqa: E402
from integration.wallet_agent import create_wallet_agent_app  # noqa: E402

TEST_JWT_SECRET = "integration-test-jwt-secret-key-min-32-chars"
TEST_MASTER_PASSPHRASE = "integration-test-master-passphrase-123"
TEST_ADMIN_TOKEN = "integration-test-admin-token"


@pytest.fixture()
def env(tmp_path: Path):
    backend_db = tmp_path / "backend.db"
    backend_settings = BackendSettings(
        database_url=f"sqlite+pysqlite:///{backend_db.as_posix()}",
        allow_non_postgres_for_tests=True,
        jwt_secret_key=TEST_JWT_SECRET,
    )
    security_settings = SecuritySettings(
        master_passphrase=TEST_MASTER_PASSPHRASE,
        admin_api_token=TEST_ADMIN_TOKEN,
        pbkdf2_iterations=100_000,
    )
    engine = create_db_engine(backend_settings)
    Base.metadata.create_all(bind=engine)
    engine.dispose()

    app = create_app(
        settings=backend_settings,
        security_settings=security_settings,
        bank_provider=MockBankProvider(),
        rehydrate_keys=True,
    )
    with TestClient(app) as client:
        yield {
            "app": app,
            "client": client,
            "tmp_path": tmp_path,
            "backend_settings": backend_settings,
            "security_settings": security_settings,
        }


def _setup_user_wallet(
    env: dict,
    *,
    name: str,
    deposit_minor: int = 0,
    provision_device: bool = True,
) -> dict:
    client: TestClient = env["client"]
    tmp_path: Path = env["tmp_path"]

    reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": f"{name}@example.com",
            "full_name": f"{name.title()} User",
            "password": "StrongPassword123!",
            "role": "USER",
        },
    )
    assert reg.status_code == 201, reg.text
    tokens = reg.json()
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    w_res = client.post("/api/v1/wallets", json={"currency": "INR"}, headers=headers)
    assert w_res.status_code == 201, w_res.text
    wallet_id = w_res.json()["id"]

    if deposit_minor > 0:
        link = client.post(
            "/api/v1/bank/accounts/link",
            json={
                "wallet_id": wallet_id,
                "external_account_ref": f"ext-{name}-{uuid.uuid4().hex[:8]}",
                "account_number_last4": "9876",
                "bank_name": "Integration Bank",
                "routing_code": "SBIN0009",
            },
            headers=headers,
        )
        assert link.status_code == 201, link.text
        dep = client.post(
            "/api/v1/bank/deposit",
            json={
                "linked_bank_account_id": link.json()["id"],
                "amount_minor": deposit_minor,
                "currency": "INR",
                "idempotency_key": f"dep-{name}-{uuid.uuid4().hex[:8]}",
            },
            headers=headers,
        )
        assert dep.status_code == 201, dep.text

    sec_adapter = OfflineSecurityAdapter(
        db_path=tmp_path / f"{name}_sec.db",
        master_passphrase=f"wallet-passphrase-{name}-strong-123",
        settings=SecuritySettings(
            master_passphrase=f"wallet-passphrase-{name}-strong-123",
            pbkdf2_iterations=100_000,
        ),
    )
    be_adapter = HttpBackendAdapter(
        security=sec_adapter,
        client=client,
        access_token=tokens["access_token"],
        refresh_token=tokens["refresh_token"],
    )
    comm_adapter = WebCommunicationAdapter()
    wallet_engine = WalletEngine(
        db_path=tmp_path / f"{name}_wallet.db",
        security=sec_adapter,
        backend=be_adapter,
        communication=comm_adapter,
        allow_simulated_allowances=False,
    )

    device_record = None
    if provision_device:
        be_adapter.sync_issuer_keys()
        device_record = be_adapter.provision_and_attest_device(
            wallet_id=wallet_id,
            device_id=f"dev-{name}-{uuid.uuid4().hex[:8]}",
            device_fingerprint=f"web-fp-{name}-001",
        )
        wallet_engine.create_wallet(
            wallet_id,
            currency="INR",
            owner_id=tokens["user"]["id"],
            device_id=device_record.device_id,
        )
    else:
        wallet_engine.create_wallet(
            wallet_id,
            currency="INR",
            owner_id=tokens["user"]["id"],
        )

    return {
        "tokens": tokens,
        "headers": headers,
        "wallet_id": wallet_id,
        "device": device_record,
        "sec": sec_adapter,
        "be": be_adapter,
        "comm": comm_adapter,
        "engine": wallet_engine,
    }


def test_e2e_full_lifecycle_scenarios_1_to_15(env) -> None:
    """Covers scenarios 1-9, 11-15: registration, keys, allowance, exchange, duplicates, tampering, sync, settlement."""
    client: TestClient = env["client"]

    # 1 & 2: User registration, wallet creation, encrypted local keypair + backend public-key registration & attestation
    alice = _setup_user_wallet(env, name="alice", deposit_minor=100_000)
    bob = _setup_user_wallet(env, name="bob", deposit_minor=0)

    try:
        # Bob caches Alice's public key while online (no private key ever leaves Alice's keystore!)
        alice["be"].sync_issuer_keys()
        bob["be"].sync_issuer_keys()
        bob["be"].cache_peer_device_public_key(alice["device"].device_id)

        # Verify private key is NOT returned by backend device endpoints
        dev_list = client.get(f"/api/v1/devices?wallet_id={alice['wallet_id']}", headers=alice["headers"])
        assert dev_list.status_code == 200
        assert "private" not in dev_list.text.lower()

        # 3: Offline allowance issuance (₹500.00 total, ₹300.00 max per tx)
        allow_payload = alice["be"].reserve_allowance(
            wallet_id=alice["wallet_id"],
            max_total_minor=50_000,
            max_tx_minor=30_000,
            ttl_seconds=3600,
            idempotency_key="allow-e2e-001",
        )
        alice_allow = alice["engine"].grant_offline_allowance(allow_payload)
        assert alice_allow.authorised_amount == Decimal("500.00")

        # 11: Offline spending beyond allowance / per-tx cap rejected cleanly
        with pytest.raises(InsufficientAllowanceError):
            alice["engine"].create_outgoing_transaction(
                alice["wallet_id"], bob["wallet_id"], Decimal("600.00")
            )
        with pytest.raises(SigningError):
            alice["engine"].create_outgoing_transaction(
                alice["wallet_id"], bob["wallet_id"], Decimal("400.00")  # > max_tx_minor (300.00)
            )
        # Verify rollback kept allowance intact at 500.00
        assert alice["engine"].get_available_allowance(alice["wallet_id"]) == Decimal("500.00")

        # 4 & 5: Alice creates and sends outgoing transaction over QR & SMS
        out1 = alice["engine"].create_outgoing_transaction(
            alice["wallet_id"],
            bob["wallet_id"],
            Decimal("200.00"),
            description="Coffee & snacks",
            transport_channel=TransportChannel.QR,
            idempotency_key="out-e2e-001",
        )
        assert out1.transaction.status == TransactionStatus.SIGNED
        assert alice["engine"].get_available_allowance(alice["wallet_id"]) == Decimal("300.00")

        env_qr = alice["engine"].prepare_outgoing_envelope(out1.transaction.transaction_id, channel=TransportChannel.QR)
        qr_text = alice["comm"].encode_qr_payload(env_qr)
        receipt = alice["engine"].deliver_outgoing_transaction(out1.transaction.transaction_id, channel=TransportChannel.QR)
        assert receipt.status == TransactionStatus.DELIVERED

        # 8: Modified transaction payload rejected by receiver
        tampered_payload = WebCommunicationAdapter.parse_qr_payload(qr_text)
        tampered_dict = tampered_payload.model_dump(mode="json")
        tampered_dict["amount"] = "250.00"
        with pytest.raises(ValidationError):
            bob["engine"].process_incoming_transaction(bob["wallet_id"], tampered_dict)
        # Even if payload_hash is stripped and a fresh tx_id is attempted without valid Ed25519 sig -> REJECTED!
        tampered_dict["transaction_id"] = "TXN-TAMPERED-AMT-001"
        tampered_dict["payload_hash"] = None
        tampered_res = bob["engine"].process_incoming_transaction(bob["wallet_id"], tampered_dict)
        assert tampered_res.accepted is False
        assert tampered_res.status == TransactionStatus.REJECTED

        # 9: Invalid signature rejected by receiver
        bad_sig_dict = WebCommunicationAdapter.parse_qr_payload(qr_text).model_dump(mode="json")
        bad_sig_dict["transaction_id"] = "TXN-FORGED-SIG-001"
        bad_sig_dict["payload_hash"] = None
        bad_sig_dict["metadata"]["signed_tx"]["payload"]["tx_id"] = "TXN-FORGED-SIG-001"
        bad_sig_dict["metadata"]["signed_tx"]["signature_b64"] = "A" * 86
        bad_sig_res = bob["engine"].process_incoming_transaction(bob["wallet_id"], bad_sig_dict)
        assert bad_sig_res.accepted is False
        assert bad_sig_res.status == TransactionStatus.REJECTED

        # 6: Bob imports and confirms valid incoming transaction (PROVISIONAL -> OFFLINE_ACCEPTED, non-spendable)
        parsed_qr = WebCommunicationAdapter.parse_qr_payload(qr_text)
        in_res = bob["engine"].process_incoming_transaction(bob["wallet_id"], parsed_qr)
        assert in_res.accepted is True
        assert in_res.status == TransactionStatus.PROVISIONAL
        bob_state = bob["engine"].get_wallet_state(bob["wallet_id"])
        assert bob_state.total_incoming_provisional == Decimal("200.00")
        assert bob_state.available_offline_balance == Decimal("0.00")  # Provisional NOT spendable!

        confirmed = bob["engine"].confirm_incoming_transaction(bob["wallet_id"], out1.transaction.transaction_id)
        assert confirmed.status == TransactionStatus.OFFLINE_ACCEPTED

        # 7: Duplicate transaction delivery does not double-credit
        dup_res = bob["engine"].process_incoming_transaction(bob["wallet_id"], parsed_qr)
        assert dup_res.is_duplicate is True
        assert bob["engine"].get_wallet_state(bob["wallet_id"]).total_incoming_provisional == Decimal("200.00")

        # 4b: Also test SMS channel transfer for a second transaction (₹100.00)
        out2 = alice["engine"].create_outgoing_transaction(
            alice["wallet_id"],
            bob["wallet_id"],
            Decimal("100.00"),
            description="Bus fare via SMS",
            transport_channel=TransportChannel.SMS,
            idempotency_key="out-e2e-002",
        )
        env_sms = alice["engine"].prepare_outgoing_envelope(out2.transaction.transaction_id, channel=TransportChannel.SMS)
        sms_text = alice["comm"].encode_sms_payload(env_sms)
        assert sms_text.startswith("OC1:")

        # Corrupted SMS rejected before import
        with pytest.raises(ValidationError):
            WebCommunicationAdapter.parse_sms_payload("OC1:corrupted!payload")

        parsed_sms = WebCommunicationAdapter.parse_sms_payload(sms_text)
        in2 = bob["engine"].process_incoming_transaction(bob["wallet_id"], parsed_sms)
        assert in2.accepted is True
        assert in2.transaction.transport_channel == TransportChannel.SMS

        # 12 & 15: Connectivity returns -> Alice synchronizes, backend verifies & settles
        sync_resp = alice["engine"].synchronize(alice["wallet_id"])
        assert sync_resp is not None
        settled_map = {r.transaction_id: r.status.value for r in sync_resp.results}
        assert settled_map[out1.transaction.transaction_id] == "SETTLED"
        assert settled_map[out2.transaction.transaction_id] == "SETTLED"

        # 14: Duplicate synchronization from Bob (receiver) is idempotent & reconciles Bob's provisional funds to SETTLED
        bob_sync = bob["engine"].synchronize(bob["wallet_id"])
        assert bob_sync is not None
        bob_map = {r.transaction_id: r.status.value for r in bob_sync.results}
        assert bob_map[out1.transaction.transaction_id] == "SETTLED"
        assert bob_map[out2.transaction.transaction_id] == "SETTLED"

        # Verify authoritative backend balances & local reconciled balances match!
        alice_be_bal = client.get(f"/api/v1/wallets/{alice['wallet_id']}/balance", headers=alice["headers"]).json()
        bob_be_bal = client.get(f"/api/v1/wallets/{bob['wallet_id']}/balance", headers=bob["headers"]).json()
        assert alice_be_bal["available_minor"] == 50_000
        assert alice_be_bal["reserved_minor"] == 20_000  # 500 - 300 spent
        assert bob_be_bal["available_minor"] == 30_000    # 200 + 100 settled

        alice_local = alice["engine"].get_wallet_state(alice["wallet_id"])
        bob_local = bob["engine"].get_wallet_state(bob["wallet_id"])
        assert alice_local.settled_outgoing_total == Decimal("300.00")
        assert alice_local.total_outgoing_pending == Decimal("0.00")
        assert bob_local.settled_incoming_total == Decimal("300.00")
        assert bob_local.total_incoming_provisional == Decimal("0.00")

        # 13: Backend rejection (unknown recipient wallet) restores local allowance cleanly
        out_bad = alice["engine"].create_outgoing_transaction(
            alice["wallet_id"],
            "wal-nonexistent-recipient",
            Decimal("50.00"),
            idempotency_key="out-e2e-bad-recip",
        )
        rej_sync = alice["engine"].synchronize(alice["wallet_id"])
        assert rej_sync is not None
        assert rej_sync.results[0].status.value == "REJECTED"
        alice_after_rej = alice["engine"].get_wallet_state(alice["wallet_id"])
        assert alice_after_rej.available_offline_balance == Decimal("200.00")
        assert alice_after_rej.total_outgoing_pending == Decimal("0.00")
        assert alice["engine"].get_transaction_details(out_bad.transaction.transaction_id).transaction.status == TransactionStatus.REJECTED
    finally:
        alice["engine"].close()
        alice["sec"].close()
        bob["engine"].close()
        bob["sec"].close()


def test_e2e_expired_allowance_conflict_and_interrupted_sync_recovery(env) -> None:
    """Covers scenarios 10, 16, 17, and WalletAgent HTTP bridge (18)."""
    client: TestClient = env["client"]
    alice = _setup_user_wallet(env, name="alice2", deposit_minor=80_000)
    bob = _setup_user_wallet(env, name="bob2", deposit_minor=0)

    try:
        alice["be"].sync_issuer_keys()
        bob["be"].sync_issuer_keys()
        bob["be"].cache_peer_device_public_key(alice["device"].device_id)

        # 10: Expired allowance rejected
        short_allow = alice["be"].reserve_allowance(
            wallet_id=alice["wallet_id"],
            max_total_minor=10_000,
            max_tx_minor=10_000,
            ttl_seconds=1,
            idempotency_key="allow-short-01",
        )
        future_check = datetime.now(timezone.utc) + timedelta(seconds=10)
        with pytest.raises(AllowanceExpiredError):
            alice["engine"].grant_offline_allowance(short_allow, now=future_check)

        # Grant valid allowance for conflict & interrupted sync tests
        allow = alice["be"].reserve_allowance(
            wallet_id=alice["wallet_id"],
            max_total_minor=30_000,
            max_tx_minor=20_000,
            ttl_seconds=3600,
            idempotency_key="allow-e2e-002",
        )
        alice["engine"].grant_offline_allowance(allow)

        # 17: Interrupted synchronization & recovery (connection drops AFTER backend settles)
        out_drop = alice["engine"].create_outgoing_transaction(
            alice["wallet_id"],
            bob["wallet_id"],
            Decimal("100.00"),
            idempotency_key="out-drop-001",
        )
        batch = alice["engine"].prepare_sync_batch(alice["wallet_id"])
        assert batch is not None
        alice["engine"]._sync.mark_batch_submitted(
            alice["wallet_id"], batch.batch_id, [out_drop.transaction.transaction_id]
        )
        # Backend processes batch, but simulate client crashing before reconciling response:
        backend_resp = alice["be"].submit_sync_batch(batch)
        assert backend_resp.results[0].status.value == "SETTLED"
        # Client restarts/recovers and calls synchronize(): fetches prior batch status via GET /sync-compat/{batch_id}
        recovered_resp = alice["engine"].synchronize(alice["wallet_id"])
        assert recovered_resp is not None
        assert recovered_resp.batch_id == batch.batch_id
        assert alice["engine"].get_transaction_details(out_drop.transaction.transaction_id).transaction.status == TransactionStatus.SETTLED
        assert alice["engine"].recover_wallet(alice["wallet_id"]).consistency_ok is True

        # 16: Conflicting offline transaction (reuse same spend_seq=1 via direct signed tx tampering / fork)
        signed_tx_1 = alice["engine"].get_transaction_details(out_drop.transaction.transaction_id).transaction.metadata["signed_tx"]
        fork_signed_tx = dict(signed_tx_1)
        fork_payload = dict(signed_tx_1["payload"])
        fork_payload["tx_id"] = "TXN-FORK-DOUBLE-SPEND"
        fork_payload["nonce"] = "nonce-fork-0123456789abcdef"
        # Sign fork_payload using Alice's keystore at spend_seq=1 (simulating cloned device state)
        from offlinecash_security.schemas import OfflineTransactionPayload

        binding = alice["sec"].get_local_device_binding(alice["wallet_id"])
        priv = alice["sec"].keystore._decrypt_private_key(binding["kid"])
        fork_obj = OfflineTransactionPayload.model_validate(fork_payload)
        fork_signed_tx["payload"] = fork_payload
        fork_signed_tx["signature_b64"] = sign_payload(priv, "OFFLINE_TX", fork_obj)

        headers_signed = alice["sec"].sign_api_headers(
            wallet_id=alice["wallet_id"],
            method="POST",
            path="/api/v1/transactions/offline/sync-compat",
            body_bytes=b"",
        )
        # Submit via HttpBackendAdapter to ensure double-spend conflict is REJECTED by backend
        from offline_wallet.integrations.backend_interface import SyncBatchRequest, SyncTransactionItem

        conflict_batch = SyncBatchRequest(
            batch_id="BATCH-CONFLICT-001",
            wallet_id=alice["wallet_id"],
            idempotency_key="BATCH-CONFLICT-001",
            transactions=[
                SyncTransactionItem(
                    transaction_id="TXN-FORK-DOUBLE-SPEND",
                    direction="OUTGOING",
                    sender_wallet_id=alice["wallet_id"],
                    receiver_wallet_id=bob["wallet_id"],
                    amount=Decimal("100.00"),
                    currency="INR",
                    status=TransactionStatus.SIGNED,
                    created_at=datetime.now(timezone.utc),
                    metadata={"signed_tx": fork_signed_tx},
                )
            ],
        )
        conflict_resp = alice["be"].submit_sync_batch(conflict_batch)
        assert conflict_resp.results[0].status.value == "REJECTED"
        assert "double" in (conflict_resp.results[0].reason or "").lower() or "seq" in (conflict_resp.results[0].reason or "").lower()

        # Bob's authoritative balance remains 10,000 minor (₹100.00) — never double-credited!
        bob_bal = client.get(f"/api/v1/wallets/{bob['wallet_id']}/balance", headers=bob["headers"]).json()
        assert bob_bal["available_minor"] == 10_000
    finally:
        alice["engine"].close()
        alice["sec"].close()
        bob["engine"].close()
        bob["sec"].close()


def test_two_thousand_allowance_enforces_five_hundred_transaction_cap(env) -> None:
    alice = _setup_user_wallet(env, name="allowance_cap_500", deposit_minor=300_000)
    try:
        payload = alice["be"].reserve_allowance(
            wallet_id=alice["wallet_id"],
            max_total_minor=200_000,
            max_tx_minor=50_000,
            ttl_seconds=3600,
            idempotency_key="allowance-cap-500",
        )
        allowance = alice["engine"].grant_offline_allowance(payload)
        assert allowance.authorised_amount == Decimal("2000.00")

        with pytest.raises(SigningError):
            alice["engine"].create_outgoing_transaction(
                alice["wallet_id"], "wal-cap-recipient", Decimal("500.01")
            )
        assert alice["engine"].get_available_allowance(alice["wallet_id"]) == Decimal("2000.00")

        at_cap = alice["engine"].create_outgoing_transaction(
            alice["wallet_id"], "wal-cap-recipient", Decimal("500.00")
        )
        assert at_cap.transaction.status == TransactionStatus.SIGNED
        assert alice["engine"].get_available_allowance(alice["wallet_id"]) == Decimal("1500.00")
    finally:
        alice["engine"].close()
        alice["sec"].close()


def test_wallet_agent_http_bridge_end_to_end(env, tmp_path: Path) -> None:
    """Tests the /wallet/v1/* FastAPI service used by frontend HttpOfflineCashAdapter."""
    client: TestClient = env["client"]

    # Register Alice & Bob on backend
    reg_a = client.post(
        "/api/v1/auth/register",
        json={"email": "agent_a@example.com", "full_name": "Agent A", "password": "StrongPassword123!"},
    ).json()
    headers_a = {"Authorization": f"Bearer {reg_a['access_token']}"}
    wal_a = client.post("/api/v1/wallets", json={"currency": "INR"}, headers=headers_a).json()["id"]
    link_a = client.post(
        "/api/v1/bank/accounts/link",
        json={
            "wallet_id": wal_a,
            "external_account_ref": "ext-agent-a",
            "account_number_last4": "1111",
            "bank_name": "Test Bank",
            "routing_code": "SBIN0001",
        },
        headers=headers_a,
    ).json()
    client.post(
        "/api/v1/bank/deposit",
        json={
            "linked_bank_account_id": link_a["id"],
            "amount_minor": 50_000,
            "currency": "INR",
            "idempotency_key": "dep-agent-a",
        },
        headers=headers_a,
    )

    reg_b = client.post(
        "/api/v1/auth/register",
        json={"email": "agent_b@example.com", "full_name": "Agent B", "password": "StrongPassword123!"},
    ).json()
    headers_b = {"Authorization": f"Bearer {reg_b['access_token']}"}
    wal_b = client.post("/api/v1/wallets", json={"currency": "INR"}, headers=headers_b).json()["id"]

    agent_a_wallet_db = tmp_path / "agent_a_w.db"
    agent_a_security_db = tmp_path / "agent_a_s.db"
    agent_b_wallet_db = tmp_path / "agent_b_w.db"
    agent_b_security_db = tmp_path / "agent_b_s.db"
    agent_a = create_wallet_agent_app(
        wallet_db_path=agent_a_wallet_db,
        security_db_path=agent_a_security_db,
        master_passphrase="agent-a-strong-passphrase-123",
        backend_client=client,
    )
    agent_b = create_wallet_agent_app(
        wallet_db_path=agent_b_wallet_db,
        security_db_path=agent_b_security_db,
        master_passphrase="agent-b-strong-passphrase-123",
        backend_client=client,
    )

    with TestClient(agent_a) as ca, TestClient(agent_b) as cb:
        # Bind sessions & create local wallets
        assert ca.post("/wallet/v1/session", json={"access_token": reg_a["access_token"], "refresh_token": reg_a["refresh_token"]}).status_code == 200
        assert cb.post("/wallet/v1/session", json={"access_token": reg_b["access_token"], "refresh_token": reg_b["refresh_token"]}).status_code == 200

        assert ca.post("/wallet/v1/wallets", json={"wallet_id": wal_a, "currency": "INR", "owner_id": reg_a["user"]["id"]}).status_code == 201
        assert cb.post("/wallet/v1/wallets", json={"wallet_id": wal_b, "currency": "INR", "owner_id": reg_b["user"]["id"]}).status_code == 201

        # Provision devices (private keys stay inside each agent's EncryptedKeyStore)
        dev_a = ca.post("/wallet/v1/devices/provision", json={"wallet_id": wal_a}).json()
        assert "private" not in str(dev_a).lower()
        cb.post("/wallet/v1/devices/provision", json={"wallet_id": wal_b})

        # Reserve ₹250.00 allowance on Alice's agent -> Decimal strings serialized without floats!
        allow_res = ca.post(
            f"/wallet/v1/wallets/{wal_a}/allowances/reserve",
            json={"max_total_minor": 25_000, "max_tx_minor": 25_000},
        )
        assert allow_res.status_code == 201, allow_res.text
        assert allow_res.json()["authorised_amount"] == "250.00"

        # Send ₹125.00 offline from Alice -> Bob via QR envelope
        out_res = ca.post(
            "/wallet/v1/transactions/outgoing",
            json={
                "sender_wallet_id": wal_a,
                "receiver_wallet_id": wal_b,
                "amount": "125.00",
                "currency": "INR",
                "transport_channel": "QR",
            },
        )
        assert out_res.status_code == 201, out_res.text
        tx_id = out_res.json()["transaction"]["transaction_id"]

        env_res = ca.get(f"/wallet/v1/transactions/{tx_id}/envelope")
        assert env_res.status_code == 200
        envelope = env_res.json()
        assert envelope["amount"] == "125.00"

        # Bob imports incoming envelope -> PROVISIONAL -> confirm -> OFFLINE_ACCEPTED -> sync
        inc_res = cb.post(f"/wallet/v1/wallets/{wal_b}/transactions/incoming", json=envelope)
        assert inc_res.status_code == 200, inc_res.text
        assert inc_res.json()["accepted"] is True
        assert inc_res.json()["status"] == "PROVISIONAL"

        assert cb.post(f"/wallet/v1/wallets/{wal_b}/transactions/{tx_id}/confirm").json()["status"] == "OFFLINE_ACCEPTED"
        receiver_transactions = cb.get(f"/wallet/v1/wallets/{wal_b}/transactions").json()
        assert any(
            tx["transaction_id"] == tx_id and tx["status"] == "OFFLINE_ACCEPTED"
            for tx in receiver_transactions
        )
        receiver_queue = cb.get(f"/wallet/v1/wallets/{wal_b}/sync/queue").json()
        assert any(
            item["transaction_id"] == tx_id
            and item["queue_type"] == "SYNC"
            and item["queue_status"] == "PENDING"
            for item in receiver_queue
        )

        sync_a = ca.post(f"/wallet/v1/wallets/{wal_a}/sync")
        assert sync_a.status_code == 200, sync_a.text
        assert sync_a.json()["results"][0]["status"] == "SETTLED"

        sync_b = cb.post(f"/wallet/v1/wallets/{wal_b}/sync")
        assert sync_b.status_code == 200, sync_b.text
        assert sync_b.json()["results"][0]["status"] == "SETTLED"

        # Check updated authoritative backend balance
        b_bal = client.get(f"/api/v1/wallets/{wal_b}/balance", headers=headers_b).json()
        assert b_bal["available_minor"] == 12_500
        b_local = cb.get(f"/wallet/v1/wallets/{wal_b}").json()
        assert b_local["settled_incoming_total"] == "125.00"
        assert b_local["total_incoming_provisional"] == "0.00"
        receiver_status = cb.get(f"/wallet/v1/wallets/{wal_b}/sync/status").json()
        assert receiver_status["last_sync_at"] is not None
        assert receiver_status["pending_sync_count"] == 0
        receiver_transactions = cb.get(f"/wallet/v1/wallets/{wal_b}/transactions").json()
        assert any(tx["transaction_id"] == tx_id and tx["status"] == "SETTLED" for tx in receiver_transactions)

    restarted_agent = create_wallet_agent_app(
        wallet_db_path=agent_a_wallet_db,
        security_db_path=agent_a_security_db,
        master_passphrase="agent-a-strong-passphrase-123",
        backend_client=client,
    )
    with TestClient(restarted_agent) as restarted_client:
        session = restarted_client.post(
            "/wallet/v1/session",
            json={"access_token": reg_a["access_token"], "refresh_token": reg_a["refresh_token"]},
        )
        assert session.status_code == 200, session.text
        restarted_wallet = restarted_client.get(f"/wallet/v1/wallets/{wal_a}").json()
        restarted_allowances = restarted_client.get(
            f"/wallet/v1/wallets/{wal_a}/allowances"
        ).json()
        assert restarted_wallet["authorised_offline_allowance"] == "250.00"
        assert restarted_wallet["available_offline_balance"] == "125.00"
        assert restarted_allowances[0]["remaining_amount"] == "125.00"
        assert restarted_wallet["last_sync_at"] is not None
        sender_transactions = restarted_client.get(
            f"/wallet/v1/wallets/{wal_a}/transactions"
        ).json()
        assert any(tx["transaction_id"] == tx_id and tx["status"] == "SETTLED" for tx in sender_transactions)
        sender_queue = restarted_client.get(
            f"/wallet/v1/wallets/{wal_a}/sync/queue"
        ).json()
        assert any(
            item["transaction_id"] == tx_id
            and item["queue_type"] == "SYNC"
            and item["queue_status"] == "COMPLETED"
            for item in sender_queue
        )

    restarted_receiver = create_wallet_agent_app(
        wallet_db_path=agent_b_wallet_db,
        security_db_path=agent_b_security_db,
        master_passphrase="agent-b-strong-passphrase-123",
        backend_client=client,
    )
    with TestClient(restarted_receiver) as restarted_client:
        session = restarted_client.post(
            "/wallet/v1/session",
            json={"access_token": reg_b["access_token"], "refresh_token": reg_b["refresh_token"]},
        )
        assert session.status_code == 200, session.text
        receiver_transactions = restarted_client.get(
            f"/wallet/v1/wallets/{wal_b}/transactions"
        ).json()
        assert any(tx["transaction_id"] == tx_id and tx["status"] == "SETTLED" for tx in receiver_transactions)
        receiver_status = restarted_client.get(
            f"/wallet/v1/wallets/{wal_b}/sync/status"
        ).json()
        assert receiver_status["last_sync_at"] is not None
        receiver_queue = restarted_client.get(
            f"/wallet/v1/wallets/{wal_b}/sync/queue"
        ).json()
        assert any(
            item["transaction_id"] == tx_id
            and item["queue_type"] == "SYNC"
            and item["queue_status"] == "COMPLETED"
            for item in receiver_queue
        )
