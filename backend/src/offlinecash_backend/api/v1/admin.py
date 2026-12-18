"""Admin security operations, review queue, crash recovery, and audit verification (/api/v1/admin)."""

from offlinecash_security.api.dependencies import require_admin_access
from offlinecash_security.schemas import AuditLogEntry, DeviceRecord, KeyMetadata
from pydantic import BaseModel, ConfigDict, Field
from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from offlinecash_backend.api.deps import (
    get_db,
    get_security_engine,
    get_settings,
    require_admin_user,
)
from offlinecash_backend.config import BackendSettings
from offlinecash_backend.db.models import BackendAuditLogModel, JournalEntryModel, UserModel
from offlinecash_backend.schemas.transactions import ReviewResolutionRequest, WalletTransactionResponse
from offlinecash_backend.security_bridge import BackendSecurityEngine, bind_security_session
from offlinecash_backend.services.device_service import DeviceService
from offlinecash_backend.services.ledger_service import LedgerService
from offlinecash_backend.services.sync_service import SyncService
from offlinecash_backend.services.wallet_service import WalletService

router = APIRouter(
    prefix="/admin",
    tags=["admin"],
    dependencies=[Depends(require_admin_user), Depends(require_admin_access)],
)


class RevokeDeviceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(default="administrative_revocation", min_length=3, max_length=256)


class ReverseTxRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=3, max_length=256)


class AuditVerificationResult(BaseModel):
    valid: bool
    verified_entries: int


@router.post("/devices/{device_id}/revoke", response_model=DeviceRecord)
def admin_revoke_device(
    device_id: str,
    body: RevokeDeviceRequest,
    admin: UserModel = Depends(require_admin_user),
    db: Session = Depends(get_db),
    sec: BackendSecurityEngine = Depends(get_security_engine),
) -> DeviceRecord:
    return DeviceService(sec).revoke_device(db, admin, device_id, body.reason)


@router.post("/keys/{kid}/rotate", response_model=KeyMetadata)
def admin_rotate_key(
    kid: str,
    db: Session = Depends(get_db),
    sec: BackendSecurityEngine = Depends(get_security_engine),
) -> KeyMetadata:
    with bind_security_session(db):
        new_meta = sec.keystore.rotate_key(kid)
        sec.audit.log_event(
            event_type="KEY_ROTATED",
            actor_id=new_meta.owner_id,
            outcome="SUCCESS",
            details={"old_kid": kid, "new_kid": new_meta.kid},
        )
    db.commit()
    return new_meta


@router.post("/transactions/{tx_id}/resolve-review", response_model=WalletTransactionResponse)
def admin_resolve_held_tx(
    tx_id: str,
    body: ReviewResolutionRequest,
    admin: UserModel = Depends(require_admin_user),
    db: Session = Depends(get_db),
    settings: BackendSettings = Depends(get_settings),
    sec: BackendSecurityEngine = Depends(get_security_engine),
) -> WalletTransactionResponse:
    return SyncService(settings, sec).resolve_held_transaction(db, admin, tx_id, body)


@router.post("/transactions/{tx_id}/reverse", response_model=WalletTransactionResponse)
def admin_reverse_settled_tx(
    tx_id: str,
    body: ReverseTxRequest,
    admin: UserModel = Depends(require_admin_user),
    db: Session = Depends(get_db),
    settings: BackendSettings = Depends(get_settings),
) -> WalletTransactionResponse:
    from offlinecash_backend.db.base import utc_now
    from offlinecash_backend.db.models import WalletTransactionModel
    from offlinecash_backend.exceptions import ConflictError, NotFoundError
    from offlinecash_backend.services.audit_helper import record_backend_audit

    tx_row = db.get(WalletTransactionModel, tx_id)
    if tx_row is None:
        raise NotFoundError(f"Transaction not found: {tx_id}")
    if tx_row.status != "SETTLED":
        raise ConflictError(f"Only SETTLED transactions can be reversed (current={tx_row.status})")

    orig_entry = db.execute(
        select(JournalEntryModel)
        .where(
            JournalEntryModel.tx_id == tx_id,
            JournalEntryModel.entry_type != "REVERSAL",
        )
        .limit(1)
    ).scalar_one_or_none()
    if orig_entry is None:
        raise NotFoundError(f"Journal entry for transaction {tx_id} not found")

    LedgerService.reverse_journal_entry(
        db,
        original_entry_id=orig_entry.id,
        idempotency_key=f"reversal:{tx_id}",
        reason=body.reason,
    )
    tx_row.status = "REVERSED"
    tx_row.failure_reason = body.reason
    tx_row.updated_at = utc_now()
    record_backend_audit(
        db,
        actor_user_id=admin.id,
        action="TX_REVERSED",
        resource_type="wallet_transaction",
        resource_id=tx_id,
        outcome="REVERSED",
        details={"reason": body.reason},
    )
    db.commit()
    db.refresh(tx_row)
    return WalletService._to_tx_response(tx_row)


@router.post("/sync/recover", response_model=list[str])
def admin_recover_syncs(
    admin: UserModel = Depends(require_admin_user),
    db: Session = Depends(get_db),
    settings: BackendSettings = Depends(get_settings),
    sec: BackendSecurityEngine = Depends(get_security_engine),
) -> list[str]:
    return SyncService(settings, sec).recover_interrupted_syncs(db, admin)


@router.get("/audit/security/verify", response_model=AuditVerificationResult)
def admin_verify_security_audit(
    db: Session = Depends(get_db),
    sec: BackendSecurityEngine = Depends(get_security_engine),
) -> AuditVerificationResult:
    with bind_security_session(db):
        count = sec.audit.verify_chain()
    return AuditVerificationResult(valid=True, verified_entries=count)


@router.get("/audit/security/entries", response_model=list[AuditLogEntry])
def admin_list_security_audit(
    limit: int = Query(default=100, ge=1, le=1000),
    db: Session = Depends(get_db),
    sec: BackendSecurityEngine = Depends(get_security_engine),
) -> list[AuditLogEntry]:
    with bind_security_session(db):
        return sec.audit.list_entries(limit=limit)


@router.get("/audit/backend/entries")
def admin_list_backend_audit(
    limit: int = Query(default=100, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> list[dict]:
    rows = (
        db.execute(
            select(BackendAuditLogModel)
            .order_by(BackendAuditLogModel.id.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return [
        {
            "id": r.id,
            "actor_user_id": r.actor_user_id,
            "action": r.action,
            "resource_type": r.resource_type,
            "resource_id": r.resource_id,
            "outcome": r.outcome,
            "details": r.details_json,
            "created_at": r.created_at,
        }
        for r in rows
    ]
