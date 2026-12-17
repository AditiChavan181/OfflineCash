"""Repository for authorised offline allowances in SQLite."""

import sqlite3
from typing import Optional

from offline_wallet.database.repositories._helpers import fmt_dt, fmt_money, parse_dt
from offline_wallet.models._money import utc_now
from offline_wallet.models.allowance import AllowanceStatus, OfflineAllowance


class AllowanceRepository:
    """Persistence operations for `offline_allowances`."""

    @staticmethod
    def _row_to_model(row: sqlite3.Row) -> OfflineAllowance:
        return OfflineAllowance(
            allowance_id=row["allowance_id"],
            wallet_id=row["wallet_id"],
            currency=row["currency"],
            authorised_amount=row["authorised_amount"],
            remaining_amount=row["remaining_amount"],
            status=AllowanceStatus(row["status"]),
            issuer_reference=row["issuer_reference"],
            security_proof=row["security_proof"],
            is_simulated=bool(row["is_simulated"]),
            issued_at=parse_dt(row["issued_at"]),
            expires_at=parse_dt(row["expires_at"]),
            created_at=parse_dt(row["created_at"]),
            updated_at=parse_dt(row["updated_at"]),
        )

    def create(self, conn: sqlite3.Connection, allowance: OfflineAllowance) -> OfflineAllowance:
        """Insert a new offline allowance record."""
        conn.execute(
            """
            INSERT INTO offline_allowances (
                allowance_id, wallet_id, currency, authorised_amount,
                remaining_amount, status, issuer_reference, security_proof,
                is_simulated, issued_at, expires_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                allowance.allowance_id,
                allowance.wallet_id,
                allowance.currency,
                fmt_money(allowance.authorised_amount),
                fmt_money(allowance.remaining_amount),
                allowance.status.value,
                allowance.issuer_reference,
                allowance.security_proof,
                1 if allowance.is_simulated else 0,
                fmt_dt(allowance.issued_at),
                fmt_dt(allowance.expires_at),
                fmt_dt(allowance.created_at),
                fmt_dt(allowance.updated_at),
            ),
        )
        return allowance

    def get(self, conn: sqlite3.Connection, allowance_id: str) -> Optional[OfflineAllowance]:
        """Fetch an allowance by ID."""
        row = conn.execute(
            "SELECT * FROM offline_allowances WHERE allowance_id = ?",
            (allowance_id,),
        ).fetchone()
        return self._row_to_model(row) if row is not None else None

    def list_by_wallet(
        self,
        conn: sqlite3.Connection,
        wallet_id: str,
        status: Optional[AllowanceStatus] = None,
    ) -> list[OfflineAllowance]:
        """List allowances for a wallet, ordered by earliest expiry then issue time."""
        if status is not None:
            rows = conn.execute(
                """
                SELECT * FROM offline_allowances
                WHERE wallet_id = ? AND status = ?
                ORDER BY CASE WHEN expires_at IS NULL THEN 1 ELSE 0 END,
                         expires_at ASC,
                         issued_at ASC,
                         allowance_id ASC
                """,
                (wallet_id, status.value),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT * FROM offline_allowances
                WHERE wallet_id = ?
                ORDER BY issued_at ASC, allowance_id ASC
                """,
                (wallet_id,),
            ).fetchall()
        return [self._row_to_model(row) for row in rows]

    def update(self, conn: sqlite3.Connection, allowance: OfflineAllowance) -> OfflineAllowance:
        """Update allowance remaining amount and status."""
        now = utc_now()
        conn.execute(
            """
            UPDATE offline_allowances
            SET remaining_amount = ?,
                status = ?,
                updated_at = ?
            WHERE allowance_id = ?
            """,
            (
                fmt_money(allowance.remaining_amount),
                allowance.status.value,
                fmt_dt(now),
                allowance.allowance_id,
            ),
        )
        return allowance.model_copy(update={"updated_at": now})
