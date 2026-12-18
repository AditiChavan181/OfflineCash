"""Replay protection: nonce uniqueness, timestamp freshness/skew, and sequence monotonicity."""

from datetime import datetime, timezone

from offlinecash_security.config import SecuritySettings
from offlinecash_security.exceptions import ReplayDetectedError
from offlinecash_security.schemas import OfflineTransactionPayload
from offlinecash_security.storage.base import SecurityStore


class ReplayGuard:
    """Prevents replay attacks using nonces, bounded clock-skew/TTL, and monotonic counters."""

    def __init__(
        self,
        store: SecurityStore,
        settings: SecuritySettings | None = None,
    ) -> None:
        self._store = store
        self._settings = settings or SecuritySettings()

    def validate_freshness_and_nonce(
        self,
        tx: OfflineTransactionPayload,
        *,
        now: datetime | None = None,
    ) -> None:
        """Verify timestamp bounds and ensure tx_id and nonce have never been used."""
        check_time = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        age_seconds = (check_time - tx.created_at).total_seconds()

        if age_seconds < -self._settings.max_future_skew_seconds:
            raise ReplayDetectedError(
                f"Transaction timestamp is too far in the future ({-age_seconds:.1f}s ahead)"
            )
        max_age = self._settings.max_offline_tx_ttl_seconds + self._settings.max_past_skew_seconds
        if age_seconds > max_age:
            raise ReplayDetectedError(
                f"Offline transaction expired: age {age_seconds:.1f}s exceeds limit {max_age}s"
            )

        if self._store.get_transaction_by_id(tx.tx_id) is not None:
            raise ReplayDetectedError(f"Duplicate transaction ID replay detected: {tx.tx_id}")

        if self._store.has_seen_nonce(tx.wallet_id, tx.nonce):
            raise ReplayDetectedError(f"Duplicate nonce replay detected for wallet {tx.wallet_id}")

    def validate_monotonic_sequence(self, tx: OfflineTransactionPayload) -> None:
        """Ensure spend_seq never rolls back below the highest committed sequence."""
        last_seq = self._store.get_last_spend_seq(tx.wallet_id, tx.allowance_epoch)
        if tx.spend_seq <= last_seq:
            raise ReplayDetectedError(
                f"Monotonic sequence rollback detected: got spend_seq={tx.spend_seq}, last={last_seq}"
            )

    def commit_replay_markers(
        self,
        tx: OfflineTransactionPayload,
        *,
        now: datetime | None = None,
    ) -> None:
        """Persist nonce and updated monotonic sequence after full validation succeeds."""
        ts = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        self._store.record_nonce(tx.wallet_id, tx.nonce, tx.tx_id, ts)
        last_seq = self._store.get_last_spend_seq(tx.wallet_id, tx.allowance_epoch)
        if tx.spend_seq > last_seq:
            self._store.set_last_spend_seq(tx.wallet_id, tx.allowance_epoch, tx.spend_seq)
