"""Provider-independent banking adapter interface."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class ExternalBankTransferResult:
    external_bank_tx_id: str
    status: str  # POSTED | PENDING | FAILED
    amount_minor: int
    currency: str
    occurred_at: datetime
    metadata: dict[str, str]


@dataclass(frozen=True, slots=True)
class ExternalBankStatementEntry:
    external_bank_tx_id: str
    external_account_ref: str
    direction: str  # DEPOSIT | WITHDRAWAL
    amount_minor: int
    currency: str
    status: str  # POSTED | PENDING | FAILED | RETURNED
    occurred_at: datetime
    wallet_tx_reference: str | None = None


class BankProvider(ABC):
    """Abstract banking provider interface (implemented by sandbox/real adapters)."""

    provider_code: str

    @abstractmethod
    def verify_account_link(self, *, external_account_ref: str, routing_code: str) -> bool:
        """Verify that an external bank account reference is valid for linking."""

    @abstractmethod
    def execute_inbound_collection(
        self,
        *,
        external_account_ref: str,
        amount_minor: int,
        currency: str,
        idempotency_key: str,
        wallet_tx_reference: str,
    ) -> ExternalBankTransferResult:
        """Initiate an inbound bank-to-wallet funding transfer."""

    @abstractmethod
    def execute_outbound_payout(
        self,
        *,
        external_account_ref: str,
        amount_minor: int,
        currency: str,
        idempotency_key: str,
        wallet_tx_reference: str,
    ) -> ExternalBankTransferResult:
        """Initiate an outbound wallet-to-bank payout."""

    @abstractmethod
    def fetch_statement_entries(
        self,
        *,
        external_account_ref: str,
        since: datetime | None = None,
    ) -> list[ExternalBankStatementEntry]:
        """Fetch external bank statement entries for sync and reconciliation."""
