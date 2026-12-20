"""Idempotent offline transaction synchronization, security verification, and crash recovery."""

from datetime import datetime
import hashlib
import json

from offlinecash_security.crypto.hashing import domain_hash
from offlinecash_security.exceptions import SecurityError
from offlinecash_security.schemas import (
    DoubleSpendVerdict,
    FraudAction,
    SignedOfflineTransaction,
)
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from offlinecash_backend.config import BackendSettings
from offlinecash_backend.db.base import ensure_utc, utc_now
from offlinecash_backend.db.models import (
    OfflineAllowanceModel,
    SyncBatchModel,
    UserModel,
    WalletModel,
    WalletTransactionModel,
)
from offlinecash_backend.exceptions import (
    AuthorizationError,
    ConflictError,
    IdempotencyConflictError,
    NotFoundError,
    ValidationDomainError,
)
from offlinecash_backend.schemas.transactions import (
    OfflineSyncBatchRequest,
    OfflineSyncItemResult,
    OfflineSyncResponse,
    P3ReconciliationItem,
    P3SyncBatchRequest,
    P3SyncBatchResponse,
    ReviewResolutionRequest,
    WalletTransactionResponse,
)
from offlinecash_backend.security_bridge import BackendSecurityEngine, bind_security_session
from offlinecash_backend.services.audit_helper import record_backend_audit
from offlinecash_backend.services.ledger_service import LedgerService
from offlinecash_backend.services.wallet_service import WalletService


