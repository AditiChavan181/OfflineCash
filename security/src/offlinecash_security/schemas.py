"""Pydantic v2 schemas for OfflineCash security primitives, transactions, and verdicts."""

import re
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


def _validate_clean_identifier(value: str) -> str:
    if value != value.strip() or any(ord(ch) < 32 for ch in value):
        raise ValueError("Identifier must not have leading/trailing whitespace or control characters")
    if not value:
        raise ValueError("Identifier must not be empty")
    return value


def _validate_hex64(value: str) -> str:
    if not _HEX64_RE.fullmatch(value):
        raise ValueError("Hash must be a 64-character lowercase hexadecimal SHA-256 digest")
    return value


def ensure_utc(dt: datetime) -> datetime:
    """Normalize a datetime to timezone-aware UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class KeyRole(str, Enum):
    ISSUER = "ISSUER"
    DEVICE = "DEVICE"
    MERCHANT = "MERCHANT"
    AUDIT = "AUDIT"


class KeyStatus(str, Enum):
    ACTIVE = "ACTIVE"
    ROTATED = "ROTATED"
    REVOKED = "REVOKED"


class DeviceStatus(str, Enum):
    ACTIVE = "ACTIVE"
    QUARANTINED = "QUARANTINED"
    REVOKED = "REVOKED"


class DoubleSpendVerdict(str, Enum):
    CLEAR = "CLEAR"
    SUSPECT_HOLD = "SUSPECT_HOLD"
    CONFIRMED_DOUBLE_SPEND = "CONFIRMED_DOUBLE_SPEND"


class FraudAction(str, Enum):
    ALLOW = "ALLOW"
    CHALLENGE = "CHALLENGE"
    BLOCK_AND_QUARANTINE = "BLOCK_AND_QUARANTINE"


class RiskLevel(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class KeyMetadata(BaseModel):
    """Public metadata for a managed Ed25519 key (never includes private bytes)."""

    model_config = ConfigDict(extra="forbid")

    kid: str = Field(min_length=8, max_length=64)
    owner_id: str = Field(min_length=1, max_length=128)
    role: KeyRole
    public_key_b64: str = Field(min_length=32, max_length=128)
    status: KeyStatus = KeyStatus.ACTIVE
    created_at: datetime
    expires_at: datetime | None = None
    revoked_at: datetime | None = None
    revocation_reason: str | None = None
    replaced_by_kid: str | None = None

    @field_validator("created_at", "expires_at", "revoked_at", mode="after")
    @classmethod
    def _norm_dt(cls, value: datetime | None) -> datetime | None:
        return ensure_utc(value) if value is not None else None


class DeviceRecord(BaseModel):
    """Registered device bound to an Ed25519 public key and hardware fingerprint."""

    model_config = ConfigDict(extra="forbid")

    device_id: str = Field(min_length=3, max_length=128)
    wallet_id: str = Field(min_length=3, max_length=128)
    public_key_b64: str = Field(min_length=32, max_length=128)
    kid: str = Field(min_length=8, max_length=64)
    fingerprint_hash: str = Field(min_length=64, max_length=64)
    status: DeviceStatus = DeviceStatus.ACTIVE
    registered_at: datetime
    last_seen_at: datetime | None = None
    attestation_verified_at: datetime | None = None
    quarantine_reason: str | None = None
    is_rooted_or_tampered: bool = False

    @field_validator("device_id", "wallet_id", "kid", mode="after")
    @classmethod
    def _clean_ids(cls, value: str) -> str:
        return _validate_clean_identifier(value)

    @field_validator("fingerprint_hash", mode="after")
    @classmethod
    def _valid_fp(cls, value: str) -> str:
        return _validate_hex64(value)

    @field_validator("registered_at", "last_seen_at", "attestation_verified_at", mode="after")
    @classmethod
    def _norm_dt(cls, value: datetime | None) -> datetime | None:
        return ensure_utc(value) if value is not None else None


class DeviceAttestationChallenge(BaseModel):
    """One-time CSPRNG challenge issued to prove possession of a device key."""

    model_config = ConfigDict(extra="forbid")

    challenge_id: str
    device_id: str
    nonce_b64: str
    issued_at: datetime
    expires_at: datetime

    @field_validator("issued_at", "expires_at", mode="after")
    @classmethod
    def _norm_dt(cls, value: datetime) -> datetime:
        return ensure_utc(value)


class DeviceAttestationResponse(BaseModel):
    """Signed device attestation proof returned by the client device."""

    model_config = ConfigDict(extra="forbid")

    challenge_id: str
    device_id: str
    nonce_b64: str
    fingerprint_hash: str = Field(min_length=64, max_length=64)
    device_clock: datetime
    is_rooted_or_tampered: bool = False
    signature_b64: str = Field(min_length=64, max_length=256)

    @field_validator("device_clock", mode="after")
    @classmethod
    def _norm_dt(cls, value: datetime) -> datetime:
        return ensure_utc(value)


class OfflineAllowancePayload(BaseModel):
    """Canonical signed payload authorizing bounded offline spending for a wallet/device."""

    model_config = ConfigDict(extra="forbid")

    allowance_id: str = Field(min_length=6, max_length=128)
    wallet_id: str = Field(min_length=3, max_length=128)
    device_id: str = Field(min_length=3, max_length=128)
    allowance_epoch: StrictInt = Field(ge=1)
    currency: str = Field(default="INR", min_length=3, max_length=6)
    max_total_minor: StrictInt = Field(gt=0)
    max_tx_minor: StrictInt = Field(gt=0)
    issued_at: datetime
    expires_at: datetime
    issuer_kid: str = Field(min_length=8, max_length=64)

    @field_validator("allowance_id", "wallet_id", "device_id", "currency", "issuer_kid", mode="after")
    @classmethod
    def _clean_ids(cls, value: str) -> str:
        return _validate_clean_identifier(value)

    @field_validator("issued_at", "expires_at", mode="after")
    @classmethod
    def _norm_dt(cls, value: datetime) -> datetime:
        return ensure_utc(value)


class SignedOfflineAllowance(BaseModel):
    """Offline allowance certificate signed by the issuing authority."""

    model_config = ConfigDict(extra="forbid")

    payload: OfflineAllowancePayload
    signature_b64: str = Field(min_length=64, max_length=256)


class OfflineTransactionPayload(BaseModel):
    """Canonical payload for an offline P2P / merchant payment voucher."""

    model_config = ConfigDict(extra="forbid")

    tx_id: str = Field(min_length=8, max_length=128)
    wallet_id: str = Field(min_length=3, max_length=128)
    device_id: str = Field(min_length=3, max_length=128)
    recipient_id: str = Field(min_length=3, max_length=128)
    allowance_id: str = Field(min_length=6, max_length=128)
    allowance_epoch: StrictInt = Field(ge=1)
    spend_seq: StrictInt = Field(ge=1)
    amount_minor: StrictInt = Field(gt=0)
    currency: str = Field(default="INR", min_length=3, max_length=6)
    nonce: str = Field(min_length=16, max_length=128)
    prev_tx_hash: str = Field(min_length=64, max_length=64)
    created_at: datetime
    signer_kid: str = Field(min_length=8, max_length=64)

    @field_validator(
        "tx_id",
        "wallet_id",
        "device_id",
        "recipient_id",
        "allowance_id",
        "currency",
        "nonce",
        "signer_kid",
        mode="after",
    )
    @classmethod
    def _clean_ids(cls, value: str) -> str:
        return _validate_clean_identifier(value)

    @field_validator("prev_tx_hash", mode="after")
    @classmethod
    def _valid_prev_hash(cls, value: str) -> str:
        return _validate_hex64(value)

    @field_validator("created_at", mode="after")
    @classmethod
    def _norm_dt(cls, value: datetime) -> datetime:
        return ensure_utc(value)


class SignedOfflineTransaction(BaseModel):
    """Signed offline transaction accompanied by its authorizing allowance token."""

    model_config = ConfigDict(extra="forbid")

    payload: OfflineTransactionPayload
    signature_b64: str = Field(min_length=64, max_length=256)
    allowance: SignedOfflineAllowance


class FraudAssessment(BaseModel):
    """Structured fraud risk evaluation result."""

    model_config = ConfigDict(extra="forbid")

    score: int = Field(ge=0, le=100)
    risk_level: RiskLevel
    action: FraudAction
    triggered_rules: list[str] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)


class DoubleSpendAssessment(BaseModel):
    """Double-spending evaluation result during offline sync or validation."""

    model_config = ConfigDict(extra="forbid")

    verdict: DoubleSpendVerdict
    reason: str
    conflicting_tx_ids: list[str] = Field(default_factory=list)
    cumulative_spent_minor: int = Field(ge=0)
    allowance_limit_minor: int = Field(gt=0)


class VerificationResult(BaseModel):
    """Unified output of the SecurityEngine offline transaction verification pipeline."""

    model_config = ConfigDict(extra="forbid")

    accepted: bool
    tx_id: str
    tx_hash: str
    remaining_allowance_minor: int = Field(ge=0)
    double_spend: DoubleSpendAssessment
    fraud: FraudAssessment
    audit_entry_hash: str


class AuditLogEntry(BaseModel):
    """Tamper-evident hash-chained audit record."""

    model_config = ConfigDict(extra="forbid")

    seq: int = Field(ge=1)
    timestamp: datetime
    event_type: str = Field(min_length=2, max_length=64)
    actor_id: str = Field(min_length=1, max_length=128)
    outcome: str = Field(min_length=2, max_length=32)
    details: dict[str, Any] = Field(default_factory=dict)
    prev_entry_hash: str = Field(min_length=64, max_length=64)
    entry_hash: str = Field(min_length=64, max_length=64)

    @field_validator("timestamp", mode="after")
    @classmethod
    def _norm_dt(cls, value: datetime) -> datetime:
        return ensure_utc(value)
