"""Command line entry point: load a portfolio and print the rebalance.

Configuration (environment variables, all optional):
    PORTFOLIO_FILE         Portfolio JSON file (default: portfolio.json)
    REBALANCE_THRESHOLD    Tolerated drift per stock as a weight, e.g. 0.05 for
                           5 percentage points (default: 0 = always exact)
    MIN_TRADE_AMOUNT       Skip trades smaller than this amount (default: 0)
    MAX_PRICE_AGE_MINUTES  Refuse prices older than this (default: no limit)
    PRICE_SOURCE           "file" uses the prices in the JSON as they are;
                           "simulated" moves them forward with a realistic
                           random model (default: file)
    SIMULATION_DAYS        Trading days to simulate (default: 1)
    SIMULATION_VOLATILITY  Annual volatility of simulated prices (default: 0.30)
    SIMULATION_SEED        Integer seed for reproducible simulations

They can also be written in a ``.env`` file (see ``.env.example``); real
environment variables take precedence over it.

Environment variables hold *configuration* only; the portfolio *data*
(prices, holdings, cash, allocation) lives in the JSON file.
"""

from __future__ import annotations

import os
import sys
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Mapping, TextIO

from logic.loader import load_portfolio
from logic.price_simulator import PriceSimulator
from models.portfolio import Portfolio
from models.trade import Action
from models.validation import to_decimal

DEFAULT_PORTFOLIO_FILE = "portfolio.json"


def main(env: Mapping[str, str] | None = None, out: TextIO = sys.stdout) -> int:
    if env is None:
        env = {**read_dotenv(Path(".env")), **os.environ}
    try:
        return _run(env, out)
    except ValueError as error:  # includes file, stale price and config errors
        print(f"Error: {error}", file=out)
        return 1


def _run(env: Mapping[str, str], out: TextIO) -> int:
    path = env.get("PORTFOLIO_FILE") or DEFAULT_PORTFOLIO_FILE
    threshold = _decimal_setting(env, "REBALANCE_THRESHOLD", "0", 0, 1)
    min_trade = _decimal_setting(env, "MIN_TRADE_AMOUNT", "0", 0, None)
    max_age_minutes = _decimal_setting(env, "MAX_PRICE_AGE_MINUTES", None, 0, 60 * 24 * 365)
    if max_age_minutes == 0:
        raise ValueError("MAX_PRICE_AGE_MINUTES must be greater than 0 (leave it empty for no limit)")
    max_price_age = None if max_age_minutes is None else timedelta(minutes=float(max_age_minutes))
    source = (env.get("PRICE_SOURCE") or "file").strip().lower()
    if source not in ("file", "simulated"):
        raise ValueError(f"PRICE_SOURCE must be 'file' or 'simulated', got {source!r}")

    portfolio = load_portfolio(path)
    stocks = set(portfolio.holdings) | set(portfolio.allocation)

    print(f"Portfolio: {path}", file=out)
    if source == "simulated":
        _simulate_prices(env, stocks, out)

    trades = portfolio.rebalance(threshold, min_trade, max_price_age)

    print(f"Total value: ${portfolio.total_value():,.2f} (cash ${portfolio.cash:,.2f})", file=out)
    print(f"Threshold: {threshold * 100:.2f} points | Min trade: ${min_trade:,.2f}\n", file=out)
    _print_weights(portfolio, out)

    print("", file=out)
    if not trades:
        print("No trades needed: the portfolio is within its allocation.", file=out)
        return 0
    print("Suggested trades (execute sells first):", file=out)
    for trade in trades:
        print(f"  {trade}", file=out)
    sold = sum((t.amount for t in trades if t.action is Action.SELL), Decimal(0))
    bought = sum((t.amount for t in trades if t.action is Action.BUY), Decimal(0))
    print(f"\nCash after trades: ${portfolio.cash + sold - bought:,.2f}", file=out)
    return 0


def _simulate_prices(env: Mapping[str, str], stocks, out: TextIO) -> None:
    days = _decimal_setting(env, "SIMULATION_DAYS", "1", 1, 3650)
    if days != days.to_integral_value():
        raise ValueError("SIMULATION_DAYS must be a whole number")
    volatility = _decimal_setting(env, "SIMULATION_VOLATILITY", "0.30", 0, 2)
    raw_seed = (env.get("SIMULATION_SEED") or "").strip()
    try:
        seed = int(raw_seed) if raw_seed else None
    except ValueError:
        raise ValueError(f"SIMULATION_SEED must be an integer, got {raw_seed!r}") from None

    before = {stock: stock.current_price() for stock in stocks}
    simulator = PriceSimulator(volatility, seed=seed)
    simulator.simulate(stocks, days=int(days))

    print(f"Simulated prices ({int(days)} trading day(s), volatility {volatility * 100:.0f}%):", file=out)
    for stock in sorted(stocks, key=lambda s: s.symbol):
        old, new = before[stock], stock.current_price()
        print(f"  {stock.symbol:<6} {old:>10,.2f} -> {new:>10,.2f} ({(new / old - 1) * 100:+.2f}%)", file=out)
    print("", file=out)


def read_dotenv(path: Path) -> dict[str, str]:
    """Minimal .env parser (KEY=VALUE lines, # comments), to avoid dependencies."""
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def _decimal_setting(env, name, default, minimum, maximum) -> Decimal | None:
    """Read a numeric setting; an empty or missing value means ``default``."""
    raw = (env.get(name) or "").strip() or default
    if raw is None:
        return None
    try:
        value = to_decimal(raw, name)
    except ValueError:
        raise ValueError(f"{name} must be a number, got {raw!r}") from None
    if value < minimum or (maximum is not None and value > maximum):
        limits = f"between {minimum} and {maximum}" if maximum is not None else f">= {minimum}"
        raise ValueError(f"{name} must be {limits}, got {raw!r}")
    return value


def _print_weights(portfolio: Portfolio, out: TextIO) -> None:
    current = portfolio.current_weights()
    target = portfolio.allocation
    stocks = sorted(set(current) | set(target), key=lambda s: s.symbol)

    print(f"{'Stock':<8}{'Price':>12}{'Current':>10}{'Target':>10}{'Drift':>10}", file=out)
    for stock in stocks:
        now = current.get(stock, Decimal(0)) * 100
        goal = target.get(stock, Decimal(0)) * 100
        print(
            f"{stock.symbol:<8}{stock.current_price():>12,.2f}"
            f"{now:>9.2f}%{goal:>9.2f}%{now - goal:>+9.2f}%",
            file=out,
        )
    total = portfolio.total_value()
    if portfolio.cash and total:
        cash_weight = portfolio.cash / total * 100
        print(f"{'CASH':<8}{'':>12}{cash_weight:>9.2f}%{0:>9.2f}%{cash_weight:>+9.2f}%", file=out)


if __name__ == "__main__":
    sys.exit(main())