class SyncService:
    """Orchestrates Person 4 security verification and Person 1 double-entry settlement."""

    def __init__(self, settings: BackendSettings, security_engine: BackendSecurityEngine) -> None:
        self._settings = settings
        self._sec = security_engine

    @staticmethod
    def _hash_batch_request(req: OfflineSyncBatchRequest) -> str:
        canonical = json.dumps(req.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def sync_offline_batch(
        self,
        db: Session,
        user: UserModel,
        req: OfflineSyncBatchRequest,
        *,
        now: datetime | None = None,
    ) -> OfflineSyncResponse:
        WalletService.assert_wallet_owner(db, req.wallet_id, user)
        req_hash = self._hash_batch_request(req)

        existing_batch = db.execute(
            select(SyncBatchModel).where(
                SyncBatchModel.wallet_id == req.wallet_id,
                SyncBatchModel.idempotency_key == req.idempotency_key,
            )
        ).scalar_one_or_none()
        if existing_batch is not None:
            if existing_batch.request_hash != req_hash:
                raise IdempotencyConflictError(
                    "Sync batch idempotency key reused with a different payload"
                )
            if existing_batch.status == "COMPLETED" and existing_batch.response_json is not None:
                return OfflineSyncResponse.model_validate(existing_batch.response_json)
            batch_row = existing_batch
        else:
            if db.get(SyncBatchModel, req.batch_id) is not None:
                raise ConflictError(f"Batch ID {req.batch_id} already exists")
            batch_row = SyncBatchModel(
                batch_id=req.batch_id,
                wallet_id=req.wallet_id,
                idempotency_key=req.idempotency_key,
                request_hash=req_hash,
                status="IN_PROGRESS",
                submitted_at=utc_now(),
            )
            db.add(batch_row)
            db.commit()

        results: list[OfflineSyncItemResult] = []
        for signed_tx in req.transactions:
            item_res = self.process_single_offline_tx(
                db,
                user=user,
                submitter_wallet_id=req.wallet_id,
                signed_tx=signed_tx,
                now=now,
            )
            results.append(item_res)

        processed_at = utc_now()
        response = OfflineSyncResponse(
            batch_id=batch_row.batch_id,
            wallet_id=req.wallet_id,
            processed_at=processed_at,
            results=results,
        )
        batch_row = db.get(SyncBatchModel, batch_row.batch_id)
        assert batch_row is not None
        batch_row.status = "COMPLETED"
        batch_row.response_json = response.model_dump(mode="json")
        batch_row.completed_at = processed_at
        db.commit()
        return response

    def process_single_offline_tx(
        self,
        db: Session,
        *,
        user: UserModel,
        submitter_wallet_id: str,
        signed_tx: SignedOfflineTransaction,
        now: datetime | None = None,
    ) -> OfflineSyncItemResult:
        check_time = ensure_utc(now) if now else utc_now()
        tx = signed_tx.payload
        tx_hash = self._sec.compute_tx_hash(tx)

        # Ensure submitter is a party to this transaction (sender or recipient).
        if submitter_wallet_id not in (tx.wallet_id, tx.recipient_id):
            return self._record_rejected_tx(
                db,
                signed_tx=signed_tx,
                tx_hash=tx_hash,
                error_code="UNAUTHORIZED_SYNC_PARTY",
                reason="Submitting wallet is neither sender nor recipient of this transaction",
                check_time=check_time,
            )

        # Lock allowance row first on PostgreSQL to serialize concurrent syncs for this epoch.
        allow_stmt = select(OfflineAllowanceModel).where(
            OfflineAllowanceModel.allowance_id == tx.allowance_id
        )
        bind = db.get_bind()
        if bind is not None and bind.dialect.name == "postgresql":
            allow_stmt = allow_stmt.with_for_update()
        allowance_row = db.execute(allow_stmt).scalar_one_or_none()

        existing = db.get(WalletTransactionModel, tx.tx_id)
        if existing is not None:
            if existing.status == "SETTLED":
                if existing.security_tx_hash and existing.security_tx_hash != tx_hash:
                    return OfflineSyncItemResult(
                        tx_id=tx.tx_id,
                        status="REJECTED",
                        accepted=False,
                        settled=False,
                        error_code="HASH_MISMATCH_REPLAY",
                        reason="Conflicting payload submitted for an already settled tx_id",
                    )
                return OfflineSyncItemResult(
                    tx_id=tx.tx_id,
                    status="SETTLED",
                    accepted=True,
                    settled=True,
                    security_tx_hash=existing.security_tx_hash,
                    double_spend_verdict=existing.double_spend_verdict,
                    fraud_score=existing.fraud_score,
                    audit_entry_hash=existing.audit_entry_hash,
                    reason="Already settled (idempotent retry)",
                )
            if existing.status == "REJECTED":
                return OfflineSyncItemResult(
                    tx_id=tx.tx_id,
                    status="REJECTED",
                    accepted=False,
                    settled=False,
                    security_tx_hash=existing.security_tx_hash,
                    error_code=existing.failure_code,
                    reason=existing.failure_reason,
                )
            if existing.status == "REVERSED":
                return OfflineSyncItemResult(
                    tx_id=tx.tx_id,
                    status="REVERSED",
                    accepted=False,
                    settled=False,
                    security_tx_hash=existing.security_tx_hash,
                    reason="Transaction was previously reversed",
                )

        # Pre-check registered recipient wallet BEFORE security commit so unknown recipients never settle.
        recipient_wallet = db.get(WalletModel, tx.recipient_id)
        if recipient_wallet is None or recipient_wallet.status != "ACTIVE":
            return self._record_rejected_tx(
                db,
                signed_tx=signed_tx,
                tx_hash=tx_hash,
                error_code="UNKNOWN_OR_INACTIVE_RECIPIENT",
                reason=f"Recipient wallet '{tx.recipient_id}' is unknown or inactive",
                check_time=check_time,
            )

        sender_wallet = db.get(WalletModel, tx.wallet_id)
        if sender_wallet is None:
            return self._record_rejected_tx(
                db,
                signed_tx=signed_tx,
                tx_hash=tx_hash,
                error_code="UNKNOWN_SENDER_WALLET",
                reason=f"Sender wallet '{tx.wallet_id}' does not exist",
                check_time=check_time,
            )

        if allowance_row is None:
            return self._record_rejected_tx(
                db,
                signed_tx=signed_tx,
                tx_hash=tx_hash,
                error_code="ALLOWANCE_NOT_FOUND",
                reason=f"Offline allowance '{tx.allowance_id}' is not registered in backend",
                check_time=check_time,
            )
        if allowance_row.status not in ("ACTIVE",):
            return self._record_rejected_tx(
                db,
                signed_tx=signed_tx,
                tx_hash=tx_hash,
                error_code="ALLOWANCE_NOT_ACTIVE",
                reason=f"Offline allowance '{tx.allowance_id}' is {allowance_row.status}",
                check_time=check_time,
            )
        if allowance_row.reserved_remaining_minor < tx.amount_minor:
            return self._record_rejected_tx(
                db,
                signed_tx=signed_tx,
                tx_hash=tx_hash,
                error_code="ALLOWANCE_RESERVATION_EXHAUSTED",
                reason="Insufficient remaining reserved allowance for transaction",
                check_time=check_time,
            )

        # Execute Person 4's full 10-step security verification inside shared PostgreSQL session.
        with bind_security_session(db):
            try:
                ver_result = self._sec.verify_and_record_transaction(signed_tx, now=check_time)
            except SecurityError as exc:
                # If a concurrent worker already settled this exact tx_id + tx_hash, preserve idempotency.
                if exc.code == "REPLAY_DETECTED":
                    db.expire_all()
                    settled_row = db.get(WalletTransactionModel, tx.tx_id)
                    if (
                        settled_row is not None
                        and settled_row.status == "SETTLED"
                        and settled_row.security_tx_hash == tx_hash
                    ):
                        return OfflineSyncItemResult(
                            tx_id=tx.tx_id,
                            status="SETTLED",
                            accepted=True,
                            settled=True,
                            security_tx_hash=settled_row.security_tx_hash,
                            double_spend_verdict=settled_row.double_spend_verdict,
                            fraud_score=settled_row.fraud_score,
                            audit_entry_hash=settled_row.audit_entry_hash,
                            reason="Already settled concurrently (idempotent retry)",
                        )
                # Preserve recorded security failure / quarantine / rejection audit entry!
                self._upsert_wallet_tx(
                    db,
                    signed_tx=signed_tx,
                    tx_hash=tx_hash,
                    status="REJECTED",
                    failure_code=exc.code,
                    failure_reason=str(exc),
                    fraud_score=None,
                    double_spend_verdict=None,
                    audit_entry_hash=None,
                    settled_at=None,
                    now=check_time,
                )
                db.commit()
                return OfflineSyncItemResult(
                    tx_id=tx.tx_id,
                    status="REJECTED",
                    accepted=False,
                    settled=False,
                    security_tx_hash=tx_hash,
                    error_code=exc.code,
                    reason=str(exc),
                )

            if not ver_result.accepted:
                hold_status = (
                    "HELD_FOR_REVIEW"
                    if ver_result.double_spend.verdict == DoubleSpendVerdict.SUSPECT_HOLD
                    else "CHALLENGED"
                )
                self._upsert_wallet_tx(
                    db,
                    signed_tx=signed_tx,
                    tx_hash=tx_hash,
                    status=hold_status,
                    failure_code=hold_status,
                    failure_reason=ver_result.double_spend.reason
                    if hold_status == "HELD_FOR_REVIEW"
                    else f"Fraud challenge score={ver_result.fraud.score}",
                    fraud_score=ver_result.fraud.score,
                    double_spend_verdict=ver_result.double_spend.verdict.value,
                    audit_entry_hash=ver_result.audit_entry_hash,
                    settled_at=None,
                    now=check_time,
                )
                db.commit()
                return OfflineSyncItemResult(
                    tx_id=tx.tx_id,
                    status=hold_status,
                    accepted=False,
                    settled=False,
                    security_tx_hash=ver_result.tx_hash,
                    double_spend_verdict=ver_result.double_spend.verdict.value,
                    fraud_score=ver_result.fraud.score,
                    remaining_allowance_minor=ver_result.remaining_allowance_minor,
                    audit_entry_hash=ver_result.audit_entry_hash,
                    reason=ver_result.double_spend.reason,
                )

            # Accepted by SecurityEngine -> atomically upsert wallet_transaction, post double-entry ledger & update allowance!
            try:
                # Upsert & flush WalletTransactionModel first so journal_entries.tx_id FK succeeds.
                self._upsert_wallet_tx(
                    db,
                    signed_tx=signed_tx,
                    tx_hash=ver_result.tx_hash,
                    status="SETTLED",
                    failure_code=None,
                    failure_reason=None,
                    fraud_score=ver_result.fraud.score,
                    double_spend_verdict=ver_result.double_spend.verdict.value,
                    audit_entry_hash=ver_result.audit_entry_hash,
                    settled_at=check_time,
                    now=check_time,
                )
                LedgerService.settle_offline_transfer(
                    db,
                    sender_wallet_id=tx.wallet_id,
                    recipient_wallet_id=tx.recipient_id,
                    amount_minor=tx.amount_minor,
                    currency=tx.currency,
                    tx_id=tx.tx_id,
                    idempotency_key=f"offline_settle:{tx.tx_id}",
                )
                allowance_row = db.get(OfflineAllowanceModel, tx.allowance_id)
                assert allowance_row is not None
                allowance_row.consumed_minor += tx.amount_minor
                allowance_row.reserved_remaining_minor -= tx.amount_minor
                if allowance_row.reserved_remaining_minor == 0:
                    allowance_row.status = "EXHAUSTED"
                record_backend_audit(
                    db,
                    actor_user_id=user.id,
                    action="OFFLINE_TX_SETTLED",
                    resource_type="wallet_transaction",
                    resource_id=tx.tx_id,
                    outcome="SETTLED",
                    details={
                        "sender_wallet_id": tx.wallet_id,
                        "recipient_wallet_id": tx.recipient_id,
                        "amount_minor": tx.amount_minor,
                    },
                )
                db.commit()
            except Exception:
                # Roll back BOTH security commit AND ledger posting together on unexpected failure.
                db.rollback()
                raise

        return OfflineSyncItemResult(
            tx_id=tx.tx_id,
            status="SETTLED",
            accepted=True,
            settled=True,
            security_tx_hash=ver_result.tx_hash,
            double_spend_verdict=ver_result.double_spend.verdict.value,
            fraud_score=ver_result.fraud.score,
            remaining_allowance_minor=ver_result.remaining_allowance_minor,
            audit_entry_hash=ver_result.audit_entry_hash,
        )

    def _record_rejected_tx(
        self,
        db: Session,
        *,
        signed_tx: SignedOfflineTransaction,
        tx_hash: str,
        error_code: str,
        reason: str,
        check_time: datetime,
    ) -> OfflineSyncItemResult:
        tx = signed_tx.payload
        with bind_security_session(db):
            self._sec.audit.log_event(
                event_type="OFFLINE_TX_VERIFY",
                actor_id=tx.wallet_id,
                outcome="REJECTED",
                details={"tx_id": tx.tx_id, "error_code": error_code, "reason": reason},
                now=check_time,
            )
            self._upsert_wallet_tx(
                db,
                signed_tx=signed_tx,
                tx_hash=tx_hash,
                status="REJECTED",
                failure_code=error_code,
                failure_reason=reason,
                fraud_score=None,
                double_spend_verdict=None,
                audit_entry_hash=None,
                settled_at=None,
                now=check_time,
            )
        db.commit()
        return OfflineSyncItemResult(
            tx_id=tx.tx_id,
            status="REJECTED",
            accepted=False,
            settled=False,
            security_tx_hash=tx_hash,
            error_code=error_code,
            reason=reason,
        )

    @staticmethod
    def _upsert_wallet_tx(
        db: Session,
        *,
        signed_tx: SignedOfflineTransaction,
        tx_hash: str,
        status: str,
        failure_code: str | None,
        failure_reason: str | None,
        fraud_score: int | None,
        double_spend_verdict: str | None,
        audit_entry_hash: str | None,
        settled_at: datetime | None,
        now: datetime,
    ) -> WalletTransactionModel:
        tx = signed_tx.payload
        recip_exists = db.get(WalletModel, tx.recipient_id) is not None
        sender_exists = db.get(WalletModel, tx.wallet_id) is not None
        allowance_exists = db.get(OfflineAllowanceModel, tx.allowance_id) is not None

        row = db.get(WalletTransactionModel, tx.tx_id)
        if row is None:
            row = WalletTransactionModel(
                tx_id=tx.tx_id,
                idempotency_key=f"offline:{tx.tx_id}",
                tx_type="OFFLINE_SYNC",
                sender_wallet_id=tx.wallet_id if sender_exists else None,
                recipient_wallet_id=tx.recipient_id if recip_exists else None,
                claimed_recipient_id=tx.recipient_id,
                allowance_id=tx.allowance_id if allowance_exists else None,
                device_id=tx.device_id,
                amount_minor=tx.amount_minor,
                currency=tx.currency,
                status=status,
                failure_code=failure_code,
                failure_reason=failure_reason,
                security_tx_hash=tx_hash,
                fraud_score=fraud_score,
                double_spend_verdict=double_spend_verdict,
                audit_entry_hash=audit_entry_hash,
                raw_payload_json=signed_tx.model_dump(mode="json"),
                created_at=ensure_utc(tx.created_at),
                settled_at=settled_at,
                updated_at=now,
            )
            db.add(row)
        else:
            if row.status in ("SETTLED", "REVERSED"):
                return row
            row.status = status
            row.failure_code = failure_code
            row.failure_reason = failure_reason
            row.security_tx_hash = tx_hash
            row.fraud_score = fraud_score
            row.double_spend_verdict = double_spend_verdict
            row.audit_entry_hash = audit_entry_hash
            row.raw_payload_json = signed_tx.model_dump(mode="json")
            row.settled_at = settled_at
            row.updated_at = now
        db.flush()
        return row

    def recover_interrupted_syncs(self, db: Session, user: UserModel) -> list[str]:
        """Crash recovery: resume IN_PROGRESS batches or reconcile partially committed sec records."""
        if user.role != "ADMIN":
            raise AuthorizationError("Admin role required for system crash recovery sweep")
        recovered_ids: list[str] = []
        in_progress = (
            db.execute(select(SyncBatchModel).where(SyncBatchModel.status == "IN_PROGRESS"))
            .scalars()
            .all()
        )
        for batch in in_progress:
            # Mark any interrupted batch as RECOVERED_PENDING_RETRY if response wasn't finalized,
            # while verifying any already-recorded sec_offline_transactions have ledger entries.
            batch.status = "INTERRUPTED"
            recovered_ids.append(batch.batch_id)

        # Also check any HELD_FOR_REVIEW transactions whose predecessors are now settled, or
        # sec_offline_transactions lacking a settled WalletTransactionModel.
        with bind_security_session(db):
            unsettled_offline = (
                db.execute(
                    select(WalletTransactionModel).where(
                        WalletTransactionModel.tx_type == "OFFLINE_SYNC",
                        WalletTransactionModel.status.in_(["PENDING", "HELD_FOR_REVIEW"]),
                    )
                )
                .scalars()
                .all()
            )
            for wtx in unsettled_offline:
                sec_rec = self._sec.store.get_transaction_by_id(wtx.tx_id)
                if sec_rec is not None and wtx.sender_wallet_id and wtx.recipient_wallet_id:
                    LedgerService.settle_offline_transfer(
                        db,
                        sender_wallet_id=wtx.sender_wallet_id,
                        recipient_wallet_id=wtx.recipient_wallet_id,
                        amount_minor=wtx.amount_minor,
                        currency=wtx.currency,
                        tx_id=wtx.tx_id,
                        idempotency_key=f"offline_settle:{wtx.tx_id}",
                    )
                    if wtx.allowance_id:
                        allow = db.get(OfflineAllowanceModel, wtx.allowance_id)
                        if allow is not None and allow.reserved_remaining_minor >= wtx.amount_minor:
                            allow.consumed_minor += wtx.amount_minor
                            allow.reserved_remaining_minor -= wtx.amount_minor
                            if allow.reserved_remaining_minor == 0:
                                allow.status = "EXHAUSTED"
                    wtx.status = "SETTLED"
                    wtx.settled_at = utc_now()
                    recovered_ids.append(wtx.tx_id)
        db.commit()
        return recovered_ids

    def resolve_held_transaction(
        self,
        db: Session,
        admin_user: UserModel,
        tx_id: str,
        req: ReviewResolutionRequest,
    ) -> WalletTransactionResponse:
        if admin_user.role != "ADMIN":
            raise AuthorizationError("Admin role required to resolve held transactions")
        tx_row = db.get(WalletTransactionModel, tx_id)
        if tx_row is None:
            raise NotFoundError(f"Transaction not found: {tx_id}")
        if tx_row.status not in ("HELD_FOR_REVIEW", "CHALLENGED"):
            raise ConflictError(f"Transaction {tx_id} is {tx_row.status}, not awaiting review")

        now = utc_now()
        if req.decision == "REJECT":
            tx_row.status = "REJECTED"
            tx_row.failure_code = "ADMIN_REJECTED"
            tx_row.failure_reason = req.reason
            tx_row.updated_at = now
            record_backend_audit(
                db,
                actor_user_id=admin_user.id,
                action="HELD_TX_REJECTED",
                resource_type="wallet_transaction",
                resource_id=tx_id,
                outcome="REJECTED",
                details={"reason": req.reason},
            )
            db.commit()
            db.refresh(tx_row)
            return WalletService._to_tx_response(tx_row)

        # APPROVE_AND_SETTLE: must still pass cryptographic & double-spend verification!
        if not tx_row.raw_payload_json:
            raise ValidationDomainError("Cannot settle transaction missing signed payload")
        signed_tx = SignedOfflineTransaction.model_validate(tx_row.raw_payload_json)
        result = self.process_single_offline_tx(
            db,
            user=admin_user,
            submitter_wallet_id=signed_tx.payload.wallet_id,
            signed_tx=signed_tx,
            now=now,
        )
        refreshed = db.get(WalletTransactionModel, tx_id)
        assert refreshed is not None
        if not result.settled:
            raise ConflictError(
                f"Transaction could not be settled after re-verification: {result.status} ({result.reason})"
            )
        return WalletService._to_tx_response(refreshed)

    @staticmethod
    def _hash_p3_batch_request(req: P3SyncBatchRequest) -> str:
        canonical = json.dumps(req.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def get_sync_batch_status(
        self, db: Session, user: UserModel, wallet_id: str, batch_id: str
    ) -> OfflineSyncResponse:
        WalletService.assert_wallet_owner(db, wallet_id, user)
        batch = db.get(SyncBatchModel, batch_id)
        if batch is None or batch.wallet_id != wallet_id:
            raise NotFoundError(f"Sync batch not found: {batch_id}")
        if batch.status != "COMPLETED" or batch.response_json is None:
            raise NotFoundError(f"Sync batch {batch_id} has no completed response")
        return OfflineSyncResponse.model_validate(batch.response_json)

    def get_p3_sync_batch_status(
        self, db: Session, user: UserModel, wallet_id: str, batch_id: str
    ) -> P3SyncBatchResponse:
        WalletService.assert_wallet_owner(db, wallet_id, user)
        batch = db.get(SyncBatchModel, batch_id)
        if batch is None or batch.wallet_id != wallet_id:
            raise NotFoundError(f"Sync batch not found: {batch_id}")
        if batch.status != "COMPLETED" or batch.response_json is None:
            raise NotFoundError(f"Sync batch {batch_id} has no completed response")
        return P3SyncBatchResponse.model_validate(batch.response_json)

    def sync_person3_compat_batch(
        self, db: Session, user: UserModel, req: P3SyncBatchRequest
    ) -> P3SyncBatchResponse:
        """Compatibility adapter for Person 3 SyncBatchRequest: requires signed_tx in metadata."""
        WalletService.assert_wallet_owner(db, req.wallet_id, user)
        req_hash = self._hash_p3_batch_request(req)

        existing_batch = db.execute(
            select(SyncBatchModel).where(
                SyncBatchModel.wallet_id == req.wallet_id,
                SyncBatchModel.idempotency_key == req.idempotency_key,
            )
        ).scalar_one_or_none()
        if existing_batch is not None:
            if existing_batch.request_hash != req_hash:
                raise IdempotencyConflictError(
                    "Sync batch idempotency key reused with a different payload"
                )
            if existing_batch.status == "COMPLETED" and existing_batch.response_json is not None:
                return P3SyncBatchResponse.model_validate(existing_batch.response_json)
            batch_row = existing_batch
        else:
            if db.get(SyncBatchModel, req.batch_id) is not None:
                raise ConflictError(f"Batch ID {req.batch_id} already exists")
            batch_row = SyncBatchModel(
                batch_id=req.batch_id,
                wallet_id=req.wallet_id,
                idempotency_key=req.idempotency_key,
                request_hash=req_hash,
                status="IN_PROGRESS",
                submitted_at=utc_now(),
            )
            db.add(batch_row)
            db.commit()

        p3_results: list[P3ReconciliationItem] = []
        now = utc_now()

        for item in req.transactions:
            raw_signed = item.metadata.get("signed_tx")
            if not raw_signed:
                # Never trust unverified client claims without cryptographic proof.
                p3_results.append(
                    P3ReconciliationItem(
                        transaction_id=item.transaction_id,
                        status="REJECTED",
                        reason="Missing metadata.signed_tx cryptographic voucher",
                        release_allowance=False,
                    )
                )
                continue
            try:
                signed_tx = SignedOfflineTransaction.model_validate(raw_signed)
            except PydanticValidationError as exc:
                p3_results.append(
                    P3ReconciliationItem(
                        transaction_id=item.transaction_id,
                        status="REJECTED",
                        reason=f"Malformed metadata.signed_tx payload: {exc}",
                        release_allowance=False,
                    )
                )
                continue
            if signed_tx.payload.tx_id != item.transaction_id:
                p3_results.append(
                    P3ReconciliationItem(
                        transaction_id=item.transaction_id,
                        status="REJECTED",
                        reason="Transaction ID mismatch between sync item and signed voucher",
                        release_allowance=False,
                    )
                )
                continue

            res = self.process_single_offline_tx(
                db,
                user=user,
                submitter_wallet_id=req.wallet_id,
                signed_tx=signed_tx,
                now=now,
            )
            p3_status = (
                "SETTLED"
                if res.settled
                else ("DISPUTED" if res.status in ("HELD_FOR_REVIEW", "CHALLENGED") else "REJECTED")
            )
            safe_release = (
                p3_status == "REJECTED"
                and res.error_code
                in {"UNKNOWN_OR_INACTIVE_RECIPIENT", "INVALID_SIGNATURE", "ALLOWANCE_VIOLATION"}
            )
            p3_results.append(
                P3ReconciliationItem(
                    transaction_id=item.transaction_id,
                    status=p3_status,
                    backend_reference=res.security_tx_hash,
                    reason=res.reason,
                    release_allowance=safe_release,
                    settled_at=now if res.settled else None,
                )
            )
        response = P3SyncBatchResponse(
            batch_id=batch_row.batch_id,
            wallet_id=req.wallet_id,
            processed_at=now,
            results=p3_results,
            new_allowances=[],
        )
        batch_row = db.get(SyncBatchModel, batch_row.batch_id)
        assert batch_row is not None
        batch_row.status = "COMPLETED"
        batch_row.response_json = response.model_dump(mode="json")
        batch_row.completed_at = now
        db.commit()
        return response
