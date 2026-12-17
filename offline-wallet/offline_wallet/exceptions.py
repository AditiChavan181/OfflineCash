"""Domain exception hierarchy for the Offline Cash wallet engine."""


class OfflineWalletError(Exception):
    """Base exception for all offline wallet errors."""


class ValidationError(OfflineWalletError):
    """Raised when input data or financial constraints fail validation."""


class WalletNotFoundError(OfflineWalletError):
    """Raised when a target wallet does not exist in local storage."""


class WalletAlreadyExistsError(OfflineWalletError):
    """Raised when attempting to create a wallet with an existing wallet ID."""


class WalletInactiveError(OfflineWalletError):
    """Raised when attempting operations on a suspended or locked wallet."""


class InsufficientAllowanceError(OfflineWalletError):
    """Raised when available offline allowance is insufficient for an outgoing transaction."""


class AllowanceError(OfflineWalletError):
    """Base exception for offline allowance errors."""


class AllowanceExpiredError(AllowanceError):
    """Raised when an offline allowance has expired."""


class AllowanceVerificationError(AllowanceError):
    """Raised when offline allowance authenticity verification fails."""


class TransactionNotFoundError(OfflineWalletError):
    """Raised when a transaction cannot be found in local storage."""


class DuplicateTransactionError(OfflineWalletError):
    """Raised when a duplicate transaction violates idempotency or uniqueness."""


class InvalidStatusTransitionError(OfflineWalletError):
    """Raised when an invalid transaction status transition is attempted."""


class SignatureVerificationError(OfflineWalletError):
    """Raised when incoming transaction signature verification fails."""


class SigningError(OfflineWalletError):
    """Raised when signing an outgoing transaction fails."""


class TransactionExpiredError(OfflineWalletError):
    """Raised when a transaction has passed its expiry timestamp."""


class SyncError(OfflineWalletError):
    """Raised when synchronization with the backend fails."""


class ConflictError(OfflineWalletError):
    """Raised when a state or reconciliation conflict is detected."""


class DatabaseConsistencyError(OfflineWalletError):
    """Raised when local wallet accounting invariants are violated."""
