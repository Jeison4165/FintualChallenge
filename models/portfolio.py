"""Portfolio model.

A Portfolio has:

- ``holdings``: the stocks it currently owns and how many shares of each.
- ``cash``: money not invested yet (e.g. a recent deposit).
- ``allocation``: the target distribution it aims for, as weights by market
  value (e.g. {META: 0.4, AAPL: 0.6} means 40% of the portfolio's *value*
  should be in META, not 40% of the number of shares). The allocation covers
  the whole portfolio, so the target is to have all cash invested.

The Portfolio is responsible for keeping that data consistent (validation).
The rebalance math lives in ``logic.rebalance`` so it stays a pure, easily
testable function, and the model only delegates to it.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Mapping

from models.stock import Stock
from models.trade import Trade
from models.validation import to_decimal


class Portfolio:
    def __init__(
        self,
        holdings: Mapping[Stock, Decimal | int | str] | None = None,
        allocation: Mapping[Stock, Decimal | int | str] | None = None,
        cash: Decimal | int | str = 0,
    ) -> None:
        self._holdings: dict[Stock, Decimal] = {}
        self._allocation: dict[Stock, Decimal] = {}
        cash = to_decimal(cash, "cash")
        if cash < 0:
            raise ValueError(f"Cash cannot be negative, got {cash}")
        self._cash = cash
        for stock, shares in (holdings or {}).items():
            self.set_holding(stock, shares)
        if allocation:
            self.set_allocation(allocation)

    # ---- holdings and cash ----------------------------------------------

    @property
    def holdings(self) -> dict[Stock, Decimal]:
        """Copy of the current holdings (stock -> shares)."""
        return dict(self._holdings)

    def set_holding(self, stock: Stock, shares: Decimal | int | str) -> None:
        """Set how many shares of ``stock`` the portfolio owns.

        Fractional shares are allowed, as most modern investment apps support
        them. Setting 0 removes the position.
        """
        self._check_stock(stock, against=(self._holdings, self._allocation))
        shares = to_decimal(shares, f"{stock.symbol} shares")
        if shares < 0:
            raise ValueError(f"{stock.symbol} shares: short positions are not supported")
        if shares == 0:
            self._holdings.pop(stock, None)
        else:
            self._holdings[stock] = shares

    @property
    def cash(self) -> Decimal:
        return self._cash

    def deposit(self, amount: Decimal | int | str) -> None:
        """Add money to the portfolio; the next rebalance will invest it."""
        amount = to_decimal(amount, "deposit")
        if amount <= 0:
            raise ValueError(f"Deposit must be positive, got {amount}")
        self._cash += amount

    @staticmethod
    def _check_stock(stock: Stock, against) -> None:
        """Reject non-Stock keys and a second, different object for a known symbol.

        Two Stock("META") objects compare equal, but each has its own price.
        Mixing them would make holdings and allocation see different prices,
        so the portfolio requires a single object per symbol.
        """
        if not isinstance(stock, Stock):
            raise TypeError(f"Expected a Stock, got {stock!r}")
        for collection in against:
            for known in collection:
                if known == stock and known is not stock:
                    raise ValueError(
                        f"{stock.symbol} is already in the portfolio as another Stock "
                        "object; reuse the same object so there is a single price"
                    )

    def invested_value(self) -> Decimal:
        return sum(
            (shares * stock.current_price() for stock, shares in self._holdings.items()),
            Decimal(0),
        )

    def total_value(self) -> Decimal:
        return self.invested_value() + self._cash

    def current_weights(self) -> dict[Stock, Decimal]:
        """Actual distribution of the portfolio by market value.

        Weights are relative to the total value *including cash*, so with cash
        they add up to less than 1 (the rest is the cash weight).
        """
        total = self.total_value()
        if total == 0:
            return {}
        return {
            stock: shares * stock.current_price() / total
            for stock, shares in self._holdings.items()
        }

    # ---- allocation -----------------------------------------------------

    @property
    def allocation(self) -> dict[Stock, Decimal]:
        """Copy of the target allocation (stock -> weight)."""
        return dict(self._allocation)

    def set_allocation(self, allocation: Mapping[Stock, Decimal | int | str]) -> None:
        """Replace the target allocation.

        Weights must be non-negative and add up to exactly 1 (100%). This is
        where a strategy layer (e.g. a momentum model deciding that META should
        go from 40% to 20%) would plug in: it changes the target, and the
        rebalance then computes how to reach it.
        """
        weights: dict[Stock, Decimal] = {}
        for stock, weight in allocation.items():
            self._check_stock(stock, against=(self._holdings,))
            weights[stock] = to_decimal(weight, f"{stock.symbol} weight")
        if not weights:
            raise ValueError("Allocation cannot be empty")
        negative = sorted(s.symbol for s, w in weights.items() if w < 0)
        if negative:
            raise ValueError(f"Allocation weights cannot be negative: {', '.join(negative)}")
        total = sum(weights.values(), Decimal(0))
        if total != 1:
            # Exact on purpose: with Decimal, "0.3333" x 3 = 0.9999 is a real
            # gap of 0.01% of the portfolio, not a rounding artifact.
            raise ValueError(
                f"Allocation weights must add up to exactly 1, got {total} "
                f"(difference {1 - total})"
            )
        self._allocation = {stock: w for stock, w in weights.items() if w > 0}

    # ---- rebalance ------------------------------------------------------

    def rebalance(
        self,
        threshold: Decimal | int | str = 0,
        min_trade_amount: Decimal | int | str = 0,
        max_price_age: timedelta | None = None,
        now: datetime | None = None,
    ) -> list[Trade]:
        """Return the trades needed to match the target allocation.

        - ``threshold``: tolerated drift per stock, as a weight (e.g.
          ``Decimal("0.05")`` = 5 percentage points). Default 0 = exact.
        - ``min_trade_amount``: trades smaller than this amount of money are
          skipped, since their cost would exceed their benefit.
        - ``max_price_age``: refuse to rebalance (``StalePriceError``) if any
          price is older than this, or has no timestamp.
        - ``now``: reference time for the age check (defaults to now).

        See ``logic.rebalance`` for the full algorithm. The method does not
        modify the portfolio: it only suggests trades.
        """
        # Imported here because logic depends on models (Trade): a top-level
        # import would be circular.
        from logic.rebalance import calculate_rebalance

        if not self._allocation:
            raise ValueError("Portfolio has no target allocation")
        return calculate_rebalance(
            self._holdings,
            self._allocation,
            cash=self._cash,
            threshold=to_decimal(threshold, "threshold"),
            min_trade_amount=to_decimal(min_trade_amount, "min_trade_amount"),
            max_price_age=max_price_age,
            now=now,
        )
