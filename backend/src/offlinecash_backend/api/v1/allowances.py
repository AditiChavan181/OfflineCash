"""Offline allowance reservation and release endpoints (/api/v1/allowances)."""

from fastapi import APIRouter, Depends, Query, status
from offlinecash_security.api.dependencies import require_signed_api_request
from offlinecash_security.schemas import DeviceRecord, KeyMetadata, KeyRole
from sqlalchemy import select
from sqlalchemy.orm import Session

from offlinecash_backend.api.deps import (
    get_current_user,
    get_db,
    get_security_engine,
    get_settings,
)
from offlinecash_backend.config import BackendSettings
from offlinecash_backend.db.models import SecurityKeyBlobModel, UserModel
from offlinecash_backend.exceptions import AuthorizationError
from offlinecash_backend.schemas.wallets import AllowanceResponse, ReserveAllowanceRequest
from offlinecash_backend.security_bridge import BackendSecurityEngine
from offlinecash_backend.security_bridge.key_persistence import PersistentKeyStore
from offlinecash_backend.services.allowance_service import AllowanceService

router = APIRouter(prefix="/allowances", tags=["allowances"])


@router.get("/issuer-keys", response_model=list[KeyMetadata])
def list_issuer_public_keys(
    _user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: BackendSettings = Depends(get_settings),
    sec: BackendSecurityEngine = Depends(get_security_engine),
) -> list[KeyMetadata]:
    """Return public metadata (no private keys) for backend allowance issuer keys."""
    sec.keystore.ensure_active_issuer_key(settings.default_issuer_owner_id)
    rows = (
        db.execute(
            select(SecurityKeyBlobModel)
            .where(SecurityKeyBlobModel.role == KeyRole.ISSUER.value)
            .order_by(SecurityKeyBlobModel.created_at.desc())
        )
        .scalars()
        .all()
    )
    return [PersistentKeyStore._row_to_metadata(r) for r in rows]


@router.post("/reserve", response_model=AllowanceResponse, status_code=status.HTTP_201_CREATED)
def reserve_offline_allowance(
    body: ReserveAllowanceRequest,
    user: UserModel = Depends(get_current_user),
    signed_device: DeviceRecord = Depends(require_signed_api_request),
    db: Session = Depends(get_db),
    settings: BackendSettings = Depends(get_settings),
    sec: BackendSecurityEngine = Depends(get_security_engine),
) -> AllowanceResponse:
    if signed_device.device_id != body.device_id or signed_device.wallet_id != body.wallet_id:
        raise AuthorizationError("Signed request device headers do not match allowance target")
    return AllowanceService(settings, sec).reserve_and_issue_allowance(db, user, body)


@router.get("/active", response_model=list[AllowanceResponse])
def list_active_allowances(
    wallet_id: str = Query(..., min_length=3, max_length=128),
    user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: BackendSettings = Depends(get_settings),
    sec: BackendSecurityEngine = Depends(get_security_engine),
) -> list[AllowanceResponse]:
    return AllowanceService(settings, sec).list_active_allowances(db, user, wallet_id)


@router.post("/{allowance_id}/release", response_model=AllowanceResponse)
def release_allowance(
    allowance_id: str,
    force: bool = Query(default=False),
    user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: BackendSettings = Depends(get_settings),
    sec: BackendSecurityEngine = Depends(get_security_engine),
) -> AllowanceResponse:
    return AllowanceService(settings, sec).release_allowance(db, user, allowance_id, force=force)
