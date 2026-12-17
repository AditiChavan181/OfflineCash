"""Unified SecurityEngine orchestrating cryptography, trust, protection, fraud, and audit."""

import threading
from datetime import datetime, timezone

from offlinecash_security.audit.logger import AuditLogger
from offlinecash_security.config import SecuritySettings
from offlinecash_security.crypto.hashing import constant_time_equals, domain_hash
from offlinecash_security.crypto.keystore import EncryptedKeyStore
from offlinecash_security.crypto.signatures import assert_valid_signature, sign_payload
from offlinecash_security.exceptions import DoubleSpendError, FraudBlockedError, SecurityError
from offlinecash_security.protection.double_spend import DoubleSpendDetector
from offlinecash_security.protection.fraud import FraudDetector
from offlinecash_security.protection.replay import ReplayGuard
from offlinecash_security.schemas import (
    DoubleSpendVerdict,
    FraudAction,
    OfflineTransactionPayload,
    SignedOfflineTransaction,
    VerificationResult,
)
from offlinecash_security.storage.base import StoredTransactionRecord
from offlinecash_security.storage.sqlite_store import SQLiteSecurityStore
from offlinecash_security.trust.allowance import AllowanceManager
from offlinecash_security.trust.device import DeviceSecurityManager

TX_DOMAIN = "OFFLINE_TX"


