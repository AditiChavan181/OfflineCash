"""Rule-based and behavioral fraud detection engine for offline transactions."""

from datetime import datetime, timedelta, timezone

from offlinecash_security.config import SecuritySettings
from offlinecash_security.schemas import (
    DeviceRecord,
    DeviceStatus,
    FraudAction,
    FraudAssessment,
    OfflineAllowancePayload,
    OfflineTransactionPayload,
    RiskLevel,
)
from offlinecash_security.storage.base import SecurityStore


class FraudDetector:
    """Evaluates velocity, structuring/smurfing, failure bursts, and device risk signals."""

    def __init__(
        self,
        store: SecurityStore,
        settings: SecuritySettings | None = None,
    ) -> None:
        self._store = store
        self._settings = settings or SecuritySettings()

    def assess_transaction(
        self,
        tx: OfflineTransactionPayload,
        allowance: OfflineAllowancePayload,
        device: DeviceRecord,
        *,
        cumulative_spent_minor: int,
        now: datetime | None = None,
    ) -> FraudAssessment:
        """Compute an explainable fraud risk score (0-100) and enforcement action."""
        check_time = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        score = 0
        rules: list[str] = []
        details: dict[str, int | float | str] = {}

        # 1. Device integrity signal
        if device.is_rooted_or_tampered or device.status != DeviceStatus.ACTIVE:
            score += 80
            rules.append("DEVICE_TAMPER_OR_UNTRUSTED")

        # 2. Velocity burst within configured sliding window
        window_start = check_time - timedelta(seconds=self._settings.velocity_window_seconds)
        recent_txs = self._store.list_recent_wallet_transactions(tx.wallet_id, window_start)
        details["recent_tx_count"] = len(recent_txs)
        if len(recent_txs) >= self._settings.velocity_max_tx_count:
            score += 35
            rules.append("VELOCITY_BURST")

        # 3. Structuring / smurfing just below per-transaction cap
        near_limit_floor = int(allowance.max_tx_minor * self._settings.structuring_ratio_threshold)
        if tx.amount_minor >= near_limit_floor:
            recent_near_limit = sum(1 for r in recent_txs if r.amount_minor >= near_limit_floor)
            details["recent_near_limit_count"] = recent_near_limit
            if recent_near_limit >= self._settings.structuring_min_count - 1:
                score += 40
                rules.append("SMURFING_STRUCTURING")

        # 4. Repeated recent security/crypto failures on wallet or device
        failure_since = check_time - timedelta(seconds=self._settings.velocity_window_seconds)
        wallet_failures = self._store.count_recent_security_failures(tx.wallet_id, failure_since)
        device_failures = self._store.count_recent_security_failures(tx.device_id, failure_since)
        max_failures = max(wallet_failures, device_failures)
        details["recent_security_failures"] = max_failures
        if max_failures >= self._settings.failure_burst_threshold:
            score += 45
            rules.append("REPEATED_SECURITY_FAILURES")

        # 5. Excessive offline age nearing allowance expiry
        age_seconds = max(0.0, (check_time - tx.created_at).total_seconds())
        if age_seconds > self._settings.max_offline_tx_ttl_seconds * 0.8:
            score += 20
            rules.append("EXCESSIVE_OFFLINE_DURATION")

        # 6. Rapid near-exhaustion of total offline allowance in one burst
        projected_total = cumulative_spent_minor + tx.amount_minor
        if (
            projected_total >= int(allowance.max_total_minor * 0.95)
            and len(recent_txs) >= 2
        ):
            score += 15
            rules.append("ALLOWANCE_RAPID_DRAIN")

        score = min(100, score)
        if score >= self._settings.fraud_block_score:
            risk_level = RiskLevel.CRITICAL
            action = FraudAction.BLOCK_AND_QUARANTINE
        elif score >= self._settings.fraud_challenge_score:
            risk_level = RiskLevel.HIGH
            action = FraudAction.CHALLENGE
        elif score >= 20:
            risk_level = RiskLevel.MEDIUM
            action = FraudAction.ALLOW
        else:
            risk_level = RiskLevel.LOW
            action = FraudAction.ALLOW

        return FraudAssessment(
            score=score,
            risk_level=risk_level,
            action=action,
            triggered_rules=rules,
            details=details,
        )
