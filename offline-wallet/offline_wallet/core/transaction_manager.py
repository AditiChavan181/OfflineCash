"""Transaction lifecycle state machine and canonical payload utilities."""

from datetime import datetime
from decimal import Decimal
import hashlib
import json
import sqlite3
from typing import Any, Optional
import uuid

from offline_wallet.database.repositories._helpers import fmt_dt, fmt_money
from offline_wallet.database.repositories.transaction_repository import TransactionRepository
from offline_wallet.exceptions import InvalidStatusTransitionError
from offline_wallet.models._money import utc_now
from offline_wallet.models.transaction import (
    TransactionRecord,
    TransactionStatus,
    TransactionStatusHistoryEntry,
)

VALID_TRANSITIONS: dict[TransactionStatus, frozenset[TransactionStatus]] = {
    TransactionStatus.CREATED: frozenset(
        {
            TransactionStatus.SIGNED,
            TransactionStatus.REJECTED,
            TransactionStatus.EXPIRED,
        }
    ),
    TransactionStatus.SIGNED: frozenset(
        {
            TransactionStatus.DELIVERED,
            TransactionStatus.SYNC_PENDING,
            TransactionStatus.REJECTED,
            TransactionStatus.EXPIRED,
        }
    ),
    TransactionStatus.DELIVERED: frozenset(
        {
            TransactionStatus.SYNC_PENDING,
            TransactionStatus.VALIDATED,
            TransactionStatus.SETTLEMENT_PENDING,
            TransactionStatus.SETTLED,
            TransactionStatus.REJECTED,
            TransactionStatus.EXPIRED,
            TransactionStatus.DISPUTED,
        }
    ),
    TransactionStatus.PROVISIONAL: frozenset(
        {
            TransactionStatus.OFFLINE_ACCEPTED,
            TransactionStatus.SYNC_PENDING,
            TransactionStatus.REJECTED,
            TransactionStatus.EXPIRED,
            TransactionStatus.DISPUTED,
        }
    ),
    TransactionStatus.OFFLINE_ACCEPTED: frozenset(
        {
            TransactionStatus.SYNC_PENDING,
            TransactionStatus.VALIDATED,
            TransactionStatus.SETTLEMENT_PENDING,
            TransactionStatus.SETTLED,
            TransactionStatus.REJECTED,
            TransactionStatus.EXPIRED,
            TransactionStatus.DISPUTED,
        }
    ),
    TransactionStatus.SYNC_PENDING: frozenset(
        {
            TransactionStatus.VALIDATED,
            TransactionStatus.SETTLEMENT_PENDING,
            TransactionStatus.SETTLED,
            TransactionStatus.REJECTED,
            TransactionStatus.EXPIRED,
            TransactionStatus.DISPUTED,
        }
    ),
    TransactionStatus.VALIDATED: frozenset(
        {
            TransactionStatus.SETTLEMENT_PENDING,
            TransactionStatus.SETTLED,
            TransactionStatus.REJECTED,
            TransactionStatus.DISPUTED,
        }
    ),
    TransactionStatus.SETTLEMENT_PENDING: frozenset(
        {
            TransactionStatus.SETTLED,
            TransactionStatus.REJECTED,
            TransactionStatus.DISPUTED,
        }
    ),
    TransactionStatus.DISPUTED: frozenset(
        {
            TransactionStatus.SETTLED,
            TransactionStatus.REJECTED,
        }
    ),
    TransactionStatus.SETTLED: frozenset(),
    TransactionStatus.REJECTED: frozenset(),
    TransactionStatus.EXPIRED: frozenset(),
}

TERMINAL_STATUSES: frozenset[TransactionStatus] = frozenset(
    {
        TransactionStatus.SETTLED,
        TransactionStatus.REJECTED,
        TransactionStatus.EXPIRED,
    }
)

