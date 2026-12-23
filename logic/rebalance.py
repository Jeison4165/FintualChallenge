"""Rebalance algorithm.

Given what a portfolio holds (shares + cash) and what it is aiming for,
compute which stocks should be sold and which should be bought.

Thinking process
----------------
1. Safety first: if fresh prices are required (``max_price_age``), refuse to
   work with any price that is too old, has no timestamp or is dated in the
   future. A suggestion based on yesterday's price can be badly wrong.

2. The allocation is defined by *market value*, so the portfolio is valued at
   current prices, including uninvested cash:
       total = sum(shares_i * price_i) + cash
   and the money each stock *should* have is:
       target_i = weight_i * total
   (the allocation adds up to 1, so the goal is to have all cash invested).

3. Cash first: selling has costs (fees, spread, taxes), so available cash is
   used before selling anything. It is spread among the *underweight* stocks
   in proportion to how far below target each one is:
       deficit_i = max(0, target_i - value_i)
       buy_i     = cash * deficit_i / sum(deficits)
   Since sum(deficits) = cash + sum(surpluses) >= cash, no stock is ever
   pushed above its target by this step.

4. Hybrid policy (``threshold``): after investing the cash, if no stock
   deviates from its target weight by more than ``threshold``, the buy-only
   trades are enough. Otherwise a *full* rebalance is done: every stock goes
   back to its exact target, selling the overweight ones:
       delta_i = target_i - value_i     (> 0 BUY, < 0 SELL)
   A stock held but not in the allocation has target 0 and is sold
   completely; an allocated stock not held yet is bought from scratch.
   With threshold 0 and no cash this is a plain exact rebalance.

5. Minimum trade (``min_trade_amount``): tiny trades cost more than the drift
   they fix, so trades below this amount are dropped. Dropping a sell removes
   money the buys were counting on, so if buys exceed (cash + sells) they are
   scaled down proportionally and re-filtered. Whatever is not used stays as
   cash.

6. Sells are listed before buys, which is the order in which they should be
   executed (sells fund the buys).

Note: rebalancing is intentionally contrarian. It sells what went up and buys
what went down, because its goal is to keep the risk level the investor chose,
not to predict the market. Deciding a *different* target (e.g. following a
trend) is a strategy concern that belongs outside this function.

Assumptions
-----------
- Fractional shares are allowed (common in modern brokers/apps).
- Transaction costs are not modeled beyond the minimum trade amount.
- The function is pure: it does not modify its inputs.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import TYPE_CHECKING, Mapping

from models.trade import Action, Trade

if TYPE_CHECKING:
    from models.stock import Stock

ZERO = Decimal(0)
# Small allowance for clock differences between the data feed and this machine.
FUTURE_TOLERANCE = timedelta(minutes=1)


class StalePriceError(ValueError):
    """At least one price is too old (or undated) to rebalance safely."""


def calculate_rebalance(
    holdings: Mapping["Stock", Decimal],
    allocation: Mapping["Stock", Decimal],
    cash: Decimal = ZERO,
    threshold: Decimal = ZERO,
    min_trade_amount: Decimal = ZERO,
    max_price_age: timedelta | None = None,
    now: datetime | None = None,
) -> list[Trade]:
    _validate_parameters(cash, threshold, min_trade_amount, max_price_age)

    stocks = set(holdings) | set(allocation)
    if max_price_age is not None:
        _check_price_freshness(stocks, max_price_age, now or datetime.now(timezone.utc))

    # Read every price once, so the whole calculation uses a consistent
    # snapshot even if prices are being updated concurrently.
    prices = {stock: stock.current_price() for stock in stocks}
    values = {stock: holdings.get(stock, ZERO) * prices[stock] for stock in stocks}
    total = sum(values.values(), ZERO) + cash
    if total == 0:
        return []
    targets = {stock: allocation.get(stock, ZERO) * total for stock in stocks}

    # Step 3: invest the cash in underweight stocks, without selling.
    cash_buys = _distribute_cash(values, targets, cash)
    after_cash = {s: values[s] + cash_buys.get(s, ZERO) for s in stocks}

    # Step 4: is that enough, or is a full rebalance needed?
    if _exceeds_threshold(after_cash, targets, total, threshold):
        deltas = {s: targets[s] - values[s] for s in stocks}
    else:
        deltas = cash_buys

    sells, buys = _to_trades(deltas, holdings, allocation, prices)

    # Step 5: drop trades that are too small to be worth it.
    if min_trade_amount > 0:
        sells, buys = _apply_min_trade(sells, buys, cash, min_trade_amount, prices)

    return sells + buys


def _validate_parameters(
    cash: Decimal,
    threshold: Decimal,
    min_trade_amount: Decimal,
    max_price_age: timedelta | None,
) -> None:
    if cash < 0:
        raise ValueError("Cash cannot be negative")
    if not 0 <= threshold <= 1:
        raise ValueError(f"Threshold must be between 0 and 1, got {threshold}")
    if min_trade_amount < 0:
        raise ValueError("Minimum trade amount cannot be negative")
    if max_price_age is not None:
        if not isinstance(max_price_age, timedelta):
            raise TypeError(f"Maximum price age must be a timedelta, got {max_price_age!r}")
        if max_price_age <= timedelta(0):
            raise ValueError("Maximum price age must be positive")


def _check_price_freshness(stocks, max_age: timedelta, now: datetime) -> None:
    stale = []
    for stock in sorted(stocks, key=lambda s: s.symbol):
        updated_at = stock.price_updated_at
        if updated_at is None:
            stale.append(f"{stock.symbol} (no timestamp)")
        elif updated_at - now > FUTURE_TOLERANCE:
            # A price "from the future" is corrupted data (or a wrong clock).
            stale.append(f"{stock.symbol} (timestamp in the future: {updated_at.isoformat()})")
        elif now - updated_at > max_age:
            stale.append(f"{stock.symbol} (updated {updated_at.isoformat()})")
    if stale:
        raise StalePriceError(
            f"Prices older than {max_age} cannot be used: {', '.join(stale)}"
        )


def _distribute_cash(values, targets, cash: Decimal) -> dict:
    """Split ``cash`` among underweight stocks, proportionally to their deficit."""
    if cash == 0:
        return {}
    deficits = {s: targets[s] - values[s] for s in values if targets[s] > values[s]}
    total_deficit = sum(deficits.values(), ZERO)
    if total_deficit == 0:
        return {}
    return {s: cash * deficit / total_deficit for s, deficit in deficits.items()}


def _exceeds_threshold(values, targets, total: Decimal, threshold: Decimal) -> bool:
    """True if any stock's weight differs from its target by more than ``threshold``."""
    return any(abs(values[s] - targets[s]) / total > threshold for s in values)


