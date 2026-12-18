"""Canonical JSON serialization and domain-separated SHA-256 hashing."""

import hashlib
import hmac
import json
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel

from offlinecash_security.exceptions import CanonicalizationError

GENESIS_HASH = "0" * 64


def _normalize_value(value: Any) -> Any:
    """Recursively normalize Python/Pydantic objects for deterministic canonical JSON."""
    if value is None or isinstance(value, (bool, str, int)):
        # bool is a subclass of int in Python; both are allowed as exact primitives.
        return value
    if isinstance(value, float):
        raise CanonicalizationError(
            "Floating-point values are forbidden in canonical security payloads; use integer minor units."
        )
    if isinstance(value, Enum):
        return _normalize_value(value.value)
    if isinstance(value, datetime):
        dt = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    if isinstance(value, BaseModel):
        return _normalize_value(value.model_dump(mode="python"))
    if isinstance(value, dict):
        normalized: dict[str, Any] = {}
        for k, v in value.items():
            if not isinstance(k, str):
                raise CanonicalizationError(f"Canonical JSON keys must be str, got {type(k).__name__}")
            normalized[k] = _normalize_value(v)
        return normalized
    if isinstance(value, (list, tuple)):
        return [_normalize_value(item) for item in value]
    raise CanonicalizationError(f"Unsupported type in canonical payload: {type(value).__name__}")


def canonical_json_bytes(payload: Any) -> bytes:
    """Serialize payload into deterministic UTF-8 canonical JSON bytes."""
    normalized = _normalize_value(payload)
    encoded = json.dumps(
        normalized,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return encoded.encode("utf-8")


def sha256_hex(data: bytes) -> str:
    """Return lowercase hex-encoded SHA-256 digest."""
    return hashlib.sha256(data).hexdigest()


def domain_message(domain: str, payload: Any, *, prefix: str = "OFFLINECASH:V1") -> bytes:
    """Build domain-separated canonical bytes to prevent cross-protocol replay."""
    if not domain or ":" in domain:
        raise CanonicalizationError("Domain tag must be a non-empty identifier without ':'")
    header = f"{prefix}:{domain}:".encode("utf-8")
    return header + canonical_json_bytes(payload)


def domain_hash(domain: str, payload: Any, *, prefix: str = "OFFLINECASH:V1") -> str:
    """Compute domain-separated SHA-256 hex digest of payload."""
    return sha256_hex(domain_message(domain, payload, prefix=prefix))


def constant_time_equals(a: str | bytes, b: str | bytes) -> bool:
    """Compare two strings or byte sequences in constant time."""
    bytes_a = a.encode("utf-8") if isinstance(a, str) else a
    bytes_b = b.encode("utf-8") if isinstance(b, str) else b
    return hmac.compare_digest(bytes_a, bytes_b)
