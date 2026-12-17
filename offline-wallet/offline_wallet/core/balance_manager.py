"""Atomic wallet balance management and consistency verification."""

from datetime import datetime
from decimal import Decimal
import sqlite3
from typing import Optional

from offline_wallet.core.allowance_manager import AllowanceManager
from offline_wallet.core.transaction_manager import (
    INCOMING_PROVISIONAL_STATUSES,
    OUTGOING_PENDING_STATUSES,
)
from offline_wallet.database.repositories.allowance_repository import AllowanceRepository
from offline_wallet.database.repositories.transaction_repository import TransactionRepository
from offline_wallet.database.repositories.wallet_repository import WalletRepository
from offline_wallet.exceptions import InsufficientAllowanceError, WalletInactiveError
from offline_wallet.models._money import normalize_money, utc_now
from offline_wallet.models.allowance import AllowanceStatus
from offline_wallet.models.transaction import AllowanceAllocation, TransactionDirection
from offline_wallet.models.wallet import WalletState, WalletStatus


class BalanceManager:
    """Enforces atomic balance invariants across allowances and transactions."""

    def __init__(
        self,
        wallet_repo: WalletRepository,
        allowance_repo: AllowanceRepository,
        txn_repo: TransactionRepository,
        allowance_manager: AllowanceManager,
    ) -> None:
        self._wallet_repo = wallet_repo
        self._allowance_repo = allowance_repo
        self._txn_repo = txn_repo
        self._allowance_manager = allowance_manager

    def get_wallet_state(self, conn: sqlite3.Connection, wallet_id: str) -> WalletState:
        """Fetch current wallet state."""
        return self._wallet_repo.get_required(conn, wallet_id)

    def get_available_allowance(
        self,
        conn: sqlite3.Connection,
        wallet_id: str,
        *,
        now: Optional[datetime] = None,
    ) -> Decimal:
        """Return currently spendable offline allowance, excluding expired allowances."""
        current_time = now or utc_now()
        wallet = self._wallet_repo.get_required(conn, wallet_id)
        active = self._allowance_repo.list_by_wallet(
            conn, wallet_id, status=AllowanceStatus.ACTIVE
        )
        valid_remaining = sum(
            (
                a.remaining_amount
                for a in active
                if a.expires_at is None or a.expires_at > current_time
            ),
            Decimal("0.00"),
        )
        return min(wallet.available_offline_balance, valid_remaining)

    def reserve_outgoing_funds(
        self,
        conn: sqlite3.Connection,
        wallet_id: str,
        amount: Decimal,
        *,
        now: Optional[datetime] = None,
    ) -> tuple[WalletState, list[AllowanceAllocation]]:
        """Atomically reserve outgoing funds from the wallet's offline allowance."""
        required = normalize_money(amount, allow_zero=False)
        current_time = now or utc_now()
        wallet = self._wallet_repo.get_required(conn, wallet_id)
        if wallet.status != WalletStatus.ACTIVE:
            raise WalletInactiveError(f"Wallet '{wallet_id}' is {wallet.status.value}")

        allocations = self._allowance_manager.reserve_from_allowances(
            conn, wallet_id, required, now=current_time
        )
        # Re-read wallet in case expiry adjustment bumped version.
        wallet = self._wallet_repo.get_required(conn, wallet_id)
        if wallet.available_offline_balance < required:
            raise InsufficientAllowanceError(
                f"Insufficient available offline balance for wallet '{wallet_id}': "
                f"requested {required:.2f}, available {wallet.available_offline_balance:.2f}"
            )

        updated_wallet = wallet.model_copy(
            update={
                "available_offline_balance": wallet.available_offline_balance - required,
                "total_offline_spending": wallet.total_offline_spending + required,
                "total_outgoing_pending": wallet.total_outgoing_pending + required,
            }
        )
        persisted = self._wallet_repo.update(conn, updated_wallet)
        return persisted, allocations

    def release_outgoing_reservation(
        self,
        conn: sqlite3.Connection,
        wallet_id: str,
        amount: Decimal,
        allocations: list[AllowanceAllocation],
        *,
        decrement_pending: bool = True,
        release_allowance: bool = True,
        now: Optional[datetime] = None,
    ) -> WalletState:
        """Roll back or release a previously reserved outgoing amount."""
        amt = normalize_money(amount, allow_zero=False)
        current_time = now or utc_now()
        released = Decimal("0.00")
        if release_allowance and allocations:
            released = self._allowance_manager.release_allocations(
                conn, allocations, now=current_time
            )

        wallet = self._wallet_repo.get_required(conn, wallet_id)
        new_available = wallet.available_offline_balance + released
        new_spending = max(Decimal("0.00"), wallet.total_offline_spending - released)
        new_pending = (
            max(Decimal("0.00"), wallet.total_outgoing_pending - amt)
            if decrement_pending
            else wallet.total_outgoing_pending
        )
        return self._wallet_repo.update(
            conn,
            wallet.model_copy(
                update={
                    "available_offline_balance": new_available,
                    "total_offline_spending": new_spending,
                    "total_outgoing_pending": new_pending,
                }
            ),
        )

    def settle_outgoing_funds(
        self, conn: sqlite3.Connection, wallet_id: str, amount: Decimal
    ) -> WalletState:
        """Move outgoing transaction funds from pending to settled after backend confirmation."""
        amt = normalize_money(amount, allow_zero=False)
        wallet = self._wallet_repo.get_required(conn, wallet_id)
        return self._wallet_repo.update(
            conn,
            wallet.model_copy(
                update={
                    "total_outgoing_pending": max(
                        Decimal("0.00"), wallet.total_outgoing_pending - amt
                    ),
                    "settled_outgoing_total": wallet.settled_outgoing_total + amt,
                }
            ),
        )

    def credit_incoming_provisional(
        self, conn: sqlite3.Connection, wallet_id: str, amount: Decimal
    ) -> WalletState:
        """Record an incoming verified transaction as provisional (never spendable offline)."""
        amt = normalize_money(amount, allow_zero=False)
        wallet = self._wallet_repo.get_required(conn, wallet_id)
        return self._wallet_repo.update(
            conn,
            wallet.model_copy(
                update={
                    "total_incoming_provisional": wallet.total_incoming_provisional + amt,
                }
            ),
        )

    def settle_incoming_funds(
        self, conn: sqlite3.Connection, wallet_id: str, amount: Decimal
    ) -> WalletState:
        """Move incoming provisional funds to settled after authoritative backend settlement."""
        amt = normalize_money(amount, allow_zero=False)
        wallet = self._wallet_repo.get_required(conn, wallet_id)
        return self._wallet_repo.update(
            conn,
            wallet.model_copy(
                update={
                    "total_incoming_provisional": max(
                        Decimal("0.00"), wallet.total_incoming_provisional - amt
                    ),
                    "settled_incoming_total": wallet.settled_incoming_total + amt,
                }
            ),
        )

    def clear_incoming_provisional(
        self, conn: sqlite3.Connection, wallet_id: str, amount: Decimal
    ) -> WalletState:
        """Remove incoming provisional balance when an incoming transaction is rejected or expired."""
        amt = normalize_money(amount, allow_zero=False)
        wallet = self._wallet_repo.get_required(conn, wallet_id)
        return self._wallet_repo.update(
            conn,
            wallet.model_copy(
                update={
                    "total_incoming_provisional": max(
                        Decimal("0.00"), wallet.total_incoming_provisional - amt
                    ),
                }
            ),
        )

    def verify_wallet_consistency(
        self, conn: sqlite3.Connection, wallet_id: str
    ) -> list[str]:
        """Check wallet counters against underlying allowance and transaction ledgers."""
        wallet = self._wallet_repo.get_required(conn, wallet_id)
        warnings: list[str] = []

        active_allowances = self._allowance_repo.list_by_wallet(
            conn, wallet_id, status=AllowanceStatus.ACTIVE
        )
        allowance_remaining_sum = sum(
            (a.remaining_amount for a in active_allowances), Decimal("0.00")
        )
        if wallet.available_offline_balance != allowance_remaining_sum:
            warnings.append(
                f"available_offline_balance ({wallet.available_offline_balance:.2f}) != "
                f"sum of active allowances remaining ({allowance_remaining_sum:.2f})"
            )

        outgoing_pending = self._txn_repo.list_by_wallet(
            conn,
            wallet_id,
            statuses=set(OUTGOING_PENDING_STATUSES),
            direction=TransactionDirection.OUTGOING,
        )
        outgoing_pending_sum = sum((t.amount for t in outgoing_pending), Decimal("0.00"))
        if wallet.total_outgoing_pending != outgoing_pending_sum:
            warnings.append(
                f"total_outgoing_pending ({wallet.total_outgoing_pending:.2f}) != "
                f"sum of pending outgoing transactions ({outgoing_pending_sum:.2f})"
            )

        incoming_provisional = self._txn_repo.list_by_wallet(
            conn,
            wallet_id,
            statuses=set(INCOMING_PROVISIONAL_STATUSES),
            direction=TransactionDirection.INCOMING,
        )
        incoming_provisional_sum = sum(
            (t.amount for t in incoming_provisional), Decimal("0.00")
        )
        if wallet.total_incoming_provisional != incoming_provisional_sum:
            warnings.append(
                f"total_incoming_provisional ({wallet.total_incoming_provisional:.2f}) != "
                f"sum of provisional incoming transactions ({incoming_provisional_sum:.2f})"
            )

        return warnings
