"""Load a Portfolio from a JSON file.

This module plays the role a database repository would play in a real app: it
turns stored data into domain objects. Swapping JSON for a database later only
means writing another loader; ``models`` and ``logic.rebalance`` stay the same.

Expected format ("holdings" and "cash" are optional, the rest is required)::

    {
      "cash": "1000",
      "prices": {
        "META": {"price": "600", "updated_at": "2026-12-23T21:00:00Z"},
        "AAPL": "250"
      },
      "holdings":   {"META": "10",  "AAPL": "30"},
      "allocation": {"META": "0.4", "AAPL": "0.6"}
    }

A price is either a plain number (observation time unknown) or an object with
"price" and a timezone-aware ISO 8601 "updated_at".

Numbers may be written as JSON numbers or as strings. JSON numbers are parsed
directly into ``Decimal`` (never ``float``) to keep money calculations exact.
Adding a new market is just adding its symbol to "prices" and "allocation".
"""

from __future__ import annotations

import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from models.portfolio import Portfolio
from models.stock import Stock
from models.validation import to_decimal, validate_symbol


class PortfolioFileError(ValueError):
    """The portfolio file is missing, malformed or inconsistent."""


TOP_LEVEL_KEYS = {"cash", "prices", "holdings", "allocation"}
PRICE_KEYS = {"price", "updated_at"}


def load_portfolio(path: str | Path) -> Portfolio:
    path = Path(path)
    if not path.is_file():
        raise PortfolioFileError(f"Portfolio file not found: {path}")
    try:
        with path.open(encoding="utf-8") as file:
            data = json.load(
                file,
                parse_float=Decimal,
                parse_constant=_reject_constant,
                object_pairs_hook=_reject_duplicate_keys,
            )
    except UnicodeDecodeError:
        raise PortfolioFileError(f"{path} is not a UTF-8 text file") from None
    except json.JSONDecodeError as error:
        raise PortfolioFileError(f"Invalid JSON in {path}: {error}") from None
    except OSError as error:
        raise PortfolioFileError(f"Cannot read {path}: {error.strerror}") from None
    return portfolio_from_dict(data)


def _reject_constant(name: str) -> None:
    """Python's json accepts NaN/Infinity, which are not valid JSON numbers."""
    raise PortfolioFileError(f"Invalid number {name} in the JSON file")


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """json.load keeps the *last* value of a repeated key without warning.

    A file with "META" twice in "prices" is ambiguous, so it is refused.
    """
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise PortfolioFileError(f"Duplicated key {key!r} in the JSON file")
        result[key] = value
    return result


def portfolio_from_dict(data: Any) -> Portfolio:
    if not isinstance(data, dict):
        raise PortfolioFileError("The portfolio file must contain a JSON object")
    # Unknown keys are refused instead of ignored: a typo such as "holding"
    # would otherwise silently produce an empty portfolio.
    _reject_unknown_keys(data, TOP_LEVEL_KEYS, "the portfolio file")

    # One Stock object per symbol, shared by holdings and allocation, so a
    # price update is seen by both.
    stocks = _read_prices(data)
    holdings = _read_section(data, "holdings", required=False)
    allocation = _read_section(data, "allocation", required=True)
    cash = _to_decimal(data.get("cash", 0), "cash")

    for section_name, section in (("holdings", holdings), ("allocation", allocation)):
        missing = sorted(set(section) - set(stocks))
        if missing:
            raise PortfolioFileError(
                f"{section_name}: no price for {', '.join(missing)}"
            )

    try:
        return Portfolio(
            holdings={stocks[s]: shares for s, shares in holdings.items()},
            allocation={stocks[s]: weight for s, weight in allocation.items()},
            cash=cash,
        )
    except (ValueError, TypeError) as error:
        raise PortfolioFileError(str(error)) from None


def _read_prices(data: dict) -> dict[str, Stock]:
    stocks: dict[str, Stock] = {}
    for symbol, raw in _symbol_items(data, "prices", required=True):
        where = f"prices.{symbol}"
        updated_at = None
        if isinstance(raw, dict):
            _reject_unknown_keys(raw, PRICE_KEYS, where)
            if "price" not in raw:
                raise PortfolioFileError(f"{where}: missing 'price'")
            if "updated_at" in raw:
                updated_at = _to_datetime(raw["updated_at"], f"{where}.updated_at")
            raw = raw["price"]
        price = _to_decimal(raw, where)
        try:
            stocks[symbol] = Stock(symbol, price, updated_at)
        except (ValueError, TypeError) as error:
            raise PortfolioFileError(f"{where}: {error}") from None
    return stocks


def _read_section(data: dict, name: str, required: bool) -> dict[str, Decimal]:
    """Read a {symbol: number} section."""
    return {
        symbol: _to_decimal(value, f"{name}.{symbol}")
        for symbol, value in _symbol_items(data, name, required)
    }


def _symbol_items(data: dict, name: str, required: bool) -> list[tuple[str, Any]]:
    """Validate a {symbol: value} section and normalize its symbols."""
    if name not in data:
        if required:
            raise PortfolioFileError(f"Missing required section '{name}'")
        return []
    section = data[name]
    if not isinstance(section, dict):
        raise PortfolioFileError(f"'{name}' must be an object of symbol -> value")

    items: dict[str, Any] = {}
    for raw_symbol, value in section.items():
        try:
            symbol = validate_symbol(raw_symbol)
        except ValueError as error:
            raise PortfolioFileError(f"{name}: {error}") from None
        if symbol in items:
            raise PortfolioFileError(f"{name}: duplicated symbol {symbol}")
        items[symbol] = value
    return list(items.items())


def _reject_unknown_keys(data: dict, allowed: set[str], where: str) -> None:
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise PortfolioFileError(
            f"Unknown key(s) in {where}: {', '.join(unknown)} "
            f"(allowed: {', '.join(sorted(allowed))})"
        )


def _to_decimal(value: Any, where: str) -> Decimal:
    # Same rules as the models (see models.validation); JSON floats were
    # already parsed as Decimal, so they are accepted here.
    try:
        return to_decimal(value, where)
    except (TypeError, ValueError) as error:
        raise PortfolioFileError(str(error)) from None


def _to_datetime(value: Any, where: str) -> datetime:
    if not isinstance(value, str):
        raise PortfolioFileError(f"{where}: expected an ISO 8601 string")
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        raise PortfolioFileError(f"{where}: invalid date {value!r}") from None
    if moment.tzinfo is None:
        raise PortfolioFileError(f"{where}: must include a timezone, e.g. 'Z'")
    return moment
