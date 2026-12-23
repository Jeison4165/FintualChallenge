import unittest
from decimal import Decimal

from models import Portfolio, Stock


class PortfolioTest(unittest.TestCase):
    def setUp(self):
        self.meta = Stock("META", 100)
        self.aapl = Stock("AAPL", 100)

    def test_total_value_and_weights_use_current_prices(self):
        portfolio = Portfolio(holdings={self.meta: 4, self.aapl: 6})
        self.assertEqual(portfolio.total_value(), Decimal(1000))

        self.meta.update_price(50)
        self.assertEqual(portfolio.total_value(), Decimal(800))
        weights = portfolio.current_weights()
        self.assertEqual(weights[self.meta], Decimal("0.25"))
        self.assertEqual(weights[self.aapl], Decimal("0.75"))

    def test_empty_portfolio_has_no_weights(self):
        self.assertEqual(Portfolio().current_weights(), {})

    def test_allocation_must_add_up_to_one(self):
        with self.assertRaises(ValueError):
            Portfolio(allocation={self.meta: "0.4", self.aapl: "0.5"})

    def test_allocation_rejects_negative_or_empty(self):
        with self.assertRaises(ValueError):
            Portfolio(allocation={self.meta: "1.2", self.aapl: "-0.2"})
        with self.assertRaises(ValueError):
            Portfolio().set_allocation({})

    def test_zero_weights_are_dropped_from_allocation(self):
        portfolio = Portfolio(allocation={self.meta: 1, self.aapl: 0})
        self.assertEqual(portfolio.allocation, {self.meta: Decimal(1)})

    def test_holdings_validation(self):
        portfolio = Portfolio(holdings={self.meta: 3})
        with self.assertRaises(ValueError):
            portfolio.set_holding(self.meta, -1)
        portfolio.set_holding(self.meta, 0)
        self.assertEqual(portfolio.holdings, {})

    def test_rebalance_requires_allocation(self):
        with self.assertRaises(ValueError):
            Portfolio(holdings={self.meta: 1}).rebalance()

    def test_rebalance_does_not_modify_holdings(self):
        portfolio = Portfolio(
            holdings={self.meta: 4, self.aapl: 6},
            allocation={self.meta: "0.4", self.aapl: "0.6"},
        )
        self.meta.update_price(50)
        portfolio.rebalance()
        self.assertEqual(portfolio.holdings, {self.meta: Decimal(4), self.aapl: Decimal(6)})


if __name__ == "__main__":
    unittest.main()
