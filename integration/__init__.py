"""Cross-module integration adapters bridging security/, offline-wallet/, backend/, and frontend/."""

from integration.backend_adapter import HttpBackendAdapter
from integration.communication_adapter import WebCommunicationAdapter
from integration.security_adapter import LocalPersistentKeyStore, OfflineSecurityAdapter

__all__ = [
    "HttpBackendAdapter",
    "LocalPersistentKeyStore",
    "OfflineSecurityAdapter",
    "WebCommunicationAdapter",
]
