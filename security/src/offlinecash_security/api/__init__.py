"""FastAPI security dependencies, router, and standalone app factory."""

from offlinecash_security.api.app import create_security_app
from offlinecash_security.api.dependencies import (
    get_security_engine,
    require_active_device,
    require_admin_access,
    require_signed_api_request,
)
from offlinecash_security.api.router import security_router

__all__ = [
    "create_security_app",
    "get_security_engine",
    "require_active_device",
    "require_admin_access",
    "require_signed_api_request",
    "security_router",
]
