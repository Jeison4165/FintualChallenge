"""Stock model.

A Stock is identified by its ticker symbol (e.g. "AAPL", "META") and knows its
last available market price and *when* that price was observed.

Design notes:
- Money is handled with ``Decimal`` instead of ``float`` to avoid binary
  floating point errors (0.1 + 0.2 != 0.3), which matter in financial code.
- Two Stock objects with the same symbol are considered the same asset, so the
  class is hashable by symbol and can be used as a dictionary key.
- The price timestamp exists because "last available price" may be old (market
  closed, data feed down). Trading on a stale price means trading on wrong
  information, so the rebalance can refuse prices older than a given age.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from models.validation import to_decimal, validate_symbol


class Stock:
    def __init__(
        self,
        symbol: str,
        price: Decimal | int | str,
        updated_at: datetime | None = None,
    ) -> None:
        """Create a stock with its last known price.

        ``updated_at`` is when that price was observed (timezone-aware).
        ``None`` means unknown: such a price is rejected by any rebalance that
        requires fresh prices.
        """
        self.symbol = validate_symbol(symbol)
        self._price = self._validate_price(price)
        self._updated_at = self._validate_timestamp(updated_at)

    def _validate_price(self, price: Decimal | int | str) -> Decimal:
        value = to_decimal(price, f"{self.symbol} price")
        if value <= 0:
            raise ValueError(f"Price must be positive, got {value}")
        return value

    @staticmethod
    def _validate_timestamp(at: datetime | None) -> datetime | None:
        if at is not None and not isinstance(at, datetime):
            raise TypeError(f"Price timestamp must be a datetime, got {at!r}")
        # Naive datetimes are ambiguous (which timezone?), so they are refused.
        if at is not None and at.tzinfo is None:
            raise ValueError("Price timestamp must be timezone-aware")
        return at

    def current_price(self) -> Decimal:
        """Return the last available price of the stock.

        In a real app this would query a market data provider; here the price
        is stored in memory and refreshed through ``update_price``.
        """
        return self._price

    @property
    def price_updated_at(self) -> datetime | None:
        """When the current price was observed, or None if unknown."""
        return self._updated_at

    def update_price(self, price: Decimal | int | str, at: datetime | None = None) -> None:
        """Record a new last available price (e.g. from a market data feed).

        ``at`` defaults to now: a price that just arrived is a fresh price.
        """
        self._price = self._validate_price(price)
        self._updated_at = self._validate_timestamp(at or datetime.now(timezone.utc))

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Stock) and other.symbol == self.symbol

    def __hash__(self) -> int:
        return hash(self.symbol)

    def __repr__(self) -> str:
        return f"Stock({self.symbol!r}, {self._price})"
