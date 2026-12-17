"""Repository for local wallet persistence in SQLite."""

import sqlite3
from typing import Optional

from offline_wallet.database.repositories._helpers import fmt_dt, fmt_money, parse_dt
from offline_wallet.exceptions import ConflictError, WalletAlreadyExistsError, WalletNotFoundError
from offline_wallet.models._money import utc_now
from offline_wallet.models.wallet import WalletState, WalletStatus


class WalletRepository:
    """CRUD and atomic update operations for the `wallets` table."""

    @staticmethod
    def _row_to_model(row: sqlite3.Row) -> WalletState:
        return WalletState(
            wallet_id=row["wallet_id"],
            owner_id=row["owner_id"],
            device_id=row["device_id"],
            currency=row["currency"],
            authorised_offline_allowance=row["authorised_offline_allowance"],
            available_offline_balance=row["available_offline_balance"],
            total_offline_spending=row["total_offline_spending"],
            total_incoming_provisional=row["total_incoming_provisional"],
            total_outgoing_pending=row["total_outgoing_pending"],
            settled_incoming_total=row["settled_incoming_total"],
            settled_outgoing_total=row["settled_outgoing_total"],
            status=WalletStatus(row["status"]),
            last_sync_at=parse_dt(row["last_sync_at"]),
            version=row["version"],
            created_at=parse_dt(row["created_at"]),
            updated_at=parse_dt(row["updated_at"]),
        )

    def create(self, conn: sqlite3.Connection, wallet: WalletState) -> WalletState:
        """Insert a new wallet record."""
        try:
            conn.execute(
                """
                INSERT INTO wallets (
                    wallet_id, owner_id, device_id, currency,
                    authorised_offline_allowance, available_offline_balance,
                    total_offline_spending, total_incoming_provisional,
                    total_outgoing_pending, settled_incoming_total,
                    settled_outgoing_total, status, last_sync_at,
                    version, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    wallet.wallet_id,
                    wallet.owner_id,
                    wallet.device_id,
                    wallet.currency,
                    fmt_money(wallet.authorised_offline_allowance),
                    fmt_money(wallet.available_offline_balance),
                    fmt_money(wallet.total_offline_spending),
                    fmt_money(wallet.total_incoming_provisional),
                    fmt_money(wallet.total_outgoing_pending),
                    fmt_money(wallet.settled_incoming_total),
                    fmt_money(wallet.settled_outgoing_total),
                    wallet.status.value,
                    fmt_dt(wallet.last_sync_at),
                    wallet.version,
                    fmt_dt(wallet.created_at),
                    fmt_dt(wallet.updated_at),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise WalletAlreadyExistsError(f"Wallet '{wallet.wallet_id}' already exists") from exc
        return wallet

    def get(self, conn: sqlite3.Connection, wallet_id: str) -> Optional[WalletState]:
        """Fetch a wallet by ID or return None."""
        row = conn.execute(
            "SELECT * FROM wallets WHERE wallet_id = ?",
            (wallet_id,),
        ).fetchone()
        return self._row_to_model(row) if row is not None else None

    def get_required(self, conn: sqlite3.Connection, wallet_id: str) -> WalletState:
        """Fetch a wallet by ID or raise WalletNotFoundError."""
        wallet = self.get(conn, wallet_id)
        if wallet is None:
            raise WalletNotFoundError(f"Wallet '{wallet_id}' not found")
        return wallet

    def update(self, conn: sqlite3.Connection, wallet: WalletState) -> WalletState:
        """Persist updated wallet balances and metadata with optimistic version check."""
        now = utc_now()
        next_version = wallet.version + 1
        cursor = conn.execute(
            """
            UPDATE wallets
            SET owner_id = ?,
                device_id = ?,
                currency = ?,
                authorised_offline_allowance = ?,
                available_offline_balance = ?,
                total_offline_spending = ?,
                total_incoming_provisional = ?,
                total_outgoing_pending = ?,
                settled_incoming_total = ?,
                settled_outgoing_total = ?,
                status = ?,
                last_sync_at = ?,
                version = ?,
                updated_at = ?
            WHERE wallet_id = ? AND version = ?
            """,
            (
                wallet.owner_id,
                wallet.device_id,
                wallet.currency,
                fmt_money(wallet.authorised_offline_allowance),
                fmt_money(wallet.available_offline_balance),
                fmt_money(wallet.total_offline_spending),
                fmt_money(wallet.total_incoming_provisional),
                fmt_money(wallet.total_outgoing_pending),
                fmt_money(wallet.settled_incoming_total),
                fmt_money(wallet.settled_outgoing_total),
                wallet.status.value,
                fmt_dt(wallet.last_sync_at),
                next_version,
                fmt_dt(now),
                wallet.wallet_id,
                wallet.version,
            ),
        )
        if cursor.rowcount == 0:
            existing = self.get(conn, wallet.wallet_id)
            if existing is None:
                raise WalletNotFoundError(f"Wallet '{wallet.wallet_id}' not found")
            raise ConflictError(
                f"Concurrent modification detected for wallet '{wallet.wallet_id}'"
            )
        return wallet.model_copy(update={"version": next_version, "updated_at": now})
