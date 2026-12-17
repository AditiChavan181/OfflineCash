"""Manages authorised offline spending allowances and atomic allocations."""

from datetime import datetime
from decimal import Decimal
import sqlite3
from typing import Optional

from offline_wallet.database.repositories.allowance_repository import AllowanceRepository
from offline_wallet.database.repositories.wallet_repository import WalletRepository
from offline_wallet.exceptions import (
    AllowanceExpiredError,
    AllowanceVerificationError,
    InsufficientAllowanceError,
    ValidationError,
    WalletInactiveError,
)
from offline_wallet.integrations.security_interface import SecurityInterface
from offline_wallet.models._money import normalize_money, utc_now
from offline_wallet.models.allowance import (
    AllowanceStatus,
    GrantAllowanceRequest,
    OfflineAllowance,
)
from offline_wallet.models.transaction import AllowanceAllocation
from offline_wallet.models.wallet import WalletState, WalletStatus


class AllowanceManager:
    """Handles verification, persistence, expiration, consumption, and rollback of allowances."""

    def __init__(
        self,
        wallet_repo: WalletRepository,
        allowance_repo: AllowanceRepository,
        security: SecurityInterface,
        *,
        allow_simulated_allowances: bool = True,
    ) -> None:
        self._wallet_repo = wallet_repo
        self._allowance_repo = allowance_repo
        self._security = security
        self._allow_simulated = allow_simulated_allowances

    def register_allowance(
        self,
        conn: sqlite3.Connection,
        request: GrantAllowanceRequest,
        *,
        now: Optional[datetime] = None,
    ) -> tuple[OfflineAllowance, WalletState, bool]:
        """Verify and register an authorised offline allowance atomically.

        Returns (allowance, updated_wallet, is_duplicate).
        """
        current_time = now or utc_now()
        wallet = self._wallet_repo.get_required(conn, request.wallet_id)
        if wallet.status != WalletStatus.ACTIVE:
            raise WalletInactiveError(f"Wallet '{wallet.wallet_id}' is {wallet.status.value}")

        if request.currency != wallet.currency:
            raise ValidationError(
                f"Allowance currency '{request.currency}' does not match wallet currency '{wallet.currency}'"
            )

        existing = self._allowance_repo.get(conn, request.allowance_id)
        if existing is not None:
            if existing.wallet_id != request.wallet_id:
                raise ValidationError(
                    f"Allowance '{request.allowance_id}' belongs to a different wallet"
                )
            return existing, wallet, True

        if request.expires_at is not None and request.expires_at <= current_time:
            raise AllowanceExpiredError(
                f"Allowance '{request.allowance_id}' is already expired"
            )

        if request.is_simulated:
            if not self._allow_simulated:
                raise AllowanceVerificationError(
                    "Simulated offline allowances are disabled in this wallet configuration"
                )
        else:
            verification = self._security.verify_allowance_authenticity(
                allowance_id=request.allowance_id,
                wallet_id=request.wallet_id,
                amount=request.authorised_amount,
                currency=request.currency,
                security_proof=request.security_proof,
            )
            if not verification.is_valid:
                raise AllowanceVerificationError(
                    verification.reason or "Offline allowance authenticity check failed"
                )

        allowance = OfflineAllowance(
            allowance_id=request.allowance_id,
            wallet_id=request.wallet_id,
            currency=request.currency,
            authorised_amount=request.authorised_amount,
            remaining_amount=request.authorised_amount,
            status=AllowanceStatus.ACTIVE,
            issuer_reference=request.issuer_reference,
            security_proof=request.security_proof,
            is_simulated=request.is_simulated,
            issued_at=request.issued_at,
            expires_at=request.expires_at,
            created_at=current_time,
            updated_at=current_time,
        )
        self._allowance_repo.create(conn, allowance)

        updated_wallet = wallet.model_copy(
            update={
                "authorised_offline_allowance": wallet.authorised_offline_allowance
                + request.authorised_amount,
                "available_offline_balance": wallet.available_offline_balance
                + request.authorised_amount,
            }
        )
        updated_wallet = self._wallet_repo.update(conn, updated_wallet)
        return allowance, updated_wallet, False

    def expire_due_allowances(
        self,
        conn: sqlite3.Connection,
        wallet_id: str,
        *,
        now: Optional[datetime] = None,
    ) -> list[str]:
        """Expire any active allowances whose expiry timestamp has elapsed."""
        current_time = now or utc_now()
        active_allowances = self._allowance_repo.list_by_wallet(
            conn, wallet_id, status=AllowanceStatus.ACTIVE
        )
        expired_ids: list[str] = []
        expired_remaining_sum = Decimal("0.00")

        for allowance in active_allowances:
            if allowance.expires_at is not None and allowance.expires_at <= current_time:
                expired_remaining_sum += allowance.remaining_amount
                updated = allowance.model_copy(
                    update={"status": AllowanceStatus.EXPIRED}
                )
                self._allowance_repo.update(conn, updated)
                expired_ids.append(allowance.allowance_id)

        if expired_ids:
            wallet = self._wallet_repo.get_required(conn, wallet_id)
            new_available = max(
                Decimal("0.00"), wallet.available_offline_balance - expired_remaining_sum
            )
            new_authorised = max(
                wallet.total_offline_spending,
                wallet.authorised_offline_allowance - expired_remaining_sum,
            )
            self._wallet_repo.update(
                conn,
                wallet.model_copy(
                    update={
                        "authorised_offline_allowance": new_authorised,
                        "available_offline_balance": new_available,
                    }
                ),
            )
        return expired_ids

    def reserve_from_allowances(
        self,
        conn: sqlite3.Connection,
        wallet_id: str,
        amount: Decimal,
        *,
        now: Optional[datetime] = None,
    ) -> list[AllowanceAllocation]:
        """Atomically deduct `amount` across active, non-expired allowances (earliest-expiry first)."""
        required = normalize_money(amount, allow_zero=False)
        current_time = now or utc_now()
        self.expire_due_allowances(conn, wallet_id, now=current_time)

        active = self._allowance_repo.list_by_wallet(
            conn, wallet_id, status=AllowanceStatus.ACTIVE
        )
        total_available = sum((a.remaining_amount for a in active), Decimal("0.00"))
        if total_available < required:
            raise InsufficientAllowanceError(
                f"Insufficient offline allowance for wallet '{wallet_id}': "
                f"requested {required:.2f}, available {total_available:.2f}"
            )

        remaining_to_allocate = required
        allocations: list[AllowanceAllocation] = []

        for allowance in active:
            if remaining_to_allocate <= Decimal("0.00"):
                break
            if allowance.remaining_amount <= Decimal("0.00"):
                continue

            take = min(allowance.remaining_amount, remaining_to_allocate)
            new_remaining = allowance.remaining_amount - take
            new_status = (
                AllowanceStatus.EXHAUSTED
                if new_remaining == Decimal("0.00")
                else AllowanceStatus.ACTIVE
            )
            self._allowance_repo.update(
                conn,
                allowance.model_copy(
                    update={
                        "remaining_amount": new_remaining,
                        "status": new_status,
                    }
                ),
            )
            allocations.append(
                AllowanceAllocation(allowance_id=allowance.allowance_id, amount=take)
            )
            remaining_to_allocate -= take

        return allocations

    def release_allocations(
        self,
        conn: sqlite3.Connection,
        allocations: list[AllowanceAllocation],
        *,
        now: Optional[datetime] = None,
    ) -> Decimal:
        """Restore reserved funds back into their source allowances when safe to release."""
        current_time = now or utc_now()
        released_total = Decimal("0.00")

        for allocation in allocations:
            allowance = self._allowance_repo.get(conn, allocation.allowance_id)
            if allowance is None:
                continue
            if allowance.status in {AllowanceStatus.EXPIRED, AllowanceStatus.REVOKED}:
                continue
            if allowance.expires_at is not None and allowance.expires_at <= current_time:
                self._allowance_repo.update(
                    conn, allowance.model_copy(update={"status": AllowanceStatus.EXPIRED})
                )
                continue

            restored_remaining = min(
                allowance.authorised_amount,
                allowance.remaining_amount + allocation.amount,
            )
            actual_released = restored_remaining - allowance.remaining_amount
            if actual_released > Decimal("0.00"):
                self._allowance_repo.update(
                    conn,
                    allowance.model_copy(
                        update={
                            "remaining_amount": restored_remaining,
                            "status": AllowanceStatus.ACTIVE,
                        }
                    ),
                )
                released_total += actual_released

        return released_total
