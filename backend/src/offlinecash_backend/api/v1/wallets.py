"""Wallet management endpoints (/api/v1/wallets)."""

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from offlinecash_backend.api.deps import get_current_user, get_db, get_settings
from offlinecash_backend.config import BackendSettings
from offlinecash_backend.db.models import UserModel
from offlinecash_backend.schemas.transactions import WalletHistoryItem
from offlinecash_backend.schemas.wallets import (
    CreateWalletRequest,
    WalletBalanceResponse,
    WalletResponse,
)
from offlinecash_backend.services.wallet_service import WalletService

router = APIRouter(prefix="/wallets", tags=["wallets"])


@router.get("", response_model=list[WalletResponse])
def list_wallets(
    user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: BackendSettings = Depends(get_settings),
) -> list[WalletResponse]:
    return WalletService(settings).list_wallets(db, user)


@router.post("", response_model=WalletResponse, status_code=status.HTTP_201_CREATED)
def create_wallet(
    body: CreateWalletRequest,
    user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: BackendSettings = Depends(get_settings),
) -> WalletResponse:
    return WalletService(settings).create_wallet(db, user, body)


@router.get("/{wallet_id}", response_model=WalletResponse)
def get_wallet(
    wallet_id: str,
    user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: BackendSettings = Depends(get_settings),
) -> WalletResponse:
    return WalletService(settings).get_wallet(db, wallet_id, user)


@router.get("/{wallet_id}/balance", response_model=WalletBalanceResponse)
def get_wallet_balance(
    wallet_id: str,
    user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: BackendSettings = Depends(get_settings),
) -> WalletBalanceResponse:
    return WalletService(settings).get_balance(db, wallet_id, user)


@router.get("/{wallet_id}/history", response_model=list[WalletHistoryItem])
def get_wallet_history(
    wallet_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: BackendSettings = Depends(get_settings),
) -> list[WalletHistoryItem]:
    return WalletService(settings).get_wallet_history(db, wallet_id, user, limit=limit)
