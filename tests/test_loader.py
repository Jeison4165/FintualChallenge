import json
import tempfile
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from logic.loader import PortfolioFileError, load_portfolio, portfolio_from_dict
from models import Action, Trade

VALID = {
    "prices": {"META": "600", "AAPL": "250", "MSFT": "450"},
    "holdings": {"META": "10", "AAPL": "30"},
    "allocation": {"META": "0.3", "AAPL": "0.5", "MSFT": "0.2"},
}


class LoaderTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)

    def write(self, content: str) -> Path:
        path = Path(self._dir.name) / "portfolio.json"
        path.write_text(content, encoding="utf-8")
        return path

    def test_loads_portfolio_and_rebalances_with_a_new_market(self):
        portfolio = load_portfolio(self.write(json.dumps(VALID)))

        self.assertEqual(portfolio.total_value(), Decimal(13500))
        # MSFT is in the allocation but not held: it is bought from scratch.
        self.assertEqual(
            portfolio.rebalance(),
            [
                Trade("AAPL", Action.SELL, Decimal(3), Decimal(750)),
                Trade("META", Action.SELL, Decimal("3.25"), Decimal(1950)),
                Trade("MSFT", Action.BUY, Decimal(6), Decimal(2700)),
            ],
        )

    def test_json_numbers_are_parsed_as_decimal_not_float(self):
        path = self.write(
            '{"prices": {"A": 10.1, "B": 20}, "allocation": {"A": 0.1, "B": 0.9}}'
        )
        portfolio = load_portfolio(path)
        weights = {s.symbol: w for s, w in portfolio.allocation.items()}
        self.assertEqual(weights, {"A": Decimal("0.1"), "B": Decimal("0.9")})

    def test_symbols_are_normalized(self):
        data = {"prices": {" meta ": 10}, "holdings": {"Meta": 1}, "allocation": {"META": 1}}
        portfolio = portfolio_from_dict(data)
        self.assertEqual([s.symbol for s in portfolio.holdings], ["META"])

    def test_holdings_are_optional(self):
        portfolio = portfolio_from_dict({"prices": {"META": 10}, "allocation": {"META": 1}})
        self.assertEqual(portfolio.holdings, {})

    def test_cash_and_dated_prices(self):
        data = {
            "cash": "1000",
            "prices": {
                "META": {"price": "600", "updated_at": "2026-12-23T21:00:00Z"},
                "AAPL": "250",
            },
            "allocation": {"META": "0.4", "AAPL": "0.6"},
        }
        portfolio = portfolio_from_dict(data)
        stocks = {s.symbol: s for s in portfolio.allocation}

        self.assertEqual(portfolio.cash, Decimal(1000))
        self.assertEqual(
            stocks["META"].price_updated_at,
            datetime(2026, 12, 23, 21, 0, tzinfo=timezone.utc),
        )
        self.assertIsNone(stocks["AAPL"].price_updated_at)

    def test_file_errors(self):
        with self.assertRaisesRegex(PortfolioFileError, "not found"):
            load_portfolio(Path(self._dir.name) / "missing.json")
        with self.assertRaisesRegex(PortfolioFileError, "Invalid JSON"):
            load_portfolio(self.write("{not json"))

    def test_invalid_content(self):
        cases = {
            "JSON object": [],
            "Missing required section 'prices'": {"allocation": {"META": 1}},
            "Missing required section 'allocation'": {"prices": {"META": 1}},
            "must be an object": {"prices": ["META"], "allocation": {"META": 1}},
            "no price for MSFT": {"prices": {"META": 1}, "allocation": {"META": 1, "MSFT": 0}},
            "expected a number": {"prices": {"META": True}, "allocation": {"META": 1}},
            "invalid number": {"prices": {"META": "abc"}, "allocation": {"META": 1}},
            "duplicated symbol": {"prices": {"META": 1, "meta": 2}, "allocation": {"META": 1}},
            "Price must be positive": {"prices": {"META": 0}, "allocation": {"META": 1}},
            "must add up to exactly 1": {"prices": {"META": 1}, "allocation": {"META": "0.5"}},
            "Cash cannot be negative": {"cash": -5, "prices": {"META": 1}, "allocation": {"META": 1}},
            "missing 'price'": {"prices": {"META": {}}, "allocation": {"META": 1}},
            "invalid date": {
                "prices": {"META": {"price": 1, "updated_at": "yesterday"}},
                "allocation": {"META": 1},
            },
            "must include a timezone": {
                "prices": {"META": {"price": 1, "updated_at": "2026-12-23T10:00:00"}},
                "allocation": {"META": 1},
            },
        }
        for message, data in cases.items():
            with self.subTest(message), self.assertRaisesRegex(PortfolioFileError, message):
                portfolio_from_dict(data)


if __name__ == "__main__":
    unittest.main()
