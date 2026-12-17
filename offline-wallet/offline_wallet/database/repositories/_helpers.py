"""Shared SQLite serialization helpers for repositories."""

from datetime import datetime
from decimal import Decimal
import json
from typing import Any, Optional

from offline_wallet.models._money import ensure_utc, normalize_money


def fmt_money(value: Decimal | int | str) -> str:
    """Format a monetary amount as a normalized 2-decimal string."""
    return f"{normalize_money(value, allow_zero=True):.2f}"


def fmt_dt(dt: Optional[datetime]) -> Optional[str]:
    """Serialize a datetime as an ISO-8601 UTC string."""
    if dt is None:
        return None
    normalized = ensure_utc(dt)
    assert normalized is not None
    return normalized.isoformat()


def parse_dt(raw: Optional[str]) -> Optional[datetime]:
    """Parse an ISO-8601 timestamp string into a UTC datetime."""
    if raw is None:
        return None
    return ensure_utc(datetime.fromisoformat(raw))


def dump_json(data: Any) -> str:
    """Serialize JSON-compatible data consistently."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"))
