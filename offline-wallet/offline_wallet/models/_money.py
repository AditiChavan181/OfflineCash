"""Shared validation helpers for monetary values and UTC timestamps."""

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

MONEY_QUANT = Decimal("0.01")


def normalize_money(value: Decimal | int | str, *, allow_zero: bool = True) -> Decimal:
    """Validate and quantize a monetary amount to 2 decimal places without float drift."""
    if isinstance(value, bool):
        raise ValueError("Monetary amount cannot be a boolean")
    if isinstance(value, float):
        raise ValueError("Float is not permitted for monetary amounts; use Decimal, int, or str")
    try:
        dec = Decimal(str(value)) if not isinstance(value, Decimal) else value
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Invalid monetary amount: {value!r}") from exc

    if not dec.is_finite():
        raise ValueError("Monetary amount must be finite")

    # Reject excess precision beyond 2 decimal places unless trailing zeros
    if dec.as_tuple().exponent < -2 and dec != dec.quantize(MONEY_QUANT):
        raise ValueError(f"Monetary amount {dec} exceeds 2 decimal places")

    quantized = dec.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)
    if allow_zero:
        if quantized < Decimal("0.00"):
            raise ValueError("Monetary amount cannot be negative")
    else:
        if quantized <= Decimal("0.00"):
            raise ValueError("Monetary amount must be greater than zero")
    return quantized


def ensure_utc(dt: datetime | None) -> datetime | None:
    """Ensure a datetime is timezone-aware UTC."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def utc_now() -> datetime:
    """Return the current timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)
