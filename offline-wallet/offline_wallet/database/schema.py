"""SQLite schema definition for the offline wallet local storage."""

import sqlite3

SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS wallets (
        wallet_id TEXT PRIMARY KEY,
        owner_id TEXT,
        device_id TEXT,
        currency TEXT NOT NULL,
        authorised_offline_allowance TEXT NOT NULL DEFAULT '0.00',
        available_offline_balance TEXT NOT NULL DEFAULT '0.00',
        total_offline_spending TEXT NOT NULL DEFAULT '0.00',
        total_incoming_provisional TEXT NOT NULL DEFAULT '0.00',
        total_outgoing_pending TEXT NOT NULL DEFAULT '0.00',
        settled_incoming_total TEXT NOT NULL DEFAULT '0.00',
        settled_outgoing_total TEXT NOT NULL DEFAULT '0.00',
        status TEXT NOT NULL DEFAULT 'ACTIVE'
            CHECK (status IN ('ACTIVE', 'SUSPENDED', 'LOCKED')),
        last_sync_at TEXT,
        version INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS offline_allowances (
        allowance_id TEXT PRIMARY KEY,
        wallet_id TEXT NOT NULL,
        currency TEXT NOT NULL,
        authorised_amount TEXT NOT NULL,
        remaining_amount TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'ACTIVE'
            CHECK (status IN ('ACTIVE', 'EXHAUSTED', 'EXPIRED', 'REVOKED')),
        issuer_reference TEXT,
        security_proof TEXT,
        is_simulated INTEGER NOT NULL DEFAULT 0 CHECK (is_simulated IN (0, 1)),
        issued_at TEXT NOT NULL,
        expires_at TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (wallet_id) REFERENCES wallets(wallet_id) ON DELETE RESTRICT
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_allowances_wallet_status
        ON offline_allowances(wallet_id, status, expires_at)
    """,
    """
    CREATE TABLE IF NOT EXISTS transactions (
        transaction_id TEXT PRIMARY KEY,
        idempotency_key TEXT UNIQUE,
        wallet_id TEXT NOT NULL,
        direction TEXT NOT NULL CHECK (direction IN ('OUTGOING', 'INCOMING')),
        sender_wallet_id TEXT NOT NULL,
        receiver_wallet_id TEXT NOT NULL,
        amount TEXT NOT NULL,
        currency TEXT NOT NULL,
        description TEXT,
        status TEXT NOT NULL CHECK (
            status IN (
                'CREATED',
                'SIGNED',
                'DELIVERED',
                'PROVISIONAL',
                'OFFLINE_ACCEPTED',
                'SYNC_PENDING',
                'VALIDATED',
                'SETTLEMENT_PENDING',
                'SETTLED',
                'REJECTED',
                'EXPIRED',
                'DISPUTED'
            )
        ),
        allowance_id TEXT,
        allowance_allocations_json TEXT NOT NULL DEFAULT '[]',
        transport_channel TEXT NOT NULL DEFAULT 'UNKNOWN',
        payload_hash TEXT,
        signature TEXT,
        signer_device_id TEXT,
        signed_at TEXT,
        expires_at TEXT,
        delivered_at TEXT,
        synced_at TEXT,
        settled_at TEXT,
        failure_reason TEXT,
        backend_reference TEXT,
        metadata_json TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (wallet_id) REFERENCES wallets(wallet_id) ON DELETE RESTRICT,
        FOREIGN KEY (allowance_id) REFERENCES offline_allowances(allowance_id) ON DELETE RESTRICT
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_transactions_wallet_status
        ON transactions(wallet_id, status)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_transactions_wallet_direction
        ON transactions(wallet_id, direction, created_at)
    """,
    """
    CREATE TABLE IF NOT EXISTS transaction_status_history (
        history_id INTEGER PRIMARY KEY AUTOINCREMENT,
        transaction_id TEXT NOT NULL,
        from_status TEXT,
        to_status TEXT NOT NULL,
        reason TEXT,
        actor TEXT NOT NULL DEFAULT 'WALLET_ENGINE',
        metadata_json TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL,
        FOREIGN KEY (transaction_id) REFERENCES transactions(transaction_id) ON DELETE RESTRICT
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_history_txn_id
        ON transaction_status_history(transaction_id, history_id)
    """,
    """
    CREATE TABLE IF NOT EXISTS synchronization_queue (
        queue_id INTEGER PRIMARY KEY AUTOINCREMENT,
        transaction_id TEXT NOT NULL,
        wallet_id TEXT NOT NULL,
        queue_type TEXT NOT NULL CHECK (queue_type IN ('DELIVERY', 'SYNC', 'BACKEND_VALIDATION')),
        queue_status TEXT NOT NULL DEFAULT 'PENDING'
            CHECK (queue_status IN ('PENDING', 'IN_PROGRESS', 'SUBMITTED', 'FAILED', 'COMPLETED', 'DEAD_LETTER')),
        priority INTEGER NOT NULL DEFAULT 100,
        retry_count INTEGER NOT NULL DEFAULT 0,
        max_retries INTEGER NOT NULL DEFAULT 10,
        next_retry_at TEXT,
        last_attempt_at TEXT,
        last_error TEXT,
        submission_batch_id TEXT,
        payload_snapshot_json TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE (transaction_id, queue_type),
        FOREIGN KEY (transaction_id) REFERENCES transactions(transaction_id) ON DELETE RESTRICT,
        FOREIGN KEY (wallet_id) REFERENCES wallets(wallet_id) ON DELETE RESTRICT
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_sync_queue_wallet_status
        ON synchronization_queue(wallet_id, queue_type, queue_status, next_retry_at)
    """,
)


def initialize_schema(conn: sqlite3.Connection) -> None:
    """Create all required tables and indexes if they do not already exist."""
    cursor = conn.cursor()
    for statement in SCHEMA_STATEMENTS:
        cursor.execute(statement)
    cursor.close()
