"""Online transfer, offline synchronization, and transaction status endpoints (/api/v1/transactions)."""

from fastapi import APIRouter, Depends, Query, status
from offlinecash_security.api.dependencies import require_signed_api_request
from offlinecash_security.schemas import DeviceRecord
from sqlalchemy.orm import Session

from offlinecash_backend.api.deps import (
    get_current_user,
    get_db,
    get_security_engine,
    get_settings,
)
from offlinecash_backend.config import BackendSettings
from offlinecash_backend.db.models import UserModel
from offlinecash_backend.exceptions import AuthorizationError
from offlinecash_backend.schemas.transactions import (
    OfflineSyncBatchRequest,
    OfflineSyncResponse,
    OnlineTransferRequest,
    P3SyncBatchRequest,
    P3SyncBatchResponse,
    WalletTransactionResponse,
)
from offlinecash_backend.security_bridge import BackendSecurityEngine
from offlinecash_backend.services.sync_service import SyncService
from offlinecash_backend.services.wallet_service import WalletService

router = APIRouter(prefix="/transactions", tags=["transactions"])


@router.post("/online", response_model=WalletTransactionResponse, status_code=status.HTTP_201_CREATED)
def create_online_transfer(
    body: OnlineTransferRequest,
    user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: BackendSettings = Depends(get_settings),
) -> WalletTransactionResponse:
    return WalletService(settings).online_p2p_transfer(db, user, body)


@router.post("/offline/sync", response_model=OfflineSyncResponse)
def sync_offline_transactions(
    body: OfflineSyncBatchRequest,
    user: UserModel = Depends(get_current_user),
    signed_device: DeviceRecord = Depends(require_signed_api_request),
    db: Session = Depends(get_db),
    settings: BackendSettings = Depends(get_settings),
    sec: BackendSecurityEngine = Depends(get_security_engine),
) -> OfflineSyncResponse:
    if signed_device.wallet_id != body.wallet_id:
        raise AuthorizationError("Signed device wallet header does not match sync wallet_id")
    return SyncService(settings, sec).sync_offline_batch(db, user, body)


@router.post("/offline/sync-compat", response_model=P3SyncBatchResponse)
def sync_offline_transactions_compat(
    body: P3SyncBatchRequest,
    user: UserModel = Depends(get_current_user),
    signed_device: DeviceRecord = Depends(require_signed_api_request),
    db: Session = Depends(get_db),
    settings: BackendSettings = Depends(get_settings),
    sec: BackendSecurityEngine = Depends(get_security_engine),
) -> P3SyncBatchResponse:
    if signed_device.wallet_id != body.wallet_id:
        raise AuthorizationError("Signed device wallet header does not match sync wallet_id")
    return SyncService(settings, sec).sync_person3_compat_batch(db, user, body)


@router.get("/offline/sync/{batch_id}", response_model=OfflineSyncResponse)
def get_offline_sync_status(
    batch_id: str,
    wallet_id: str = Query(..., min_length=3, max_length=128),
    user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: BackendSettings = Depends(get_settings),
    sec: BackendSecurityEngine = Depends(get_security_engine),
) -> OfflineSyncResponse:
    return SyncService(settings, sec).get_sync_batch_status(db, user, wallet_id, batch_id)


@router.get("/offline/sync-compat/{batch_id}", response_model=P3SyncBatchResponse)
def get_offline_sync_compat_status(
    batch_id: str,
    wallet_id: str = Query(..., min_length=3, max_length=128),
    user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: BackendSettings = Depends(get_settings),
    sec: BackendSecurityEngine = Depends(get_security_engine),
) -> P3SyncBatchResponse:
    return SyncService(settings, sec).get_p3_sync_batch_status(db, user, wallet_id, batch_id)


@router.get("/{tx_id}", response_model=WalletTransactionResponse)
def get_transaction_status(
    tx_id: str,
    user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: BackendSettings = Depends(get_settings),
) -> WalletTransactionResponse:
    return WalletService(settings).get_transaction(db, tx_id, user)