OUTGOING_PENDING_STATUSES: frozenset[TransactionStatus] = frozenset(
    {
        TransactionStatus.CREATED,
        TransactionStatus.SIGNED,
        TransactionStatus.DELIVERED,
        TransactionStatus.SYNC_PENDING,
        TransactionStatus.VALIDATED,
        TransactionStatus.SETTLEMENT_PENDING,
        TransactionStatus.DISPUTED,
    }
)

INCOMING_PROVISIONAL_STATUSES: frozenset[TransactionStatus] = frozenset(
    {
        TransactionStatus.PROVISIONAL,
        TransactionStatus.OFFLINE_ACCEPTED,
        TransactionStatus.SYNC_PENDING,
        TransactionStatus.VALIDATED,
        TransactionStatus.SETTLEMENT_PENDING,
        TransactionStatus.DISPUTED,
    }
)


def generate_transaction_id() -> str:
    """Generate a globally unique offline transaction identifier."""
    return f"TXN-{uuid.uuid4().hex.upper()}"


def compute_payload_hash(
    *,
    transaction_id: str,
    sender_wallet_id: str,
    receiver_wallet_id: str,
    amount: Decimal | int | str,
    currency: str,
    created_at: datetime,
    expires_at: Optional[datetime],
) -> str:
    """Compute a deterministic SHA-256 digest of canonical transaction fields for integrity binding."""
    canonical = {
        "transaction_id": transaction_id,
        "sender_wallet_id": sender_wallet_id,
        "receiver_wallet_id": receiver_wallet_id,
        "amount": fmt_money(amount),
        "currency": currency.upper(),
        "created_at": fmt_dt(created_at),
        "expires_at": fmt_dt(expires_at),
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class TransactionManager:
    """Enforces transaction status transitions and maintains audit history."""

    def __init__(self, txn_repo: TransactionRepository) -> None:
        self._txn_repo = txn_repo

    @staticmethod
    def validate_transition(
        current_status: TransactionStatus,
        target_status: TransactionStatus,
    ) -> None:
        """Raise InvalidStatusTransitionError if transitioning between statuses is forbidden."""
        allowed = VALID_TRANSITIONS.get(current_status, frozenset())
        if target_status not in allowed:
            raise InvalidStatusTransitionError(
                f"Invalid transaction status transition: {current_status.value} -> {target_status.value}"
            )

    def create_with_initial_history(
        self,
        conn: sqlite3.Connection,
        txn: TransactionRecord,
        *,
        reason: str,
        actor: str = "WALLET_ENGINE",
        metadata: Optional[dict[str, Any]] = None,
    ) -> TransactionRecord:
        """Persist a new transaction and write its initial status history entry."""
        created = self._txn_repo.create(conn, txn)
        self._txn_repo.add_history(
            conn,
            TransactionStatusHistoryEntry(
                transaction_id=created.transaction_id,
                from_status=None,
                to_status=created.status,
                reason=reason,
                actor=actor,
                metadata=metadata or {},
                created_at=created.created_at,
            ),
        )
        return created

    def transition_status(
        self,
        conn: sqlite3.Connection,
        transaction_id: str,
        target_status: TransactionStatus,
        *,
        reason: Optional[str] = None,
        actor: str = "WALLET_ENGINE",
        metadata: Optional[dict[str, Any]] = None,
        updates: Optional[dict[str, Any]] = None,
    ) -> TransactionRecord:
        """Atomically validate and apply a status transition with audit history."""
        txn = self._txn_repo.get_required(conn, transaction_id)
        self.validate_transition(txn.status, target_status)

        patch: dict[str, Any] = {"status": target_status}
        if updates:
            patch.update(updates)
        updated_txn = txn.model_copy(update=patch)
        persisted = self._txn_repo.update(conn, updated_txn)

        self._txn_repo.add_history(
            conn,
            TransactionStatusHistoryEntry(
                transaction_id=txn.transaction_id,
                from_status=txn.status,
                to_status=target_status,
                reason=reason,
                actor=actor,
                metadata=metadata or {},
                created_at=utc_now(),
            ),
        )
        return persisted
