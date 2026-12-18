"""Initial Offline Cash schema (ledger, wallets, allowances, banking, security store).

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-18 15:45:00+00:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from offlinecash_backend.db import models  # noqa: F401
from offlinecash_backend.db.base import Base

revision: str = "0001_initial_schema"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)

    # Enforce posted ledger immutability at the PostgreSQL database level.
    if bind.dialect.name == "postgresql":
        op.execute(
            sa.text(
                """
                CREATE OR REPLACE FUNCTION prevent_ledger_mutation()
                RETURNS trigger AS $$
                BEGIN
                    RAISE EXCEPTION 'Posted ledger records are immutable; create an offsetting REVERSAL entry instead';
                END;
                $$ LANGUAGE plpgsql
                """
            )
        )
        op.execute(
            sa.text(
                """
                CREATE TRIGGER trg_journal_entries_immutable
                BEFORE UPDATE OR DELETE ON journal_entries
                FOR EACH ROW EXECUTE FUNCTION prevent_ledger_mutation()
                """
            )
        )
        op.execute(
            sa.text(
                """
                CREATE TRIGGER trg_ledger_lines_immutable
                BEFORE UPDATE OR DELETE ON ledger_lines
                FOR EACH ROW EXECUTE FUNCTION prevent_ledger_mutation()
                """
            )
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(sa.text("DROP TRIGGER IF EXISTS trg_ledger_lines_immutable ON ledger_lines"))
        op.execute(sa.text("DROP TRIGGER IF EXISTS trg_journal_entries_immutable ON journal_entries"))
        op.execute(sa.text("DROP FUNCTION IF EXISTS prevent_ledger_mutation()"))
    Base.metadata.drop_all(bind=bind)
