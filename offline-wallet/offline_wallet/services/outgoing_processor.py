"""Outgoing offline transaction creation, signing, rollback, and delivery tracking."""

from datetime import datetime, timedelta
import sqlite3
from typing import Optional

from offline_wallet.core.balance_manager import BalanceManager
from offline_wallet.core.transaction_manager import (
    TransactionManager,
    compute_payload_hash,
    generate_transaction_id,
)
from offline_wallet.database.connection import DatabaseConnectionManager
from offline_wallet.database.repositories.transaction_repository import TransactionRepository
from offline_wallet.database.repositories.wallet_repository import WalletRepository
from offline_wallet.exceptions import (
    ConflictError,
    SigningError,
    TransactionExpiredError,
    ValidationError,
    WalletInactiveError,
)
from offline_wallet.integrations.communication_interface import (
    DeliveryReceipt,
    OutgoingTransportEnvelope,
)
from offline_wallet.integrations.security_interface import (
    SecurityInterface,
    SignatureRequest,
    SignedTransactionPayload,
)
from offline_wallet.models._money import utc_now
from offline_wallet.models.sync import QueueType
from offline_wallet.models.transaction import (
    CreateOutgoingTransactionRequest,
    OutgoingTransactionResult,
    TransactionDirection,
    TransactionRecord,
    TransactionStatus,
    TransportChannel,
)
from offline_wallet.models.wallet import WalletStatus
from offline_wallet.services.transaction_queue import TransactionQueue

DEFAULT_OFFLINE_TXN_TTL = timedelta(hours=24)


