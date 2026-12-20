"""Banking integration service: account linking, funding, payouts, sync, and bank history."""

import hashlib
import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from offlinecash_backend.banking.base import BankProvider
from offlinecash_backend.db.base import ensure_utc, utc_now
from offlinecash_backend.db.models import (
    BankTransactionModel,
    LinkedBankAccountModel,
    UserModel,
    WalletTransactionModel,
)
from offlinecash_backend.exceptions import (
    AuthorizationError,
    ConflictError,
    IdempotencyConflictError,
    NotFoundError,
    ValidationDomainError,
)
from offlinecash_backend.schemas.banking import (
    BankDepositRequest,
    BankHistoryItem,
    BankSyncResponse,
    BankWithdrawalRequest,
    LinkBankAccountRequest,
    LinkedBankAccountResponse,
)
from offlinecash_backend.schemas.transactions import WalletTransactionResponse
from offlinecash_backend.services.audit_helper import record_backend_audit
from offlinecash_backend.services.ledger_service import LedgerService
from offlinecash_backend.services.wallet_service import WalletService


class BankService:
    """Manages linked bank accounts, deposits/withdrawals, and separate bank history."""

    def __init__(self, bank_provider: BankProvider) -> None:
        self._provider = bank_provider

    def link_account(
        self, db: Session, user: UserModel, req: LinkBankAccountRequest
    ) -> LinkedBankAccountResponse:
        WalletService.assert_wallet_owner(db, req.wallet_id, user)
        existing = db.execute(
            select(LinkedBankAccountModel).where(
                LinkedBankAccountModel.provider_code == self._provider.provider_code,
                LinkedBankAccountModel.external_account_ref == req.external_account_ref,
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise ConflictError("Bank account reference is already linked")

        verified = self._provider.verify_account_link(
            external_account_ref=req.external_account_ref,
            routing_code=req.routing_code,
        )
        if not verified:
            raise ValidationDomainError("Bank account link verification failed")

        account = LinkedBankAccountModel(
            id=f"bnk-{uuid.uuid4().hex[:16]}",
            user_id=user.id,
            wallet_id=req.wallet_id,
            provider_code=self._provider.provider_code,
            external_account_ref=req.external_account_ref,
            masked_account=f"XXXX{req.account_number_last4}",
            bank_name=req.bank_name,
            routing_code=req.routing_code,
            status="VERIFIED",
            created_at=utc_now(),
        )
        db.add(account)
        record_backend_audit(
            db,
            actor_user_id=user.id,
            action="BANK_ACCOUNT_LINKED",
            resource_type="linked_bank_account",
            resource_id=account.id,
            outcome="VERIFIED",
            details={"wallet_id": req.wallet_id, "provider": account.provider_code},
        )
        db.commit()
        db.refresh(account)
        return LinkedBankAccountResponse.model_validate(account)

    def list_accounts(self, db: Session, user: UserModel) -> list[LinkedBankAccountResponse]:
        stmt = select(LinkedBankAccountModel)
        if user.role != "ADMIN":
            stmt = stmt.where(LinkedBankAccountModel.user_id == user.id)
        rows = db.execute(stmt.order_by(LinkedBankAccountModel.created_at.desc())).scalars().all()
        return [LinkedBankAccountResponse.model_validate(r) for r in rows]

    def _get_owned_bank_account(
        self, db: Session, account_id: str, user: UserModel
    ) -> LinkedBankAccountModel:
        acct = db.get(LinkedBankAccountModel, account_id)
        if acct is None:
            raise NotFoundError(f"Linked bank account not found: {account_id}")
        if user.role != "ADMIN" and acct.user_id != user.id:
            raise AuthorizationError("You do not own this linked bank account")
        if acct.status != "VERIFIED":
            raise ValidationDomainError(f"Linked bank account is {acct.status}")
        return acct

    def deposit_from_bank(
        self, db: Session, user: UserModel, req: BankDepositRequest
    ) -> WalletTransactionResponse:
        acct = self._get_owned_bank_account(db, req.linked_bank_account_id, user)
        def _check_existing_deposit(row: WalletTransactionModel | None) -> WalletTransactionResponse | None:
            if row is None:
                return None
            if (
                row.tx_type != "TOPUP_BANK"
                or row.amount_minor != req.amount_minor
                or row.recipient_wallet_id != acct.wallet_id
                or row.currency != req.currency
            ):
                raise IdempotencyConflictError("Deposit idempotency key reused with different parameters")
            return WalletService._to_tx_response(row)

        existing = db.execute(
            select(WalletTransactionModel).where(
                WalletTransactionModel.idempotency_key == req.idempotency_key
            )
        ).scalar_one_or_none()
        if (cached := _check_existing_deposit(existing)) is not None:
            return cached

        wallet = LedgerService.lock_wallets(db, [acct.wallet_id])[acct.wallet_id]
        # Re-check after acquiring the wallet row lock so concurrent duplicate retries stay idempotent.
        existing = db.execute(
            select(WalletTransactionModel).where(
                WalletTransactionModel.idempotency_key == req.idempotency_key
            )
        ).scalar_one_or_none()
        if (cached := _check_existing_deposit(existing)) is not None:
            return cached

        if wallet.currency != req.currency:
            raise ValidationDomainError(f"Currency mismatch: wallet is {wallet.currency}, got {req.currency}")
        if wallet.status != "ACTIVE":
            raise ValidationDomainError(f"Wallet {wallet.id} is {wallet.status}")

        tx_id = "bdep-" + hashlib.sha256(req.idempotency_key.encode("utf-8")).hexdigest()[:16]
        ext = self._provider.execute_inbound_collection(
            external_account_ref=acct.external_account_ref,
            amount_minor=req.amount_minor,
            currency=req.currency,
            idempotency_key=req.idempotency_key,
            wallet_tx_reference=tx_id,
        )
        now = utc_now()

        try:
            # Persist canonical WalletTransactionModel before journal_entries insertion so FK succeeds.
            wtx = WalletTransactionModel(
                tx_id=tx_id,
                idempotency_key=req.idempotency_key,
                tx_type="TOPUP_BANK",
                sender_wallet_id=None,
                recipient_wallet_id=acct.wallet_id,
                claimed_recipient_id=acct.wallet_id,
                amount_minor=req.amount_minor,
                currency=req.currency,
                status="SETTLED" if ext.status == "POSTED" else "PENDING",
                created_at=now,
                settled_at=now if ext.status == "POSTED" else None,
                updated_at=now,
            )
            db.add(wtx)
            db.flush()

            LedgerService.deposit_from_bank(
                db,
                wallet_id=acct.wallet_id,
                amount_minor=req.amount_minor,
                currency=req.currency,
                tx_id=wtx.tx_id,
                idempotency_key=f"bank_dep:{req.idempotency_key}",
            )

            btx = BankTransactionModel(
                id=f"btx-{uuid.uuid4().hex[:16]}",
                linked_bank_account_id=acct.id,
                wallet_id=acct.wallet_id,
                wallet_tx_id=wtx.tx_id,
                provider_code=acct.provider_code,
                external_bank_tx_id=ext.external_bank_tx_id,
                direction="DEPOSIT",
                amount_minor=ext.amount_minor,
                currency=ext.currency,
                bank_status=ext.status,
                reconciliation_status="UNMATCHED",
                raw_metadata=ext.metadata,
                occurred_at=ensure_utc(ext.occurred_at),
                imported_at=now,
            )
            db.add(btx)
            record_backend_audit(
                db,
                actor_user_id=user.id,
                action="BANK_DEPOSIT",
                resource_type="wallet_transaction",
                resource_id=wtx.tx_id,
                outcome=wtx.status,
                details={"amount_minor": req.amount_minor, "external_bank_tx_id": ext.external_bank_tx_id},
            )
            db.commit()
        except IntegrityError:
            db.rollback()
            concurrent_row = db.execute(
                select(WalletTransactionModel).where(
                    WalletTransactionModel.idempotency_key == req.idempotency_key
                )
            ).scalar_one_or_none()
            if (cached := _check_existing_deposit(concurrent_row)) is not None:
                return cached
            raise
        except Exception:
            db.rollback()
            raise

        db.refresh(wtx)
        return WalletService._to_tx_response(wtx)

    def withdraw_to_bank(
        self, db: Session, user: UserModel, req: BankWithdrawalRequest
    ) -> WalletTransactionResponse:
        acct = self._get_owned_bank_account(db, req.linked_bank_account_id, user)
        def _check_existing_wdr(row: WalletTransactionModel | None) -> WalletTransactionResponse | None:
            if row is None:
                return None
            if (
                row.tx_type != "WITHDRAW_BANK"
                or row.amount_minor != req.amount_minor
                or row.sender_wallet_id != acct.wallet_id
                or row.currency != req.currency
            ):
                raise IdempotencyConflictError("Withdrawal idempotency key reused with different parameters")
            return WalletService._to_tx_response(row)

        existing = db.execute(
            select(WalletTransactionModel).where(
                WalletTransactionModel.idempotency_key == req.idempotency_key
            )
        ).scalar_one_or_none()
        if (cached := _check_existing_wdr(existing)) is not None:
            return cached

        LedgerService.lock_wallets(db, [acct.wallet_id])
        existing = db.execute(
            select(WalletTransactionModel).where(
                WalletTransactionModel.idempotency_key == req.idempotency_key
            )
        ).scalar_one_or_none()
        if (cached := _check_existing_wdr(existing)) is not None:
            return cached

        tx_id = "bwdr-" + hashlib.sha256(req.idempotency_key.encode("utf-8")).hexdigest()[:16]
        now = utc_now()

        try:
            # Flush canonical WalletTransactionModel first so journal_entries.tx_id FK succeeds.
            wtx = WalletTransactionModel(
                tx_id=tx_id,
                idempotency_key=req.idempotency_key,
                tx_type="WITHDRAW_BANK",
                sender_wallet_id=acct.wallet_id,
                recipient_wallet_id=None,
                amount_minor=req.amount_minor,
                currency=req.currency,
                status="PENDING",
                created_at=now,
                settled_at=None,
                updated_at=now,
            )
            db.add(wtx)
            db.flush()

            # Debit wallet first inside DB transaction; only commit after provider succeeds!
            LedgerService.withdraw_to_bank(
                db,
                wallet_id=acct.wallet_id,
                amount_minor=req.amount_minor,
                currency=req.currency,
                tx_id=wtx.tx_id,
                idempotency_key=f"bank_wdr:{req.idempotency_key}",
            )
            ext = self._provider.execute_outbound_payout(
                external_account_ref=acct.external_account_ref,
                amount_minor=req.amount_minor,
                currency=req.currency,
                idempotency_key=req.idempotency_key,
                wallet_tx_reference=wtx.tx_id,
            )

            wtx.status = "SETTLED" if ext.status == "POSTED" else "PENDING"
            wtx.settled_at = now if ext.status == "POSTED" else None
            wtx.updated_at = utc_now()

            btx = BankTransactionModel(
                id=f"btx-{uuid.uuid4().hex[:16]}",
                linked_bank_account_id=acct.id,
                wallet_id=acct.wallet_id,
                wallet_tx_id=wtx.tx_id,
                provider_code=acct.provider_code,
                external_bank_tx_id=ext.external_bank_tx_id,
                direction="WITHDRAWAL",
                amount_minor=ext.amount_minor,
                currency=ext.currency,
                bank_status=ext.status,
                reconciliation_status="UNMATCHED",
                raw_metadata=ext.metadata,
                occurred_at=ensure_utc(ext.occurred_at),
                imported_at=now,
            )
            db.add(btx)
            record_backend_audit(
                db,
                actor_user_id=user.id,
                action="BANK_WITHDRAWAL",
                resource_type="wallet_transaction",
                resource_id=wtx.tx_id,
                outcome=wtx.status,
                details={"amount_minor": req.amount_minor, "external_bank_tx_id": ext.external_bank_tx_id},
            )
            db.commit()
        except IntegrityError:
            db.rollback()
            concurrent_row = db.execute(
                select(WalletTransactionModel).where(
                    WalletTransactionModel.idempotency_key == req.idempotency_key
                )
            ).scalar_one_or_none()
            if (cached := _check_existing_wdr(concurrent_row)) is not None:
                return cached
            raise
        except Exception:
            db.rollback()
            raise

        db.refresh(wtx)
        return WalletService._to_tx_response(wtx)

    def sync_statement(
        self, db: Session, user: UserModel, linked_bank_account_id: str
    ) -> BankSyncResponse:
        acct = self._get_owned_bank_account(db, linked_bank_account_id, user)
        entries = self._provider.fetch_statement_entries(
            external_account_ref=acct.external_account_ref,
        )
        imported = 0
        now = utc_now()
        for entry in entries:
            existing = db.execute(
                select(BankTransactionModel).where(
                    BankTransactionModel.provider_code == acct.provider_code,
                    BankTransactionModel.external_bank_tx_id == entry.external_bank_tx_id,
                )
            ).scalar_one_or_none()
            if existing is not None:
                continue
            linked_wtx_id = None
            if entry.wallet_tx_reference and db.get(WalletTransactionModel, entry.wallet_tx_reference):
                linked_wtx_id = entry.wallet_tx_reference
            db.add(
                BankTransactionModel(
                    id=f"btx-{uuid.uuid4().hex[:16]}",
                    linked_bank_account_id=acct.id,
                    wallet_id=acct.wallet_id,
                    wallet_tx_id=linked_wtx_id,
                    provider_code=acct.provider_code,
                    external_bank_tx_id=entry.external_bank_tx_id,
                    direction=entry.direction,
                    amount_minor=entry.amount_minor,
                    currency=entry.currency,
                    bank_status=entry.status,
                    reconciliation_status="UNMATCHED",
                    raw_metadata=(
                        {"wallet_tx_reference": entry.wallet_tx_reference}
                        if entry.wallet_tx_reference
                        else {}
                    ),
                    occurred_at=ensure_utc(entry.occurred_at),
                    imported_at=now,
                )
            )
            imported += 1

        acct.last_synced_at = now
        db.commit()
        return BankSyncResponse(
            linked_bank_account_id=acct.id,
            provider_code=acct.provider_code,
            imported_count=imported,
            synced_at=now,
        )

    def get_bank_history(
        self, db: Session, user: UserModel, *, wallet_id: str | None = None, limit: int = 100
    ) -> list[BankHistoryItem]:
        stmt = select(BankTransactionModel)
        if wallet_id is not None:
            WalletService.assert_wallet_owner(db, wallet_id, user)
            stmt = stmt.where(BankTransactionModel.wallet_id == wallet_id)
        elif user.role != "ADMIN":
            acct_ids = (
                db.execute(
                    select(LinkedBankAccountModel.id).where(
                        LinkedBankAccountModel.user_id == user.id
                    )
                )
                .scalars()
                .all()
            )
            stmt = stmt.where(BankTransactionModel.linked_bank_account_id.in_(acct_ids))
        rows = db.execute(stmt.order_by(BankTransactionModel.occurred_at.desc()).limit(limit)).scalars().all()
        return [BankHistoryItem.model_validate(r) for r in rows]
