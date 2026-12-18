"""User registration, bcrypt password hashing, JWT issuance, and refresh token rotation."""

from datetime import timedelta
import uuid

import bcrypt
import jwt
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from offlinecash_backend.config import BackendSettings
from offlinecash_backend.db.base import ensure_utc, utc_now
from offlinecash_backend.db.models import RefreshTokenModel, UserModel
from offlinecash_backend.exceptions import AuthenticationError, ConflictError
from offlinecash_backend.schemas.auth import (
    LoginRequest,
    RegisterUserRequest,
    TokenResponse,
    UserResponse,
)
from offlinecash_backend.services.audit_helper import record_backend_audit


class AuthService:
    """Manages user identities, credential verification, and single-use refresh token rotation."""

    def __init__(self, settings: BackendSettings) -> None:
        self._settings = settings

    def _require_jwt_secret(self) -> str:
        secret = self._settings.jwt_secret_key
        if not secret or len(secret.strip()) < 32:
            raise AuthenticationError("JWT signing secret is not safely configured")
        return secret

    @staticmethod
    def hash_password(password: str) -> str:
        return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

    @staticmethod
    def verify_password(password: str, password_hash: str) -> bool:
        try:
            return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
        except ValueError:
            return False

    def _issue_tokens(self, db: Session, user: UserModel) -> TokenResponse:
        secret = self._require_jwt_secret()
        now = utc_now()
        access_exp = now + timedelta(minutes=self._settings.access_token_expire_minutes)
        refresh_exp = now + timedelta(days=self._settings.refresh_token_expire_days)
        refresh_jti = str(uuid.uuid4())

        db.add(
            RefreshTokenModel(
                jti=refresh_jti,
                user_id=user.id,
                expires_at=refresh_exp,
                created_at=now,
            )
        )
        db.flush()

        access_payload = {
            "sub": user.id,
            "email": user.email,
            "role": user.role,
            "type": "access",
            "jti": str(uuid.uuid4()),
            "iat": int(now.timestamp()),
            "exp": int(access_exp.timestamp()),
        }
        refresh_payload = {
            "sub": user.id,
            "type": "refresh",
            "jti": refresh_jti,
            "iat": int(now.timestamp()),
            "exp": int(refresh_exp.timestamp()),
        }
        access_token = jwt.encode(access_payload, secret, algorithm=self._settings.jwt_algorithm)
        refresh_token = jwt.encode(refresh_payload, secret, algorithm=self._settings.jwt_algorithm)
        return TokenResponse(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in_seconds=self._settings.access_token_expire_minutes * 60,
            user=UserResponse.model_validate(user),
        )

    def decode_token(self, token: str, *, expected_type: str = "access") -> dict:
        secret = self._require_jwt_secret()
        try:
            payload = jwt.decode(token, secret, algorithms=[self._settings.jwt_algorithm])
        except jwt.PyJWTError as exc:
            raise AuthenticationError("Invalid or expired authentication token") from exc
        if payload.get("type") != expected_type or not payload.get("sub"):
            raise AuthenticationError("Invalid token type")
        return payload

    def register(self, db: Session, req: RegisterUserRequest) -> TokenResponse:
        existing_email = db.execute(
            select(UserModel).where(UserModel.email == req.email)
        ).scalar_one_or_none()
        if existing_email is not None:
            raise ConflictError("An account with this email already exists")

        if req.phone:
            existing_phone = db.execute(
                select(UserModel).where(UserModel.phone == req.phone)
            ).scalar_one_or_none()
            if existing_phone is not None:
                raise ConflictError("An account with this phone number already exists")

        user = UserModel(
            id=f"usr-{uuid.uuid4().hex[:16]}",
            email=req.email,
            phone=req.phone,
            full_name=req.full_name,
            password_hash=self.hash_password(req.password),
            role=req.role.value,
            status="ACTIVE",
            created_at=utc_now(),
            updated_at=utc_now(),
        )
        db.add(user)
        db.flush()

        record_backend_audit(
            db,
            actor_user_id=user.id,
            action="USER_REGISTERED",
            resource_type="user",
            resource_id=user.id,
            outcome="SUCCESS",
            details={"role": user.role},
        )
        tokens = self._issue_tokens(db, user)
        db.commit()
        db.refresh(user)
        return tokens

    def create_internal_user(
        self,
        db: Session,
        *,
        email: str,
        full_name: str,
        password: str,
        role: str,
    ) -> TokenResponse:
        """Internal/bootstrap provisioning helper (e.g. for ADMIN accounts; never exposed publicly)."""
        norm_email = email.strip().lower()
        if db.execute(select(UserModel).where(UserModel.email == norm_email)).scalar_one_or_none():
            raise ConflictError("Account already exists")
        user = UserModel(
            id=f"usr-{uuid.uuid4().hex[:16]}",
            email=norm_email,
            phone=None,
            full_name=full_name,
            password_hash=self.hash_password(password),
            role=role,
            status="ACTIVE",
            created_at=utc_now(),
            updated_at=utc_now(),
        )
        db.add(user)
        db.flush()
        tokens = self._issue_tokens(db, user)
        db.commit()
        db.refresh(user)
        return tokens

    def login(self, db: Session, req: LoginRequest) -> TokenResponse:
        user = db.execute(select(UserModel).where(UserModel.email == req.email)).scalar_one_or_none()
        if user is None or not self.verify_password(req.password, user.password_hash):
            raise AuthenticationError("Invalid email or password")
        if user.status != "ACTIVE":
            raise AuthenticationError(f"Account is {user.status}")

        record_backend_audit(
            db,
            actor_user_id=user.id,
            action="USER_LOGIN",
            resource_type="user",
            resource_id=user.id,
            outcome="SUCCESS",
        )
        tokens = self._issue_tokens(db, user)
        db.commit()
        return tokens

    def refresh(self, db: Session, refresh_token: str) -> TokenResponse:
        payload = self.decode_token(refresh_token, expected_type="refresh")
        jti = payload.get("jti")
        if not jti:
            raise AuthenticationError("Refresh token missing jti")

        stmt = select(RefreshTokenModel).where(RefreshTokenModel.jti == jti)
        bind = db.get_bind()
        if bind is not None and bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update()
        token_row = db.execute(stmt).scalar_one_or_none()
        if token_row is None:
            raise AuthenticationError("Unknown refresh token")

        now = utc_now()
        if token_row.revoked_at is not None:
            # Refresh token replay detected -> revoke all active sessions for this user.
            db.execute(
                update(RefreshTokenModel)
                .where(
                    RefreshTokenModel.user_id == token_row.user_id,
                    RefreshTokenModel.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
            record_backend_audit(
                db,
                actor_user_id=token_row.user_id,
                action="REFRESH_TOKEN_REPLAY",
                resource_type="refresh_token",
                resource_id=jti,
                outcome="REVOKED_ALL",
            )
            db.commit()
            raise AuthenticationError("Refresh token has already been rotated or revoked")

        if now > ensure_utc(token_row.expires_at):
            token_row.revoked_at = now
            db.commit()
            raise AuthenticationError("Refresh token expired")

        user = db.get(UserModel, payload["sub"])
        if user is None or user.status != "ACTIVE":
            raise AuthenticationError("User account is unavailable")

        new_tokens = self._issue_tokens(db, user)
        new_jti = self.decode_token(new_tokens.refresh_token, expected_type="refresh")["jti"]
        token_row.revoked_at = now
        token_row.replaced_by_jti = new_jti
        db.commit()
        return new_tokens

    def logout(self, db: Session, refresh_token: str) -> None:
        payload = self.decode_token(refresh_token, expected_type="refresh")
        jti = payload.get("jti")
        if jti:
            row = db.get(RefreshTokenModel, jti)
            if row is not None and row.revoked_at is None:
                row.revoked_at = utc_now()
                db.commit()