def _to_trades(deltas, holdings, allocation, prices) -> tuple[list[Trade], list[Trade]]:
    """Turn money deltas into share-based trades, sorted by symbol."""
    sells: list[Trade] = []
    buys: list[Trade] = []
    for stock in sorted(deltas, key=lambda s: s.symbol):
        delta = deltas[stock]
        if delta == 0:
            continue
        if delta < 0 and stock not in allocation:
            # Leaving the allocation: sell the exact number of shares held,
            # avoiding a rounding leftover from dividing money by price.
            shares = holdings[stock]
        else:
            shares = abs(delta) / prices[stock]
        trade = _make_trade(stock, Action.BUY if delta > 0 else Action.SELL, shares, prices)
        (buys if delta > 0 else sells).append(trade)
    return sells, buys


def _apply_min_trade(sells, buys, cash, min_amount, prices):
    sells = [t for t in sells if t.amount >= min_amount]
    buys = [t for t in buys if t.amount >= min_amount]

    available = cash + sum((t.amount for t in sells), ZERO)
    needed = sum((t.amount for t in buys), ZERO)
    if needed > available:
        # Some sells were dropped and buys can no longer be fully funded.
        factor = available / needed
        stocks = {s.symbol: s for s in prices}
        buys = [
            _make_trade(stocks[t.symbol], Action.BUY, t.shares * factor, prices)
            for t in buys
        ]
        # Dropping a buy only frees money, so this cannot underfund anything.
        buys = [t for t in buys if t.amount >= min_amount]
    return sells, buys


def _make_trade(stock, action: Action, shares: Decimal, prices) -> Trade:
    return Trade(stock.symbol, action, shares, shares * prices[stock])
