import io
import json
import tempfile
import unittest
from pathlib import Path

from main import main, read_dotenv


class MainTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.path = Path(self._dir.name) / "portfolio.json"

    def run_main(self, data: dict, **env: str) -> tuple[int, str]:
        self.path.write_text(json.dumps(data), encoding="utf-8")
        out = io.StringIO()
        code = main({"PORTFOLIO_FILE": str(self.path), **env}, out)
        return code, out.getvalue()

    def test_prints_trades(self):
        data = {
            "prices": {"META": "50", "AAPL": "100"},
            "holdings": {"META": "4", "AAPL": "6"},
            "allocation": {"META": "0.4", "AAPL": "0.6"},
        }
        code, output = self.run_main(data)
        self.assertEqual(code, 0)
        self.assertIn("SELL 1.200000 AAPL ($120.00)", output)
        self.assertIn("BUY 2.400000 META ($120.00)", output)

    def test_threshold_from_environment(self):
        data = {
            "prices": {"META": "110", "AAPL": "100"},
            "holdings": {"META": "4", "AAPL": "6"},
            "allocation": {"META": "0.4", "AAPL": "0.6"},
        }
        code, output = self.run_main(data, REBALANCE_THRESHOLD="0.05")
        self.assertEqual(code, 0)
        self.assertIn("No trades needed", output)

    def test_errors_return_exit_code_1(self):
        valid = {"prices": {"META": 1}, "allocation": {"META": 1}}
        self.assertEqual(self.run_main({"prices": {}})[0], 1)
        for bad in ("abc", "-0.1", "2", "NaN"):
            with self.subTest(bad):
                code, output = self.run_main(valid, REBALANCE_THRESHOLD=bad)
                self.assertEqual(code, 1)
                self.assertIn("REBALANCE_THRESHOLD", output)

    def test_simulated_prices_are_reproducible_with_a_seed(self):
        data = {
            "prices": {"META": "600", "AAPL": "250"},
            "holdings": {"META": "10", "AAPL": "30"},
            "allocation": {"META": "0.5", "AAPL": "0.5"},
        }
        env = {"PRICE_SOURCE": "simulated", "SIMULATION_SEED": "42", "SIMULATION_DAYS": "5"}
        first = self.run_main(data, **env)
        second = self.run_main(data, **env)

        self.assertEqual(first, second)
        self.assertEqual(first[0], 0)
        self.assertIn("Simulated prices (5 trading day(s)", first[1])

    def test_simulated_prices_pass_the_freshness_check(self):
        data = {
            "prices": {"META": {"price": "600", "updated_at": "2020-01-01T00:00:00Z"}},
            "holdings": {"META": "1"},
            "allocation": {"META": "1"},
        }
        code, output = self.run_main(data, MAX_PRICE_AGE_MINUTES="15")
        self.assertEqual(code, 1)
        self.assertIn("Prices older than", output)

        code, _ = self.run_main(data, MAX_PRICE_AGE_MINUTES="15", PRICE_SOURCE="simulated")
        self.assertEqual(code, 0)

    def test_min_trade_amount_and_cash_from_file(self):
        data = {
            "cash": "3",
            "prices": {"META": "100"},
            "holdings": {"META": "1"},
            "allocation": {"META": "1"},
        }
        _, output = self.run_main(data, MIN_TRADE_AMOUNT="5")
        self.assertIn("No trades needed", output)
        _, output = self.run_main(data)
        self.assertIn("BUY 0.030000 META ($3.00)", output)
        self.assertIn("Cash after trades: $0.00", output)

    def test_invalid_settings(self):
        valid = {"prices": {"META": 1}, "allocation": {"META": 1}}
        for name, value in [
            ("PRICE_SOURCE", "api"),
            ("MIN_TRADE_AMOUNT", "-1"),
            ("MAX_PRICE_AGE_MINUTES", "abc"),
            ("SIMULATION_DAYS", "1.5"),
            ("SIMULATION_SEED", "x"),
        ]:
            with self.subTest(name):
                env = {name: value, "PRICE_SOURCE": "simulated"} if name != "PRICE_SOURCE" else {name: value}
                code, output = self.run_main(valid, **env)
                self.assertEqual(code, 1)
                self.assertIn(name, output)

    def test_read_dotenv(self):
        dotenv = Path(self._dir.name) / ".env"
        dotenv.write_text(
            "# comment\n\nPORTFOLIO_FILE = 'data/my.json'\nREBALANCE_THRESHOLD=0.05\ninvalid line\n",
            encoding="utf-8",
        )
        self.assertEqual(
            read_dotenv(dotenv),
            {"PORTFOLIO_FILE": "data/my.json", "REBALANCE_THRESHOLD": "0.05"},
        )
        self.assertEqual(read_dotenv(Path(self._dir.name) / "missing"), {})


if __name__ == "__main__":
    unittest.main()
