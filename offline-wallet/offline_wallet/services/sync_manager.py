"""Synchronization preparation, backend submission, retry, and reconciliation handling."""

from datetime import datetime
from typing import Optional
import uuid

from offline_wallet.core.allowance_manager import AllowanceManager
from offline_wallet.core.balance_manager import BalanceManager
from offline_wallet.core.transaction_manager import TERMINAL_STATUSES, TransactionManager
from offline_wallet.database.connection import DatabaseConnectionManager
from offline_wallet.database.repositories.transaction_repository import TransactionRepository
from offline_wallet.database.repositories.wallet_repository import WalletRepository
from offline_wallet.exceptions import ConflictError, SyncError
from offline_wallet.integrations.backend_interface import (
    BackendInterface,
    ReconciliationStatus,
    SyncBatchRequest,
    SyncBatchResponse,
    SyncTransactionItem,
)
from offline_wallet.models._money import utc_now
from offline_wallet.models.allowance import GrantAllowanceRequest
from offline_wallet.models.sync import QueueStatus, QueueType, SyncStatusSummary
from offline_wallet.models.transaction import (
    TransactionDirection,
    TransactionRecord,
    TransactionStatus,
)
from offline_wallet.services.transaction_queue import TransactionQueue

SYNC_ELIGIBLE_STATUSES: frozenset[TransactionStatus] = frozenset(
    {
        TransactionStatus.SIGNED,
        TransactionStatus.DELIVERED,
        TransactionStatus.PROVISIONAL,
        TransactionStatus.OFFLINE_ACCEPTED,
        TransactionStatus.SYNC_PENDING,
        TransactionStatus.VALIDATED,
        TransactionStatus.SETTLEMENT_PENDING,
    }
)

RECONCILIATION_TO_TXN_STATUS: dict[ReconciliationStatus, TransactionStatus] = {
    ReconciliationStatus.VALIDATED: TransactionStatus.VALIDATED,
    ReconciliationStatus.SETTLEMENT_PENDING: TransactionStatus.SETTLEMENT_PENDING,
    ReconciliationStatus.SETTLED: TransactionStatus.SETTLED,
    ReconciliationStatus.REJECTED: TransactionStatus.REJECTED,
    ReconciliationStatus.DISPUTED: TransactionStatus.DISPUTED,
    ReconciliationStatus.EXPIRED: TransactionStatus.EXPIRED,
}


