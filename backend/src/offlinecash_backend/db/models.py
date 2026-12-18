"""SQLAlchemy 2.x ORM models for Offline Cash financial ledger, banking, and security state."""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from offlinecash_backend.db.base import Base, utc_now


class UserModel(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    phone: Mapped[str | None] = mapped_column(String(32), unique=True, nullable=True)
    full_name: Mapped[str] = mapped_column(String(128), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="USER")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ACTIVE")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    wallets: Mapped[list["WalletModel"]] = relationship(back_populates="user")


class RefreshTokenModel(Base):
    __tablename__ = "refresh_tokens"

    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    replaced_by_jti: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class WalletModel(Base):
    __tablename__ = "wallets"
    __table_args__ = (
        CheckConstraint("available_minor >= 0", name="ck_wallets_available_nonneg"),
        CheckConstraint("reserved_minor >= 0", name="ck_wallets_reserved_nonneg"),
    )

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    currency: Mapped[str] = mapped_column(String(6), nullable=False, default="INR")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ACTIVE")
    available_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    reserved_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    next_allowance_epoch: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )

    user: Mapped["UserModel"] = relationship(back_populates="wallets")

    @property
    def ledger_balance_minor(self) -> int:
        return self.available_minor + self.reserved_minor


class OfflineAllowanceModel(Base):
    __tablename__ = "offline_allowances"
    __table_args__ = (
        UniqueConstraint("wallet_id", "allowance_epoch", name="uq_allowances_wallet_epoch"),
        CheckConstraint("max_total_minor > 0", name="ck_allowances_max_total_pos"),
        CheckConstraint("max_tx_minor > 0", name="ck_allowances_max_tx_pos"),
        CheckConstraint("max_tx_minor <= max_total_minor", name="ck_allowances_tx_le_total"),
        CheckConstraint("consumed_minor >= 0", name="ck_allowances_consumed_nonneg"),
        CheckConstraint("reserved_remaining_minor >= 0", name="ck_allowances_reserved_nonneg"),
        CheckConstraint(
            "consumed_minor + reserved_remaining_minor <= max_total_minor",
            name="ck_allowances_sum_le_max",
        ),
    )

    allowance_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    wallet_id: Mapped[str] = mapped_column(
        ForeignKey("wallets.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    device_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    allowance_epoch: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(6), nullable=False, default="INR")
    max_total_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    max_tx_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    consumed_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    reserved_remaining_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    issuer_kid: Mapped[str] = mapped_column(String(64), nullable=False)
    signed_allowance_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ACTIVE")
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WalletTransactionModel(Base):
    __tablename__ = "wallet_transactions"
    __table_args__ = (
        CheckConstraint("amount_minor > 0", name="ck_wallet_tx_amount_pos"),
        Index("ix_wallet_tx_sender_created", "sender_wallet_id", "created_at"),
        Index("ix_wallet_tx_recipient_created", "recipient_wallet_id", "created_at"),
        Index("ix_wallet_tx_status", "status"),
    )

    tx_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True)
    tx_type: Mapped[str] = mapped_column(String(32), nullable=False)
    sender_wallet_id: Mapped[str | None] = mapped_column(
        ForeignKey("wallets.id", ondelete="RESTRICT"), nullable=True
    )
    recipient_wallet_id: Mapped[str | None] = mapped_column(
        ForeignKey("wallets.id", ondelete="RESTRICT"), nullable=True
    )
    claimed_recipient_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    allowance_id: Mapped[str | None] = mapped_column(
        ForeignKey("offline_allowances.allowance_id", ondelete="RESTRICT"), nullable=True
    )
    device_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(6), nullable=False, default="INR")
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    failure_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    security_tx_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    fraud_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    double_spend_verdict: Mapped[str | None] = mapped_column(String(32), nullable=True)
    audit_entry_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    raw_payload_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


