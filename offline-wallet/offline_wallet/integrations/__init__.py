"""External integration interfaces for security, backend, and communication modules."""

from offline_wallet.integrations.backend_interface import (
    AuthorisedAllowancePayload,
    BackendInterface,
    ReconciliationItem,
    ReconciliationStatus,
    SyncBatchRequest,
    SyncBatchResponse,
    SyncTransactionItem,
    WalletRegistrationPayload,
)
from offline_wallet.integrations.communication_interface import (
    CommunicationInterface,
    DeliveryReceipt,
    IncomingTransportPayload,
    OutgoingTransportEnvelope,
)
from offline_wallet.integrations.security_interface import (
    AllowanceVerificationResult,
    SecurityInterface,
    SignatureRequest,
    SignedTransactionPayload,
    VerificationRequest,
    VerificationResult,
)

__all__ = [
    "AllowanceVerificationResult",
    "AuthorisedAllowancePayload",
    "BackendInterface",
    "CommunicationInterface",
    "DeliveryReceipt",
    "IncomingTransportPayload",
    "OutgoingTransportEnvelope",
    "ReconciliationItem",
    "ReconciliationStatus",
    "SecurityInterface",
    "SignatureRequest",
    "SignedTransactionPayload",
    "SyncBatchRequest",
    "SyncBatchResponse",
    "SyncTransactionItem",
    "VerificationRequest",
    "VerificationResult",
    "WalletRegistrationPayload",
]
