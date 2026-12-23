import unittest
from datetime import datetime, timezone
from decimal import Decimal

from models import Stock


class StockTest(unittest.TestCase):
    def test_current_price_returns_last_available_price(self):
        stock = Stock("AAPL", "190.50")
        self.assertEqual(stock.current_price(), Decimal("190.50"))

        stock.update_price("200")
        self.assertEqual(stock.current_price(), Decimal("200"))

    def test_price_timestamp(self):
        observed = datetime(2026, 12, 23, 15, 0, tzinfo=timezone.utc)
        self.assertIsNone(Stock("AAPL", 1).price_updated_at)
        self.assertEqual(Stock("AAPL", 1, observed).price_updated_at, observed)

        stock = Stock("AAPL", 1)
        stock.update_price(2)  # a new price from the feed is fresh
        self.assertIsNotNone(stock.price_updated_at)

        with self.assertRaises(ValueError):
            Stock("AAPL", 1, datetime(2026, 12, 23))  # naive datetime

    def test_symbol_is_normalized(self):
        self.assertEqual(Stock(" aapl ", 1).symbol, "AAPL")

    def test_rejects_invalid_prices(self):
        with self.assertRaises(ValueError):
            Stock("AAPL", 0)
        with self.assertRaises(ValueError):
            Stock("AAPL", -5)
        with self.assertRaises(TypeError):
            Stock("AAPL", 10.5)

    def test_rejects_empty_symbol(self):
        with self.assertRaises(ValueError):
            Stock("  ", 10)

    def test_stocks_with_same_symbol_are_the_same_asset(self):
        self.assertEqual(Stock("META", 100), Stock("META", 200))
        self.assertEqual(len({Stock("META", 100), Stock("META", 200)}), 1)


if __name__ == "__main__":
    unittest.main()
