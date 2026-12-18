"""BackendSecurityEngine integrating Person 4 managers with PostgreSQL persistence."""

import threading

from offlinecash_security.audit.logger import AuditLogger
from offlinecash_security.config import SecuritySettings
from offlinecash_security.engine import SecurityEngine
from offlinecash_security.exceptions import CryptographyError
from offlinecash_security.protection.double_spend import DoubleSpendDetector
from offlinecash_security.protection.fraud import FraudDetector
from offlinecash_security.protection.replay import ReplayGuard
from offlinecash_security.trust.allowance import AllowanceManager
from offlinecash_security.trust.device import DeviceSecurityManager
from sqlalchemy.orm import Session, sessionmaker

from offlinecash_backend.security_bridge.key_persistence import PersistentKeyStore
from offlinecash_backend.security_bridge.pg_store import SQLAlchemySecurityStore


class BackendSecurityEngine(SecurityEngine):
    """SecurityEngine subclass backed by SQLAlchemySecurityStore & PersistentKeyStore."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        master_passphrase: str | None = None,
        settings: SecuritySettings | None = None,
    ) -> None:
        resolved_settings = settings or SecuritySettings()
        resolved_passphrase = master_passphrase or resolved_settings.master_passphrase
        if not resolved_passphrase or len(resolved_passphrase.strip()) < 12:
            raise CryptographyError(
                "OFFLINECASH_SEC_MASTER_PASSPHRASE must have at least 12 non-whitespace characters"
            )

        # Intentionally initialize SecurityEngine attributes directly with PostgreSQL-backed store/keystore
        # so no SQLite connection is opened while preserving full Person 4 verification pipelines.
        self.settings = resolved_settings
        self.store = SQLAlchemySecurityStore(session_factory=session_factory)
        self.keystore = PersistentKeyStore(
            session_factory=session_factory,
            master_passphrase=resolved_passphrase,
            pbkdf2_iterations=self.settings.pbkdf2_iterations,
        )
        self.devices = DeviceSecurityManager(self.store, self.keystore, self.settings)
        self.allowances = AllowanceManager(self.keystore, self.settings)
        self.replay = ReplayGuard(self.store, self.settings)
        self.double_spend = DoubleSpendDetector(self.store)
        self.fraud = FraudDetector(self.store, self.settings)
        self.audit = AuditLogger(self.store, self.settings)
        self._tx_lock = threading.RLock()

    def close(self) -> None:
        """Session lifecycle is managed per-request / per-unit-of-work."""
        return None
