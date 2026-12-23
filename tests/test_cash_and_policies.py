"""Tests for cash (deposits), minimum trade amount and stale price checks."""

import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from logic.rebalance import StalePriceError, calculate_rebalance
from models import Action, Portfolio, Stock, Trade


class CashTest(unittest.TestCase):
    def setUp(self):
        self.meta = Stock("META", 100)
        self.aapl = Stock("AAPL", 100)
        self.portfolio = Portfolio(
            holdings={self.meta: 4, self.aapl: 6},
            allocation={self.meta: "0.4", self.aapl: "0.6"},
        )

    def test_deposit_is_invested_following_the_allocation(self):
        self.portfolio.deposit(500)  # total 1500 -> META 600, AAPL 900

        self.assertEqual(
            self.portfolio.rebalance(),
            [
                Trade("AAPL", Action.BUY, Decimal(3), Decimal(300)),
                Trade("META", Action.BUY, Decimal(2), Decimal(200)),
            ],
        )

    def test_cash_only_portfolio_buys_everything(self):
        portfolio = Portfolio(allocation={self.meta: "0.4", self.aapl: "0.6"}, cash=1000)
        self.assertEqual(
            portfolio.rebalance(),
            [
                Trade("AAPL", Action.BUY, Decimal(6), Decimal(600)),
                Trade("META", Action.BUY, Decimal(4), Decimal(400)),
            ],
        )

    def test_cash_goes_to_underweight_stock_without_selling_when_within_threshold(self):
        # META $600, AAPL $600, cash $100 -> total $1300; targets 520 / 780.
        # Investing the $100 in AAPL leaves META at 46.15% (6.15 points drift).
        self.meta.update_price(150)
        self.portfolio.deposit(100)

        trades = self.portfolio.rebalance(threshold="0.10")

        self.assertEqual(trades, [Trade("AAPL", Action.BUY, Decimal(1), Decimal(100))])

    def test_full_rebalance_when_cash_is_not_enough_to_fix_the_drift(self):
        self.meta.update_price(150)
        self.portfolio.deposit(100)

        trades = self.portfolio.rebalance(threshold="0.05")

        self.assertEqual([(t.symbol, t.action) for t in trades],
                         [("META", Action.SELL), ("AAPL", Action.BUY)])
        self.assertAlmostEqual(trades[0].amount, Decimal(80), places=10)
        self.assertAlmostEqual(trades[1].amount, Decimal(180), places=10)

    def test_weights_include_cash(self):
        self.portfolio.deposit(1000)
        self.assertEqual(self.portfolio.total_value(), Decimal(2000))
        self.assertEqual(self.portfolio.current_weights()[self.meta], Decimal("0.2"))

    def test_invalid_cash(self):
        with self.assertRaises(ValueError):
            self.portfolio.deposit(0)
        with self.assertRaises(ValueError):
            Portfolio(cash=-1)


class MinTradeAmountTest(unittest.TestCase):
    def test_tiny_trades_are_skipped(self):
        meta, aapl = Stock("META", 101), Stock("AAPL", 100)
        portfolio = Portfolio(holdings={meta: 4, aapl: 6}, allocation={meta: "0.4", aapl: "0.6"})

        self.assertEqual(len(portfolio.rebalance()), 2)  # $2.40 each way
        self.assertEqual(portfolio.rebalance(min_trade_amount=5), [])

    def test_buys_are_scaled_down_when_a_skipped_sell_leaves_them_unfunded(self):
        a, b, c = Stock("A", 1), Stock("B", 1), Stock("C", 1)
        portfolio = Portfolio(
            holdings={a: 303, b: 497, c: 200},
            allocation={a: "0.3", b: "0.4", c: "0.3"},
        )
        # Exact: SELL A $3, SELL B $97, BUY C $100. The $3 sell is too small,
        # so only $97 is available for C.
        self.assertEqual(
            portfolio.rebalance(min_trade_amount=5),
            [
                Trade("B", Action.SELL, Decimal(97), Decimal(97)),
                Trade("C", Action.BUY, Decimal(97), Decimal(97)),
            ],
        )

    def test_negative_minimum_is_rejected(self):
        meta = Stock("META", 1)
        with self.assertRaises(ValueError):
            calculate_rebalance({meta: Decimal(1)}, {meta: Decimal(1)}, min_trade_amount=Decimal(-1))


class StalePriceTest(unittest.TestCase):
    NOW = datetime(2026, 12, 23, 15, 0, tzinfo=timezone.utc)

    def make_portfolio(self, meta_updated_at):
        self.meta = Stock("META", 100, meta_updated_at)
        self.aapl = Stock("AAPL", 100, self.NOW)
        return Portfolio(
            holdings={self.meta: 4, self.aapl: 6},
            allocation={self.meta: "0.4", self.aapl: "0.6"},
        )

    def test_fresh_prices_are_accepted(self):
        portfolio = self.make_portfolio(self.NOW - timedelta(minutes=5))
        self.assertEqual(portfolio.rebalance(max_price_age=timedelta(minutes=15), now=self.NOW), [])

    def test_old_price_is_rejected(self):
        portfolio = self.make_portfolio(self.NOW - timedelta(hours=2))
        with self.assertRaisesRegex(StalePriceError, "META"):
            portfolio.rebalance(max_price_age=timedelta(hours=1), now=self.NOW)

    def test_undated_price_is_rejected_when_freshness_is_required(self):
        portfolio = self.make_portfolio(None)
        with self.assertRaisesRegex(StalePriceError, "META \\(no timestamp\\)"):
            portfolio.rebalance(max_price_age=timedelta(hours=1), now=self.NOW)

    def test_price_dated_in_the_future_is_rejected(self):
        portfolio = self.make_portfolio(self.NOW + timedelta(hours=4))
        with self.assertRaisesRegex(StalePriceError, "in the future"):
            portfolio.rebalance(max_price_age=timedelta(hours=1), now=self.NOW)

    def test_without_max_age_any_price_is_used(self):
        portfolio = self.make_portfolio(None)
        self.assertEqual(portfolio.rebalance(), [])

    def test_max_age_must_be_positive(self):
        portfolio = self.make_portfolio(self.NOW)
        with self.assertRaises(ValueError):
            portfolio.rebalance(max_price_age=timedelta(0))


if __name__ == "__main__":
    unittest.main()
