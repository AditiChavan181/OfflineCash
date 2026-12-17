"""Typed security exceptions for OfflineCash."""


class SecurityError(Exception):
    """Base exception for all OfflineCash security failures."""

    code: str = "SECURITY_ERROR"
    http_status: int = 400

    def __init__(self, message: str, *, code: str | None = None, http_status: int | None = None) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code
        if http_status is not None:
            self.http_status = http_status


class CanonicalizationError(SecurityError):
    """Raised when a payload contains non-canonical or disallowed types (e.g., floats)."""

    code = "CANONICALIZATION_ERROR"
    http_status = 422


class CryptographyError(SecurityError):
    """Raised on encryption, decryption, or key-format failure."""

    code = "CRYPTOGRAPHY_ERROR"
    http_status = 400


class SignatureVerificationError(SecurityError):
    """Raised when an Ed25519 signature or key binding fails verification."""

    code = "INVALID_SIGNATURE"
    http_status = 401


class KeyManagementError(SecurityError):
    """Raised for missing, expired, rotated, or revoked keys."""

    code = "KEY_MANAGEMENT_ERROR"
    http_status = 403


class DeviceSecurityError(SecurityError):
    """Raised when a device is unknown, revoked, quarantined, or fails attestation."""

    code = "DEVICE_SECURITY_ERROR"
    http_status = 403


class ReplayDetectedError(SecurityError):
    """Raised on duplicate nonce/tx_id, expired TTL, future skew, or sequence rollback."""

    code = "REPLAY_DETECTED"
    http_status = 409


class AllowanceValidationError(SecurityError):
    """Raised when an offline allowance is forged, expired, unbound, or exceeded."""

    code = "ALLOWANCE_VIOLATION"
    http_status = 403


class DoubleSpendError(SecurityError):
    """Raised when conflicting spends, chain forks, or overdraws are detected."""

    code = "DOUBLE_SPEND_DETECTED"
    http_status = 409


class FraudBlockedError(SecurityError):
    """Raised when fraud risk score crosses the blocking threshold."""

    code = "FRAUD_BLOCKED"
    http_status = 403


class AuditIntegrityError(SecurityError):
    """Raised when audit log chain verification detects tampering."""

    code = "AUDIT_INTEGRITY_ERROR"
    http_status = 500
