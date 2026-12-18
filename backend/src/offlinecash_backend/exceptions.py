"""Typed domain and financial exceptions for Offline Cash Backend."""

from typing import Any


class BackendError(Exception):
    """Base domain exception mapped to structured JSON HTTP responses."""

    code: str = "BACKEND_ERROR"
    http_status: int = 400

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        http_status: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code
        if http_status is not None:
            self.http_status = http_status
        self.details = details or {}


class AuthenticationError(BackendError):
    code = "AUTHENTICATION_ERROR"
    http_status = 401


class AuthorizationError(BackendError):
    code = "AUTHORIZATION_ERROR"
    http_status = 403


class NotFoundError(BackendError):
    code = "NOT_FOUND"
    http_status = 404


class ValidationDomainError(BackendError):
    code = "VALIDATION_ERROR"
    http_status = 422


class InsufficientFundsError(BackendError):
    code = "INSUFFICIENT_FUNDS"
    http_status = 409


class ConflictError(BackendError):
    code = "CONFLICT"
    http_status = 409


class IdempotencyConflictError(BackendError):
    code = "IDEMPOTENCY_CONFLICT"
    http_status = 409


class LedgerInvariantError(BackendError):
    code = "LEDGER_INVARIANT_ERROR"
    http_status = 500


class BankingIntegrationError(BackendError):
    code = "BANKING_INTEGRATION_ERROR"
    http_status = 502
