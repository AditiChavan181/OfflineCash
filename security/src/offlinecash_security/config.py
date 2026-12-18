"""Configuration settings for OfflineCash Security module."""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class SecuritySettings(BaseSettings):
    """Centralized security policy parameters with safe defaults."""

    model_config = SettingsConfigDict(
        env_prefix="OFFLINECASH_SEC_",
        case_sensitive=False,
        extra="ignore",
    )

    # Cryptographic & Keystore settings
    domain_prefix: str = "OFFLINECASH:V1"
    pbkdf2_iterations: int = Field(default=600_000, ge=100_000)
    master_passphrase: str | None = Field(default=None, repr=False)
    admin_api_token: str | None = Field(default=None, repr=False)

    # Replay & clock-skew bounds (seconds)
    max_past_skew_seconds: int = Field(default=300, ge=0)
    max_future_skew_seconds: int = Field(default=60, ge=0)
    max_offline_tx_ttl_seconds: int = Field(default=7 * 24 * 3600, ge=60)
    attestation_challenge_ttl_seconds: int = Field(default=120, ge=10)

    # Allowance & offline caps (minor units, e.g., paise/cents)
    default_max_allowance_minor: int = Field(default=500_000, gt=0)
    default_max_tx_minor: int = Field(default=100_000, gt=0)

    # Fraud detection thresholds
    velocity_window_seconds: int = Field(default=300, ge=10)
    velocity_max_tx_count: int = Field(default=8, ge=2)
    structuring_ratio_threshold: float = Field(default=0.85, gt=0.5, lt=1.0)
    structuring_min_count: int = Field(default=3, ge=2)
    failure_burst_threshold: int = Field(default=3, ge=1)
    fraud_challenge_score: int = Field(default=40, ge=1, le=99)
    fraud_block_score: int = Field(default=75, ge=2, le=100)

    # Audit redaction keys
    redacted_fields: tuple[str, ...] = (
        "private_key",
        "private_key_b64",
        "privatekey",
        "priv_key",
        "passphrase",
        "password",
        "secret",
        "master_key",
        "seed",
        "pin",
        "api_key",
        "authorization",
        "bearer",
        "credential",
    )
