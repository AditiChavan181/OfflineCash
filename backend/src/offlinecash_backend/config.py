"""Application configuration with PostgreSQL-first validation and fail-closed secrets."""

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class BackendSettings(BaseSettings):
    """Centralized settings for Offline Cash Backend (Person 1)."""

    model_config = SettingsConfigDict(
        env_prefix="OFFLINECASH_",
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    env: str = "development"
    app_name: str = "Offline Cash Backend"
    debug: bool = False

    # Primary PostgreSQL database
    database_url: str = Field(
        default="postgresql+psycopg://offlinecash:offlinecash_dev_password@localhost:5432/offlinecash"
    )
    allow_non_postgres_for_tests: bool = False
    db_echo: bool = False
    db_pool_size: int = Field(default=10, ge=1, le=100)
    db_max_overflow: int = Field(default=20, ge=0, le=100)

    # JWT authentication settings
    jwt_secret_key: str | None = Field(default=None, repr=False)
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = Field(default=30, ge=1, le=1440)
    refresh_token_expire_days: int = Field(default=7, ge=1, le=90)

    # Financial policy defaults
    default_currency: str = Field(default="INR", min_length=3, max_length=6)
    default_issuer_owner_id: str = "offlinecash-backend-issuer"
    bank_provider: str = "mock"
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:4173",
            "http://127.0.0.1:4173",
        ]
    )

    @field_validator("database_url", mode="after")
    @classmethod
    def _validate_postgres_url(cls, value: str, info) -> str:
        # Enforced cleanly via validate_runtime() as well; keep normalized here.
        return value.strip()

    def validate_runtime(self) -> None:
        """Fail closed if database URL or required secrets are unsafe."""
        if not self.allow_non_postgres_for_tests and not self.database_url.startswith("postgresql"):
            raise ValueError(
                "OFFLINECASH_DATABASE_URL must be a PostgreSQL connection string (e.g. postgresql+psycopg://...)"
            )
        if not self.jwt_secret_key or len(self.jwt_secret_key.strip()) < 32:
            raise ValueError(
                "OFFLINECASH_JWT_SECRET_KEY must be configured with at least 32 non-whitespace characters"
            )
