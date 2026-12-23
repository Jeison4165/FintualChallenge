# FintualChallenge

Portfolio management module for a personal investments and trading app: a
`Portfolio` holds a collection of `Stock`s plus a target allocation, and its
`rebalance()` method tells which stocks should be sold and which bought to
match that allocation.

## Structure

```
models/          Domain classes: Stock, Portfolio, Trade
logic/           Rebalance algorithm, JSON loader and price simulator
tests/           Unit tests (stdlib unittest, no dependencies)
main.py          Command line entry point
portfolio.json   Sample portfolio data
.env.example     Documented configuration
```

## Running from the command line

Requires Python 3.11+ and nothing else.

```
python main.py
```

The portfolio data lives in a JSON file, which acts as the "database" of this
exercise. `cash` and `holdings` are optional; a price can be a plain number or
an object with the time it was observed:

```json
{
  "cash": "1500",
  "prices": {
    "META": { "price": "600", "updated_at": "2026-12-22T21:00:00Z" },
    "AAPL": { "price": "250", "updated_at": "2026-12-22T21:00:00Z" },
    "MSFT": { "price": "450", "updated_at": "2026-12-22T21:00:00Z" }
  },
  "holdings":   { "META": "10",  "AAPL": "30" },
  "allocation": { "META": "0.3", "AAPL": "0.5", "MSFT": "0.2" }
}
```

To add a new market, add its symbol to `prices` and `allocation` (keeping the
weights adding up to 1) and run again; no code changes are needed.

```
Total value: $15,000.00 (cash $1,500.00)
Threshold: 0.00 points | Min trade: $0.00

Stock          Price   Current    Target     Drift
AAPL          250.00    50.00%    50.00%    +0.00%
META          600.00    40.00%    30.00%   +10.00%
MSFT          450.00     0.00%    20.00%   -20.00%
CASH                    10.00%     0.00%   +10.00%

Suggested trades (execute sells first):
  SELL 2.500000 META ($1,500.00)
  BUY 6.666667 MSFT ($3,000.00)

Cash after trades: $0.00
```

### Configuration

Environment variables hold configuration only. They can be set in the shell or
in a `.env` file (`cp .env.example .env`, which documents each one); shell
variables win.

| Variable | Default | Meaning |
|---|---|---|
| `PORTFOLIO_FILE` | `portfolio.json` | Portfolio file to load |
| `REBALANCE_THRESHOLD` | `0` | Tolerated drift per stock as a weight (`0.05` = 5 points) |
| `MIN_TRADE_AMOUNT` | `0` | Skip trades smaller than this amount of money |
| `MAX_PRICE_AGE_MINUTES` | _(no limit)_ | Refuse prices older than this, undated or dated in the future |
| `PRICE_SOURCE` | `file` | `file` uses the JSON prices; `simulated` moves them forward |
| `SIMULATION_DAYS` | `1` | Trading days to simulate |
| `SIMULATION_VOLATILITY` | `0.30` | Annual volatility of simulated prices |
| `SIMULATION_SEED` | _(random)_ | Integer seed for reproducible simulations |

```
# bash
PRICE_SOURCE=simulated SIMULATION_SEED=42 SIMULATION_DAYS=20 python main.py
# PowerShell
$env:PRICE_SOURCE="simulated"; $env:SIMULATION_SEED="42"; python main.py
```

```
Simulated prices (20 trading day(s), volatility 30%):
  AAPL       250.00 ->     247.46 (-1.02%)
  META       600.00 ->     592.47 (-1.26%)
  MSFT       450.00 ->     446.67 (-0.74%)
```

## Using it as a library

```python
from datetime import datetime, timedelta, timezone
from models import Portfolio, Stock

now = datetime.now(timezone.utc)
meta = Stock("META", 100, updated_at=now)       # price + when it was observed
aapl = Stock("AAPL", 100, updated_at=now)
portfolio = Portfolio(
    holdings={meta: 4, aapl: 6},                # shares owned
    allocation={meta: "0.4", aapl: "0.6"},      # target: 40% META / 60% AAPL
)

meta.update_price(50)                            # META halves
for trade in portfolio.rebalance():
    print(trade)
# SELL 1.200000 AAPL ($120.00)
# BUY 2.400000 META ($120.00)

portfolio.deposit(500)                           # new money is invested first
portfolio.rebalance(
    threshold="0.05",                            # only trade if drift > 5 points
    min_trade_amount=10,                         # skip trades under $10
    max_price_age=timedelta(minutes=15),         # refuse stale prices
)
```

## Running the tests

```
python -m unittest discover -s tests -t . -v
```

## Design decisions

