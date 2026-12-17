"""Primary facade and callable service API for the Offline Cash wallet engine."""

from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional
import uuid

from offline_wallet.core.allowance_manager import AllowanceManager
from offline_wallet.core.balance_manager import BalanceManager
from offline_wallet.core.transaction_manager import (
    INCOMING_PROVISIONAL_STATUSES,
    OUTGOING_PENDING_STATUSES,
    TransactionManager,
)
from offline_wallet.database.connection import DatabaseConnectionManager
from offline_wallet.database.repositories.allowance_repository import AllowanceRepository
from offline_wallet.database.repositories.sync_queue_repository import SyncQueueRepository
from offline_wallet.database.repositories.transaction_repository import TransactionRepository
from offline_wallet.database.repositories.wallet_repository import WalletRepository
from offline_wallet.exceptions import SyncError, ValidationError
from offline_wallet.integrations.backend_interface import (
    AuthorisedAllowancePayload,
    BackendInterface,
    SyncBatchRequest,
    SyncBatchResponse,
)
from offline_wallet.integrations.communication_interface import (
    CommunicationInterface,
    DeliveryReceipt,
    IncomingTransportPayload,
    OutgoingTransportEnvelope,
)
from offline_wallet.integrations.security_interface import SecurityInterface
from offline_wallet.models._money import normalize_money, utc_now
from offline_wallet.models.allowance import GrantAllowanceRequest, OfflineAllowance
from offline_wallet.models.sync import RecoveryReport, SyncQueueItem, SyncStatusSummary
from offline_wallet.models.transaction import (
    CreateOutgoingTransactionRequest,
    IncomingTransactionResult,
    OutgoingTransactionResult,
    TransactionDetail,
    TransactionDirection,
    TransactionRecord,
    TransactionStatus,
    TransportChannel,
)
from offline_wallet.models.wallet import CreateWalletRequest, WalletState
from offline_wallet.services.incoming_processor import IncomingProcessor
from offline_wallet.services.outgoing_processor import OutgoingProcessor
from offline_wallet.services.recovery_manager import RecoveryManager
from offline_wallet.services.sync_manager import SyncManager
from offline_wallet.services.transaction_queue import TransactionQueue


