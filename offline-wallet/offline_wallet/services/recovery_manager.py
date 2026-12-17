"""Crash and restart recovery for interrupted local transactions and queues."""

from datetime import datetime
from typing import Optional

from offline_wallet.core.allowance_manager import AllowanceManager
from offline_wallet.core.balance_manager import BalanceManager
from offline_wallet.core.transaction_manager import TransactionManager
from offline_wallet.database.connection import DatabaseConnectionManager
from offline_wallet.database.repositories.transaction_repository import TransactionRepository
from offline_wallet.database.repositories.wallet_repository import WalletRepository
from offline_wallet.models._money import utc_now
from offline_wallet.models.sync import QueueType, RecoveryReport
from offline_wallet.models.transaction import TransactionDirection, TransactionStatus
from offline_wallet.services.transaction_queue import TransactionQueue


class RecoveryManager:
    """Recovers wallet state cleanly after crashes, power loss, or interrupted syncs."""

    def __init__(
        self,
        db: DatabaseConnectionManager,
        wallet_repo: WalletRepository,
        txn_repo: TransactionRepository,
        txn_manager: TransactionManager,
        balance_manager: BalanceManager,
        allowance_manager: AllowanceManager,
        queue: TransactionQueue,
    ) -> None:
        self._db = db
        self._wallet_repo = wallet_repo
        self._txn_repo = txn_repo
        self._txn_manager = txn_manager
        self._balance_manager = balance_manager
        self._allowance_manager = allowance_manager
        self._queue = queue

    def recover_wallet(
        self,
        wallet_id: str,
        *,
        now: Optional[datetime] = None,
    ) -> RecoveryReport:
        """Inspect and recover interrupted transactions, stale queue items, and expired allowances."""
        current_time = now or utc_now()
        rolled_back_unsigned: list[str] = []
        expired_txns: list[str] = []

        with self._db.atomic_transaction() as conn:
            self._wallet_repo.get_required(conn, wallet_id)

            # 1. Expire any elapsed offline allowances.
            expired_allowances = self._allowance_manager.expire_due_allowances(
                conn, wallet_id, now=current_time
            )

            # 2. Recover outgoing transactions stuck in CREATED (crash before signing completed).
            stuck_created = self._txn_repo.list_by_wallet(
                conn,
                wallet_id,
                statuses={TransactionStatus.CREATED},
                direction=TransactionDirection.OUTGOING,
            )
            for txn in stuck_created:
                self._balance_manager.release_outgoing_reservation(
                    conn,
                    wallet_id,
                    txn.amount,
                    txn.allowance_allocations,
                    decrement_pending=True,
                    release_allowance=True,
                    now=current_time,
                )
                reason = "Recovered interrupted unsigned transaction after restart"
                self._txn_manager.transition_status(
                    conn,
                    txn.transaction_id,
                    TransactionStatus.REJECTED,
                    reason=reason,
                    actor="RECOVERY_MANAGER",
                    updates={"failure_reason": reason},
                )
                rolled_back_unsigned.append(txn.transaction_id)

            # 3. Expire unaccepted incoming PROVISIONAL transactions past expiry.
            provisional_incoming = self._txn_repo.list_by_wallet(
                conn,
                wallet_id,
                statuses={TransactionStatus.PROVISIONAL},
                direction=TransactionDirection.INCOMING,
            )
            for txn in provisional_incoming:
                if txn.expires_at is not None and txn.expires_at <= current_time:
                    self._balance_manager.clear_incoming_provisional(
                        conn, wallet_id, txn.amount
                    )
                    reason = "Provisional incoming transaction expired prior to acceptance"
                    self._txn_manager.transition_status(
                        conn,
                        txn.transaction_id,
                        TransactionStatus.EXPIRED,
                        reason=reason,
                        actor="RECOVERY_MANAGER",
                        updates={"failure_reason": reason},
                    )
                    self._queue.mark_completed(conn, txn.transaction_id, QueueType.SYNC)
                    expired_txns.append(txn.transaction_id)

            # 4. Reset queue items left IN_PROGRESS during a crash or disconnect.
            reset_sync_items = self._queue.reset_interrupted_in_progress(
                conn, wallet_id, now=current_time
            )

            # 5. Re-verify wallet ledger consistency invariants.
            warnings = self._balance_manager.verify_wallet_consistency(conn, wallet_id)

        return RecoveryReport(
            wallet_id=wallet_id,
            rolled_back_unsigned_transactions=rolled_back_unsigned,
            reset_interrupted_sync_items=reset_sync_items,
            expired_allowances=expired_allowances,
            expired_transactions=expired_txns,
            consistency_ok=len(warnings) == 0,
            consistency_warnings=warnings,
            recovered_at=current_time,
        )
