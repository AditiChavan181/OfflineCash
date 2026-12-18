"""Deterministic MockBankProvider for local development and automated tests."""

from datetime import datetime
import hashlib
import threading

from offlinecash_backend.banking.base import (
    BankProvider,
    ExternalBankStatementEntry,
    ExternalBankTransferResult,
)
from offlinecash_backend.db.base import ensure_utc, utc_now
from offlinecash_backend.exceptions import BankingIntegrationError


class MockBankProvider(BankProvider):
    """Sandbox banking provider; never connects to real bank APIs or stores real credentials."""

    provider_code = "mock"

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._statements: dict[str, list[ExternalBankStatementEntry]] = {}
        self._idempotent_results: dict[str, ExternalBankTransferResult] = {}

    def verify_account_link(self, *, external_account_ref: str, routing_code: str) -> bool:
        if external_account_ref.startswith("INVALID"):
            return False
        return len(external_account_ref.strip()) >= 4 and len(routing_code.strip()) >= 4

    def execute_inbound_collection(
        self,
        *,
        external_account_ref: str,
        amount_minor: int,
        currency: str,
        idempotency_key: str,
        wallet_tx_reference: str,
    ) -> ExternalBankTransferResult:
        if external_account_ref.startswith("FAIL_DEPOSIT"):
            raise BankingIntegrationError("Simulated bank inbound collection failure")
        with self._lock:
            cache_key = f"in:{idempotency_key}"
            if cache_key in self._idempotent_results:
                return self._idempotent_results[cache_key]
            ext_id = "mbank-in-" + hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()[:16]
            now = utc_now()
            result = ExternalBankTransferResult(
                external_bank_tx_id=ext_id,
                status="POSTED",
                amount_minor=amount_minor,
                currency=currency,
                occurred_at=now,
                metadata={"wallet_tx_reference": wallet_tx_reference},
            )
            self._idempotent_results[cache_key] = result
            self._statements.setdefault(external_account_ref, []).append(
                ExternalBankStatementEntry(
                    external_bank_tx_id=ext_id,
                    external_account_ref=external_account_ref,
                    direction="DEPOSIT",
                    amount_minor=amount_minor,
                    currency=currency,
                    status="POSTED",
                    occurred_at=now,
                    wallet_tx_reference=wallet_tx_reference,
                )
            )
            return result

    def execute_outbound_payout(
        self,
        *,
        external_account_ref: str,
        amount_minor: int,
        currency: str,
        idempotency_key: str,
        wallet_tx_reference: str,
    ) -> ExternalBankTransferResult:
        if external_account_ref.startswith("FAIL_PAYOUT"):
            raise BankingIntegrationError("Simulated bank outbound payout failure")
        with self._lock:
            cache_key = f"out:{idempotency_key}"
            if cache_key in self._idempotent_results:
                return self._idempotent_results[cache_key]
            ext_id = "mbank-out-" + hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()[:16]
            now = utc_now()
            result = ExternalBankTransferResult(
                external_bank_tx_id=ext_id,
                status="POSTED",
                amount_minor=amount_minor,
                currency=currency,
                occurred_at=now,
                metadata={"wallet_tx_reference": wallet_tx_reference},
            )
            self._idempotent_results[cache_key] = result
            self._statements.setdefault(external_account_ref, []).append(
                ExternalBankStatementEntry(
                    external_bank_tx_id=ext_id,
                    external_account_ref=external_account_ref,
                    direction="WITHDRAWAL",
                    amount_minor=amount_minor,
                    currency=currency,
                    status="POSTED",
                    occurred_at=now,
                    wallet_tx_reference=wallet_tx_reference,
                )
            )
            return result

    def fetch_statement_entries(
        self,
        *,
        external_account_ref: str,
        since: datetime | None = None,
    ) -> list[ExternalBankStatementEntry]:
        with self._lock:
            entries = list(self._statements.get(external_account_ref, []))
        if since is None:
            return entries
        since_utc = ensure_utc(since)
        return [e for e in entries if ensure_utc(e.occurred_at) >= since_utc]

    def inject_statement_entry(self, entry: ExternalBankStatementEntry) -> None:
        """Test helper for injecting orphan or mismatched external bank statement records."""
        with self._lock:
            self._statements.setdefault(entry.external_account_ref, []).append(entry)
