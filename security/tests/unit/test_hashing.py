"""Unit tests for canonical JSON serialization and domain-separated SHA-256."""

from datetime import datetime, timedelta, timezone

import pytest

from offlinecash_security.crypto.hashing import (
    canonical_json_bytes,
    constant_time_equals,
    domain_hash,
)
from offlinecash_security.exceptions import CanonicalizationError


def test_canonical_json_is_key_order_independent() -> None:
    a = {"b": 2, "a": 1, "nested": {"z": True, "y": "ok"}}
    b = {"nested": {"y": "ok", "z": True}, "a": 1, "b": 2}
    assert canonical_json_bytes(a) == canonical_json_bytes(b)


def test_canonical_json_normalizes_timezones_to_utc() -> None:
    utc_dt = datetime(2026, 12, 17, 10, 30, 0, tzinfo=timezone.utc)
    ist_dt = utc_dt.astimezone(timezone(timedelta(hours=5, minutes=30)))
    assert canonical_json_bytes({"ts": utc_dt}) == canonical_json_bytes({"ts": ist_dt})


def test_canonical_json_rejects_floats() -> None:
    with pytest.raises(CanonicalizationError):
        canonical_json_bytes({"amount": 12.34})


def test_domain_hash_separates_domains() -> None:
    payload = {"id": "tx-1", "amount": 100}
    assert domain_hash("OFFLINE_TX", payload) != domain_hash("OFFLINE_ALLOWANCE", payload)


def test_constant_time_equals() -> None:
    assert constant_time_equals("abc123", "abc123")
    assert not constant_time_equals("abc123", "abc124")
