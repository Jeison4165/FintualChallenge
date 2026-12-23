"""Invalid input must be rejected with a clear error, never silently accepted."""

import io
import json
import tempfile
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from logic.loader import PortfolioFileError, load_portfolio, portfolio_from_dict
from main import main
from models import Portfolio, Stock
from models.validation import to_decimal, validate_symbol


class NumberValidationTest(unittest.TestCase):
    def test_accepted_numbers(self):
        for raw, expected in [
            (5, Decimal(5)),
            ("12.50", Decimal("12.50")),
            (" 7 ", Decimal(7)),
            ("-3", Decimal(-3)),
            ("1e3", Decimal(1000)),
            (".5", Decimal("0.5")),
            (Decimal("0.1"), Decimal("0.1")),
        ]:
            with self.subTest(raw=raw):
                self.assertEqual(to_decimal(raw, "x"), expected)

    def test_rejected_values(self):
        for raw in ["abc", "", "12,5", "1_000", "NaN", "Infinity", "0x10", "5 USD", "1e999999"]:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                to_decimal(raw, "x")
        for raw in [0.1, True, None, [1], {"a": 1}]:
            with self.subTest(raw=raw), self.assertRaises(TypeError):
                to_decimal(raw, "x")

    def test_error_names_the_field(self):
        with self.assertRaisesRegex(ValueError, "META price"):
            Stock("META", "abc")


class SymbolValidationTest(unittest.TestCase):
    def test_valid_symbols(self):
        for raw, expected in [("aapl", "AAPL"), (" BRK.B ", "BRK.B"), ("RDS-A", "RDS-A"), ("7203", "7203")]:
            with self.subTest(raw=raw):
                self.assertEqual(validate_symbol(raw), expected)

    def test_invalid_symbols(self):
        for raw in ["", "   ", "AA PL", "$$$", ".AAPL", "TOOLONGSYMBOL", "MÉTA"]:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                validate_symbol(raw)
        with self.assertRaises(TypeError):
            validate_symbol(123)


class PortfolioValidationTest(unittest.TestCase):
    def setUp(self):
        self.meta = Stock("META", 100)
        self.aapl = Stock("AAPL", 100)

    def test_floats_and_bools_are_rejected_everywhere(self):
        with self.assertRaisesRegex(TypeError, "float"):
            Portfolio(cash=0.1)
        with self.assertRaises(TypeError):
            Portfolio(cash=True)
        with self.assertRaises(TypeError):
            Portfolio(holdings={self.meta: 0.5})
        with self.assertRaises(TypeError):
            Portfolio(allocation={self.meta: 0.4, self.aapl: 0.6})
        with self.assertRaises(TypeError):
            Stock("META", True)

    def test_text_is_rejected_with_value_error(self):
        with self.assertRaisesRegex(ValueError, "cash"):
            Portfolio(cash="abc")
        with self.assertRaisesRegex(ValueError, "META shares"):
            Portfolio(holdings={self.meta: "x"})
        with self.assertRaisesRegex(ValueError, "META weight"):
            Portfolio(allocation={self.meta: "abc"})
        with self.assertRaisesRegex(ValueError, "deposit"):
            Portfolio().deposit("abc")

    def test_keys_must_be_stocks(self):
        with self.assertRaises(TypeError):
            Portfolio(holdings={"META": 1})
        with self.assertRaises(TypeError):
            Portfolio(allocation={"META": 1})

    def test_one_object_per_symbol(self):
        # Equal symbols but different objects would carry different prices.
        with self.assertRaisesRegex(ValueError, "another Stock object"):
            Portfolio(holdings={Stock("META", 100): 1}, allocation={Stock("META", 200): 1})
        portfolio = Portfolio(holdings={self.meta: 1}, allocation={self.meta: 1})
        with self.assertRaisesRegex(ValueError, "another Stock object"):
            portfolio.set_holding(Stock("META", 300), 2)
        portfolio.set_holding(self.meta, 2)  # same object: fine

    def test_negative_weights_are_listed(self):
        with self.assertRaisesRegex(ValueError, "negative: AAPL"):
            Portfolio(allocation={self.meta: "1.5", self.aapl: "-0.5"})

    def test_weights_must_add_up_exactly(self):
        a, b, c = Stock("A", 1), Stock("B", 1), Stock("C", 1)
        with self.assertRaisesRegex(ValueError, "difference 0.0001"):
            Portfolio(allocation={a: "0.3333", b: "0.3333", c: "0.3333"})
        Portfolio(allocation={a: "0.3333", b: "0.3333", c: "0.3334"})

    def test_rebalance_parameters(self):
        portfolio = Portfolio(holdings={self.meta: 1}, allocation={self.meta: 1})
        with self.assertRaises(ValueError):
            portfolio.rebalance(threshold="abc")
        with self.assertRaisesRegex(ValueError, "between 0 and 1"):
            portfolio.rebalance(threshold=5)
        with self.assertRaises(TypeError):
            portfolio.rebalance(min_trade_amount=0.5)
        with self.assertRaises(TypeError):
            portfolio.rebalance(max_price_age=15)

    def test_timestamp_must_be_a_datetime(self):
        with self.assertRaises(TypeError):
            Stock("META", 1, "2026-12-23")
        Stock("META", 1, datetime(2026, 12, 23, tzinfo=timezone.utc))


class LoaderValidationTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.path = Path(self._dir.name) / "portfolio.json"

    def load_text(self, text: str):
        self.path.write_text(text, encoding="utf-8")
        return load_portfolio(self.path)

    def test_typos_in_keys_are_reported_instead_of_ignored(self):
        with self.assertRaisesRegex(PortfolioFileError, "Unknown key.*holding"):
            portfolio_from_dict({"prices": {"META": 1}, "holding": {"META": 1}, "allocation": {"META": 1}})
        with self.assertRaisesRegex(PortfolioFileError, "Unknown key.*updatedAt"):
            portfolio_from_dict({
                "prices": {"META": {"price": 1, "updatedAt": "2026-12-23T00:00:00Z"}},
                "allocation": {"META": 1},
            })

    def test_repeated_json_keys_are_rejected(self):
        with self.assertRaisesRegex(PortfolioFileError, "Duplicated key 'META'"):
            self.load_text('{"prices": {"META": 1, "META": 2}, "allocation": {"META": 1}}')

    def test_nan_and_infinity_literals_are_rejected(self):
        for literal in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(literal), self.assertRaisesRegex(PortfolioFileError, literal):
                self.load_text('{"prices": {"META": %s}, "allocation": {"META": 1}}' % literal)

    def test_invalid_symbols_and_values(self):
        cases = {
            "Invalid stock symbol": {"prices": {"AA PL": 1}, "allocation": {"AA PL": 1}},
            "too large": {"prices": {"META": "1e20"}, "allocation": {"META": 1}},
            "invalid number": {"prices": {"META": "1_000"}, "allocation": {"META": 1}},
            "short positions": {"prices": {"META": 1}, "holdings": {"META": -1}, "allocation": {"META": 1}},
            "negative": {"prices": {"A": 1, "B": 1}, "allocation": {"A": 2, "B": -1}},
        }
        for message, data in cases.items():
            with self.subTest(message), self.assertRaisesRegex(PortfolioFileError, message):
                portfolio_from_dict(data)

    def test_unreadable_files(self):
        with self.assertRaisesRegex(PortfolioFileError, "not found"):
            load_portfolio(self._dir.name)  # a directory, not a file
        self.path.write_bytes(b'{"prices": {"M\xe9TA": 1}}')
        with self.assertRaisesRegex(PortfolioFileError, "not a UTF-8"):
            load_portfolio(self.path)

    def test_cli_reports_errors_without_traceback(self):
        out = io.StringIO()
        self.path.write_text(json.dumps({"prices": {"META": "abc"}, "allocation": {"META": 1}}), encoding="utf-8")
        code = main({"PORTFOLIO_FILE": str(self.path)}, out)
        self.assertEqual(code, 1)
        self.assertTrue(out.getvalue().startswith("Error: prices.META: invalid number"))

        out = io.StringIO()
        code = main({"PORTFOLIO_FILE": str(self.path), "MAX_PRICE_AGE_MINUTES": "0"}, out)
        self.assertEqual(code, 1)
        self.assertIn("MAX_PRICE_AGE_MINUTES must be greater than 0", out.getvalue())


if __name__ == "__main__":
    unittest.main()