- **Allocation is by market value**, not by number of shares: 40% META means
  40% of the portfolio's value at current prices. The allocation covers the
  whole portfolio, so the target is to have all cash invested.
- **The algorithm** (step by step in `logic/rebalance.py`): value the
  portfolio including cash, compute each stock's target value
  (`weight * total`), and trade the difference at the current price. Held
  stocks not in the allocation are sold completely; allocated stocks not held
  are bought from scratch. Sells are listed first because they fund the buys.
- **Cash first**: selling costs fees, spread and taxes. Deposited cash is
  spread among the underweight stocks (proportionally to how far below target
  each one is) before considering any sale. Robo-advisors use deposits this
  way to rebalance with as few sales as possible.
- **When to rebalance (hybrid policy)**: the statement doesn't define a
  frequency. Checking is free but trading is not, so `threshold` sets a
  tolerance: if, after investing the cash, no stock drifts more than that from
  its target, only those buys are suggested; otherwise the whole portfolio
  goes back to its exact target. *How often* to call it (daily, monthly...) is
  a scheduling concern kept outside the class.
- **Minimum trade amount**: a $0.30 order costs more than the drift it fixes.
  Trades below `min_trade_amount` are dropped; if a dropped sell leaves the
  buys underfunded, they are scaled down so money is never overspent. The
  remainder stays as cash.
- **Stale prices**: "last available price" can be yesterday's (market closed,
  feed down). Each price carries its observation time, and `max_price_age`
  refuses to rebalance with old, undated or future-dated prices rather than
  suggesting trades based on wrong information.
- **Simulated prices (Geometric Brownian Motion)**: instead of a random number
  (a $2000 stock "jumping" to $100), each simulated price is the current price
  times a small random *percentage* move scaled by the stock's volatility
  (~1.9% per day at 30% annual volatility). It can never go negative. This is
  the standard model behind Black-Scholes; its known limits (fat tails, gaps)
  are documented in `logic/price_simulator.py`.
- **Rebalancing vs. trading strategy**: rebalancing is contrarian by nature
  (sells winners, buys losers) to keep the chosen risk level. Changing the
  target itself (e.g. following a trend) is a strategy decision that would
  call `set_allocation()`; the rebalance then computes how to reach it.
- **`Decimal` instead of `float`** for prices and amounts, to avoid floating
  point errors in money calculations (JSON numbers are parsed straight into
  `Decimal`).
- **Separation of concerns**: `Portfolio` validates and keeps state; the math
  is a pure function in `logic/`, easy to test in isolation. `rebalance()`
  only *suggests* trades and never changes the portfolio.
- **Data in a file, configuration in the environment**: environment variables
  are meant for settings, not for structured data that changes often. The JSON
  loader plays the role of a database repository: replacing it with a real
  database would not touch `models/` or the rebalance algorithm.
- **Assumptions**: fractional shares allowed, no short positions, transaction
  costs only approximated by the minimum trade amount.
- The statement mentions "APPL"; the actual Apple ticker is **AAPL**, used here.

## Input validation

Invalid input is rejected with a message naming the field, never silently
accepted. The same rules (`models/validation.py`) apply to the classes, the
JSON file and the environment variables:

- **Numbers**: `Decimal`, `int` or numeric strings (`"12.5"`, `"1e3"`). Rejected:
  `float` (write `"0.1"`, not `0.1`), booleans, text such as `"abc"` or
  `"1_000"`, NaN/Infinity and values of 10^15 or more.
- **Business rules**: prices > 0, shares and cash >= 0, deposits > 0,
  weights >= 0 adding up to *exactly* 1, threshold between 0 and 1,
  timezone-aware price timestamps.
- **Symbols**: 1-10 letters or digits, optionally with `.` or `-` (`BRK.B`);
  normalized to uppercase.
- **Consistency**: one `Stock` object per symbol in a portfolio (two objects
  for `META` would carry two different prices).
- **JSON file**: unknown keys are errors (a typo like `"holding"` would
  otherwise produce an empty portfolio), as are repeated keys, missing prices
  for held or allocated stocks, non-UTF-8 files and NaN/Infinity literals.
- **CLI**: errors are printed as `Error: ...` with exit code 1, without a traceback.

## Possible extensions

- Whole shares only (for brokers without fractional shares), distributing the
  rounding remainder.
- Withdrawals: selling to raise cash while moving towards the target.
- Taxes (choosing which purchase lots to sell) and per-broker commissions.
- Stocks quoted in different currencies.

## LLM usage

This solution was built with the help of Claude (Claude Code). The full
conversation, including the reasoning behind each decision, is in
[LLM_CONVERSATION.md](LLM_CONVERSATION.md).
