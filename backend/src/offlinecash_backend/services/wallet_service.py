"""Wallet creation, balance reporting, online P2P transfers, and wallet history."""

import hashlib
import uuid

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from offlinecash_backend.config import BackendSettings
from offlinecash_backend.db.base import ensure_utc, utc_now
from offlinecash_backend.db.models import UserModel, WalletModel, WalletTransactionModel
from offlinecash_backend.exceptions import (
    AuthorizationError,
    ConflictError,
    IdempotencyConflictError,
    NotFoundError,
    ValidationDomainError,
)
from offlinecash_backend.schemas.transactions import (
    OnlineTransferRequest,
    WalletHistoryItem,
    WalletTransactionResponse,
)
from offlinecash_backend.schemas.wallets import (
    CreateWalletRequest,
    WalletBalanceResponse,
    WalletResponse,
)
from offlinecash_backend.services.audit_helper import record_backend_audit
from offlinecash_backend.services.ledger_service import LedgerService


class WalletService:
    """Manages user wallets, ownership enforcement, online transfers, and wallet history."""

    def __init__(self, settings: BackendSettings) -> None:
        self._settings = settings

    @staticmethod
    def assert_wallet_owner(db: Session, wallet_id: str, user: UserModel) -> WalletModel:
        wallet = db.get(WalletModel, wallet_id)
        if wallet is None:
            raise NotFoundError(f"Wallet not found: {wallet_id}")
        if user.role != "ADMIN" and wallet.user_id != user.id:
            raise AuthorizationError("You do not own this wallet")
        return wallet

    def create_wallet(
        self, db: Session, user: UserModel, req: CreateWalletRequest
    ) -> WalletResponse:
        wallet_id = req.wallet_id or f"wal-{uuid.uuid4().hex[:16]}"
        if db.get(WalletModel, wallet_id) is not None:
            raise ConflictError(f"Wallet ID {wallet_id} already exists")

        now = utc_now()
        wallet = WalletModel(
            id=wallet_id,
            user_id=user.id,
            currency=req.currency,
            status="ACTIVE",
            available_minor=0,
            reserved_minor=0,
            next_allowance_epoch=1,
            created_at=now,
            updated_at=now,
        )
        db.add(wallet)
        db.flush()
        LedgerService.get_or_create_wallet_accounts(db, wallet.id, wallet.currency)
        record_backend_audit(
            db,
            actor_user_id=user.id,
            action="WALLET_CREATED",
            resource_type="wallet",
            resource_id=wallet.id,
            outcome="SUCCESS",
            details={"currency": wallet.currency},
        )
        db.commit()
        db.refresh(wallet)
        return WalletResponse.model_validate(wallet)

    def list_wallets(self, db: Session, user: UserModel) -> list[WalletResponse]:
        stmt = (
            select(WalletModel)
            .where(WalletModel.user_id == user.id)
            .order_by(WalletModel.created_at.asc())
        )
        rows = db.execute(stmt).scalars().all()
        return [WalletResponse.model_validate(r) for r in rows]

    def get_wallet(self, db: Session, wallet_id: str, user: UserModel) -> WalletResponse:
        wallet = self.assert_wallet_owner(db, wallet_id, user)
        return WalletResponse.model_validate(wallet)

    def get_balance(self, db: Session, wallet_id: str, user: UserModel) -> WalletBalanceResponse:
        wallet = self.assert_wallet_owner(db, wallet_id, user)
        return WalletBalanceResponse(
            wallet_id=wallet.id,
            currency=wallet.currency,
            available_minor=wallet.available_minor,
            reserved_minor=wallet.reserved_minor,
            ledger_balance_minor=wallet.ledger_balance_minor,
            status=wallet.status,
            updated_at=ensure_utc(wallet.updated_at),
        )

    def online_p2p_transfer(
        self, db: Session, user: UserModel, req: OnlineTransferRequest
    ) -> WalletTransactionResponse:
        self.assert_wallet_owner(db, req.sender_wallet_id, user)

        # Deterministic idempotency check first
        existing = db.execute(
            select(WalletTransactionModel).where(
                WalletTransactionModel.idempotency_key == req.idempotency_key
            )
        ).scalar_one_or_none()
        if existing is not None:
            if (
                existing.sender_wallet_id != req.sender_wallet_id
                or existing.recipient_wallet_id != req.recipient_wallet_id
                or existing.amount_minor != req.amount_minor
                or existing.currency != req.currency
            ):
                raise IdempotencyConflictError("Idempotency key reused with different transfer parameters")
            return self._to_tx_response(existing)

        if req.sender_wallet_id == req.recipient_wallet_id:
            raise ValidationDomainError("Sender and recipient wallets must differ")

        recipient_wallet = db.get(WalletModel, req.recipient_wallet_id)
        if recipient_wallet is None:
            raise NotFoundError(f"Recipient wallet not found: {req.recipient_wallet_id}")

        tx_id = "otx-" + hashlib.sha256(
            f"{req.sender_wallet_id}:{req.idempotency_key}".encode("utf-8")
        ).hexdigest()[:20]
        now = utc_now()

        try:
            # Flush canonical WalletTransactionModel first so journal_entries.tx_id FK succeeds.
            tx_row = WalletTransactionModel(
                tx_id=tx_id,
                idempotency_key=req.idempotency_key,
                tx_type="ONLINE_P2P",
                sender_wallet_id=req.sender_wallet_id,
                recipient_wallet_id=req.recipient_wallet_id,
                claimed_recipient_id=req.recipient_wallet_id,
                amount_minor=req.amount_minor,
                currency=req.currency,
                status="SETTLED",
                raw_payload_json={"note": req.note} if req.note else None,
                created_at=now,
                settled_at=now,
                updated_at=now,
            )
            db.add(tx_row)
            db.flush()

            LedgerService.settle_online_transfer(
                db,
                sender_wallet_id=req.sender_wallet_id,
                recipient_wallet_id=req.recipient_wallet_id,
                amount_minor=req.amount_minor,
                currency=req.currency,
                tx_id=tx_row.tx_id,
                idempotency_key=f"online:{req.idempotency_key}",
            )

            record_backend_audit(
                db,
                actor_user_id=user.id,
                action="ONLINE_P2P_TRANSFER",
                resource_type="wallet_transaction",
                resource_id=tx_row.tx_id,
                outcome="SETTLED",
                details={
                    "sender_wallet_id": req.sender_wallet_id,
                    "recipient_wallet_id": req.recipient_wallet_id,
                    "amount_minor": req.amount_minor,
                    "currency": req.currency,
                },
            )
            db.commit()
        except Exception:
            db.rollback()
            raise

        db.refresh(tx_row)
        return self._to_tx_response(tx_row)

    def get_transaction(
        self, db: Session, tx_id: str, user: UserModel
    ) -> WalletTransactionResponse:
        tx = db.get(WalletTransactionModel, tx_id)
        if tx is None:
            raise NotFoundError(f"Transaction not found: {tx_id}")
        if user.role != "ADMIN":
            owned_ids = {
                w.id
                for w in db.execute(select(WalletModel).where(WalletModel.user_id == user.id))
                .scalars()
                .all()
            }
            if tx.sender_wallet_id not in owned_ids and tx.recipient_wallet_id not in owned_ids:
                raise AuthorizationError("You do not have access to this transaction")
        return self._to_tx_response(tx)

    def get_wallet_history(
        self, db: Session, wallet_id: str, user: UserModel, *, limit: int = 100
    ) -> list[WalletHistoryItem]:
        self.assert_wallet_owner(db, wallet_id, user)
        stmt = (
            select(WalletTransactionModel)
            .where(
                or_(
                    WalletTransactionModel.sender_wallet_id == wallet_id,
                    WalletTransactionModel.recipient_wallet_id == wallet_id,
                )
            )
            .order_by(WalletTransactionModel.created_at.desc())
            .limit(limit)
        )
        rows = db.execute(stmt).scalars().all()
        items: list[WalletHistoryItem] = []
        for r in rows:
            if r.sender_wallet_id == wallet_id and r.recipient_wallet_id != wallet_id:
                direction = "DEBIT"
                counterparty = r.recipient_wallet_id or r.claimed_recipient_id
            elif r.recipient_wallet_id == wallet_id and r.sender_wallet_id != wallet_id:
                direction = "CREDIT"
                counterparty = r.sender_wallet_id
            else:
                direction = "INTERNAL"
                counterparty = None
            items.append(
                WalletHistoryItem(
                    tx_id=r.tx_id,
                    tx_type=r.tx_type,
                    direction=direction,
                    counterparty_wallet_id=counterparty,
                    amount_minor=r.amount_minor,
                    currency=r.currency,
                    status=r.status,
                    failure_code=r.failure_code,
                    failure_reason=r.failure_reason,
                    created_at=ensure_utc(r.created_at),
                    settled_at=ensure_utc(r.settled_at) if r.settled_at else None,
                )
            )
        return items

    @staticmethod
    def _to_tx_response(row: WalletTransactionModel) -> WalletTransactionResponse:
        return WalletTransactionResponse(
            tx_id=row.tx_id,
            tx_type=row.tx_type,
            sender_wallet_id=row.sender_wallet_id,
            recipient_wallet_id=row.recipient_wallet_id,
            claimed_recipient_id=row.claimed_recipient_id,
            allowance_id=row.allowance_id,
            device_id=row.device_id,
            amount_minor=row.amount_minor,
            currency=row.currency,
            status=row.status,
            failure_code=row.failure_code,
            failure_reason=row.failure_reason,
            security_tx_hash=row.security_tx_hash,
            fraud_score=row.fraud_score,
            double_spend_verdict=row.double_spend_verdict,
            audit_entry_hash=row.audit_entry_hash,
            created_at=ensure_utc(row.created_at),
            settled_at=ensure_utc(row.settled_at) if row.settled_at else None,
        )