class OutgoingProcessor:
    """Orchestrates outgoing offline transaction lifecycle with atomic rollback."""

    def __init__(
        self,
        db: DatabaseConnectionManager,
        wallet_repo: WalletRepository,
        txn_repo: TransactionRepository,
        txn_manager: TransactionManager,
        balance_manager: BalanceManager,
        queue: TransactionQueue,
        security: SecurityInterface,
    ) -> None:
        self._db = db
        self._wallet_repo = wallet_repo
        self._txn_repo = txn_repo
        self._txn_manager = txn_manager
        self._balance_manager = balance_manager
        self._queue = queue
        self._security = security

    def create_outgoing_transaction(
        self,
        request: CreateOutgoingTransactionRequest,
        *,
        now: Optional[datetime] = None,
    ) -> OutgoingTransactionResult:
        """Create, reserve allowance for, and sign an outgoing offline transaction."""
        current_time = now or utc_now()
        expires_at = request.expires_at
        if expires_at is None:
            ttl = (
                timedelta(seconds=request.ttl_seconds)
                if request.ttl_seconds is not None
                else DEFAULT_OFFLINE_TXN_TTL
            )
            expires_at = current_time + ttl

        if expires_at <= current_time:
            raise ValidationError("Transaction expiry timestamp must be in the future")

        # Phase 1: Validate, check idempotency, reserve allowance, and create CREATED record atomically.
        with self._db.atomic_transaction() as conn:
            if request.idempotency_key:
                existing = self._txn_repo.get_by_idempotency_key(
                    conn, request.idempotency_key
                )
                if existing is not None:
                    if (
                        existing.sender_wallet_id != request.sender_wallet_id
                        or existing.receiver_wallet_id != request.receiver_wallet_id
                        or existing.amount != request.amount
                        or existing.currency != request.currency
                    ):
                        raise ConflictError(
                            f"Idempotency key '{request.idempotency_key}' was already used "
                            f"for a different transaction ('{existing.transaction_id}')"
                        )
                    return OutgoingTransactionResult(
                        transaction=existing,
                        is_duplicate=True,
                        ready_for_delivery=existing.status
                        in {TransactionStatus.SIGNED, TransactionStatus.DELIVERED},
                    )

            wallet = self._wallet_repo.get_required(conn, request.sender_wallet_id)
            if wallet.status != WalletStatus.ACTIVE:
                raise WalletInactiveError(
                    f"Sender wallet '{wallet.wallet_id}' is {wallet.status.value}"
                )
            if request.currency != wallet.currency:
                raise ValidationError(
                    f"Transaction currency '{request.currency}' does not match wallet currency '{wallet.currency}'"
                )

            _, allocations = self._balance_manager.reserve_outgoing_funds(
                conn, wallet.wallet_id, request.amount, now=current_time
            )

            txn_id = generate_transaction_id()
            payload_hash = compute_payload_hash(
                transaction_id=txn_id,
                sender_wallet_id=request.sender_wallet_id,
                receiver_wallet_id=request.receiver_wallet_id,
                amount=request.amount,
                currency=request.currency,
                created_at=current_time,
                expires_at=expires_at,
            )

            primary_allowance_id = allocations[0].allowance_id if allocations else None
            txn = TransactionRecord(
                transaction_id=txn_id,
                idempotency_key=request.idempotency_key,
                wallet_id=wallet.wallet_id,
                direction=TransactionDirection.OUTGOING,
                sender_wallet_id=request.sender_wallet_id,
                receiver_wallet_id=request.receiver_wallet_id,
                amount=request.amount,
                currency=request.currency,
                description=request.description,
                status=TransactionStatus.CREATED,
                allowance_id=primary_allowance_id,
                allowance_allocations=allocations,
                transport_channel=request.transport_channel,
                payload_hash=payload_hash,
                expires_at=expires_at,
                metadata=request.metadata,
                created_at=current_time,
                updated_at=current_time,
            )
            created_txn = self._txn_manager.create_with_initial_history(
                conn,
                txn,
                reason="Outgoing transaction created and allowance reserved; awaiting signing",
                actor="OUTGOING_PROCESSOR",
            )

        # Phase 2: Request signature from external security module outside DB lock.
        sig_request = SignatureRequest(
            transaction_id=created_txn.transaction_id,
            sender_wallet_id=created_txn.sender_wallet_id,
            receiver_wallet_id=created_txn.receiver_wallet_id,
            amount=created_txn.amount,
            currency=created_txn.currency,
            created_at=created_txn.created_at,
            expires_at=created_txn.expires_at,
            payload_hash=payload_hash,
            allowance_id=created_txn.allowance_id,
            metadata=created_txn.metadata,
        )

        try:
            signed_payload = self._security.sign_transaction(sig_request)
            self._validate_signed_payload(created_txn, signed_payload)
        except Exception as exc:
            self._rollback_failed_signing(
                created_txn.transaction_id,
                reason=f"Signing failed: {exc}",
                now=current_time,
            )
            if isinstance(exc, SigningError):
                raise
            raise SigningError(f"Failed to sign transaction '{created_txn.transaction_id}': {exc}") from exc

        # Phase 3: Persist signature, transition CREATED -> SIGNED, and enqueue for delivery & sync.
        phase3_updates: dict[str, object] = {
            "signature": signed_payload.signature,
            "signer_device_id": signed_payload.signer_device_id,
            "signed_at": signed_payload.signed_at,
        }
        if signed_payload.metadata_updates:
            phase3_updates["metadata"] = {
                **created_txn.metadata,
                **signed_payload.metadata_updates,
            }
        with self._db.atomic_transaction() as conn:
            signed_txn = self._txn_manager.transition_status(
                conn,
                created_txn.transaction_id,
                TransactionStatus.SIGNED,
                reason="Transaction signed by security module and ready for delivery",
                actor="SECURITY_INTERFACE",
                updates=phase3_updates,
            )
            self._queue.enqueue(conn, signed_txn, QueueType.DELIVERY, priority=50)
            self._queue.enqueue(conn, signed_txn, QueueType.SYNC, priority=100)

        return OutgoingTransactionResult(
            transaction=signed_txn,
            is_duplicate=False,
            ready_for_delivery=True,
        )

    @staticmethod
    def _validate_signed_payload(
        txn: TransactionRecord, signed_payload: SignedTransactionPayload
    ) -> None:
        if signed_payload is None:
            raise SigningError("Security module returned None instead of SignedTransactionPayload")
        if signed_payload.transaction_id != txn.transaction_id:
            raise SigningError(
                f"Signed payload transaction_id '{signed_payload.transaction_id}' "
                f"does not match '{txn.transaction_id}'"
            )
        if not signed_payload.signature or not signed_payload.signature.strip():
            raise SigningError("Security module returned an empty signature")

    def _rollback_failed_signing(
        self,
        transaction_id: str,
        *,
        reason: str,
        now: datetime,
    ) -> None:
        with self._db.atomic_transaction() as conn:
            txn = self._txn_repo.get_required(conn, transaction_id)
            if txn.status != TransactionStatus.CREATED:
                return
            self._balance_manager.release_outgoing_reservation(
                conn,
                txn.wallet_id,
                txn.amount,
                txn.allowance_allocations,
                decrement_pending=True,
                release_allowance=True,
                now=now,
            )
            self._txn_manager.transition_status(
                conn,
                transaction_id,
                TransactionStatus.REJECTED,
                reason=reason,
                actor="OUTGOING_PROCESSOR",
                updates={"failure_reason": reason},
            )

    def prepare_transport_envelope(
        self,
        transaction_id: str,
        *,
        channel: Optional[TransportChannel] = None,
        now: Optional[datetime] = None,
    ) -> OutgoingTransportEnvelope:
        """Build a signed transport envelope for QR, Bluetooth, NFC, or SMS delivery."""
        current_time = now or utc_now()
        with self._db.read_session() as conn:
            txn = self._txn_repo.get_required(conn, transaction_id)

        if txn.direction != TransactionDirection.OUTGOING:
            raise ValidationError("Only outgoing transactions can be exported for delivery")
        if txn.status not in {TransactionStatus.SIGNED, TransactionStatus.DELIVERED}:
            raise ValidationError(
                f"Transaction '{transaction_id}' in status '{txn.status.value}' is not ready for delivery"
            )
        if txn.expires_at is not None and txn.expires_at <= current_time:
            raise TransactionExpiredError(f"Transaction '{transaction_id}' has expired")
        if not txn.signature or not txn.signed_at or not txn.payload_hash:
            raise ValidationError(f"Transaction '{transaction_id}' is missing signature data")

        return OutgoingTransportEnvelope(
            transaction_id=txn.transaction_id,
            sender_wallet_id=txn.sender_wallet_id,
            receiver_wallet_id=txn.receiver_wallet_id,
            amount=txn.amount,
            currency=txn.currency,
            description=txn.description,
            signature=txn.signature,
            signer_device_id=txn.signer_device_id,
            payload_hash=txn.payload_hash,
            created_at=txn.created_at,
            signed_at=txn.signed_at,
            expires_at=txn.expires_at,
            channel=channel or txn.transport_channel,
            metadata=txn.metadata,
        )

    def record_delivery_receipt(
        self,
        receipt: DeliveryReceipt,
        *,
        now: Optional[datetime] = None,
    ) -> TransactionRecord:
        """Update transaction and delivery queue status from a communication receipt."""
        current_time = now or utc_now()
        with self._db.atomic_transaction() as conn:
            txn = self._txn_repo.get_required(conn, receipt.transaction_id)
            if txn.direction != TransactionDirection.OUTGOING:
                raise ValidationError("Delivery receipts apply only to outgoing transactions")

            if receipt.delivered:
                if txn.status == TransactionStatus.DELIVERED:
                    self._queue.mark_completed(conn, txn.transaction_id, QueueType.DELIVERY)
                    return txn
                delivered_at = receipt.delivered_at or current_time
                updated = self._txn_manager.transition_status(
                    conn,
                    txn.transaction_id,
                    TransactionStatus.DELIVERED,
                    reason=f"Delivered via {receipt.channel.value}",
                    actor="COMMUNICATION_INTERFACE",
                    updates={
                        "delivered_at": delivered_at,
                        "transport_channel": receipt.channel,
                    },
                )
                self._queue.mark_completed(conn, txn.transaction_id, QueueType.DELIVERY)
                return updated

            error_msg = receipt.failure_reason or f"Delivery failed via {receipt.channel.value}"
            self._queue.mark_failed(
                conn,
                txn.transaction_id,
                QueueType.DELIVERY,
                error_msg,
                now=current_time,
            )
            return self._txn_repo.update(
                conn,
                txn.model_copy(update={"failure_reason": error_msg}),
            )