class SecurityEngine:
    """High-level facade integrating all Person 4 security controls."""

    def __init__(
        self,
        *,
        master_passphrase: str,
        db_path: str = ":memory:",
        settings: SecuritySettings | None = None,
    ) -> None:
        self.settings = settings or SecuritySettings()
        self.store = SQLiteSecurityStore(db_path=db_path)
        self.keystore = EncryptedKeyStore(
            master_passphrase=master_passphrase,
            pbkdf2_iterations=self.settings.pbkdf2_iterations,
        )
        self.devices = DeviceSecurityManager(self.store, self.keystore, self.settings)
        self.allowances = AllowanceManager(self.keystore, self.settings)
        self.replay = ReplayGuard(self.store, self.settings)
        self.double_spend = DoubleSpendDetector(self.store)
        self.fraud = FraudDetector(self.store, self.settings)
        self.audit = AuditLogger(self.store, self.settings)
        self._tx_lock = threading.RLock()

    def close(self) -> None:
        """Close backing store resources."""
        self.store.close()

    def compute_tx_hash(self, payload: OfflineTransactionPayload) -> str:
        """Compute canonical domain-separated SHA-256 hash of an offline transaction."""
        return domain_hash(TX_DOMAIN, payload, prefix=self.settings.domain_prefix)

    @staticmethod
    def sign_transaction(
        private_key_bytes: bytes,
        payload: OfflineTransactionPayload,
        *,
        prefix: str = "OFFLINECASH:V1",
    ) -> str:
        """Helper for wallets/tests to sign an OfflineTransactionPayload with Ed25519."""
        return sign_payload(private_key_bytes, TX_DOMAIN, payload, prefix=prefix)

    def validate_offline_transaction(
        self,
        signed_tx: SignedOfflineTransaction,
        *,
        already_spent_minor: int = 0,
        expected_prev_tx_hash: str | None = None,
        now: datetime | None = None,
    ) -> tuple[str, int]:
        """Stateless validation of signature, device, allowance caps, and optional chain link.

        Designed for Person 3 (offline-wallet pre-sync validation) and Person 1 pre-checks.
        Returns (tx_hash, remaining_allowance_minor).
        """
        check_time = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        tx = signed_tx.payload
        tx_hash = self.compute_tx_hash(tx)

        device = self.devices.get_active_device(
            tx.device_id,
            expected_wallet_id=tx.wallet_id,
            expected_kid=tx.signer_kid,
            now=check_time,
        )
        assert_valid_signature(
            device.public_key_b64,
            TX_DOMAIN,
            tx,
            signed_tx.signature_b64,
            prefix=self.settings.domain_prefix,
            context="offline transaction signature",
        )
        remaining = self.allowances.validate_spend_against_allowance(
            tx,
            signed_tx.allowance,
            already_spent_minor=already_spent_minor,
            now=check_time,
        )
        if expected_prev_tx_hash is not None and not constant_time_equals(
            tx.prev_tx_hash, expected_prev_tx_hash
        ):
            raise DoubleSpendError("Transaction prev_tx_hash does not match expected offline chain head")
        return tx_hash, remaining

    def verify_transaction_chain(
        self,
        transactions: list[SignedOfflineTransaction],
        *,
        now: datetime | None = None,
    ) -> list[VerificationResult]:
        """Verify and synchronize a sequence/batch of offline transactions atomically under lock."""
        with self._tx_lock:
            return [
                self.verify_and_record_transaction(signed_tx, now=now)
                for signed_tx in transactions
            ]

    def verify_and_record_transaction(
        self,
        signed_tx: SignedOfflineTransaction,
        *,
        now: datetime | None = None,
    ) -> VerificationResult:
        """Execute full verification pipeline: device -> signature -> allowance -> replay -> double-spend -> fraud -> audit."""
        check_time = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        tx = signed_tx.payload
        tx_hash = self.compute_tx_hash(tx)

        with self._tx_lock:
            try:
                # 1. Device status & key binding
                device = self.devices.get_active_device(
                    tx.device_id,
                    expected_wallet_id=tx.wallet_id,
                    expected_kid=tx.signer_kid,
                    now=check_time,
                )

                # 2. Ed25519 signature over canonical domain-separated transaction payload
                assert_valid_signature(
                    device.public_key_b64,
                    TX_DOMAIN,
                    tx,
                    signed_tx.signature_b64,
                    prefix=self.settings.domain_prefix,
                    context="offline transaction signature",
                )

                # 3. Allowance signature, bindings, and per-tx cap BEFORE ledger queries
                allowance_payload = self.allowances.verify_tx_allowance_binding(
                    tx,
                    signed_tx.allowance,
                    now=check_time,
                )

                # 4. Replay freshness, tx_id, and nonce check
                self.replay.validate_freshness_and_nonce(tx, now=check_time)

                # 5. Double-spending risk & hash-chain equivocation check
                ds_assessment = self.double_spend.evaluate(
                    tx,
                    allowance_payload,
                    tx_hash=tx_hash,
                    raise_on_confirmed=True,
                )

                # 6. Monotonic sequence check (runs after double-spend collision check)
                self.replay.validate_monotonic_sequence(tx)

                # 7. Cumulative allowance cap validation
                remaining_minor = self.allowances.validate_spend_against_allowance(
                    tx,
                    signed_tx.allowance,
                    already_spent_minor=ds_assessment.cumulative_spent_minor,
                    now=check_time,
                )

                # 8. Fraud risk scoring
                fraud_assessment = self.fraud.assess_transaction(
                    tx,
                    allowance_payload,
                    device,
                    cumulative_spent_minor=ds_assessment.cumulative_spent_minor,
                    now=check_time,
                )
                if fraud_assessment.action == FraudAction.BLOCK_AND_QUARANTINE:
                    self.devices.quarantine_device(
                        device.device_id,
                        f"fraud_blocked:{','.join(fraud_assessment.triggered_rules)}",
                        now=check_time,
                    )
                    raise FraudBlockedError(
                        f"Transaction blocked by fraud engine (score={fraud_assessment.score}): "
                        f"{', '.join(fraud_assessment.triggered_rules)}"
                    )

                # 9. Hold on missing chain predecessor or high-risk challenge
                if (
                    ds_assessment.verdict == DoubleSpendVerdict.SUSPECT_HOLD
                    or fraud_assessment.action == FraudAction.CHALLENGE
                ):
                    outcome = "HELD" if ds_assessment.verdict == DoubleSpendVerdict.SUSPECT_HOLD else "CHALLENGE"
                    audit_entry = self.audit.log_event(
                        event_type="OFFLINE_TX_VERIFY",
                        actor_id=tx.wallet_id,
                        outcome=outcome,
                        details={
                            "tx_id": tx.tx_id,
                            "device_id": tx.device_id,
                            "amount_minor": tx.amount_minor,
                            "double_spend_verdict": ds_assessment.verdict.value,
                            "fraud_score": fraud_assessment.score,
                            "fraud_rules": fraud_assessment.triggered_rules,
                        },
                        now=check_time,
                    )
                    return VerificationResult(
                        accepted=False,
                        tx_id=tx.tx_id,
                        tx_hash=tx_hash,
                        remaining_allowance_minor=remaining_minor,
                        double_spend=ds_assessment,
                        fraud=fraud_assessment,
                        audit_entry_hash=audit_entry.entry_hash,
                    )

                # 10. Atomically commit replay markers and transaction ledger record
                self.store.commit_verified_transaction(
                    StoredTransactionRecord(
                        tx_id=tx.tx_id,
                        wallet_id=tx.wallet_id,
                        device_id=tx.device_id,
                        recipient_id=tx.recipient_id,
                        allowance_id=tx.allowance_id,
                        allowance_epoch=tx.allowance_epoch,
                        spend_seq=tx.spend_seq,
                        amount_minor=tx.amount_minor,
                        nonce=tx.nonce,
                        prev_tx_hash=tx.prev_tx_hash,
                        tx_hash=tx_hash,
                        created_at=tx.created_at,
                        recorded_at=check_time,
                    )
                )
                audit_entry = self.audit.log_event(
                    event_type="OFFLINE_TX_VERIFY",
                    actor_id=tx.wallet_id,
                    outcome="ACCEPTED",
                    details={
                        "tx_id": tx.tx_id,
                        "device_id": tx.device_id,
                        "recipient_id": tx.recipient_id,
                        "amount_minor": tx.amount_minor,
                        "spend_seq": tx.spend_seq,
                        "remaining_allowance_minor": remaining_minor,
                        "fraud_score": fraud_assessment.score,
                    },
                    now=check_time,
                )
                return VerificationResult(
                    accepted=True,
                    tx_id=tx.tx_id,
                    tx_hash=tx_hash,
                    remaining_allowance_minor=remaining_minor,
                    double_spend=ds_assessment,
                    fraud=fraud_assessment,
                    audit_entry_hash=audit_entry.entry_hash,
                )
            except SecurityError as exc:
                self.store.record_security_failure(tx.wallet_id, exc.code, check_time)
                self.store.record_security_failure(tx.device_id, exc.code, check_time)
                self.audit.log_event(
                    event_type="OFFLINE_TX_VERIFY",
                    actor_id=tx.wallet_id,
                    outcome="REJECTED",
                    details={
                        "tx_id": tx.tx_id,
                        "device_id": tx.device_id,
                        "error_code": exc.code,
                        "reason": str(exc),
                    },
                    now=check_time,
                )
                raise
