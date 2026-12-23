import statistics
import unittest
from datetime import datetime, timezone
from decimal import Decimal

from logic.price_simulator import PriceSimulator
from models import Stock


class PriceSimulatorTest(unittest.TestCase):
    def test_same_seed_gives_same_prices(self):
        first = PriceSimulator(seed=42).next_price(Decimal(2000))
        second = PriceSimulator(seed=42).next_price(Decimal(2000))
        self.assertEqual(first, second)

    def test_moves_are_small_and_relative_to_the_current_price(self):
        # 30% annual volatility -> ~1.9% per day. 10k simulated days from
        # $2000 should all stay within +-15% (about 8 standard deviations).
        simulator = PriceSimulator(annual_volatility="0.30", seed=1)
        prices = [simulator.next_price(Decimal(2000)) for _ in range(10_000)]

        self.assertTrue(all(Decimal(1700) < p < Decimal(2300) for p in prices))
        daily_moves = [float(p / 2000 - 1) for p in prices]
        self.assertAlmostEqual(statistics.stdev(daily_moves), 0.30 / 252**0.5, delta=0.002)

    def test_more_days_means_wider_moves(self):
        one_day = PriceSimulator(seed=7)
        one_year = PriceSimulator(seed=7)
        day_moves = [abs(one_day.next_price(Decimal(100)) - 100) for _ in range(2000)]
        year_moves = [abs(one_year.next_price(Decimal(100), days=252) - 100) for _ in range(2000)]
        self.assertGreater(statistics.mean(year_moves), 10 * statistics.mean(day_moves))

    def test_no_volatility_and_no_drift_keeps_the_price(self):
        simulator = PriceSimulator(annual_volatility=0, annual_drift=0)
        self.assertEqual(simulator.next_price(Decimal("123.45")), Decimal("123.45"))

    def test_prices_are_positive_and_rounded_to_cents(self):
        simulator = PriceSimulator(annual_volatility=2, seed=3)
        for _ in range(1000):
            price = simulator.next_price(Decimal("0.01"), days=252)
            self.assertGreaterEqual(price, Decimal("0.01"))
            self.assertEqual(price, price.quantize(Decimal("0.01")))

    def test_simulate_updates_stocks_in_a_stable_order(self):
        now = datetime(2026, 12, 23, tzinfo=timezone.utc)
        a1, b1 = Stock("A", 100), Stock("B", 100)
        a2, b2 = Stock("A", 100), Stock("B", 100)

        PriceSimulator(seed=5).simulate([a1, b1], now=now)
        PriceSimulator(seed=5).simulate([b2, a2], now=now)

        self.assertEqual(a1.current_price(), a2.current_price())
        self.assertEqual(b1.current_price(), b2.current_price())
        self.assertEqual(a1.price_updated_at, now)

    def test_invalid_parameters(self):
        with self.assertRaises(ValueError):
            PriceSimulator(annual_volatility="-0.1")
        with self.assertRaises(ValueError):
            PriceSimulator(annual_drift="5")
        with self.assertRaises(ValueError):
            PriceSimulator().next_price(Decimal(100), days=0)


if __name__ == "__main__":
    unittest.main()
