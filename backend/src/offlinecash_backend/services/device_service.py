"""Device registration and attestation service delegating cryptography to Person 4."""

from offlinecash_security.exceptions import SecurityError
from offlinecash_security.schemas import (
    DeviceAttestationChallenge,
    DeviceAttestationResponse,
    DeviceRecord,
    DeviceStatus,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from offlinecash_backend.db.base import ensure_utc
from offlinecash_backend.db.models import SecDeviceModel, UserModel
from offlinecash_backend.exceptions import AuthorizationError, NotFoundError
from offlinecash_backend.schemas.wallets import RegisterWalletDeviceRequest
from offlinecash_backend.security_bridge import BackendSecurityEngine, bind_security_session
from offlinecash_backend.services.audit_helper import record_backend_audit
from offlinecash_backend.services.wallet_service import WalletService


class DeviceService:
    """Enforces wallet ownership before delegating device trust operations to Person 4."""

    def __init__(self, security_engine: BackendSecurityEngine) -> None:
        self._sec = security_engine

    def list_devices_for_wallet(
        self, db: Session, user: UserModel, wallet_id: str
    ) -> list[DeviceRecord]:
        WalletService.assert_wallet_owner(db, wallet_id, user)
        rows = (
            db.execute(
                select(SecDeviceModel)
                .where(SecDeviceModel.wallet_id == wallet_id)
                .order_by(SecDeviceModel.registered_at.desc())
            )
            .scalars()
            .all()
        )
        return [
            DeviceRecord(
                device_id=r.device_id,
                wallet_id=r.wallet_id,
                public_key_b64=r.public_key_b64,
                kid=r.kid,
                fingerprint_hash=r.fingerprint_hash,
                status=DeviceStatus(r.status),
                registered_at=ensure_utc(r.registered_at),
                last_seen_at=ensure_utc(r.last_seen_at) if r.last_seen_at else None,
                attestation_verified_at=(
                    ensure_utc(r.attestation_verified_at) if r.attestation_verified_at else None
                ),
                quarantine_reason=r.quarantine_reason,
                is_rooted_or_tampered=bool(r.is_rooted_or_tampered),
            )
            for r in rows
        ]

    def get_device_public_record(self, db: Session, device_id: str) -> DeviceRecord:
        with bind_security_session(db):
            record = self._sec.store.get_device(device_id)
        if record is None:
            raise NotFoundError(f"Device not found: {device_id}")
        return record

    def register_device(
        self, db: Session, user: UserModel, req: RegisterWalletDeviceRequest
    ) -> DeviceRecord:
        WalletService.assert_wallet_owner(db, req.wallet_id, user)
        with bind_security_session(db):
            device = self._sec.devices.register_device(
                device_id=req.device_id,
                wallet_id=req.wallet_id,
                public_key_b64=req.public_key_b64,
                device_fingerprint=req.device_fingerprint,
                is_rooted_or_tampered=req.is_rooted_or_tampered,
            )
            self._sec.audit.log_event(
                event_type="DEVICE_REGISTERED",
                actor_id=device.device_id,
                outcome="QUARANTINED" if device.status.value == "QUARANTINED" else "ACTIVE",
                details={"wallet_id": device.wallet_id, "kid": device.kid, "user_id": user.id},
            )
            record_backend_audit(
                db,
                actor_user_id=user.id,
                action="DEVICE_REGISTERED",
                resource_type="device",
                resource_id=device.device_id,
                outcome=device.status.value,
                details={"wallet_id": device.wallet_id, "kid": device.kid},
            )
        db.commit()
        return device

    def issue_attestation_challenge(
        self, db: Session, user: UserModel, device_id: str
    ) -> DeviceAttestationChallenge:
        with bind_security_session(db):
            existing = self._sec.store.get_device(device_id)
            if existing is not None:
                WalletService.assert_wallet_owner(db, existing.wallet_id, user)
            challenge = self._sec.devices.issue_attestation_challenge(device_id)
        db.commit()
        return challenge

    def verify_attestation_response(
        self, db: Session, user: UserModel, response: DeviceAttestationResponse
    ) -> DeviceRecord:
        with bind_security_session(db):
            existing = self._sec.store.get_device(response.device_id)
            if existing is not None:
                WalletService.assert_wallet_owner(db, existing.wallet_id, user)
            try:
                device = self._sec.devices.verify_attestation_response(response)
                self._sec.audit.log_event(
                    event_type="DEVICE_ATTESTED",
                    actor_id=device.device_id,
                    outcome="VERIFIED",
                    details={"wallet_id": device.wallet_id},
                )
            except SecurityError:
                # Commit consumed challenge, security failure counter, or quarantine state
                db.commit()
                raise
        db.commit()
        return device

    def revoke_device(
        self, db: Session, admin_user: UserModel, device_id: str, reason: str
    ) -> DeviceRecord:
        if admin_user.role != "ADMIN":
            raise AuthorizationError("Admin role required to revoke devices")
        with bind_security_session(db):
            device = self._sec.devices.revoke_device(device_id, reason=reason)
            self._sec.audit.log_event(
                event_type="DEVICE_REVOKED",
                actor_id=device.device_id,
                outcome="REVOKED",
                details={"reason": reason, "admin_user_id": admin_user.id},
            )
            record_backend_audit(
                db,
                actor_user_id=admin_user.id,
                action="DEVICE_REVOKED",
                resource_type="device",
                resource_id=device.device_id,
                outcome="REVOKED",
                details={"reason": reason},
            )
        db.commit()
        return device
