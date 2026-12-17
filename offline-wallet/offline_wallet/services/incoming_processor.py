"""Incoming offline transaction validation, deduplication, verification, and provisional storage."""

from datetime import datetime
from decimal import Decimal
from typing import Any, Optional

from pydantic import ValidationError as PydanticValidationError

from offline_wallet.core.balance_manager import BalanceManager
from offline_wallet.core.transaction_manager import TransactionManager, compute_payload_hash
from offline_wallet.database.connection import DatabaseConnectionManager
from offline_wallet.database.repositories.transaction_repository import TransactionRepository
from offline_wallet.database.repositories.wallet_repository import WalletRepository
from offline_wallet.exceptions import ConflictError, ValidationError, WalletInactiveError
from offline_wallet.integrations.communication_interface import IncomingTransportPayload
from offline_wallet.integrations.security_interface import SecurityInterface, VerificationRequest
from offline_wallet.models._money import utc_now
from offline_wallet.models.sync import QueueType
from offline_wallet.models.transaction import (
    IncomingTransactionResult,
    TransactionDirection,
    TransactionRecord,
    TransactionStatus,
)
from offline_wallet.models.wallet import WalletStatus
from offline_wallet.services.transaction_queue import TransactionQueue


class IncomingProcessor:
    """Processes incoming transactions from QR, Bluetooth, NFC, or SMS transports."""

    def __init__(
        self,
        db: DatabaseConnectionManager,
        wallet_repo: WalletRepository,
        txn_repo: TransactionRepository,
        txn_manager: TransactionManager,
        balance_manager: BalanceManager,
        queue: TransactionQueue,
        security: SecurityInterface,
        *,
        max_single_transaction_amount: Optional[Decimal] = None,
    ) -> None:
        self._db = db
        self._wallet_repo = wallet_repo
        self._txn_repo = txn_repo
        self._txn_manager = txn_manager
        self._balance_manager = balance_manager
        self._queue = queue
        self._security = security
        self._max_single_amount = max_single_transaction_amount

    def process_incoming_transaction(
        self,
        wallet_id: str,
        payload: IncomingTransportPayload | dict[str, Any],
        *,
        now: Optional[datetime] = None,
    ) -> IncomingTransactionResult:
        """Validate, deduplicate, verify, and provisionally record an incoming transaction."""
        current_time = now or utc_now()

        if isinstance(payload, dict):
            try:
                parsed = IncomingTransportPayload.model_validate(payload)
            except PydanticValidationError as exc:
                raise ValidationError(f"Invalid incoming transaction payload: {exc}") from exc
        elif isinstance(payload, IncomingTransportPayload):
            parsed = payload
        else:
            raise ValidationError("Payload must be an IncomingTransportPayload or dict")

        if parsed.receiver_wallet_id != wallet_id:
            raise ValidationError(
                f"Incoming transaction receiver '{parsed.receiver_wallet_id}' "
                f"does not match local wallet '{wallet_id}'"
            )
        if parsed.sender_wallet_id == parsed.receiver_wallet_id:
            raise ValidationError("Sender and receiver wallet IDs must be different")

        # Fast duplicate check + wallet/constraint validation before external signature verification.
        with self._db.read_session() as conn:
            existing = self._txn_repo.get(conn, parsed.transaction_id)
            if existing is not None:
                return self._handle_duplicate(existing, parsed)

            wallet = self._wallet_repo.get_required(conn, wallet_id)
            if wallet.status != WalletStatus.ACTIVE:
                raise WalletInactiveError(f"Wallet '{wallet_id}' is {wallet.status.value}")
            if parsed.currency != wallet.currency:
                raise ValidationError(
                    f"Incoming currency '{parsed.currency}' does not match wallet currency '{wallet.currency}'"
                )
            if (
                self._max_single_amount is not None
                and parsed.amount > self._max_single_amount
            ):
                raise ValidationError(
                    f"Incoming amount {parsed.amount:.2f} exceeds maximum offline limit "
                    f"{self._max_single_amount:.2f}"
                )

        computed_hash = compute_payload_hash(
            transaction_id=parsed.transaction_id,
            sender_wallet_id=parsed.sender_wallet_id,
            receiver_wallet_id=parsed.receiver_wallet_id,
            amount=parsed.amount,
            currency=parsed.currency,
            created_at=parsed.created_at,
            expires_at=parsed.expires_at,
        )
        if parsed.payload_hash is not None and parsed.payload_hash != computed_hash:
            raise ValidationError(
                f"Payload hash mismatch for incoming transaction '{parsed.transaction_id}'"
            )

        # Check expiry before accepting funds.
        if parsed.expires_at is not None and parsed.expires_at <= current_time:
            return self._record_rejected_or_expired(
                wallet_id=wallet_id,
                parsed=parsed,
                payload_hash=computed_hash,
                status=TransactionStatus.EXPIRED,
                reason="Incoming transaction has expired",
                now=current_time,
            )

        # Verify cryptographic signature via the external SecurityInterface.
        verification = self._security.verify_transaction_signature(
            VerificationRequest(
                transaction_id=parsed.transaction_id,
                sender_wallet_id=parsed.sender_wallet_id,
                receiver_wallet_id=parsed.receiver_wallet_id,
                amount=parsed.amount,
                currency=parsed.currency,
                created_at=parsed.created_at,
                expires_at=parsed.expires_at,
                signature=parsed.signature,
                signer_device_id=parsed.signer_device_id,
                payload_hash=computed_hash,
                metadata=parsed.metadata,
            )
        )
        if not verification.is_valid:
            reason = verification.reason or "Signature verification failed"
            return self._record_rejected_or_expired(
                wallet_id=wallet_id,
                parsed=parsed,
                payload_hash=computed_hash,
                status=TransactionStatus.REJECTED,
                reason=reason,
                now=current_time,
            )

        # Store atomically as PROVISIONAL (never immediately spendable!).
        with self._db.atomic_transaction() as conn:
            existing = self._txn_repo.get(conn, parsed.transaction_id)
            if existing is not None:
                return self._handle_duplicate(existing, parsed)

            wallet = self._wallet_repo.get_required(conn, wallet_id)
            if wallet.status != WalletStatus.ACTIVE:
                raise WalletInactiveError(f"Wallet '{wallet_id}' is {wallet.status.value}")

            txn = TransactionRecord(
                transaction_id=parsed.transaction_id,
                wallet_id=wallet_id,
                direction=TransactionDirection.INCOMING,
                sender_wallet_id=parsed.sender_wallet_id,
                receiver_wallet_id=parsed.receiver_wallet_id,
                amount=parsed.amount,
                currency=parsed.currency,
                description=parsed.description,
                status=TransactionStatus.PROVISIONAL,
                transport_channel=parsed.channel,
                payload_hash=computed_hash,
                signature=parsed.signature,
                signer_device_id=verification.verified_device_id or parsed.signer_device_id,
                signed_at=parsed.signed_at,
                expires_at=parsed.expires_at,
                metadata=parsed.metadata,
                created_at=current_time,
                updated_at=current_time,
            )
            created = self._txn_manager.create_with_initial_history(
                conn,
                txn,
                reason=f"Verified incoming transaction via {parsed.channel.value}; stored as provisional",
                actor="INCOMING_PROCESSOR",
            )
            self._balance_manager.credit_incoming_provisional(
                conn, wallet_id, parsed.amount
            )
            self._queue.enqueue(conn, created, QueueType.SYNC, priority=100)

        return IncomingTransactionResult(
            transaction=created,
            accepted=True,
            is_duplicate=False,
            status=TransactionStatus.PROVISIONAL,
            reason="Incoming transaction verified and awaiting local confirmation",
        )

    @staticmethod
    def _handle_duplicate(
        existing: TransactionRecord, parsed: IncomingTransportPayload
    ) -> IncomingTransactionResult:
        if (
            existing.sender_wallet_id != parsed.sender_wallet_id
            or existing.receiver_wallet_id != parsed.receiver_wallet_id
            or existing.amount != parsed.amount
            or existing.currency != parsed.currency
        ):
            raise ConflictError(
                f"Conflicting duplicate payload detected for transaction '{parsed.transaction_id}'"
            )
        return IncomingTransactionResult(
            transaction=existing,
            accepted=existing.status
            not in {TransactionStatus.REJECTED, TransactionStatus.EXPIRED},
            is_duplicate=True,
            status=existing.status,
            reason=f"Duplicate transaction '{parsed.transaction_id}' ignored",
        )

    def _record_rejected_or_expired(
        self,
        *,
        wallet_id: str,
        parsed: IncomingTransportPayload,
        payload_hash: str,
        status: TransactionStatus,
        reason: str,
        now: datetime,
    ) -> IncomingTransactionResult:
        with self._db.atomic_transaction() as conn:
            existing = self._txn_repo.get(conn, parsed.transaction_id)
            if existing is not None:
                return self._handle_duplicate(existing, parsed)

            txn = TransactionRecord(
                transaction_id=parsed.transaction_id,
                wallet_id=wallet_id,
                direction=TransactionDirection.INCOMING,
                sender_wallet_id=parsed.sender_wallet_id,
                receiver_wallet_id=parsed.receiver_wallet_id,
                amount=parsed.amount,
                currency=parsed.currency,
                description=parsed.description,
                status=status,
                transport_channel=parsed.channel,
                payload_hash=payload_hash,
                signature=parsed.signature,
                signer_device_id=parsed.signer_device_id,
                signed_at=parsed.signed_at,
                expires_at=parsed.expires_at,
                failure_reason=reason,
                metadata=parsed.metadata,
                created_at=now,
                updated_at=now,
            )
            recorded = self._txn_manager.create_with_initial_history(
                conn,
                txn,
                reason=reason,
                actor="INCOMING_PROCESSOR",
            )
        return IncomingTransactionResult(
            transaction=recorded,
            accepted=False,
            is_duplicate=False,
            status=status,
            reason=reason,
        )

    def confirm_incoming_transaction(
        self,
        wallet_id: str,
        transaction_id: str,
        *,
        now: Optional[datetime] = None,
    ) -> TransactionRecord:
        """Locally accept a verified PROVISIONAL incoming transaction (still non-spendable until settled)."""
        current_time = now or utc_now()
        with self._db.atomic_transaction() as conn:
            txn = self._txn_repo.get_required(conn, transaction_id)
            if txn.wallet_id != wallet_id or txn.direction != TransactionDirection.INCOMING:
                raise ValidationError(
                    f"Transaction '{transaction_id}' is not an incoming transaction for wallet '{wallet_id}'"
                )
            if txn.status == TransactionStatus.OFFLINE_ACCEPTED:
                return txn
            if txn.expires_at is not None and txn.expires_at <= current_time:
                self._balance_manager.clear_incoming_provisional(conn, wallet_id, txn.amount)
                return self._txn_manager.transition_status(
                    conn,
                    transaction_id,
                    TransactionStatus.EXPIRED,
                    reason="Incoming transaction expired before local confirmation",
                    actor="INCOMING_PROCESSOR",
                    updates={"failure_reason": "Transaction expired before local confirmation"},
                )

            return self._txn_manager.transition_status(
                conn,
                transaction_id,
                TransactionStatus.OFFLINE_ACCEPTED,
                reason="Receiver confirmed incoming offline payment locally",
                actor="USER",
            )

    def reject_incoming_transaction(
        self,
        wallet_id: str,
        transaction_id: str,
        *,
        reason: str = "Rejected locally by receiver",
    ) -> TransactionRecord:
        """Decline a provisional incoming transaction and remove it from provisional totals."""
        with self._db.atomic_transaction() as conn:
            txn = self._txn_repo.get_required(conn, transaction_id)
            if txn.wallet_id != wallet_id or txn.direction != TransactionDirection.INCOMING:
                raise ValidationError(
                    f"Transaction '{transaction_id}' is not an incoming transaction for wallet '{wallet_id}'"
                )
            if txn.status == TransactionStatus.REJECTED:
                return txn

            updated = self._txn_manager.transition_status(
                conn,
                transaction_id,
                TransactionStatus.REJECTED,
                reason=reason,
                actor="USER",
                updates={"failure_reason": reason},
            )
            self._balance_manager.clear_incoming_provisional(conn, wallet_id, txn.amount)
            self._queue.mark_completed(conn, transaction_id, QueueType.SYNC)
            return updated
