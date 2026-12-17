"""SQLite connection management with atomic IMMEDIATE transactions."""

from contextlib import contextmanager
from pathlib import Path
import sqlite3
import threading
from typing import Iterator

from offline_wallet.database.schema import initialize_schema


class DatabaseConnectionManager:
    """Manages SQLite connections, PRAGMAs, and atomic transactional boundaries."""

    def __init__(self, db_path: str | Path = "offline_wallet.db", busy_timeout_ms: int = 30000) -> None:
        self._raw_path = str(db_path)
        self._is_memory = self._raw_path == ":memory:"
        if not self._is_memory:
            path = Path(self._raw_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            self._db_path = str(path)
        else:
            self._db_path = ":memory:"

        self._busy_timeout_ms = busy_timeout_ms
        self._local = threading.local()
        self._lock = threading.RLock()
        self._all_connections: list[sqlite3.Connection] = []
        self._memory_conn: sqlite3.Connection | None = None

        # Ensure schema is initialized immediately on startup.
        with self.atomic_transaction() as conn:
            initialize_schema(conn)

    @property
    def db_path(self) -> str:
        """Return configured SQLite database path."""
        return self._db_path

    def _configure_connection(self, conn: sqlite3.Connection) -> sqlite3.Connection:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(f"PRAGMA busy_timeout = {self._busy_timeout_ms}")
        if not self._is_memory:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = FULL")
        return conn

    def _get_connection(self) -> sqlite3.Connection:
        if self._is_memory:
            with self._lock:
                if self._memory_conn is None:
                    conn = sqlite3.connect(":memory:", isolation_level=None, check_same_thread=False)
                    self._memory_conn = self._configure_connection(conn)
                    self._all_connections.append(self._memory_conn)
                return self._memory_conn

        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(
                self._db_path,
                timeout=self._busy_timeout_ms / 1000.0,
                isolation_level=None,
                check_same_thread=False,
            )
            self._configure_connection(conn)
            self._local.conn = conn
            with self._lock:
                self._all_connections.append(conn)
        return conn

    def _get_tx_depth(self) -> int:
        if self._is_memory:
            return getattr(self, "_memory_tx_depth", 0)
        return getattr(self._local, "tx_depth", 0)

    def _set_tx_depth(self, depth: int) -> None:
        if self._is_memory:
            self._memory_tx_depth = depth
        else:
            self._local.tx_depth = depth

    @contextmanager
    def atomic_transaction(self) -> Iterator[sqlite3.Connection]:
        """Execute operations inside an atomic BEGIN IMMEDIATE SQLite transaction.

        Supports re-entrant nesting on the same thread; only the outermost block
        issues BEGIN IMMEDIATE and COMMIT/ROLLBACK.
        """
        if self._is_memory:
            self._lock.acquire()
        try:
            conn = self._get_connection()
            depth = self._get_tx_depth()
            if depth == 0:
                conn.execute("BEGIN IMMEDIATE")
            self._set_tx_depth(depth + 1)
            try:
                yield conn
            except BaseException:
                self._set_tx_depth(depth)
                if depth == 0 and conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
            else:
                self._set_tx_depth(depth)
                if depth == 0 and conn.in_transaction:
                    conn.execute("COMMIT")
        finally:
            if self._is_memory:
                self._lock.release()

    @contextmanager
    def read_session(self) -> Iterator[sqlite3.Connection]:
        """Provide a read-consistent SQLite connection."""
        if self._is_memory:
            self._lock.acquire()
        try:
            conn = self._get_connection()
            yield conn
        finally:
            if self._is_memory:
                self._lock.release()

    def close(self) -> None:
        """Close all managed SQLite connections."""
        with self._lock:
            for conn in self._all_connections:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass
            self._all_connections.clear()
            self._memory_conn = None
            self._memory_tx_depth = 0
            if hasattr(self._local, "conn"):
                delattr(self._local, "conn")
            if hasattr(self._local, "tx_depth"):
                delattr(self._local, "tx_depth")
