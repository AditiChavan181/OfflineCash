"""FastAPI dependencies for DB sessions, JWT auth, and security engine access."""

from typing import Iterator

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from offlinecash_backend.banking.base import BankProvider
from offlinecash_backend.config import BackendSettings
from offlinecash_backend.db.models import UserModel
from offlinecash_backend.exceptions import AuthenticationError, AuthorizationError
from offlinecash_backend.security_bridge import BackendSecurityEngine
from offlinecash_backend.services.auth_service import AuthService

_bearer_scheme = HTTPBearer(auto_error=False)


def get_settings(request: Request) -> BackendSettings:
    return request.app.state.settings


def get_security_engine(request: Request) -> BackendSecurityEngine:
    return request.app.state.security_engine


def get_bank_provider(request: Request) -> BankProvider:
    return request.app.state.bank_provider


def get_db(request: Request) -> Iterator[Session]:
    session_factory = request.app.state.session_factory
    session: Session = session_factory()
    try:
        yield session
    finally:
        session.close()


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    db: Session = Depends(get_db),
    settings: BackendSettings = Depends(get_settings),
) -> UserModel:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError("Missing bearer authentication token")
    payload = AuthService(settings).decode_token(credentials.credentials, expected_type="access")
    user = db.get(UserModel, payload["sub"])
    if user is None or user.status != "ACTIVE":
        raise AuthenticationError("User account is inactive or missing")
    return user


def require_admin_user(user: UserModel = Depends(get_current_user)) -> UserModel:
    if user.role != "ADMIN":
        raise AuthorizationError("Administrator privileges required")
    return user
