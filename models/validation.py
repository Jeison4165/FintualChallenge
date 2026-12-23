"""Shared input validation for numbers and ticker symbols.

Every entry point (the classes, the JSON loader, the CLI) goes through these
helpers, so the same value is accepted or rejected everywhere with the same
message.

Rules for numbers:
- Accepted types: ``Decimal``, ``int`` and numeric strings ("12.5", "1e3").
- ``float`` is rejected: it cannot represent most decimals exactly
  (0.1 becomes 0.1000000000000000055...), which is unacceptable for money.
  Write the number as a string instead.
- ``bool`` is rejected even though Python treats True as 1.
- NaN, Infinity and absurdly large values (>= 10^15) are rejected: no price,
  quantity or amount in this domain is that large, and they would overflow
  later calculations.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

MAX_ABS_VALUE = Decimal(10) ** 15

# Plain decimal notation with optional exponent. Stricter than Decimal(),
# which also accepts things like "1_000", "NaN" or "Infinity".
_NUMBER = re.compile(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?")

# Ticker: letters/digits, optionally with "." or "-" (BRK.B, RDS-A), 1-10 chars.
_SYMBOL = re.compile(r"[A-Z0-9][A-Z0-9.\-]{0,9}")


def to_decimal(value: Any, field: str) -> Decimal:
    """Convert ``value`` to a finite Decimal, or raise TypeError/ValueError."""
    if isinstance(value, bool):
        raise TypeError(f"{field}: expected a number, got {value!r}")
    if isinstance(value, float):
        raise TypeError(
            f"{field}: float is not accepted for money, write it as a string "
            f"(e.g. '{value}') or a Decimal"
        )
    if isinstance(value, str):
        text = value.strip()
        if not _NUMBER.fullmatch(text):
            raise ValueError(f"{field}: invalid number {value!r}")
        value = text
    elif not isinstance(value, (Decimal, int)):
        raise TypeError(f"{field}: expected a number, got {value!r}")

    try:
        number = Decimal(value)
    except InvalidOperation:  # pragma: no cover - guarded by the regex above
        raise ValueError(f"{field}: invalid number {value!r}") from None
    if not number.is_finite():
        raise ValueError(f"{field}: invalid number {value!r}")
    if abs(number) >= MAX_ABS_VALUE:
        raise ValueError(f"{field}: value too large ({value})")
    return number


def validate_symbol(symbol: Any) -> str:
    """Normalize a ticker symbol (trim + uppercase) and check its format."""
    if not isinstance(symbol, str):
        raise TypeError(f"Stock symbol must be a string, got {symbol!r}")
    normalized = symbol.strip().upper()
    if not normalized:
        raise ValueError("Stock symbol cannot be empty")
    if not _SYMBOL.fullmatch(normalized):
        raise ValueError(
            f"Invalid stock symbol {symbol!r}: use 1-10 letters or digits, "
            "optionally with '.' or '-' (e.g. AAPL, BRK.B)"
        )
    return normalized