class SyncManager:
    """Prepares pending transactions for backend synchronization and processes reconciliation."""

    def __init__(
        self,
        db: DatabaseConnectionManager,
        wallet_repo: WalletRepository,
        txn_repo: TransactionRepository,
        txn_manager: TransactionManager,
        balance_manager: BalanceManager,
        allowance_manager: AllowanceManager,
        queue: TransactionQueue,
        backend: Optional[BackendInterface] = None,
    ) -> None:
        self._db = db
        self._wallet_repo = wallet_repo
        self._txn_repo = txn_repo
        self._txn_manager = txn_manager
        self._balance_manager = balance_manager
        self._allowance_manager = allowance_manager
        self._queue = queue
        self._backend = backend

    def set_backend(self, backend: BackendInterface) -> None:
        """Attach or replace the backend integration implementation."""
        self._backend = backend

    @staticmethod
    def _to_sync_item(txn: TransactionRecord) -> SyncTransactionItem:
        return SyncTransactionItem(
            transaction_id=txn.transaction_id,
            idempotency_key=txn.idempotency_key,
            direction=txn.direction,
            sender_wallet_id=txn.sender_wallet_id,
            receiver_wallet_id=txn.receiver_wallet_id,
            amount=txn.amount,
            currency=txn.currency,
            status=txn.status,
            signature=txn.signature,
            signer_device_id=txn.signer_device_id,
            payload_hash=txn.payload_hash,
            created_at=txn.created_at,
            signed_at=txn.signed_at,
            delivered_at=txn.delivered_at,
            expires_at=txn.expires_at,
            metadata=txn.metadata,
        )

    def get_pending_sync_transactions(
        self,
        wallet_id: str,
        *,
        include_failed: bool = True,
        ignore_backoff: bool = False,
        now: Optional[datetime] = None,
    ) -> list[TransactionRecord]:
        """Return transactions awaiting synchronization or retry."""
        current_time = now or utc_now()
        with self._db.read_session() as conn:
            self._wallet_repo.get_required(conn, wallet_id)
            queue_items = self._queue.get_due_items(
                conn,
                wallet_id,
                QueueType.SYNC,
                now=current_time,
                include_failed=include_failed,
                ignore_backoff=ignore_backoff,
            )
            txns: list[TransactionRecord] = []
            for item in queue_items:
                txn = self._txn_repo.get(conn, item.transaction_id)
                if txn is not None and txn.status in SYNC_ELIGIBLE_STATUSES:
                    txns.append(txn)
            return txns

    def prepare_sync_batch(
        self,
        wallet_id: str,
        *,
        batch_id: Optional[str] = None,
        max_items: int = 100,
        ignore_backoff: bool = False,
        now: Optional[datetime] = None,
    ) -> Optional[SyncBatchRequest]:
        """Export due pending transactions into an idempotent SyncBatchRequest and mark SYNC_PENDING."""
        current_time = now or utc_now()
        with self._db.atomic_transaction() as conn:
            self._wallet_repo.get_required(conn, wallet_id)

            # Ensure any eligible transactions without a SYNC queue row are enqueued.
            eligible_txns = self._txn_repo.list_by_wallet(
                conn, wallet_id, statuses=set(SYNC_ELIGIBLE_STATUSES)
            )
            for txn in eligible_txns:
                self._queue.enqueue(conn, txn, QueueType.SYNC, priority=100)

            due_items = self._queue.get_due_items(
                conn,
                wallet_id,
                QueueType.SYNC,
                now=current_time,
                include_failed=True,
                ignore_backoff=ignore_backoff,
                limit=max_items,
            )
            if not due_items:
                return None

            # Reuse previous batch_id only when every due item shares that exact batch_id.
            all_batch_ids = {item.submission_batch_id for item in due_items}
            resolved_batch_id = (
                batch_id
                or (
                    next(iter(all_batch_ids))
                    if len(all_batch_ids) == 1 and None not in all_batch_ids
                    else f"BATCH-{uuid.uuid4().hex.upper()}"
                )
            )

            sync_items: list[SyncTransactionItem] = []
            for item in due_items:
                txn = self._txn_repo.get_required(conn, item.transaction_id)
                if txn.status in TERMINAL_STATUSES:
                    self._queue.mark_completed(conn, txn.transaction_id, QueueType.SYNC)
                    continue

                if txn.status in {
                    TransactionStatus.SIGNED,
                    TransactionStatus.DELIVERED,
                    TransactionStatus.PROVISIONAL,
                    TransactionStatus.OFFLINE_ACCEPTED,
                }:
                    txn = self._txn_manager.transition_status(
                        conn,
                        txn.transaction_id,
                        TransactionStatus.SYNC_PENDING,
                        reason=f"Prepared in sync batch '{resolved_batch_id}'",
                        actor="SYNC_MANAGER",
                    )

                self._queue.mark_in_progress(
                    conn,
                    txn.transaction_id,
                    QueueType.SYNC,
                    batch_id=resolved_batch_id,
                    now=current_time,
                )
                sync_items.append(self._to_sync_item(txn))

            if not sync_items:
                return None

            return SyncBatchRequest(
                batch_id=resolved_batch_id,
                wallet_id=wallet_id,
                idempotency_key=resolved_batch_id,
                transactions=sync_items,
                submitted_at=current_time,
            )

    def mark_batch_submitted(
        self,
        wallet_id: str,
        batch_id: str,
        transaction_ids: list[str],
        *,
        now: Optional[datetime] = None,
    ) -> None:
        """Record that a batch was handed to the backend transport and awaits confirmation."""
        current_time = now or utc_now()
        with self._db.atomic_transaction() as conn:
            self._wallet_repo.get_required(conn, wallet_id)
            for txn_id in transaction_ids:
                self._queue.mark_submitted(
                    conn, txn_id, QueueType.SYNC, batch_id, now=current_time
                )

    def mark_batch_failed(
        self,
        wallet_id: str,
        transaction_ids: list[str],
        error_message: str,
        *,
        now: Optional[datetime] = None,
        retry_immediately: bool = False,
    ) -> None:
        """Record failed sync submission so items remain durable for retry."""
        current_time = now or utc_now()
        with self._db.atomic_transaction() as conn:
            self._wallet_repo.get_required(conn, wallet_id)
            for txn_id in transaction_ids:
                self._queue.mark_failed(
                    conn,
                    txn_id,
                    QueueType.SYNC,
                    error_message,
                    now=current_time,
                    retry_immediately=retry_immediately,
                )

    def synchronize(
        self,
        wallet_id: str,
        *,
        ignore_backoff: bool = True,
        max_items: int = 100,
        now: Optional[datetime] = None,
    ) -> Optional[SyncBatchResponse]:
        """Execute an end-to-end sync cycle with the configured BackendInterface."""
        if self._backend is None:
            raise SyncError("No BackendInterface configured for synchronization")

        current_time = now or utc_now()

        # First recover any previously SUBMITTED batches whose response may have been lost.
        recovered_response = self._recover_submitted_batches(wallet_id, now=current_time)

        batch = self.prepare_sync_batch(
            wallet_id,
            max_items=max_items,
            ignore_backoff=ignore_backoff,
            now=current_time,
        )
        if batch is None:
            return recovered_response

        txn_ids = [t.transaction_id for t in batch.transactions]
        self.mark_batch_submitted(wallet_id, batch.batch_id, txn_ids, now=current_time)

        try:
            response = self._backend.submit_sync_batch(batch)
        except Exception as exc:
            self.mark_batch_failed(
                wallet_id,
                txn_ids,
                f"Backend sync failed: {exc}",
                now=current_time,
                retry_immediately=False,
            )
            raise SyncError(f"Synchronization failed for batch '{batch.batch_id}': {exc}") from exc

        self.reconcile_sync_response(response, now=current_time)
        return response

    def _recover_submitted_batches(
        self,
        wallet_id: str,
        *,
        now: datetime,
    ) -> Optional[SyncBatchResponse]:
        if self._backend is None:
            return None

        with self._db.read_session() as conn:
            submitted_items = self._queue.list_items(
                conn,
                wallet_id,
                queue_type=QueueType.SYNC,
                statuses={QueueStatus.SUBMITTED, QueueStatus.FAILED},
            )

        batches: dict[str, list[str]] = {}
        for item in submitted_items:
            if item.submission_batch_id:
                batches.setdefault(item.submission_batch_id, []).append(item.transaction_id)

        last_response: Optional[SyncBatchResponse] = None
        for batch_id, txn_ids in batches.items():
            try:
                existing_resp = self._backend.fetch_sync_status(wallet_id, batch_id)
            except Exception as exc:
                self.mark_batch_failed(
                    wallet_id,
                    txn_ids,
                    f"Failed to query prior batch '{batch_id}': {exc}",
                    now=now,
                )
                continue

            if existing_resp is not None:
                self.reconcile_sync_response(existing_resp, now=now)
                last_response = existing_resp
            else:
                # Backend did not record the batch; reset to FAILED/PENDING for clean retry with same batch_id.
                self.mark_batch_failed(
                    wallet_id,
                    txn_ids,
                    f"Prior batch '{batch_id}' not found on backend; scheduled for retry",
                    now=now,
                    retry_immediately=True,
                )
        return last_response

    def reconcile_sync_response(
        self,
        response: SyncBatchResponse,
        *,
        now: Optional[datetime] = None,
    ) -> list[TransactionRecord]:
        """Apply authoritative backend reconciliation outcomes atomically."""
        current_time = now or utc_now()
        updated_records: list[TransactionRecord] = []

        with self._db.atomic_transaction() as conn:
            wallet = self._wallet_repo.get_required(conn, response.wallet_id)
            if response.wallet_id != wallet.wallet_id:
                raise ConflictError("Reconciliation response wallet ID mismatch")

            for item in response.results:
                txn = self._txn_repo.get_required(conn, item.transaction_id)
                if txn.wallet_id != response.wallet_id:
                    raise ConflictError(
                        f"Transaction '{txn.transaction_id}' does not belong to wallet '{response.wallet_id}'"
                    )

                target_status = RECONCILIATION_TO_TXN_STATUS[item.status]

                # Idempotent replay of the exact same reconciliation status.
                if txn.status == target_status:
                    if target_status in TERMINAL_STATUSES:
                        self._queue.mark_completed(conn, txn.transaction_id, QueueType.SYNC)
                        self._queue.mark_completed(
                            conn, txn.transaction_id, QueueType.BACKEND_VALIDATION
                        )
                    updated_records.append(txn)
                    continue

                updates: dict[str, object] = {
                    "synced_at": response.processed_at,
                    "backend_reference": item.backend_reference or txn.backend_reference,
                }
                if item.reason:
                    updates["failure_reason"] = item.reason

                if target_status == TransactionStatus.SETTLED:
                    updates["settled_at"] = item.settled_at or response.processed_at
                    updated_txn = self._txn_manager.transition_status(
                        conn,
                        txn.transaction_id,
                        TransactionStatus.SETTLED,
                        reason=item.reason or "Authoritatively settled by backend",
                        actor="BACKEND_RECONCILIATION",
                        updates=updates,
                    )
                    if txn.direction == TransactionDirection.OUTGOING:
                        self._balance_manager.settle_outgoing_funds(
                            conn, txn.wallet_id, txn.amount
                        )
                    else:
                        self._balance_manager.settle_incoming_funds(
                            conn, txn.wallet_id, txn.amount
                        )
                    self._queue.mark_completed(conn, txn.transaction_id, QueueType.SYNC)
                    self._queue.mark_completed(
                        conn, txn.transaction_id, QueueType.BACKEND_VALIDATION
                    )

                elif target_status in {TransactionStatus.REJECTED, TransactionStatus.EXPIRED}:
                    updated_txn = self._txn_manager.transition_status(
                        conn,
                        txn.transaction_id,
                        target_status,
                        reason=item.reason or f"Marked {target_status.value} by backend",
                        actor="BACKEND_RECONCILIATION",
                        updates=updates,
                    )
                    if txn.direction == TransactionDirection.OUTGOING:
                        self._balance_manager.release_outgoing_reservation(
                            conn,
                            txn.wallet_id,
                            txn.amount,
                            txn.allowance_allocations,
                            decrement_pending=True,
                            release_allowance=(
                                item.release_allowance
                                and target_status == TransactionStatus.REJECTED
                            ),
                            now=current_time,
                        )
                    else:
                        self._balance_manager.clear_incoming_provisional(
                            conn, txn.wallet_id, txn.amount
                        )
                    self._queue.mark_completed(conn, txn.transaction_id, QueueType.SYNC)
                    self._queue.mark_completed(
                        conn, txn.transaction_id, QueueType.BACKEND_VALIDATION
                    )

                elif target_status == TransactionStatus.DISPUTED:
                    updated_txn = self._txn_manager.transition_status(
                        conn,
                        txn.transaction_id,
                        TransactionStatus.DISPUTED,
                        reason=item.reason or "Transaction flagged as disputed by backend",
                        actor="BACKEND_RECONCILIATION",
                        updates=updates,
                    )
                    self._queue.enqueue(conn, updated_txn, QueueType.BACKEND_VALIDATION)
                    self._queue.mark_submitted(
                        conn,
                        txn.transaction_id,
                        QueueType.BACKEND_VALIDATION,
                        response.batch_id,
                        now=current_time,
                    )
                    self._queue.mark_submitted(
                        conn, txn.transaction_id, QueueType.SYNC, response.batch_id, now=current_time
                    )

                else:
                    # VALIDATED or SETTLEMENT_PENDING: not yet settled, keep awaiting backend settlement.
                    updated_txn = self._txn_manager.transition_status(
                        conn,
                        txn.transaction_id,
                        target_status,
                        reason=item.reason or f"Backend marked {target_status.value}",
                        actor="BACKEND_RECONCILIATION",
                        updates=updates,
                    )
                    self._queue.enqueue(conn, updated_txn, QueueType.BACKEND_VALIDATION)
                    self._queue.mark_submitted(
                        conn,
                        txn.transaction_id,
                        QueueType.BACKEND_VALIDATION,
                        response.batch_id,
                        now=current_time,
                    )
                    self._queue.mark_submitted(
                        conn, txn.transaction_id, QueueType.SYNC, response.batch_id, now=current_time
                    )

                updated_records.append(updated_txn)

            for allowance_payload in response.new_allowances:
                self._allowance_manager.register_allowance(
                    conn,
                    GrantAllowanceRequest(
                        allowance_id=allowance_payload.allowance_id,
                        wallet_id=allowance_payload.wallet_id,
                        currency=allowance_payload.currency,
                        authorised_amount=allowance_payload.authorised_amount,
                        issued_at=allowance_payload.issued_at,
                        expires_at=allowance_payload.expires_at,
                        issuer_reference=allowance_payload.issuer_reference,
                        security_proof=allowance_payload.security_proof,
                        is_simulated=allowance_payload.is_simulated,
                    ),
                    now=current_time,
                )

            refreshed_wallet = self._wallet_repo.get_required(conn, response.wallet_id)
            self._wallet_repo.update(
                conn, refreshed_wallet.model_copy(update={"last_sync_at": response.processed_at})
            )

        return updated_records

    def get_sync_status(self, wallet_id: str) -> SyncStatusSummary:
        """Build a summary of queue counts and last synchronization timestamp."""
        with self._db.read_session() as conn:
            wallet = self._wallet_repo.get_required(conn, wallet_id)
            delivery_items = self._queue.list_items(
                conn,
                wallet_id,
                queue_type=QueueType.DELIVERY,
                statuses={QueueStatus.PENDING, QueueStatus.FAILED, QueueStatus.IN_PROGRESS},
            )
            sync_pending = self._queue.list_items(
                conn,
                wallet_id,
                queue_type=QueueType.SYNC,
                statuses={QueueStatus.PENDING, QueueStatus.IN_PROGRESS},
            )
            sync_submitted = self._queue.list_items(
                conn,
                wallet_id,
                queue_type=QueueType.SYNC,
                statuses={QueueStatus.SUBMITTED},
            )
            sync_failed_items = self._queue.list_items(
                conn,
                wallet_id,
                queue_type=QueueType.SYNC,
                statuses={QueueStatus.FAILED, QueueStatus.DEAD_LETTER},
            )
            failed_txns = self._txn_repo.list_by_wallet(
                conn,
                wallet_id,
                statuses={TransactionStatus.REJECTED, TransactionStatus.EXPIRED},
            )
            awaiting_validation = self._queue.list_items(
                conn,
                wallet_id,
                queue_type=QueueType.BACKEND_VALIDATION,
                statuses={QueueStatus.PENDING, QueueStatus.SUBMITTED, QueueStatus.IN_PROGRESS},
            )
            provisional_txns = self._txn_repo.list_by_wallet(
                conn,
                wallet_id,
                statuses={TransactionStatus.PROVISIONAL, TransactionStatus.OFFLINE_ACCEPTED},
                direction=TransactionDirection.INCOMING,
            )
            disputed_txns = self._txn_repo.list_by_wallet(
                conn,
                wallet_id,
                statuses={TransactionStatus.DISPUTED},
            )
            return SyncStatusSummary(
                wallet_id=wallet_id,
                last_sync_at=wallet.last_sync_at,
                pending_delivery_count=len(delivery_items),
                pending_sync_count=len(sync_pending),
                submitted_count=len(sync_submitted),
                failed_sync_count=len(
                    {item.transaction_id for item in sync_failed_items}
                    | {txn.transaction_id for txn in failed_txns}
                ),
                awaiting_validation_count=len(awaiting_validation),
                incoming_provisional_count=len(provisional_txns),
                disputed_count=len(disputed_txns),
            )
