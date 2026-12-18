"""Banking account linking, deposit/withdrawal, bank history, and reconciliation (/api/v1/bank)."""

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from offlinecash_backend.api.deps import (
    get_bank_provider,
    get_current_user,
    get_db,
    require_admin_user,
)
from offlinecash_backend.banking.base import BankProvider
from offlinecash_backend.db.models import UserModel
from offlinecash_backend.schemas.banking import (
    BankDepositRequest,
    BankHistoryItem,
    BankSyncResponse,
    BankWithdrawalRequest,
    LinkBankAccountRequest,
    LinkedBankAccountResponse,
    ReconciliationExceptionItem,
    ReconciliationRunResponse,
)
from offlinecash_backend.schemas.transactions import WalletTransactionResponse
from offlinecash_backend.services.bank_service import BankService
from offlinecash_backend.services.reconciliation_service import ReconciliationService

router = APIRouter(prefix="/bank", tags=["banking"])


@router.post("/accounts/link", response_model=LinkedBankAccountResponse, status_code=status.HTTP_201_CREATED)
def link_bank_account(
    body: LinkBankAccountRequest,
    user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
    provider: BankProvider = Depends(get_bank_provider),
) -> LinkedBankAccountResponse:
    return BankService(provider).link_account(db, user, body)


@router.get("/accounts", response_model=list[LinkedBankAccountResponse])
def list_linked_bank_accounts(
    user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
    provider: BankProvider = Depends(get_bank_provider),
) -> list[LinkedBankAccountResponse]:
    return BankService(provider).list_accounts(db, user)


@router.post("/deposit", response_model=WalletTransactionResponse, status_code=status.HTTP_201_CREATED)
def deposit_from_bank(
    body: BankDepositRequest,
    user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
    provider: BankProvider = Depends(get_bank_provider),
) -> WalletTransactionResponse:
    return BankService(provider).deposit_from_bank(db, user, body)


@router.post("/withdraw", response_model=WalletTransactionResponse, status_code=status.HTTP_201_CREATED)
def withdraw_to_bank(
    body: BankWithdrawalRequest,
    user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
    provider: BankProvider = Depends(get_bank_provider),
) -> WalletTransactionResponse:
    return BankService(provider).withdraw_to_bank(db, user, body)


@router.post("/accounts/{linked_bank_account_id}/sync", response_model=BankSyncResponse)
def sync_bank_account(
    linked_bank_account_id: str,
    user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
    provider: BankProvider = Depends(get_bank_provider),
) -> BankSyncResponse:
    return BankService(provider).sync_statement(db, user, linked_bank_account_id)


@router.get("/history", response_model=list[BankHistoryItem])
def get_bank_history(
    wallet_id: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    user: UserModel = Depends(get_current_user),
    db: Session = Depends(get_db),
    provider: BankProvider = Depends(get_bank_provider),
) -> list[BankHistoryItem]:
    return BankService(provider).get_bank_history(db, user, wallet_id=wallet_id, limit=limit)


@router.post("/reconcile", response_model=ReconciliationRunResponse)
def run_reconciliation(
    admin: UserModel = Depends(require_admin_user),
    db: Session = Depends(get_db),
    provider: BankProvider = Depends(get_bank_provider),
) -> ReconciliationRunResponse:
    return ReconciliationService().run_reconciliation(db, admin, provider_code=provider.provider_code)


@router.get("/reconciliation/exceptions", response_model=list[ReconciliationExceptionItem])
def list_reconciliation_exceptions(
    unresolved_only: bool = Query(default=True),
    admin: UserModel = Depends(require_admin_user),
    db: Session = Depends(get_db),
) -> list[ReconciliationExceptionItem]:
    return ReconciliationService().list_exceptions(db, admin, unresolved_only=unresolved_only)
