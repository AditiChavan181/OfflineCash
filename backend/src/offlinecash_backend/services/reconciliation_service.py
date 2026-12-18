"""Reconciliation engine comparing bank records against wallet settlement records."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from offlinecash_backend.db.base import utc_now
from offlinecash_backend.db.models import (
    BankTransactionModel,
    ReconciliationItemModel,
    ReconciliationRunModel,
    UserModel,
    WalletTransactionModel,
)
from offlinecash_backend.exceptions import AuthorizationError
from offlinecash_backend.schemas.banking import (
    ReconciliationExceptionItem,
    ReconciliationRunResponse,
)
from offlinecash_backend.services.audit_helper import record_backend_audit


class ReconciliationService:
    """Reconciles external bank transactions against internal wallet bank-settlement records."""

    def run_reconciliation(
        self, db: Session, user: UserModel, *, provider_code: str = "mock"
    ) -> ReconciliationRunResponse:
        if user.role != "ADMIN":
            raise AuthorizationError("Admin role required to execute settlement reconciliation")

        run_id = f"rec-{uuid.uuid4().hex[:16]}"
        now = utc_now()
        run = ReconciliationRunModel(
            id=run_id,
            provider_code=provider_code,
            status="RUNNING",
            started_at=now,
        )
        db.add(run)
        db.flush()

        bank_txs = (
            db.execute(
                select(BankTransactionModel).where(
                    BankTransactionModel.provider_code == provider_code
                )
            )
            .scalars()
            .all()
        )
        wallet_bank_txs = (
            db.execute(
                select(WalletTransactionModel).where(
                    WalletTransactionModel.tx_type.in_(["TOPUP_BANK", "WITHDRAW_BANK"])
                )
            )
            .scalars()
            .all()
        )
        wallet_tx_by_id = {w.tx_id: w for w in wallet_bank_txs}
        matched_wallet_ids: set[str] = set()

        matched_count = 0
        mismatch_count = 0
        orphan_bank_count = 0
        exceptions: list[ReconciliationItemModel] = []

        for btx in bank_txs:
            ref_id = btx.wallet_tx_id or (btx.raw_metadata or {}).get("wallet_tx_reference")
            wtx = wallet_tx_by_id.get(ref_id) if ref_id else None
            if wtx is None:
                btx.reconciliation_status = "ORPHAN_BANK"
                orphan_bank_count += 1
                item = ReconciliationItemModel(
                    id=f"reci-{uuid.uuid4().hex[:16]}",
                    run_id=run_id,
                    bank_tx_id=btx.id,
                    wallet_tx_id=None,
                    outcome="ORPHAN_BANK",
                    discrepancy_minor=btx.amount_minor,
                    notes=f"External bank tx {btx.external_bank_tx_id} has no matching wallet record",
                    resolved=False,
                    created_at=now,
                )
                db.add(item)
                exceptions.append(item)
                continue

            matched_wallet_ids.add(wtx.tx_id)
            expected_dir = "DEPOSIT" if wtx.tx_type == "TOPUP_BANK" else "WITHDRAWAL"
            if (
                btx.amount_minor != wtx.amount_minor
                or btx.currency != wtx.currency
                or btx.direction != expected_dir
                or btx.bank_status != "POSTED"
                or wtx.status != "SETTLED"
            ):
                btx.reconciliation_status = "MISMATCH"
                mismatch_count += 1
                item = ReconciliationItemModel(
                    id=f"reci-{uuid.uuid4().hex[:16]}",
                    run_id=run_id,
                    bank_tx_id=btx.id,
                    wallet_tx_id=wtx.tx_id,
                    outcome="MISMATCH_AMOUNT" if btx.amount_minor != wtx.amount_minor else "MISMATCH_STATE",
                    discrepancy_minor=btx.amount_minor - wtx.amount_minor,
                    notes=(
                        f"Mismatch bank=({btx.direction},{btx.amount_minor},{btx.bank_status}) vs "
                        f"wallet=({wtx.tx_type},{wtx.amount_minor},{wtx.status})"
                    ),
                    resolved=False,
                    created_at=now,
                )
                db.add(item)
                exceptions.append(item)
            else:
                btx.wallet_tx_id = wtx.tx_id
                btx.reconciliation_status = "MATCHED"
                matched_count += 1

        orphan_wallet_count = 0
        for wtx in wallet_bank_txs:
            if wtx.tx_id not in matched_wallet_ids:
                orphan_wallet_count += 1
                item = ReconciliationItemModel(
                    id=f"reci-{uuid.uuid4().hex[:16]}",
                    run_id=run_id,
                    bank_tx_id=None,
                    wallet_tx_id=wtx.tx_id,
                    outcome="ORPHAN_WALLET",
                    discrepancy_minor=-wtx.amount_minor,
                    notes=f"Wallet tx {wtx.tx_id} has no matching external bank record",
                    resolved=False,
                    created_at=now,
                )
                db.add(item)
                exceptions.append(item)

        run.matched_count = matched_count
        run.mismatch_count = mismatch_count
        run.orphan_bank_count = orphan_bank_count
        run.orphan_wallet_count = orphan_wallet_count
        run.status = "COMPLETED_WITH_EXCEPTIONS" if exceptions else "COMPLETED_CLEAN"
        run.completed_at = utc_now()

        record_backend_audit(
            db,
            actor_user_id=user.id,
            action="BANK_RECONCILIATION_RUN",
            resource_type="reconciliation_run",
            resource_id=run_id,
            outcome=run.status,
            details={
                "matched": matched_count,
                "mismatch": mismatch_count,
                "orphan_bank": orphan_bank_count,
                "orphan_wallet": orphan_wallet_count,
            },
        )
        db.commit()
        db.refresh(run)
        return ReconciliationRunResponse(
            id=run.id,
            provider_code=run.provider_code,
            status=run.status,
            matched_count=run.matched_count,
            mismatch_count=run.mismatch_count,
            orphan_bank_count=run.orphan_bank_count,
            orphan_wallet_count=run.orphan_wallet_count,
            started_at=run.started_at,
            completed_at=run.completed_at,
            exceptions=[ReconciliationExceptionItem.model_validate(e) for e in exceptions],
        )

    def list_exceptions(
        self, db: Session, user: UserModel, *, unresolved_only: bool = True
    ) -> list[ReconciliationExceptionItem]:
        if user.role != "ADMIN":
            raise AuthorizationError("Admin role required to inspect reconciliation exceptions")
        stmt = select(ReconciliationItemModel)
        if unresolved_only:
            stmt = stmt.where(ReconciliationItemModel.resolved.is_(False))
        rows = db.execute(stmt.order_by(ReconciliationItemModel.created_at.desc())).scalars().all()
        return [ReconciliationExceptionItem.model_validate(r) for r in rows]
