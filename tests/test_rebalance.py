import unittest
from decimal import Decimal

from logic.rebalance import calculate_rebalance
from models import Action, Portfolio, Stock, Trade


class RebalanceTest(unittest.TestCase):
    def setUp(self):
        # 40% META / 60% AAPL, starting perfectly balanced with $1000.
        self.meta = Stock("META", 100)
        self.aapl = Stock("AAPL", 100)
        self.portfolio = Portfolio(
            holdings={self.meta: 4, self.aapl: 6},
            allocation={self.meta: "0.4", self.aapl: "0.6"},
        )

    def test_balanced_portfolio_needs_no_trades(self):
        self.assertEqual(self.portfolio.rebalance(), [])

    def test_buys_the_stock_that_fell_and_sells_the_one_that_is_overweight(self):
        # META halves: META $200 (25%), AAPL $600 (75%), total $800.
        # Target: META $320 (6.4 shares), AAPL $480 (4.8 shares).
        self.meta.update_price(50)

        trades = self.portfolio.rebalance()

        self.assertEqual(
            trades,
            [
                Trade("AAPL", Action.SELL, Decimal("1.2"), Decimal("120")),
                Trade("META", Action.BUY, Decimal("2.4"), Decimal("120")),
            ],
        )

    def test_rebalance_is_self_funded(self):
        self.meta.update_price(73)
        self.aapl.update_price(131)
        trades = self.portfolio.rebalance()

        sold = sum(t.amount for t in trades if t.action is Action.SELL)
        bought = sum(t.amount for t in trades if t.action is Action.BUY)
        self.assertAlmostEqual(sold, bought, places=10)

    def test_applying_the_trades_reaches_the_target_allocation(self):
        self.meta.update_price(73)
        self.aapl.update_price(131)

        stocks = {"META": self.meta, "AAPL": self.aapl}
        for trade in self.portfolio.rebalance():
            stock = stocks[trade.symbol]
            sign = 1 if trade.action is Action.BUY else -1
            self.portfolio.set_holding(stock, self.portfolio.holdings[stock] + sign * trade.shares)

        weights = self.portfolio.current_weights()
        self.assertAlmostEqual(weights[self.meta], Decimal("0.4"), places=10)
        self.assertAlmostEqual(weights[self.aapl], Decimal("0.6"), places=10)

    def test_sells_are_listed_before_buys(self):
        self.aapl.update_price(50)
        trades = self.portfolio.rebalance()
        self.assertEqual([t.action for t in trades], [Action.SELL, Action.BUY])

    def test_stock_not_in_allocation_is_sold_completely(self):
        tsla = Stock("TSLA", 250)
        self.portfolio.set_holding(tsla, 2)  # total = 1000 + 500 = 1500

        trades = {t.symbol: t for t in self.portfolio.rebalance()}

        self.assertEqual(trades["TSLA"], Trade("TSLA", Action.SELL, Decimal(2), Decimal(500)))
        self.assertEqual(trades["META"].action, Action.BUY)  # 600 target vs 400
        self.assertEqual(trades["AAPL"].action, Action.BUY)  # 900 target vs 600

    def test_new_stock_in_allocation_is_bought_from_scratch(self):
        msft = Stock("MSFT", 200)
        self.portfolio.set_allocation({self.meta: "0.4", self.aapl: "0.4", msft: "0.2"})

        trades = {t.symbol: t for t in self.portfolio.rebalance()}

        self.assertEqual(trades["MSFT"], Trade("MSFT", Action.BUY, Decimal(1), Decimal(200)))
        self.assertEqual(trades["AAPL"], Trade("AAPL", Action.SELL, Decimal(2), Decimal(200)))
        self.assertNotIn("META", trades)

    def test_drift_within_threshold_produces_no_trades(self):
        # META +10%: META $440 / $1040 = 42.3% -> drift of 2.3 points.
        self.meta.update_price(110)
        self.assertEqual(self.portfolio.rebalance(threshold="0.05"), [])

    def test_drift_beyond_threshold_rebalances_to_exact_target(self):
        # META halves: drift of 15 points > 5 points.
        self.meta.update_price(50)
        trades = self.portfolio.rebalance(threshold="0.05")
        self.assertEqual(trades, self.portfolio.rebalance())

    def test_empty_portfolio_needs_no_trades(self):
        portfolio = Portfolio(allocation={self.meta: 1})
        self.assertEqual(portfolio.rebalance(), [])

    def test_negative_threshold_is_rejected(self):
        with self.assertRaises(ValueError):
            calculate_rebalance({self.meta: Decimal(1)}, {self.meta: Decimal(1)}, Decimal("-0.1"))


if __name__ == "__main__":
    unittest.main()