class WalletEngine:
    """Offline-first digital wallet engine orchestrating local persistence,
    allowances, outgoing/incoming transactions, queuing, sync, and recovery.
    """

    def __init__(
        self,
        *,
        db_path: str | Path = "offline_wallet.db",
        security: SecurityInterface,
        backend: Optional[BackendInterface] = None,
        communication: Optional[CommunicationInterface] = None,
        allow_simulated_allowances: bool = True,
        max_single_incoming_amount: Optional[Decimal] = None,
    ) -> None:
        self._db = DatabaseConnectionManager(db_path=db_path)
        self._security = security
        self._backend = backend
        self._communication = communication

        self._wallet_repo = WalletRepository()
        self._allowance_repo = AllowanceRepository()
        self._txn_repo = TransactionRepository()
        self._queue_repo = SyncQueueRepository()

        self._txn_manager = TransactionManager(self._txn_repo)
        self._allowance_manager = AllowanceManager(
            self._wallet_repo,
            self._allowance_repo,
            security,
            allow_simulated_allowances=allow_simulated_allowances,
        )
        self._balance_manager = BalanceManager(
            self._wallet_repo,
            self._allowance_repo,
            self._txn_repo,
            self._allowance_manager,
        )
        self._queue = TransactionQueue(self._queue_repo)
        self._outgoing = OutgoingProcessor(
            self._db,
            self._wallet_repo,
            self._txn_repo,
            self._txn_manager,
            self._balance_manager,
            self._queue,
            security,
        )
        self._incoming = IncomingProcessor(
            self._db,
            self._wallet_repo,
            self._txn_repo,
            self._txn_manager,
            self._balance_manager,
            self._queue,
            security,
            max_single_transaction_amount=max_single_incoming_amount,
        )
        self._sync = SyncManager(
            self._db,
            self._wallet_repo,
            self._txn_repo,
            self._txn_manager,
            self._balance_manager,
            self._allowance_manager,
            self._queue,
            backend=backend,
        )
        self._recovery = RecoveryManager(
            self._db,
            self._wallet_repo,
            self._txn_repo,
            self._txn_manager,
            self._balance_manager,
            self._allowance_manager,
            self._queue,
        )

    @property
    def db(self) -> DatabaseConnectionManager:
        """Expose database connection manager for advanced inspection or testing."""
        return self._db

    def __enter__(self) -> "WalletEngine":
        return self

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:
        self.close()

    def close(self) -> None:
        """Close all underlying SQLite connections."""
        self._db.close()

    # ------------------------------------------------------------------
    # Wallet & Allowance Management
    # ------------------------------------------------------------------

    def create_wallet(
        self,
        wallet_id: str,
        *,
        currency: str = "INR",
        owner_id: Optional[str] = None,
        device_id: Optional[str] = None,
    ) -> WalletState:
        """Initialize and persist a new local wallet."""
        req = CreateWalletRequest(
            wallet_id=wallet_id,
            currency=currency,
            owner_id=owner_id,
            device_id=device_id,
        )
        now = utc_now()
        wallet = WalletState(
            wallet_id=req.wallet_id,
            owner_id=req.owner_id,
            device_id=req.device_id,
            currency=req.currency,
            created_at=now,
            updated_at=now,
        )
        with self._db.atomic_transaction() as conn:
            return self._wallet_repo.create(conn, wallet)

    def get_wallet_state(self, wallet_id: str) -> WalletState:
        """Return the current local wallet state."""
        with self._db.read_session() as conn:
            return self._balance_manager.get_wallet_state(conn, wallet_id)

    def get_available_allowance(
        self, wallet_id: str, *, now: Optional[datetime] = None
    ) -> Decimal:
        """Return remaining spendable offline allowance (excluding expired allowances)."""
        with self._db.read_session() as conn:
            return self._balance_manager.get_available_allowance(conn, wallet_id, now=now)

    def list_allowances(self, wallet_id: str) -> list[OfflineAllowance]:
        """Return all offline allowances associated with a wallet."""
        with self._db.read_session() as conn:
            self._wallet_repo.get_required(conn, wallet_id)
            return self._allowance_repo.list_by_wallet(conn, wallet_id)

    def grant_offline_allowance(
        self,
        payload: GrantAllowanceRequest | AuthorisedAllowancePayload,
        *,
        now: Optional[datetime] = None,
    ) -> OfflineAllowance:
        """Verify and register an authorised offline spending allowance atomically."""
        if isinstance(payload, AuthorisedAllowancePayload):
            request = GrantAllowanceRequest(
                allowance_id=payload.allowance_id,
                wallet_id=payload.wallet_id,
                currency=payload.currency,
                authorised_amount=payload.authorised_amount,
                issued_at=payload.issued_at,
                expires_at=payload.expires_at,
                issuer_reference=payload.issuer_reference,
                security_proof=payload.security_proof,
                is_simulated=payload.is_simulated,
            )
        else:
            request = payload

        with self._db.atomic_transaction() as conn:
            allowance, _, _ = self._allowance_manager.register_allowance(
                conn, request, now=now
            )
            return allowance

    def grant_simulated_allowance(
        self,
        wallet_id: str,
        amount: Decimal | int | str,
        *,
        currency: str = "INR",
        allowance_id: Optional[str] = None,
        expires_at: Optional[datetime] = None,
        issuer_reference: str = "SIMULATED_BACKEND",
        now: Optional[datetime] = None,
    ) -> OfflineAllowance:
        """Register a simulated authorised offline allowance for prototype/testing use."""
        normalized_amount = normalize_money(amount, allow_zero=False)
        request = GrantAllowanceRequest(
            allowance_id=allowance_id or f"ALW-{uuid.uuid4().hex.upper()}",
            wallet_id=wallet_id,
            currency=currency,
            authorised_amount=normalized_amount,
            issued_at=now or utc_now(),
            expires_at=expires_at,
            issuer_reference=issuer_reference,
            is_simulated=True,
        )
        return self.grant_offline_allowance(request, now=now)

    # ------------------------------------------------------------------
    # Outgoing Transactions
    # ------------------------------------------------------------------

    def create_outgoing_transaction(
        self,
        sender_wallet_id: str,
        receiver_wallet_id: str,
        amount: Decimal | int | str,
        *,
        currency: str = "INR",
        description: Optional[str] = None,
        expires_at: Optional[datetime] = None,
        ttl_seconds: Optional[int] = None,
        transport_channel: TransportChannel = TransportChannel.UNKNOWN,
        idempotency_key: Optional[str] = None,
        metadata: Optional[dict[str, Any]] = None,
        now: Optional[datetime] = None,
    ) -> OutgoingTransactionResult:
        """Validate, reserve allowance, create, sign, and queue an outgoing transaction."""
        try:
            request = CreateOutgoingTransactionRequest(
                sender_wallet_id=sender_wallet_id,
                receiver_wallet_id=receiver_wallet_id,
                amount=amount,
                currency=currency,
                description=description,
                expires_at=expires_at,
                ttl_seconds=ttl_seconds,
                transport_channel=transport_channel,
                idempotency_key=idempotency_key,
                metadata=metadata or {},
            )
        except Exception as exc:
            raise ValidationError(f"Invalid outgoing transaction request: {exc}") from exc

        return self._outgoing.create_outgoing_transaction(request, now=now)

    def prepare_outgoing_envelope(
        self,
        transaction_id: str,
        *,
        channel: Optional[TransportChannel] = None,
        now: Optional[datetime] = None,
    ) -> OutgoingTransportEnvelope:
        """Export a signed outgoing transaction envelope for QR/BLE/NFC/SMS transport."""
        return self._outgoing.prepare_transport_envelope(
            transaction_id, channel=channel, now=now
        )

    def deliver_outgoing_transaction(
        self,
        transaction_id: str,
        *,
        channel: Optional[TransportChannel] = None,
        now: Optional[datetime] = None,
    ) -> TransactionRecord:
        """Send a signed outgoing transaction through the configured CommunicationInterface."""
        if self._communication is None:
            raise ValidationError("No CommunicationInterface configured for delivery")
        envelope = self.prepare_outgoing_envelope(transaction_id, channel=channel, now=now)
        receipt = self._communication.send_transaction(envelope)
        return self.record_delivery_receipt(receipt, now=now)

    def record_delivery_receipt(
        self, receipt: DeliveryReceipt, *, now: Optional[datetime] = None
    ) -> TransactionRecord:
        """Record a transport delivery outcome from the communication module."""
        return self._outgoing.record_delivery_receipt(receipt, now=now)

    # ------------------------------------------------------------------
    # Incoming Transactions
    # ------------------------------------------------------------------

    def process_incoming_transaction(
        self,
        wallet_id: str,
        payload: IncomingTransportPayload | dict[str, Any],
        *,
        now: Optional[datetime] = None,
    ) -> IncomingTransactionResult:
        """Receive, deduplicate, verify, and store an incoming offline transaction."""
        return self._incoming.process_incoming_transaction(wallet_id, payload, now=now)

    def confirm_incoming_transaction(
        self,
        wallet_id: str,
        transaction_id: str,
        *,
        now: Optional[datetime] = None,
    ) -> TransactionRecord:
        """Confirm a provisional incoming transaction locally as OFFLINE_ACCEPTED."""
        return self._incoming.confirm_incoming_transaction(wallet_id, transaction_id, now=now)

    def reject_incoming_transaction(
        self,
        wallet_id: str,
        transaction_id: str,
        *,
        reason: str = "Rejected locally by receiver",
    ) -> TransactionRecord:
        """Reject a provisional incoming transaction locally."""
        return self._incoming.reject_incoming_transaction(
            wallet_id, transaction_id, reason=reason
        )

    # ------------------------------------------------------------------
    # Queries & Frontend Service APIs
    # ------------------------------------------------------------------

    def get_transaction_history(
        self,
        wallet_id: str,
        *,
        statuses: Optional[set[TransactionStatus]] = None,
        direction: Optional[TransactionDirection] = None,
        limit: Optional[int] = None,
    ) -> list[TransactionRecord]:
        """Return transaction history for a wallet."""
        with self._db.read_session() as conn:
            self._wallet_repo.get_required(conn, wallet_id)
            return self._txn_repo.list_by_wallet(
                conn,
                wallet_id,
                statuses=statuses,
                direction=direction,
                limit=limit,
            )

    def get_pending_transactions(self, wallet_id: str) -> list[TransactionRecord]:
        """Return all non-terminal (pending/provisional/disputed) transactions for a wallet."""
        pending_statuses = set(OUTGOING_PENDING_STATUSES) | set(INCOMING_PROVISIONAL_STATUSES)
        with self._db.read_session() as conn:
            self._wallet_repo.get_required(conn, wallet_id)
            return self._txn_repo.list_by_wallet(
                conn, wallet_id, statuses=pending_statuses
            )

    def get_transaction_details(self, transaction_id: str) -> TransactionDetail:
        """Return a transaction record together with its full status audit history."""
        with self._db.read_session() as conn:
            txn = self._txn_repo.get_required(conn, transaction_id)
            history = self._txn_repo.get_history(conn, transaction_id)
            return TransactionDetail(transaction=txn, status_history=history)

    def get_queue_items(self, wallet_id: str) -> list[SyncQueueItem]:
        """Inspect persistent delivery/sync queue items for a wallet."""
        with self._db.read_session() as conn:
            self._wallet_repo.get_required(conn, wallet_id)
            return self._queue.list_items(conn, wallet_id)

    def transition_transaction_status(
        self,
        transaction_id: str,
        target_status: TransactionStatus,
        *,
        reason: Optional[str] = None,
        actor: str = "WALLET_ENGINE",
    ) -> TransactionRecord:
        """Explicitly transition a transaction's status while enforcing lifecycle rules."""
        with self._db.atomic_transaction() as conn:
            return self._txn_manager.transition_status(
                conn,
                transaction_id,
                target_status,
                reason=reason,
                actor=actor,
            )

    # ------------------------------------------------------------------
    # Synchronization & Reconciliation
    # ------------------------------------------------------------------

    def get_sync_status(self, wallet_id: str) -> SyncStatusSummary:
        """Return synchronization and queue status summary for a wallet."""
        return self._sync.get_sync_status(wallet_id)

    def prepare_sync_batch(
        self,
        wallet_id: str,
        *,
        batch_id: Optional[str] = None,
        max_items: int = 100,
        ignore_backoff: bool = False,
        now: Optional[datetime] = None,
    ) -> Optional[SyncBatchRequest]:
        """Prepare pending transactions in the agreed backend synchronization payload format."""
        return self._sync.prepare_sync_batch(
            wallet_id,
            batch_id=batch_id,
            max_items=max_items,
            ignore_backoff=ignore_backoff,
            now=now,
        )

    def synchronize(
        self,
        wallet_id: str,
        *,
        ignore_backoff: bool = True,
        max_items: int = 100,
        now: Optional[datetime] = None,
    ) -> Optional[SyncBatchResponse]:
        """Synchronize pending transactions with the configured BackendInterface."""
        return self._sync.synchronize(
            wallet_id,
            ignore_backoff=ignore_backoff,
            max_items=max_items,
            now=now,
        )

    def reconcile_sync_response(
        self, response: SyncBatchResponse, *, now: Optional[datetime] = None
    ) -> list[TransactionRecord]:
        """Apply an authoritative backend reconciliation response to local storage."""
        return self._sync.reconcile_sync_response(response, now=now)

    def sync_allowances_from_backend(
        self, wallet_id: str, *, now: Optional[datetime] = None
    ) -> list[OfflineAllowance]:
        """Pull newly authorised offline allowances from BackendInterface and register them."""
        if self._backend is None:
            raise SyncError("No BackendInterface configured for allowance synchronization")
        payloads = self._backend.fetch_authorised_allowances(wallet_id)
        registered: list[OfflineAllowance] = []
        for payload in payloads:
            registered.append(self.grant_offline_allowance(payload, now=now))
        return registered

    # ------------------------------------------------------------------
    # Recovery & Consistency
    # ------------------------------------------------------------------

    def recover_wallet(
        self, wallet_id: str, *, now: Optional[datetime] = None
    ) -> RecoveryReport:
        """Recover interrupted transactions, reset stuck sync items, and verify invariants."""
        return self._recovery.recover_wallet(wallet_id, now=now)

    def verify_wallet_consistency(self, wallet_id: str) -> list[str]:
        """Return consistency warnings for the wallet (empty list means fully consistent)."""
        with self._db.read_session() as conn:
            return self._balance_manager.verify_wallet_consistency(conn, wallet_id)
