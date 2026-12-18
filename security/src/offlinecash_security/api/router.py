"""FastAPI APIRouter exposing OfflineCash security, trust, and audit endpoints."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from offlinecash_security.api.dependencies import get_security_engine, require_admin_access
from offlinecash_security.engine import SecurityEngine
from offlinecash_security.schemas import (
    AuditLogEntry,
    DeviceAttestationChallenge,
    DeviceAttestationResponse,
    DeviceRecord,
    KeyMetadata,
    KeyRole,
    SignedOfflineAllowance,
    SignedOfflineTransaction,
    VerificationResult,
)

security_router = APIRouter(prefix="/security/v1", tags=["security"])


class CreateKeyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner_id: str = Field(min_length=1, max_length=128)
    role: KeyRole = KeyRole.ISSUER
    ttl_seconds: int | None = Field(default=None, gt=0)


class RevokeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(default="administrative_revocation", min_length=3, max_length=256)


class RegisterDeviceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device_id: str = Field(min_length=3, max_length=128)
    wallet_id: str = Field(min_length=3, max_length=128)
    public_key_b64: str = Field(min_length=32, max_length=128)
    device_fingerprint: str = Field(min_length=4, max_length=512)
    is_rooted_or_tampered: bool = False


class IssueAllowanceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    allowance_id: str = Field(min_length=6, max_length=128)
    wallet_id: str = Field(min_length=3, max_length=128)
    device_id: str = Field(min_length=3, max_length=128)
    allowance_epoch: int = Field(ge=1)
    issuer_kid: str = Field(min_length=8, max_length=64)
    max_total_minor: int = Field(gt=0)
    max_tx_minor: int = Field(gt=0)
    currency: str = Field(default="INR", min_length=3, max_length=6)
    ttl_seconds: int | None = Field(default=None, gt=0)


class AuditVerificationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    valid: bool
    verified_entries: int


@security_router.post("/keys", response_model=KeyMetadata, dependencies=[Depends(require_admin_access)])
def create_key(
    body: CreateKeyRequest,
    engine: SecurityEngine = Depends(get_security_engine),
) -> KeyMetadata:
    meta = engine.keystore.create_key(
        body.owner_id,
        body.role,
        ttl_seconds=body.ttl_seconds,
    )
    engine.audit.log_event(
        event_type="KEY_CREATED",
        actor_id=body.owner_id,
        outcome="SUCCESS",
        details={"kid": meta.kid, "role": meta.role.value},
    )
    return meta


@security_router.post("/keys/{kid}/rotate", response_model=KeyMetadata, dependencies=[Depends(require_admin_access)])
def rotate_key(
    kid: str,
    engine: SecurityEngine = Depends(get_security_engine),
) -> KeyMetadata:
    new_meta = engine.keystore.rotate_key(kid)
    engine.audit.log_event(
        event_type="KEY_ROTATED",
        actor_id=new_meta.owner_id,
        outcome="SUCCESS",
        details={"old_kid": kid, "new_kid": new_meta.kid},
    )
    return new_meta


@security_router.post("/keys/{kid}/revoke", response_model=KeyMetadata, dependencies=[Depends(require_admin_access)])
def revoke_key(
    kid: str,
    body: RevokeRequest,
    engine: SecurityEngine = Depends(get_security_engine),
) -> KeyMetadata:
    meta = engine.keystore.revoke_key(kid, reason=body.reason)
    engine.audit.log_event(
        event_type="KEY_REVOKED",
        actor_id=meta.owner_id,
        outcome="SUCCESS",
        details={"kid": kid, "reason": body.reason},
    )
    return meta


@security_router.post("/devices/register", response_model=DeviceRecord)
def register_device(
    body: RegisterDeviceRequest,
    engine: SecurityEngine = Depends(get_security_engine),
) -> DeviceRecord:
    device = engine.devices.register_device(
        device_id=body.device_id,
        wallet_id=body.wallet_id,
        public_key_b64=body.public_key_b64,
        device_fingerprint=body.device_fingerprint,
        is_rooted_or_tampered=body.is_rooted_or_tampered,
    )
    engine.audit.log_event(
        event_type="DEVICE_REGISTERED",
        actor_id=device.device_id,
        outcome="QUARANTINED" if device.status.value == "QUARANTINED" else "ACTIVE",
        details={"wallet_id": device.wallet_id, "kid": device.kid},
    )
    return device


@security_router.post("/devices/{device_id}/attestation/challenge", response_model=DeviceAttestationChallenge)
def create_attestation_challenge(
    device_id: str,
    engine: SecurityEngine = Depends(get_security_engine),
) -> DeviceAttestationChallenge:
    return engine.devices.issue_attestation_challenge(device_id)


@security_router.post("/devices/attestation/verify", response_model=DeviceRecord)
def verify_attestation(
    body: DeviceAttestationResponse,
    engine: SecurityEngine = Depends(get_security_engine),
) -> DeviceRecord:
    device = engine.devices.verify_attestation_response(body)
    engine.audit.log_event(
        event_type="DEVICE_ATTESTED",
        actor_id=device.device_id,
        outcome="VERIFIED",
        details={"wallet_id": device.wallet_id},
    )
    return device


@security_router.post("/devices/{device_id}/revoke", response_model=DeviceRecord, dependencies=[Depends(require_admin_access)])
def revoke_device(
    device_id: str,
    body: RevokeRequest,
    engine: SecurityEngine = Depends(get_security_engine),
) -> DeviceRecord:
    device = engine.devices.revoke_device(device_id, reason=body.reason)
    engine.audit.log_event(
        event_type="DEVICE_REVOKED",
        actor_id=device.device_id,
        outcome="REVOKED",
        details={"reason": body.reason},
    )
    return device


@security_router.post("/allowances/issue", response_model=SignedOfflineAllowance, dependencies=[Depends(require_admin_access)])
def issue_allowance(
    body: IssueAllowanceRequest,
    engine: SecurityEngine = Depends(get_security_engine),
) -> SignedOfflineAllowance:
    now = datetime.now(timezone.utc)
    engine.devices.get_active_device(
        body.device_id,
        expected_wallet_id=body.wallet_id,
        now=now,
    )
    allowance = engine.allowances.issue_allowance(
        allowance_id=body.allowance_id,
        wallet_id=body.wallet_id,
        device_id=body.device_id,
        allowance_epoch=body.allowance_epoch,
        issuer_kid=body.issuer_kid,
        max_total_minor=body.max_total_minor,
        max_tx_minor=body.max_tx_minor,
        currency=body.currency,
        ttl_seconds=body.ttl_seconds,
        now=now,
    )
    engine.audit.log_event(
        event_type="ALLOWANCE_ISSUED",
        actor_id=body.wallet_id,
        outcome="ISSUED",
        details={
            "allowance_id": body.allowance_id,
            "device_id": body.device_id,
            "max_total_minor": body.max_total_minor,
            "max_tx_minor": body.max_tx_minor,
        },
        now=now,
    )
    return allowance


@security_router.post("/transactions/verify", response_model=VerificationResult)
def verify_transaction(
    body: SignedOfflineTransaction,
    engine: SecurityEngine = Depends(get_security_engine),
) -> VerificationResult:
    return engine.verify_and_record_transaction(body)


@security_router.get("/audit/entries", response_model=list[AuditLogEntry], dependencies=[Depends(require_admin_access)])
def list_audit_entries(
    limit: int | None = Query(default=100, ge=1, le=1000),
    engine: SecurityEngine = Depends(get_security_engine),
) -> list[AuditLogEntry]:
    return engine.audit.list_entries(limit=limit)


@security_router.get("/audit/verify", response_model=AuditVerificationResponse, dependencies=[Depends(require_admin_access)])
def verify_audit_chain(
    engine: SecurityEngine = Depends(get_security_engine),
) -> AuditVerificationResponse:
    count = engine.audit.verify_chain()
    return AuditVerificationResponse(valid=True, verified_entries=count)
