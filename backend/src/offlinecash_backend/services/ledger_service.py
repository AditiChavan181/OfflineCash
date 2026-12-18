"""Double-entry immutable financial ledger with deterministic row locking and reversals."""

from dataclasses import dataclass
from typing import Iterable
import uuid

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from offlinecash_backend.db.base import utc_now
from offlinecash_backend.db.models import (
    JournalEntryModel,
    LedgerAccountModel,
    LedgerLineModel,
    WalletModel,
)
from offlinecash_backend.exceptions import (
    InsufficientFundsError,
    LedgerInvariantError,
    NotFoundError,
    ValidationDomainError,
)


@dataclass(frozen=True, slots=True)
class LedgerPostingSpec:
    account_id: str
    direction: str  # "DEBIT" or "CREDIT"
    amount_minor: int
    currency: str


class LedgerService:
    """Enforces double-entry accounting invariants and concurrency-safe wallet balance updates."""

    @staticmethod
    def _validate_minor_amount(amount_minor: int) -> int:
        if isinstance(amount_minor, bool) or not isinstance(amount_minor, int) or amount_minor <= 0:
            raise ValidationDomainError("Monetary amount must be a strictly positive integer in minor units")
        return amount_minor

    @staticmethod
    def lock_wallets(db: Session, wallet_ids: Iterable[str]) -> dict[str, WalletModel]:
        """Acquire deterministic row-level locks ordered by wallet_id to prevent deadlocks."""
        unique_ids = sorted(set(wallet_ids))
        if not unique_ids:
            return {}

        stmt = select(WalletModel).where(WalletModel.id.in_(unique_ids)).order_by(WalletModel.id.asc())
        bind = db.get_bind()
        if bind is not None and bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update()

        rows = db.execute(stmt).scalars().all()
        found = {w.id: w for w in rows}
        missing = [wid for wid in unique_ids if wid not in found]
        if missing:
            raise NotFoundError(f"Wallet not found: {missing[0]}")
        return found

    @staticmethod
    def get_or_create_wallet_accounts(
        db: Session, wallet_id: str, currency: str
    ) -> tuple[LedgerAccountModel, LedgerAccountModel]:
        """Ensure WALLET_AVAILABLE and WALLET_RESERVED accounts exist for a wallet."""
        avail_code = f"WALLET_AVAILABLE:{wallet_id}"
        res_code = f"WALLET_RESERVED:{wallet_id}"
        accounts: list[LedgerAccountModel] = []
        for code, acct_type in ((avail_code, "WALLET_AVAILABLE"), (res_code, "WALLET_RESERVED")):
            acct = db.execute(
                select(LedgerAccountModel).where(LedgerAccountModel.account_code == code)
            ).scalar_one_or_none()
            if acct is None:
                acct = LedgerAccountModel(
                    id=code,
                    account_code=code,
                    account_type=acct_type,
                    wallet_id=wallet_id,
                    currency=currency,
                    normal_balance="CREDIT",
                    created_at=utc_now(),
                )
                db.add(acct)
                db.flush()
            accounts.append(acct)
        return accounts[0], accounts[1]

    @staticmethod
    def get_or_create_system_account(
        db: Session, *, account_type: str, currency: str
    ) -> LedgerAccountModel:
        code = f"{account_type}:{currency}"
        acct = db.execute(
            select(LedgerAccountModel).where(LedgerAccountModel.account_code == code)
        ).scalar_one_or_none()
        if acct is None:
            acct = LedgerAccountModel(
                id=code,
                account_code=code,
                account_type=account_type,
                wallet_id=None,
                currency=currency,
                normal_balance="DEBIT",
                created_at=utc_now(),
            )
            db.add(acct)
            db.flush()
        return acct

    @classmethod
    def post_journal_entry(
        cls,
        db: Session,
        *,
        idempotency_key: str,
        tx_id: str | None,
        entry_type: str,
        description: str,
        lines: list[LedgerPostingSpec],
        reverses_entry_id: str | None = None,
    ) -> JournalEntryModel:
        """Post an immutable balanced double-entry journal entry idempotently."""
        existing = db.execute(
            select(JournalEntryModel).where(JournalEntryModel.idempotency_key == idempotency_key)
        ).scalar_one_or_none()
        if existing is not None:
            return existing

        if len(lines) < 2:
            raise LedgerInvariantError("Double-entry journal requires at least 2 lines")

        currencies = {line.currency for line in lines}
        if len(currencies) != 1:
            raise LedgerInvariantError("Journal entry lines must share a single currency")

        debit_sum = 0
        credit_sum = 0
        for line in lines:
            cls._validate_minor_amount(line.amount_minor)
            if line.direction == "DEBIT":
                debit_sum += line.amount_minor
            elif line.direction == "CREDIT":
                credit_sum += line.amount_minor
            else:
                raise LedgerInvariantError(f"Invalid ledger direction: {line.direction}")

        if debit_sum != credit_sum:
            raise LedgerInvariantError(
                f"Unbalanced journal entry: debits={debit_sum} != credits={credit_sum}"
            )

        now = utc_now()
        entry = JournalEntryModel(
            id=str(uuid.uuid4()),
            idempotency_key=idempotency_key,
            tx_id=tx_id,
            entry_type=entry_type,
            description=description,
            reverses_entry_id=reverses_entry_id,
            posted_at=now,
        )
        db.add(entry)
        db.flush()

        for line in lines:
            db.add(
                LedgerLineModel(
                    journal_entry_id=entry.id,
                    account_id=line.account_id,
                    direction=line.direction,
                    amount_minor=line.amount_minor,
                    currency=line.currency,
                    created_at=now,
                )
            )
        db.flush()
        return entry

    @classmethod
    def deposit_from_bank(
        cls,
        db: Session,
        *,
        wallet_id: str,
        amount_minor: int,
        currency: str,
        tx_id: str,
        idempotency_key: str,
    ) -> JournalEntryModel:
        amount = cls._validate_minor_amount(amount_minor)
        wallets = cls.lock_wallets(db, [wallet_id])
        wallet = wallets[wallet_id]
        if wallet.currency != currency:
            raise ValidationDomainError(f"Currency mismatch: wallet is {wallet.currency}, got {currency}")
        if wallet.status != "ACTIVE":
            raise ValidationDomainError(f"Wallet {wallet_id} is {wallet.status}")

        existing = db.execute(
            select(JournalEntryModel).where(JournalEntryModel.idempotency_key == idempotency_key)
        ).scalar_one_or_none()
        if existing is not None:
            return existing

        avail_acct, _ = cls.get_or_create_wallet_accounts(db, wallet_id, currency)
        bank_acct = cls.get_or_create_system_account(db, account_type="BANK_SETTLEMENT", currency=currency)

        wallet.available_minor += amount
        wallet.updated_at = utc_now()
        return cls.post_journal_entry(
            db,
            idempotency_key=idempotency_key,
            tx_id=tx_id,
            entry_type="BANK_DEPOSIT",
            description=f"Bank deposit to wallet {wallet_id}",
            lines=[
                LedgerPostingSpec(bank_acct.id, "DEBIT", amount, currency),
                LedgerPostingSpec(avail_acct.id, "CREDIT", amount, currency),
            ],
        )

    @classmethod
    def withdraw_to_bank(
        cls,
        db: Session,
        *,
        wallet_id: str,
        amount_minor: int,
        currency: str,
        tx_id: str,
        idempotency_key: str,
    ) -> JournalEntryModel:
        amount = cls._validate_minor_amount(amount_minor)
        wallets = cls.lock_wallets(db, [wallet_id])
        wallet = wallets[wallet_id]
        if wallet.currency != currency:
            raise ValidationDomainError(f"Currency mismatch: wallet is {wallet.currency}, got {currency}")
        if wallet.status != "ACTIVE":
            raise ValidationDomainError(f"Wallet {wallet_id} is {wallet.status}")

        existing = db.execute(
            select(JournalEntryModel).where(JournalEntryModel.idempotency_key == idempotency_key)
        ).scalar_one_or_none()
        if existing is not None:
            return existing

        if wallet.available_minor < amount:
            raise InsufficientFundsError("Insufficient available balance for bank withdrawal")

        avail_acct, _ = cls.get_or_create_wallet_accounts(db, wallet_id, currency)
        bank_acct = cls.get_or_create_system_account(db, account_type="BANK_SETTLEMENT", currency=currency)

        wallet.available_minor -= amount
        wallet.updated_at = utc_now()
        return cls.post_journal_entry(
            db,
            idempotency_key=idempotency_key,
            tx_id=tx_id,
            entry_type="BANK_WITHDRAWAL",
            description=f"Bank withdrawal from wallet {wallet_id}",
            lines=[
                LedgerPostingSpec(avail_acct.id, "DEBIT", amount, currency),
                LedgerPostingSpec(bank_acct.id, "CREDIT", amount, currency),
            ],
        )

    @classmethod
    def reserve_for_offline_allowance(
        cls,
        db: Session,
        *,
        wallet_id: str,
        amount_minor: int,
        currency: str,
        allowance_id: str,
        idempotency_key: str,
    ) -> JournalEntryModel:
        amount = cls._validate_minor_amount(amount_minor)
        wallets = cls.lock_wallets(db, [wallet_id])
        wallet = wallets[wallet_id]
        if wallet.currency != currency:
            raise ValidationDomainError(f"Currency mismatch: wallet is {wallet.currency}, got {currency}")
        if wallet.status != "ACTIVE":
            raise ValidationDomainError(f"Wallet {wallet_id} is {wallet.status}")

        existing = db.execute(
            select(JournalEntryModel).where(JournalEntryModel.idempotency_key == idempotency_key)
        ).scalar_one_or_none()
        if existing is not None:
            return existing

        if wallet.available_minor < amount:
            raise InsufficientFundsError("Insufficient available balance to reserve offline allowance")

        avail_acct, res_acct = cls.get_or_create_wallet_accounts(db, wallet_id, currency)
        wallet.available_minor -= amount
        wallet.reserved_minor += amount
        wallet.updated_at = utc_now()

        return cls.post_journal_entry(
            db,
            idempotency_key=idempotency_key,
            tx_id=None,
            entry_type="RESERVE",
            description=f"Reserve funds for offline allowance {allowance_id}",
            lines=[
                LedgerPostingSpec(avail_acct.id, "DEBIT", amount, currency),
                LedgerPostingSpec(res_acct.id, "CREDIT", amount, currency),
            ],
        )

    @classmethod
    def release_offline_allowance(
        cls,
        db: Session,
        *,
        wallet_id: str,
        amount_minor: int,
        currency: str,
        allowance_id: str,
        idempotency_key: str,
    ) -> JournalEntryModel:
        amount = cls._validate_minor_amount(amount_minor)
        wallets = cls.lock_wallets(db, [wallet_id])
        wallet = wallets[wallet_id]

        existing = db.execute(
            select(JournalEntryModel).where(JournalEntryModel.idempotency_key == idempotency_key)
        ).scalar_one_or_none()
        if existing is not None:
            return existing

        if wallet.reserved_minor < amount:
            raise LedgerInvariantError(
                f"Cannot release {amount} from wallet {wallet_id} with reserved_minor={wallet.reserved_minor}"
            )

        avail_acct, res_acct = cls.get_or_create_wallet_accounts(db, wallet_id, currency)
        wallet.reserved_minor -= amount
        wallet.available_minor += amount
        wallet.updated_at = utc_now()

        return cls.post_journal_entry(
            db,
            idempotency_key=idempotency_key,
            tx_id=None,
            entry_type="RELEASE",
            description=f"Release unused offline allowance {allowance_id}",
            lines=[
                LedgerPostingSpec(res_acct.id, "DEBIT", amount, currency),
                LedgerPostingSpec(avail_acct.id, "CREDIT", amount, currency),
            ],
        )

    @classmethod
    def settle_online_transfer(
        cls,
        db: Session,
        *,
        sender_wallet_id: str,
        recipient_wallet_id: str,
        amount_minor: int,
        currency: str,
        tx_id: str,
        idempotency_key: str,
    ) -> JournalEntryModel:
        if sender_wallet_id == recipient_wallet_id:
            raise ValidationDomainError("Sender and recipient wallets must be distinct")
        amount = cls._validate_minor_amount(amount_minor)
        wallets = cls.lock_wallets(db, [sender_wallet_id, recipient_wallet_id])
        sender = wallets[sender_wallet_id]
        recipient = wallets[recipient_wallet_id]

        if sender.currency != currency or recipient.currency != currency:
            raise ValidationDomainError("Wallet currency mismatch for P2P transfer")
        if sender.status != "ACTIVE" or recipient.status != "ACTIVE":
            raise ValidationDomainError("Both sender and recipient wallets must be ACTIVE")

        existing = db.execute(
            select(JournalEntryModel).where(JournalEntryModel.idempotency_key == idempotency_key)
        ).scalar_one_or_none()
        if existing is not None:
            return existing

        if sender.available_minor < amount:
            raise InsufficientFundsError("Insufficient available balance for online transfer")

        sender_avail, _ = cls.get_or_create_wallet_accounts(db, sender_wallet_id, currency)
        recip_avail, _ = cls.get_or_create_wallet_accounts(db, recipient_wallet_id, currency)

        now = utc_now()
        sender.available_minor -= amount
        sender.updated_at = now
        recipient.available_minor += amount
        recipient.updated_at = now

        return cls.post_journal_entry(
            db,
            idempotency_key=idempotency_key,
            tx_id=tx_id,
            entry_type="P2P_SETTLE",
            description=f"Online P2P transfer {sender_wallet_id} -> {recipient_wallet_id}",
            lines=[
                LedgerPostingSpec(sender_avail.id, "DEBIT", amount, currency),
                LedgerPostingSpec(recip_avail.id, "CREDIT", amount, currency),
            ],
        )

    @classmethod
    def settle_offline_transfer(
        cls,
        db: Session,
        *,
        sender_wallet_id: str,
        recipient_wallet_id: str,
        amount_minor: int,
        currency: str,
        tx_id: str,
        idempotency_key: str,
    ) -> JournalEntryModel:
        if sender_wallet_id == recipient_wallet_id:
            raise ValidationDomainError("Sender and recipient wallets must be distinct")
        amount = cls._validate_minor_amount(amount_minor)
        wallets = cls.lock_wallets(db, [sender_wallet_id, recipient_wallet_id])
        sender = wallets[sender_wallet_id]
        recipient = wallets[recipient_wallet_id]

        if sender.currency != currency or recipient.currency != currency:
            raise ValidationDomainError("Wallet currency mismatch for offline settlement")
        if recipient.status != "ACTIVE":
            raise ValidationDomainError("Recipient wallet must be ACTIVE to receive settlement")

        existing = db.execute(
            select(JournalEntryModel).where(JournalEntryModel.idempotency_key == idempotency_key)
        ).scalar_one_or_none()
        if existing is not None:
            return existing

        if sender.reserved_minor < amount:
            raise LedgerInvariantError(
                f"Insufficient reserved balance on sender {sender_wallet_id}: "
                f"reserved={sender.reserved_minor}, amount={amount}"
            )

        _, sender_res = cls.get_or_create_wallet_accounts(db, sender_wallet_id, currency)
        recip_avail, _ = cls.get_or_create_wallet_accounts(db, recipient_wallet_id, currency)

        now = utc_now()
        sender.reserved_minor -= amount
        sender.updated_at = now
        recipient.available_minor += amount
        recipient.updated_at = now

        return cls.post_journal_entry(
            db,
            idempotency_key=idempotency_key,
            tx_id=tx_id,
            entry_type="OFFLINE_SETTLE",
            description=f"Offline tx settlement {sender_wallet_id} -> {recipient_wallet_id}",
            lines=[
                LedgerPostingSpec(sender_res.id, "DEBIT", amount, currency),
                LedgerPostingSpec(recip_avail.id, "CREDIT", amount, currency),
            ],
        )

    @classmethod
    def reverse_journal_entry(
        cls,
        db: Session,
        *,
        original_entry_id: str,
        idempotency_key: str,
        reason: str,
    ) -> JournalEntryModel:
        """Create an immutable offsetting reversal entry rather than deleting/mutating records."""
        existing = db.execute(
            select(JournalEntryModel).where(JournalEntryModel.idempotency_key == idempotency_key)
        ).scalar_one_or_none()
        if existing is not None:
            return existing

        orig = db.get(JournalEntryModel, original_entry_id)
        if orig is None:
            raise NotFoundError(f"Journal entry not found: {original_entry_id}")

        orig_lines = db.execute(
            select(LedgerLineModel).where(LedgerLineModel.journal_entry_id == orig.id)
        ).scalars().all()
        if not orig_lines:
            raise LedgerInvariantError("Cannot reverse journal entry with no lines")

        # Lock affected wallets and update materialized balances in reverse.
        account_ids = [line.account_id for line in orig_lines]
        accounts = {
            a.id: a
            for a in db.execute(select(LedgerAccountModel).where(LedgerAccountModel.id.in_(account_ids)))
            .scalars()
            .all()
        }
        wallet_ids = [a.wallet_id for a in accounts.values() if a.wallet_id is not None]
        wallets = cls.lock_wallets(db, wallet_ids)

        reversed_specs: list[LedgerPostingSpec] = []
        now = utc_now()
        for line in orig_lines:
            opp_dir = "CREDIT" if line.direction == "DEBIT" else "DEBIT"
            reversed_specs.append(
                LedgerPostingSpec(
                    account_id=line.account_id,
                    direction=opp_dir,
                    amount_minor=line.amount_minor,
                    currency=line.currency,
                )
            )
            acct = accounts[line.account_id]
            if acct.wallet_id is not None:
                w = wallets[acct.wallet_id]
                delta = line.amount_minor if opp_dir == "CREDIT" else -line.amount_minor
                if acct.account_type == "WALLET_AVAILABLE":
                    if w.available_minor + delta < 0:
                        raise InsufficientFundsError("Insufficient available balance to reverse entry")
                    w.available_minor += delta
                elif acct.account_type == "WALLET_RESERVED":
                    if w.reserved_minor + delta < 0:
                        raise InsufficientFundsError("Insufficient reserved balance to reverse entry")
                    w.reserved_minor += delta
                w.updated_at = now

        return cls.post_journal_entry(
            db,
            idempotency_key=idempotency_key,
            tx_id=orig.tx_id,
            entry_type="REVERSAL",
            description=f"Reversal of {orig.id}: {reason}",
            lines=reversed_specs,
            reverses_entry_id=orig.id,
        )

    @staticmethod
    def compute_account_credit_balance(db: Session, account_id: str) -> int:
        """Recompute net (CREDIT - DEBIT) balance directly from immutable ledger lines."""
        stmt = select(
            func.coalesce(
                func.sum(
                    case(
                        (LedgerLineModel.direction == "CREDIT", LedgerLineModel.amount_minor),
                        else_=-LedgerLineModel.amount_minor,
                    )
                ),
                0,
            )
        ).where(LedgerLineModel.account_id == account_id)
        return int(db.execute(stmt).scalar_one())

    @classmethod
    def assert_wallet_ledger_consistency(cls, db: Session, wallet_id: str) -> None:
        """Verify materialized wallet balances match immutable double-entry ledger lines."""
        wallet = db.get(WalletModel, wallet_id)
        if wallet is None:
            raise NotFoundError(f"Wallet not found: {wallet_id}")
        avail_sum = cls.compute_account_credit_balance(db, f"WALLET_AVAILABLE:{wallet_id}")
        res_sum = cls.compute_account_credit_balance(db, f"WALLET_RESERVED:{wallet_id}")
        if wallet.available_minor != avail_sum or wallet.reserved_minor != res_sum:
            raise LedgerInvariantError(
                f"Wallet {wallet_id} ledger drift: "
                f"materialized=({wallet.available_minor}, {wallet.reserved_minor}) != "
                f"ledger=({avail_sum}, {res_sum})"
            )
