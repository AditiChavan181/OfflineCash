"""Offline fund reservation, signed allowance issuance, and expiry/unused release."""

import hashlib

from offlinecash_security.schemas import SignedOfflineAllowance
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from offlinecash_backend.config import BackendSettings
from offlinecash_backend.db.base import ensure_utc, utc_now
from offlinecash_backend.db.models import OfflineAllowanceModel, UserModel
from offlinecash_backend.exceptions import (
    ConflictError,
    IdempotencyConflictError,
    NotFoundError,
    ValidationDomainError,
)
from offlinecash_backend.schemas.wallets import AllowanceResponse, ReserveAllowanceRequest
from offlinecash_backend.security_bridge import BackendSecurityEngine, bind_security_session
from offlinecash_backend.services.audit_helper import record_backend_audit
from offlinecash_backend.services.ledger_service import LedgerService
from offlinecash_backend.services.wallet_service import WalletService


class AllowanceService:
    """Coordinates atomic fund reservation with Person 4's AllowanceManager."""

    def __init__(self, settings: BackendSettings, security_engine: BackendSecurityEngine) -> None:
        self._settings = settings
        self._sec = security_engine

    def reserve_and_issue_allowance(
        self, db: Session, user: UserModel, req: ReserveAllowanceRequest
    ) -> AllowanceResponse:
        WalletService.assert_wallet_owner(db, req.wallet_id, user)

        if req.max_tx_minor > req.max_total_minor:
            raise ValidationDomainError("max_tx_minor cannot exceed max_total_minor")
        if req.max_total_minor > self._sec.settings.default_max_allowance_minor:
            raise ValidationDomainError(
                f"Requested max_total_minor exceeds policy cap {self._sec.settings.default_max_allowance_minor}"
            )
        if req.max_tx_minor > self._sec.settings.default_max_tx_minor:
            raise ValidationDomainError(
                f"Requested max_tx_minor exceeds policy cap {self._sec.settings.default_max_tx_minor}"
            )

        allowance_id = "allow-" + hashlib.sha256(
            f"{req.wallet_id}:{req.idempotency_key}".encode("utf-8")
        ).hexdigest()[:16]

        def _check_existing(row: OfflineAllowanceModel | None) -> AllowanceResponse | None:
            if row is None:
                return None
            if (
                row.wallet_id != req.wallet_id
                or row.device_id != req.device_id
                or row.max_total_minor != req.max_total_minor
                or row.max_tx_minor != req.max_tx_minor
            ):
                raise IdempotencyConflictError("Allowance idempotency key reused with different parameters")
            return self._to_response(row)

        if (cached := _check_existing(db.get(OfflineAllowanceModel, allowance_id))) is not None:
            return cached

        now = utc_now()
        try:
            with bind_security_session(db):
                self._sec.devices.get_active_device(
                    req.device_id,
                    expected_wallet_id=req.wallet_id,
                    now=now,
                )

                wallets = LedgerService.lock_wallets(db, [req.wallet_id])
                if (cached := _check_existing(db.get(OfflineAllowanceModel, allowance_id))) is not None:
                    return cached

                wallet = wallets[req.wallet_id]
                epoch = wallet.next_allowance_epoch

                LedgerService.reserve_for_offline_allowance(
                    db,
                    wallet_id=wallet.id,
                    amount_minor=req.max_total_minor,
                    currency=wallet.currency,
                    allowance_id=allowance_id,
                    idempotency_key=f"reserve:{req.idempotency_key}",
                )

                issuer_meta = self._sec.keystore.ensure_active_issuer_key(
                    self._settings.default_issuer_owner_id
                )
                signed = self._sec.allowances.issue_allowance(
                    allowance_id=allowance_id,
                    wallet_id=wallet.id,
                    device_id=req.device_id,
                    allowance_epoch=epoch,
                    issuer_kid=issuer_meta.kid,
                    max_total_minor=req.max_total_minor,
                    max_tx_minor=req.max_tx_minor,
                    currency=wallet.currency,
                    ttl_seconds=req.ttl_seconds,
                    now=now,
                )

                wallet.next_allowance_epoch = epoch + 1
                row = OfflineAllowanceModel(
                    allowance_id=allowance_id,
                    wallet_id=wallet.id,
                    device_id=req.device_id,
                    allowance_epoch=epoch,
                    currency=wallet.currency,
                    max_total_minor=req.max_total_minor,
                    max_tx_minor=req.max_tx_minor,
                    consumed_minor=0,
                    reserved_remaining_minor=req.max_total_minor,
                    issuer_kid=issuer_meta.kid,
                    signed_allowance_json=signed.model_dump(mode="json"),
                    status="ACTIVE",
                    issued_at=signed.payload.issued_at,
                    expires_at=signed.payload.expires_at,
                )
                db.add(row)
                self._sec.audit.log_event(
                    event_type="ALLOWANCE_ISSUED",
                    actor_id=wallet.id,
                    outcome="ISSUED",
                    details={
                        "allowance_id": allowance_id,
                        "device_id": req.device_id,
                        "allowance_epoch": epoch,
                        "max_total_minor": req.max_total_minor,
                        "max_tx_minor": req.max_tx_minor,
                    },
                    now=now,
                )
                record_backend_audit(
                    db,
                    actor_user_id=user.id,
                    action="ALLOWANCE_RESERVED",
                    resource_type="offline_allowance",
                    resource_id=allowance_id,
                    outcome="ACTIVE",
                    details={
                        "wallet_id": wallet.id,
                        "allowance_epoch": epoch,
                        "max_total_minor": req.max_total_minor,
                    },
                )
            db.commit()
        except IntegrityError:
            db.rollback()
            if (cached := _check_existing(db.get(OfflineAllowanceModel, allowance_id))) is not None:
                return cached
            raise
        except Exception:
            db.rollback()
            raise

        db.refresh(row)
        return self._to_response(row)

    def list_active_allowances(
        self, db: Session, user: UserModel, wallet_id: str
    ) -> list[AllowanceResponse]:
        WalletService.assert_wallet_owner(db, wallet_id, user)
        rows = (
            db.execute(
                select(OfflineAllowanceModel)
                .where(
                    OfflineAllowanceModel.wallet_id == wallet_id,
                    OfflineAllowanceModel.status == "ACTIVE",
                )
                .order_by(OfflineAllowanceModel.allowance_epoch.desc())
            )
            .scalars()
            .all()
        )
        return [self._to_response(r) for r in rows]

    def release_allowance(
        self, db: Session, user: UserModel, allowance_id: str, *, force: bool = False
    ) -> AllowanceResponse:
        stmt = select(OfflineAllowanceModel).where(OfflineAllowanceModel.allowance_id == allowance_id)
        bind = db.get_bind()
        if bind is not None and bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update()
        allowance = db.execute(stmt).scalar_one_or_none()
        if allowance is None:
            raise NotFoundError(f"Allowance not found: {allowance_id}")
        WalletService.assert_wallet_owner(db, allowance.wallet_id, user)

        if allowance.status in ("RELEASED", "EXHAUSTED"):
            return self._to_response(allowance)

        now = utc_now()
        if not force and now <= ensure_utc(allowance.expires_at):
            raise ConflictError(
                "Allowance has not expired yet; pass force=true to close and release early"
            )

        if allowance.reserved_remaining_minor > 0:
            LedgerService.release_offline_allowance(
                db,
                wallet_id=allowance.wallet_id,
                amount_minor=allowance.reserved_remaining_minor,
                currency=allowance.currency,
                allowance_id=allowance.allowance_id,
                idempotency_key=f"release:{allowance.allowance_id}",
            )

        allowance.reserved_remaining_minor = 0
        allowance.status = "RELEASED" if force or now <= ensure_utc(allowance.expires_at) else "EXPIRED"
        allowance.released_at = now

        record_backend_audit(
            db,
            actor_user_id=user.id,
            action="ALLOWANCE_RELEASED",
            resource_type="offline_allowance",
            resource_id=allowance.allowance_id,
            outcome=allowance.status,
            details={"consumed_minor": allowance.consumed_minor},
        )
        db.commit()
        db.refresh(allowance)
        return self._to_response(allowance)

    @staticmethod
    def _to_response(row: OfflineAllowanceModel) -> AllowanceResponse:
        return AllowanceResponse(
            allowance_id=row.allowance_id,
            wallet_id=row.wallet_id,
            device_id=row.device_id,
            allowance_epoch=row.allowance_epoch,
            currency=row.currency,
            max_total_minor=row.max_total_minor,
            max_tx_minor=row.max_tx_minor,
            consumed_minor=row.consumed_minor,
            reserved_remaining_minor=row.reserved_remaining_minor,
            status=row.status,
            issued_at=ensure_utc(row.issued_at),
            expires_at=ensure_utc(row.expires_at),
            signed_allowance=SignedOfflineAllowance.model_validate(row.signed_allowance_json),
        )
