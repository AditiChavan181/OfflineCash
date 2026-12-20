"""Integration tests for Bluetooth offline payment transport across WalletEngine, Security, and Backend."""

from __future__ import annotations

from decimal import Decimal
import json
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
    Path(__file__).resolve().parent,
):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from offline_wallet.exceptions import ValidationError  # noqa: E402
from offline_wallet.models.transaction import TransactionStatus, TransportChannel  # noqa: E402
from integration.communication_adapter import WebCommunicationAdapter  # noqa: E402
from test_e2e_integration import _setup_user_wallet, env  # noqa: F401,E402


def test_bluetooth_offline_exchange_tamper_duplicate_interruption_and_sync(env) -> None:  # noqa: F811
    client: TestClient = env["client"]
    alice = _setup_user_wallet(env, name="alice_ble", deposit_minor=100_000)
    bob = _setup_user_wallet(env, name="bob_ble", deposit_minor=0)

    try:
        alice["be"].sync_issuer_keys()
        bob["be"].sync_issuer_keys()
        bob["be"].cache_peer_device_public_key(alice["device"].device_id)

        # Two consecutive allowance reservations via real HttpBackendAdapter verify fresh nonces work E2E
        allow_1 = alice["be"].reserve_allowance(
            wallet_id=alice["wallet_id"],
            max_total_minor=30_000,
            max_tx_minor=20_000,
            idempotency_key=f"ble-allow-1-{uuid.uuid4().hex}",
        )
        allow_2 = alice["be"].reserve_allowance(
            wallet_id=alice["wallet_id"],
            max_total_minor=10_000,
            max_tx_minor=10_000,
            idempotency_key=f"ble-allow-2-{uuid.uuid4().hex}",
        )
        alice["engine"].grant_offline_allowance(allow_1)
        alice["engine"].grant_offline_allowance(allow_2)

        # Mocked Bluetooth GATT byte relay capturing transmitted OCBLE1/JSON frames
        ble_frames: list[str] = []

        def _mock_ble_relay(envelope) -> bool:
            ble_frames.append(WebCommunicationAdapter.encode_bluetooth_payload(envelope))
            return True

        ble_comm = WebCommunicationAdapter(bluetooth_sender=_mock_ble_relay)

        # Outgoing offline payment over BLUETOOTH
        out_res = alice["engine"].create_outgoing_transaction(
            sender_wallet_id=alice["wallet_id"],
            receiver_wallet_id=bob["wallet_id"],
            amount=Decimal("150.00"),
            currency="INR",
            description="Offline Bluetooth payment",
            transport_channel=TransportChannel.BLUETOOTH,
            idempotency_key="ble-idemp-tx-1",
        )
        tx = out_res.transaction
        assert tx.status == TransactionStatus.SIGNED  # Never settled locally!

        envelope = alice["engine"].prepare_outgoing_envelope(
            tx.transaction_id, channel=TransportChannel.BLUETOOTH
        )
        receipt = ble_comm.send_transaction(envelope)
        assert receipt.delivered is True
        assert receipt.channel == TransportChannel.BLUETOOTH
        assert len(ble_frames) == 1

        alice_after_send = alice["engine"].record_delivery_receipt(receipt)
        assert alice_after_send.status == TransactionStatus.DELIVERED  # Still NOT settled

        # Receiver decodes Bluetooth packet & ingests through real SecurityInterface verification
        incoming_payload = WebCommunicationAdapter.parse_bluetooth_payload(ble_frames[0])
        assert incoming_payload.channel == TransportChannel.BLUETOOTH
        bob_ingest = bob["engine"].process_incoming_transaction(bob["wallet_id"], incoming_payload)
        assert bob_ingest.accepted is True
        assert bob_ingest.status == TransactionStatus.PROVISIONAL

        bob["engine"].confirm_incoming_transaction(bob["wallet_id"], tx.transaction_id)
        bob_state = bob["engine"].get_wallet_state(bob["wallet_id"])
        assert bob_state.available_offline_balance == Decimal("0.00")  # Provisional NOT spendable!
        assert bob_state.total_incoming_provisional == Decimal("150.00")

        # Duplicate Bluetooth delivery -> idempotent, zero double credit
        dup_ingest = bob["engine"].process_incoming_transaction(bob["wallet_id"], incoming_payload)
        assert dup_ingest.is_duplicate is True
        assert bob["engine"].get_wallet_state(bob["wallet_id"]).total_incoming_provisional == Decimal("150.00")

        # Tampered Bluetooth payload amount -> rejected fail-closed (payload_hash mismatch AND cryptographic signature mismatch)
        tampered_dict = json.loads(ble_frames[0])
        tampered_dict["transaction_id"] = "TXN-BLE-TAMPERED-001"
        tampered_dict["amount"] = "250.00"
        tampered_payload = WebCommunicationAdapter.parse_bluetooth_payload(json.dumps(tampered_dict))
        with pytest.raises(ValidationError, match="Payload hash mismatch"):
            bob["engine"].process_incoming_transaction(bob["wallet_id"], tampered_payload)

        # Even if attacker strips payload_hash to bypass hash check, Ed25519 signature verification rejects it
        tampered_no_hash = dict(tampered_dict)
        tampered_no_hash.pop("payload_hash", None)
        tampered_no_hash_payload = WebCommunicationAdapter.parse_bluetooth_payload(
            json.dumps(tampered_no_hash)
        )
        tampered_sig_res = bob["engine"].process_incoming_transaction(
            bob["wallet_id"], tampered_no_hash_payload
        )
        assert tampered_sig_res.accepted is False
        assert tampered_sig_res.status == TransactionStatus.REJECTED

        # Invalid signature over Bluetooth -> rejected fail-closed (using a fresh wallet/tx without triggering payload_hash)
        bob_fresh = _setup_user_wallet(env, name="bob_ble_badsig", deposit_minor=0)
        try:
            bob_fresh["be"].sync_issuer_keys()
            bob_fresh["be"].cache_peer_device_public_key(alice["device"].device_id)
            out_res_bad = alice["engine"].create_outgoing_transaction(
                sender_wallet_id=alice["wallet_id"],
                receiver_wallet_id=bob_fresh["wallet_id"],
                amount=Decimal("25.00"),
                currency="INR",
                transport_channel=TransportChannel.BLUETOOTH,
                idempotency_key="ble-idemp-badsig-1",
            )
            env_bad = alice["engine"].prepare_outgoing_envelope(
                out_res_bad.transaction.transaction_id, channel=TransportChannel.BLUETOOTH
            )
            bad_sig_dict = json.loads(WebCommunicationAdapter.encode_bluetooth_payload(env_bad))
            bad_sig_dict["signature"] = "A" * 88
            bad_sig_dict["metadata"]["signed_tx"]["signature_b64"] = "A" * 88
            bad_sig_payload = WebCommunicationAdapter.parse_bluetooth_payload(json.dumps(bad_sig_dict))
            bad_sig_res = bob_fresh["engine"].process_incoming_transaction(
                bob_fresh["wallet_id"], bad_sig_payload
            )
            assert bad_sig_res.accepted is False
            assert bad_sig_res.status == TransactionStatus.REJECTED
        finally:
            bob_fresh["engine"].close()
            bob_fresh["be"].close()
            bob_fresh["sec"].close()

        # Interrupted Bluetooth transfer -> voucher stays SIGNED and can fall back to QR without double debit
        interrupted_comm = WebCommunicationAdapter(bluetooth_sender=lambda _env: False)
        out_res_2 = alice["engine"].create_outgoing_transaction(
            sender_wallet_id=alice["wallet_id"],
            receiver_wallet_id=bob["wallet_id"],
            amount=Decimal("50.00"),
            currency="INR",
            transport_channel=TransportChannel.BLUETOOTH,
            idempotency_key="ble-idemp-tx-2",
        )
        env_2 = alice["engine"].prepare_outgoing_envelope(
            out_res_2.transaction.transaction_id, channel=TransportChannel.BLUETOOTH
        )
        failed_rcpt = interrupted_comm.send_transaction(env_2)
        assert failed_rcpt.delivered is False
        alice["engine"].record_delivery_receipt(failed_rcpt)

        # Fallback to QR for tx 2 + SMS still works unaffected
        qr_env_2 = alice["engine"].prepare_outgoing_envelope(
            out_res_2.transaction.transaction_id, channel=TransportChannel.QR
        )
        qr_payload_2 = WebCommunicationAdapter.parse_qr_payload(
            WebCommunicationAdapter.encode_qr_payload(qr_env_2)
        )
        bob_qr_in = bob["engine"].process_incoming_transaction(bob["wallet_id"], qr_payload_2)
        assert bob_qr_in.accepted is True

        sms_text_2 = WebCommunicationAdapter.encode_sms_payload(qr_env_2)
        sms_parsed = WebCommunicationAdapter.parse_sms_payload(sms_text_2)
        assert sms_parsed.transaction_id == out_res_2.transaction.transaction_id

        # Connectivity returns -> synchronize with backend -> both Bluetooth & QR fallback settle!
        sync_resp = alice["engine"].synchronize(alice["wallet_id"])
        statuses = {r.transaction_id: r.status for r in sync_resp.results}
        assert statuses[tx.transaction_id] == TransactionStatus.SETTLED
        assert statuses[out_res_2.transaction.transaction_id] == TransactionStatus.SETTLED

        bob_bal = client.get(f"/api/v1/wallets/{bob['wallet_id']}/balance", headers=bob["headers"]).json()
        assert bob_bal["available_minor"] == 20_000  # ₹150 + ₹50 settled on backend ledger
    finally:
        alice["engine"].close()
        alice["be"].close()
        alice["sec"].close()
        bob["engine"].close()
        bob["be"].close()
        bob["sec"].close()
