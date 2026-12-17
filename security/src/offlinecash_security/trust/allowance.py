"""Signed offline allowance issuance and bounded offline spend validation."""

from datetime import datetime, timedelta, timezone

from offlinecash_security.config import SecuritySettings
from offlinecash_security.crypto.keystore import EncryptedKeyStore
from offlinecash_security.crypto.signatures import assert_valid_signature
from offlinecash_security.exceptions import (
    AllowanceValidationError,
    KeyManagementError,
    SignatureVerificationError,
)
from offlinecash_security.schemas import (
    KeyRole,
    OfflineAllowancePayload,
    OfflineTransactionPayload,
    SignedOfflineAllowance,
)

ALLOWANCE_DOMAIN = "OFFLINE_ALLOWANCE"


class AllowanceManager:
    """Issues and cryptographically validates bounded offline spending allowances."""

    def __init__(
        self,
        keystore: EncryptedKeyStore,
        settings: SecuritySettings | None = None,
    ) -> None:
        self._keystore = keystore
        self._settings = settings or SecuritySettings()

    def issue_allowance(
        self,
        *,
        allowance_id: str,
        wallet_id: str,
        device_id: str,
        allowance_epoch: int,
        issuer_kid: str,
        max_total_minor: int | None = None,
        max_tx_minor: int | None = None,
        currency: str = "INR",
        ttl_seconds: int | None = None,
        now: datetime | None = None,
    ) -> SignedOfflineAllowance:
        """Create and sign a bounded offline allowance certificate for a wallet/device pair."""
        if ttl_seconds is not None and ttl_seconds <= 0:
            raise AllowanceValidationError("ttl_seconds must be strictly positive")
        issued_at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        total_cap = max_total_minor if max_total_minor is not None else self._settings.default_max_allowance_minor
        tx_cap = max_tx_minor if max_tx_minor is not None else self._settings.default_max_tx_minor
        if tx_cap > total_cap:
            raise AllowanceValidationError("max_tx_minor cannot exceed max_total_minor")
        ttl = ttl_seconds if ttl_seconds is not None else self._settings.max_offline_tx_ttl_seconds

        issuer_meta = self._keystore.assert_key_usable_for_verification(
            issuer_kid, expected_role=KeyRole.ISSUER, now=issued_at
        )
        payload = OfflineAllowancePayload(
            allowance_id=allowance_id,
            wallet_id=wallet_id,
            device_id=device_id,
            allowance_epoch=allowance_epoch,
            currency=currency,
            max_total_minor=total_cap,
            max_tx_minor=tx_cap,
            issued_at=issued_at,
            expires_at=issued_at + timedelta(seconds=ttl),
            issuer_kid=issuer_meta.kid,
        )
        signature_b64 = self._keystore.sign(
            issuer_meta.kid,
            ALLOWANCE_DOMAIN,
            payload,
            prefix=self._settings.domain_prefix,
            now=issued_at,
        )
        return SignedOfflineAllowance(payload=payload, signature_b64=signature_b64)

    def verify_allowance(
        self,
        allowance: SignedOfflineAllowance,
        *,
        now: datetime | None = None,
    ) -> OfflineAllowancePayload:
        """Verify issuer signature, key status, internal caps, and expiry of an allowance."""
        check_time = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        payload = allowance.payload
        try:
            issuer_meta = self._keystore.assert_key_usable_for_verification(
                payload.issuer_kid,
                expected_role=KeyRole.ISSUER,
                now=check_time,
            )
            assert_valid_signature(
                issuer_meta.public_key_b64,
                ALLOWANCE_DOMAIN,
                payload,
                allowance.signature_b64,
                prefix=self._settings.domain_prefix,
                context="offline allowance signature",
            )
        except (KeyManagementError, SignatureVerificationError) as exc:
            raise AllowanceValidationError(str(exc)) from exc

        if payload.max_tx_minor > payload.max_total_minor:
            raise AllowanceValidationError("Allowance max_tx_minor exceeds max_total_minor")
        if payload.expires_at <= payload.issued_at:
            raise AllowanceValidationError("Allowance expiry must be after issued_at")
        if check_time > payload.expires_at:
            raise AllowanceValidationError("Offline allowance has expired")
        return payload

    def verify_tx_allowance_binding(
        self,
        tx: OfflineTransactionPayload,
        allowance: SignedOfflineAllowance,
        *,
        now: datetime | None = None,
    ) -> OfflineAllowancePayload:
        """Verify allowance certificate and ensure tx bindings & per-tx cap match before ledger checks."""
        check_time = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        a = self.verify_allowance(allowance, now=check_time)
        if tx.allowance_id != a.allowance_id:
            raise AllowanceValidationError("Transaction allowance_id does not match certificate")
        if tx.allowance_epoch != a.allowance_epoch:
            raise AllowanceValidationError("Transaction allowance_epoch does not match certificate")
        if tx.wallet_id != a.wallet_id:
            raise AllowanceValidationError("Transaction wallet_id does not match allowance binding")
        if tx.device_id != a.device_id:
            raise AllowanceValidationError("Transaction device_id does not match allowance binding")
        if tx.currency != a.currency:
            raise AllowanceValidationError("Transaction currency does not match allowance currency")
        if tx.created_at < a.issued_at:
            raise AllowanceValidationError("Transaction timestamp predates allowance issuance")
        if tx.created_at > a.expires_at:
            raise AllowanceValidationError("Transaction timestamp exceeds allowance expiration")
        if tx.amount_minor > a.max_tx_minor:
            raise AllowanceValidationError(
                f"Transaction amount {tx.amount_minor} exceeds per-tx offline cap {a.max_tx_minor}"
            )
        return a

    def validate_spend_against_allowance(
        self,
        tx: OfflineTransactionPayload,
        allowance: SignedOfflineAllowance,
        *,
        already_spent_minor: int,
        now: datetime | None = None,
    ) -> int:
        """Validate a transaction against its signed allowance and return remaining balance."""
        if already_spent_minor < 0:
            raise AllowanceValidationError("already_spent_minor cannot be negative")
        a = self.verify_tx_allowance_binding(tx, allowance, now=now)
        new_total = already_spent_minor + tx.amount_minor
        if new_total > a.max_total_minor:
            raise AllowanceValidationError(
                f"Cumulative spend {new_total} exceeds allowance cap {a.max_total_minor}"
            )
        return a.max_total_minor - new_total
