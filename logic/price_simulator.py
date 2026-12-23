"""Realistic price simulation (Geometric Brownian Motion).

Why not just ``random.uniform``?
--------------------------------
A random price ignores where the stock is today: a stock at $2000 could
"jump" to $100. Real prices move in *percentages of their current value*, and
those daily percentages are usually small (around +-1-3% for a large stock).

Geometric Brownian Motion (GBM) is the standard model for this (it is the
basis of Black-Scholes). Each step multiplies the current price by a random
factor:

    S_next = S * exp((mu - sigma^2 / 2) * dt + sigma * sqrt(dt) * Z)

- ``S``     current price
- ``mu``    expected annual return (drift), e.g. 0.07 = 7% per year
- ``sigma`` annual volatility, e.g. 0.30 = 30% per year (a typical big tech
            stock; an index fund is closer to 0.15)
- ``dt``    elapsed time in years (1 trading day = 1/252)
- ``Z``     a standard normal random number

Properties that make it "logical":
- The move is relative: a $2000 stock and a $20 stock move by similar
  *percentages*.
- ``exp(...)`` is always positive, so a price can never become zero or negative.
- With sigma = 30%, one day's typical move is 30% / sqrt(252) ~= 1.9%. Going
  from $2000 to $100 in a day would need Z ~= -160, which in practice never
  happens.

Limitations (fine for a simulation, worth knowing): real markets have fatter
tails (crashes are more frequent than GBM predicts), gaps at the open and
volatility that changes over time.
"""

from __future__ import annotations

import math
import random
from datetime import datetime
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Iterable

from models.stock import Stock

TRADING_DAYS_PER_YEAR = 252
CENT = Decimal("0.01")


class PriceSimulator:
    def __init__(
        self,
        annual_volatility: Decimal | str = Decimal("0.30"),
        annual_drift: Decimal | str = Decimal("0.07"),
        seed: int | None = None,
    ) -> None:
        """``seed`` makes the simulation reproducible (same seed, same prices)."""
        self.volatility = Decimal(annual_volatility)
        self.drift = Decimal(annual_drift)
        if not self.volatility.is_finite() or not 0 <= self.volatility <= 2:
            raise ValueError("Annual volatility must be between 0 and 2 (0% - 200%)")
        if not self.drift.is_finite() or not -1 <= self.drift <= 1:
            raise ValueError("Annual drift must be between -1 and 1 (-100% - 100%)")
        self._random = random.Random(seed)

    def next_price(self, price: Decimal, days: int = 1) -> Decimal:
        """Simulate the price ``days`` trading days after ``price``.

        One GBM step with dt = days/252 is statistically equivalent to
        ``days`` consecutive daily steps, so a single draw is enough.
        """
        if days < 1:
            raise ValueError("Days must be at least 1")
        if price <= 0:
            raise ValueError("Price must be positive")
        # math works in float; the result is converted back to Decimal cents.
        dt = days / TRADING_DAYS_PER_YEAR
        sigma = float(self.volatility)
        mu = float(self.drift)
        z = self._random.gauss(0, 1)
        factor = math.exp((mu - sigma**2 / 2) * dt + sigma * math.sqrt(dt) * z)
        new_price = (price * Decimal(repr(factor))).quantize(CENT, ROUND_HALF_EVEN)
        return max(new_price, CENT)  # a quoted price is at least one cent

    def simulate(self, stocks: Iterable[Stock], days: int = 1, now: datetime | None = None) -> None:
        """Move every stock's price forward and stamp it as freshly updated.

        Stocks are processed in symbol order so that a given seed always
        produces the same prices, whatever the iteration order of the input.
        """
        for stock in sorted(stocks, key=lambda s: s.symbol):
            stock.update_price(self.next_price(stock.current_price(), days), at=now)
