"""Authentication endpoints (/api/v1/auth)."""

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from offlinecash_backend.api.deps import get_current_user, get_db, get_settings
from offlinecash_backend.config import BackendSettings
from offlinecash_backend.db.models import UserModel
from offlinecash_backend.schemas.auth import (
    LoginRequest,
    RefreshTokenRequest,
    RegisterUserRequest,
    TokenResponse,
    UserResponse,
)
from offlinecash_backend.services.auth_service import AuthService

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register_user(
    body: RegisterUserRequest,
    db: Session = Depends(get_db),
    settings: BackendSettings = Depends(get_settings),
) -> TokenResponse:
    return AuthService(settings).register(db, body)


@router.post("/login", response_model=TokenResponse)
def login_user(
    body: LoginRequest,
    db: Session = Depends(get_db),
    settings: BackendSettings = Depends(get_settings),
) -> TokenResponse:
    return AuthService(settings).login(db, body)


@router.post("/refresh", response_model=TokenResponse)
def refresh_token(
    body: RefreshTokenRequest,
    db: Session = Depends(get_db),
    settings: BackendSettings = Depends(get_settings),
) -> TokenResponse:
    return AuthService(settings).refresh(db, body.refresh_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout_user(
    body: RefreshTokenRequest,
    db: Session = Depends(get_db),
    settings: BackendSettings = Depends(get_settings),
) -> None:
    AuthService(settings).logout(db, body.refresh_token)


@router.get("/me", response_model=UserResponse)
def get_me(user: UserModel = Depends(get_current_user)) -> UserResponse:
    return UserResponse.model_validate(user)