class SyncBatchModel(Base):
    __tablename__ = "sync_batches"
    __table_args__ = (
        UniqueConstraint("wallet_id", "idempotency_key", name="uq_sync_batch_wallet_idemp"),
    )

    batch_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    wallet_id: Mapped[str] = mapped_column(
        ForeignKey("wallets.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    response_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LedgerAccountModel(Base):
    __tablename__ = "ledger_accounts"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    account_code: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    account_type: Mapped[str] = mapped_column(String(32), nullable=False)
    wallet_id: Mapped[str | None] = mapped_column(
        ForeignKey("wallets.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    currency: Mapped[str] = mapped_column(String(6), nullable=False, default="INR")
    normal_balance: Mapped[str] = mapped_column(String(8), nullable=False)  # DEBIT or CREDIT
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class JournalEntryModel(Base):
    __tablename__ = "journal_entries"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    tx_id: Mapped[str | None] = mapped_column(
        ForeignKey("wallet_transactions.tx_id", ondelete="RESTRICT"), nullable=True, index=True
    )
    entry_type: Mapped[str] = mapped_column(String(32), nullable=False)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    reverses_entry_id: Mapped[str | None] = mapped_column(
        ForeignKey("journal_entries.id", ondelete="RESTRICT"), nullable=True
    )
    posted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)

    lines: Mapped[list["LedgerLineModel"]] = relationship(back_populates="journal_entry")


class LedgerLineModel(Base):
    __tablename__ = "ledger_lines"
    __table_args__ = (
        CheckConstraint("amount_minor > 0", name="ck_ledger_line_amount_pos"),
        CheckConstraint("direction IN ('DEBIT', 'CREDIT')", name="ck_ledger_line_dir"),
        Index("ix_ledger_lines_account", "account_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    journal_entry_id: Mapped[str] = mapped_column(
        ForeignKey("journal_entries.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    account_id: Mapped[str] = mapped_column(
        ForeignKey("ledger_accounts.id", ondelete="RESTRICT"), nullable=False
    )
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(6), nullable=False, default="INR")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)

    journal_entry: Mapped["JournalEntryModel"] = relationship(back_populates="lines")


class LinkedBankAccountModel(Base):
    __tablename__ = "linked_bank_accounts"
    __table_args__ = (
        UniqueConstraint("provider_code", "external_account_ref", name="uq_bank_provider_ref"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    wallet_id: Mapped[str] = mapped_column(
        ForeignKey("wallets.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    external_account_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    masked_account: Mapped[str] = mapped_column(String(32), nullable=False)
    bank_name: Mapped[str] = mapped_column(String(128), nullable=False)
    routing_code: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="VERIFIED")
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class BankTransactionModel(Base):
    __tablename__ = "bank_transactions"
    __table_args__ = (
        UniqueConstraint("provider_code", "external_bank_tx_id", name="uq_bank_tx_external"),
        CheckConstraint("amount_minor > 0", name="ck_bank_tx_amount_pos"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    linked_bank_account_id: Mapped[str] = mapped_column(
        ForeignKey("linked_bank_accounts.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    wallet_id: Mapped[str] = mapped_column(
        ForeignKey("wallets.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    wallet_tx_id: Mapped[str | None] = mapped_column(
        ForeignKey("wallet_transactions.tx_id", ondelete="RESTRICT"), nullable=True, index=True
    )
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    external_bank_tx_id: Mapped[str] = mapped_column(String(128), nullable=False)
    direction: Mapped[str] = mapped_column(String(32), nullable=False)  # DEPOSIT or WITHDRAWAL
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(6), nullable=False, default="INR")
    bank_status: Mapped[str] = mapped_column(String(32), nullable=False)
    reconciliation_status: Mapped[str] = mapped_column(String(32), nullable=False, default="UNMATCHED")
    raw_metadata: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class ReconciliationRunModel(Base):
    __tablename__ = "reconciliation_runs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    provider_code: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    matched_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    mismatch_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    orphan_bank_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    orphan_wallet_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ReconciliationItemModel(Base):
    __tablename__ = "reconciliation_items"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("reconciliation_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    bank_tx_id: Mapped[str | None] = mapped_column(
        ForeignKey("bank_transactions.id", ondelete="RESTRICT"), nullable=True
    )
    wallet_tx_id: Mapped[str | None] = mapped_column(
        ForeignKey("wallet_transactions.tx_id", ondelete="RESTRICT"), nullable=True
    )
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    discrepancy_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


class BackendAuditLogModel(Base):
    __tablename__ = "backend_audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(128), nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    details_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)


# --- Person 4 SecurityStore & EncryptedKeyStore Persistence Tables ---


class SecurityKeyBlobModel(Base):
    __tablename__ = "security_key_blobs"

    kid: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    public_key_b64: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revocation_reason: Mapped[str | None] = mapped_column(String(256), nullable=True)
    replaced_by_kid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    salt_hex: Mapped[str | None] = mapped_column(String(64), nullable=True)
    nonce_hex: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ciphertext_hex: Mapped[str | None] = mapped_column(Text, nullable=True)


class SecDeviceModel(Base):
    __tablename__ = "sec_devices"

    device_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    wallet_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    public_key_b64: Mapped[str] = mapped_column(String(128), nullable=False)
    kid: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    fingerprint_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    registered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attestation_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    quarantine_reason: Mapped[str | None] = mapped_column(String(256), nullable=True)
    is_rooted_or_tampered: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class SecAttestationChallengeModel(Base):
    __tablename__ = "sec_attestation_challenges"

    challenge_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    device_id: Mapped[str] = mapped_column(String(128), nullable=False)
    nonce_b64: Mapped[str] = mapped_column(String(128), nullable=False)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SecSeenNonceModel(Base):
    __tablename__ = "sec_seen_nonces"

    wallet_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    nonce: Mapped[str] = mapped_column(String(128), primary_key=True)
    tx_id: Mapped[str] = mapped_column(String(128), nullable=False)
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SecSpendSequenceModel(Base):
    __tablename__ = "sec_spend_sequences"

    wallet_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    allowance_epoch: Mapped[int] = mapped_column(Integer, primary_key=True)
    last_seq: Mapped[int] = mapped_column(Integer, nullable=False)


class SecOfflineTransactionModel(Base):
    __tablename__ = "sec_offline_transactions"
    __table_args__ = (
        UniqueConstraint("wallet_id", "allowance_epoch", "spend_seq", name="uq_sec_tx_wallet_epoch_seq"),
        Index("ix_sec_tx_wallet_epoch", "wallet_id", "allowance_epoch", "spend_seq"),
    )

    tx_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    wallet_id: Mapped[str] = mapped_column(String(128), nullable=False)
    device_id: Mapped[str] = mapped_column(String(128), nullable=False)
    recipient_id: Mapped[str] = mapped_column(String(128), nullable=False)
    allowance_id: Mapped[str] = mapped_column(String(128), nullable=False)
    allowance_epoch: Mapped[int] = mapped_column(Integer, nullable=False)
    spend_seq: Mapped[int] = mapped_column(Integer, nullable=False)
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    nonce: Mapped[str] = mapped_column(String(128), nullable=False)
    prev_tx_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    tx_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SecSecurityFailureModel(Base):
    __tablename__ = "sec_security_failures"
    __table_args__ = (Index("ix_sec_failures_actor_time", "actor_id", "occurred_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    reason: Mapped[str] = mapped_column(String(128), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SecAuditLogModel(Base):
    __tablename__ = "sec_audit_log"

    seq: Mapped[int] = mapped_column(Integer, primary_key=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    details_json: Mapped[str] = mapped_column(Text, nullable=False)
    prev_entry_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    entry_hash: Mapped[str] = mapped_column(String(64), nullable=False)
