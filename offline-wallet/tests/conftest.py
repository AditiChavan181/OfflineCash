"""Shared test doubles and fixtures for offline wallet engine tests."""

from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Optional
import pytest

from offline_wallet import WalletEngine
from offline_wallet.integrations import (
    AllowanceVerificationResult,
    AuthorisedAllowancePayload,
    BackendInterface,
    CommunicationInterface,
    DeliveryReceipt,
    OutgoingTransportEnvelope,
    ReconciliationItem,
    ReconciliationStatus,
    SecurityInterface,
    SignatureRequest,
    SignedTransactionPayload,
    SyncBatchRequest,
    SyncBatchResponse,
    VerificationRequest,
    VerificationResult,
)
from offline_wallet.models.transaction import TransportChannel


class FakeSecurityModule(SecurityInterface):
    """Test double simulating the external security module."""

    def __init__(self) -> None:
        self.fail_signing = False
        self.return_empty_signature = False
        self.fail_verification = False
        self.fail_allowance_verification = False
        self.valid_devices: set[tuple[str, str]] = {
            ("WALLET_ADITI", "DEV_ADITI"),
            ("WALLET_RAHUL", "DEV_RAHUL"),
        }

    def sign_transaction(self, request: SignatureRequest) -> SignedTransactionPayload:
        if self.fail_signing:
            raise RuntimeError("Secure element unavailable")
        if self.return_empty_signature:
            return SignedTransactionPayload(
                transaction_id=request.transaction_id,
                signature="   ",
                signer_device_id="DEV_ADITI",
                signed_at=datetime.now(timezone.utc),
            )
        return SignedTransactionPayload(
            transaction_id=request.transaction_id,
            signature=f"SIG:{request.payload_hash}",
            signer_device_id="DEV_ADITI",
            signed_at=datetime.now(timezone.utc),
            algorithm_hint="TEST_STUB",
        )

    def verify_transaction_signature(self, request: VerificationRequest) -> VerificationResult:
        if self.fail_verification:
            return VerificationResult(is_valid=False, reason="Invalid cryptographic signature")
        expected = f"SIG:{request.payload_hash}"
        if request.signature != expected:
            return VerificationResult(is_valid=False, reason="Signature mismatch")
        return VerificationResult(
            is_valid=True,
            verified_device_id=request.signer_device_id or "DEV_ADITI",
        )

    def verify_device_identity(self, wallet_id: str, device_id: str) -> bool:
        return (wallet_id, device_id) in self.valid_devices

    def verify_allowance_authenticity(
        self,
        allowance_id: str,
        wallet_id: str,
        amount: Decimal,
        currency: str,
        security_proof: Optional[str],
    ) -> AllowanceVerificationResult:
        if self.fail_allowance_verification:
            return AllowanceVerificationResult(is_valid=False, reason="Invalid allowance proof")
        if security_proof == "INVALID_PROOF":
            return AllowanceVerificationResult(is_valid=False, reason="Forged allowance proof")
        return AllowanceVerificationResult(is_valid=True)


class FakeBackendModule(BackendInterface):
    """Test double simulating the backend reconciliation server with idempotency."""

    def __init__(self) -> None:
        self.fail_next_submit = False
        self.drop_response_after_processing = False
        self.reject_transaction_ids: set[str] = set()
        self.dispute_transaction_ids: set[str] = set()
        self.release_allowance_on_reject = True
        self.processed_batches: dict[str, SyncBatchResponse] = {}
        self.submit_call_count = 0
        self.submitted_transaction_ids: list[str] = []
        self.pending_allowances: dict[str, list[AuthorisedAllowancePayload]] = {}

    def submit_sync_batch(self, batch: SyncBatchRequest) -> SyncBatchResponse:
        self.submit_call_count += 1
        if self.fail_next_submit:
            raise ConnectionError("Network timeout reaching backend")

        if batch.batch_id in self.processed_batches:
            return self.processed_batches[batch.batch_id]

        results: list[ReconciliationItem] = []
        for item in batch.transactions:
            self.submitted_transaction_ids.append(item.transaction_id)
            if item.transaction_id in self.reject_transaction_ids:
                results.append(
                    ReconciliationItem(
                        transaction_id=item.transaction_id,
                        status=ReconciliationStatus.REJECTED,
                        backend_reference=f"BE-REJ-{item.transaction_id}",
                        reason="Backend validation rejected transaction",
                        release_allowance=self.release_allowance_on_reject,
                    )
                )
            elif item.transaction_id in self.dispute_transaction_ids:
                results.append(
                    ReconciliationItem(
                        transaction_id=item.transaction_id,
                        status=ReconciliationStatus.DISPUTED,
                        backend_reference=f"BE-DSP-{item.transaction_id}",
                        reason="Conflicting claim detected",
                    )
                )
            else:
                results.append(
                    ReconciliationItem(
                        transaction_id=item.transaction_id,
                        status=ReconciliationStatus.SETTLED,
                        backend_reference=f"BE-SET-{item.transaction_id}",
                        settled_at=datetime.now(timezone.utc),
                    )
                )

        response = SyncBatchResponse(
            batch_id=batch.batch_id,
            wallet_id=batch.wallet_id,
            processed_at=datetime.now(timezone.utc),
            results=results,
        )
        self.processed_batches[batch.batch_id] = response

        if self.drop_response_after_processing:
            self.drop_response_after_processing = False
            raise ConnectionError("Connection reset before client received sync response")

        return response

    def fetch_sync_status(self, wallet_id: str, batch_id: str) -> Optional[SyncBatchResponse]:
        resp = self.processed_batches.get(batch_id)
        if resp is not None and resp.wallet_id == wallet_id:
            return resp
        return None

    def fetch_authorised_allowances(self, wallet_id: str) -> list[AuthorisedAllowancePayload]:
        return self.pending_allowances.pop(wallet_id, [])


class FakeCommunicationModule(CommunicationInterface):
    """Test double simulating QR/BLE/NFC/SMS transport."""

    def __init__(self) -> None:
        self.fail_delivery = False
        self.sent_envelopes: list[OutgoingTransportEnvelope] = []

    def send_transaction(self, envelope: OutgoingTransportEnvelope) -> DeliveryReceipt:
        self.sent_envelopes.append(envelope)
        if self.fail_delivery:
            return DeliveryReceipt(
                transaction_id=envelope.transaction_id,
                channel=envelope.channel,
                delivered=False,
                failure_reason="Bluetooth peer unreachable",
            )
        return DeliveryReceipt(
            transaction_id=envelope.transaction_id,
            channel=envelope.channel if envelope.channel != TransportChannel.UNKNOWN else TransportChannel.QR,
            delivered=True,
            delivered_at=datetime.now(timezone.utc),
        )


@pytest.fixture
def security_double() -> FakeSecurityModule:
    return FakeSecurityModule()


@pytest.fixture
def backend_double() -> FakeBackendModule:
    return FakeBackendModule()


@pytest.fixture
def comm_double() -> FakeCommunicationModule:
    return FakeCommunicationModule()


@pytest.fixture
def db_file(tmp_path: Path) -> Path:
    return tmp_path / "wallet_test.db"


@pytest.fixture
def engine(
    db_file: Path,
    security_double: FakeSecurityModule,
    backend_double: FakeBackendModule,
    comm_double: FakeCommunicationModule,
) -> WalletEngine:
    eng = WalletEngine(
        db_path=db_file,
        security=security_double,
        backend=backend_double,
        communication=comm_double,
    )
    yield eng
    eng.close()
