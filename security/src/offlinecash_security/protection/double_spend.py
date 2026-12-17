"""Double-spending risk detection for offline hash-chained transactions."""

from offlinecash_security.crypto.hashing import GENESIS_HASH, constant_time_equals
from offlinecash_security.exceptions import DoubleSpendError
from offlinecash_security.schemas import (
    DoubleSpendAssessment,
    DoubleSpendVerdict,
    OfflineAllowancePayload,
    OfflineTransactionPayload,
)
from offlinecash_security.storage.base import SecurityStore, StoredTransactionRecord


class DoubleSpendDetector:
    """Detects offline double-spending via sequence collisions, hash-chain forks, and overdraws."""

    def __init__(self, store: SecurityStore) -> None:
        self._store = store

    def evaluate(
        self,
        tx: OfflineTransactionPayload,
        allowance: OfflineAllowancePayload,
        *,
        tx_hash: str | None = None,
        raise_on_confirmed: bool = True,
    ) -> DoubleSpendAssessment:
        """Evaluate an offline transaction against existing ledger records for the same epoch."""
        existing = self._store.list_epoch_transactions(tx.wallet_id, tx.allowance_epoch)
        cumulative_spent = sum(r.amount_minor for r in existing)
        by_seq: dict[int, StoredTransactionRecord] = {r.spend_seq: r for r in existing}

        # 0. Allowance certificate consistency within an epoch.
        mismatched_allowance = [r.tx_id for r in existing if r.allowance_id != allowance.allowance_id]
        if mismatched_allowance:
            assessment = DoubleSpendAssessment(
                verdict=DoubleSpendVerdict.CONFIRMED_DOUBLE_SPEND,
                reason=(
                    f"Conflicting allowance_id '{allowance.allowance_id}' used in epoch {tx.allowance_epoch}"
                ),
                conflicting_tx_ids=mismatched_allowance,
                cumulative_spent_minor=cumulative_spent,
                allowance_limit_minor=allowance.max_total_minor,
            )
            if raise_on_confirmed:
                raise DoubleSpendError(assessment.reason)
            return assessment

        # 1. Sequence collision: two distinct transactions claim the same spend_seq in one epoch.
        colliding = by_seq.get(tx.spend_seq)
        if colliding is not None and colliding.tx_id != tx.tx_id:
            assessment = DoubleSpendAssessment(
                verdict=DoubleSpendVerdict.CONFIRMED_DOUBLE_SPEND,
                reason=(
                    f"Equivocation: spend_seq {tx.spend_seq} already claimed by tx {colliding.tx_id}"
                ),
                conflicting_tx_ids=[colliding.tx_id],
                cumulative_spent_minor=cumulative_spent,
                allowance_limit_minor=allowance.max_total_minor,
            )
            if raise_on_confirmed:
                raise DoubleSpendError(assessment.reason)
            return assessment

        # 2. Hash-chain fork check against the immediate predecessor (or genesis for seq=1).
        if tx.spend_seq == 1:
            if not constant_time_equals(tx.prev_tx_hash, GENESIS_HASH):
                assessment = DoubleSpendAssessment(
                    verdict=DoubleSpendVerdict.CONFIRMED_DOUBLE_SPEND,
                    reason="Invalid genesis prev_tx_hash for spend_seq=1 (possible hidden fork)",
                    conflicting_tx_ids=[r.tx_id for r in existing],
                    cumulative_spent_minor=cumulative_spent,
                    allowance_limit_minor=allowance.max_total_minor,
                )
                if raise_on_confirmed:
                    raise DoubleSpendError(assessment.reason)
                return assessment
        else:
            prev_record = by_seq.get(tx.spend_seq - 1)
            if prev_record is not None and not constant_time_equals(tx.prev_tx_hash, prev_record.tx_hash):
                assessment = DoubleSpendAssessment(
                    verdict=DoubleSpendVerdict.CONFIRMED_DOUBLE_SPEND,
                    reason=(
                        f"Offline hash-chain fork detected at spend_seq={tx.spend_seq}: "
                        f"prev_tx_hash does not match tx {prev_record.tx_id}"
                    ),
                    conflicting_tx_ids=[prev_record.tx_id],
                    cumulative_spent_minor=cumulative_spent,
                    allowance_limit_minor=allowance.max_total_minor,
                )
                if raise_on_confirmed:
                    raise DoubleSpendError(assessment.reason)
                return assessment

            next_record = by_seq.get(tx.spend_seq + 1)
            if (
                next_record is not None
                and tx_hash is not None
                and not constant_time_equals(next_record.prev_tx_hash, tx_hash)
            ):
                assessment = DoubleSpendAssessment(
                    verdict=DoubleSpendVerdict.CONFIRMED_DOUBLE_SPEND,
                    reason=(
                        f"Offline hash-chain fork detected: tx {next_record.tx_id} at spend_seq={tx.spend_seq + 1} "
                        "does not link to this transaction"
                    ),
                    conflicting_tx_ids=[next_record.tx_id],
                    cumulative_spent_minor=cumulative_spent,
                    allowance_limit_minor=allowance.max_total_minor,
                )
                if raise_on_confirmed:
                    raise DoubleSpendError(assessment.reason)
                return assessment

        # 3. Cumulative allowance overdraw across synced transactions.
        projected_total = cumulative_spent + tx.amount_minor
        if projected_total > allowance.max_total_minor:
            assessment = DoubleSpendAssessment(
                verdict=DoubleSpendVerdict.CONFIRMED_DOUBLE_SPEND,
                reason=(
                    f"Cumulative offline spend {projected_total} exceeds allowance "
                    f"{allowance.max_total_minor}"
                ),
                conflicting_tx_ids=[r.tx_id for r in existing],
                cumulative_spent_minor=cumulative_spent,
                allowance_limit_minor=allowance.max_total_minor,
            )
            if raise_on_confirmed:
                raise DoubleSpendError(assessment.reason)
            return assessment

        # 4. Out-of-order / missing predecessor gap signals double-spend risk pending full sync.
        expected_next_seq = (max(by_seq.keys()) + 1) if by_seq else 1
        if tx.spend_seq > expected_next_seq:
            return DoubleSpendAssessment(
                verdict=DoubleSpendVerdict.SUSPECT_HOLD,
                reason=(
                    f"Missing intermediate offline transactions: expected spend_seq={expected_next_seq}, "
                    f"received {tx.spend_seq}"
                ),
                conflicting_tx_ids=[],
                cumulative_spent_minor=cumulative_spent,
                allowance_limit_minor=allowance.max_total_minor,
            )

        return DoubleSpendAssessment(
            verdict=DoubleSpendVerdict.CLEAR,
            reason="Hash chain continuous and within offline allowance",
            conflicting_tx_ids=[],
            cumulative_spent_minor=cumulative_spent,
            allowance_limit_minor=allowance.max_total_minor,
        )
