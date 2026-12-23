"""Trade model: the output of a rebalance.

A Trade is an *order suggestion*, not an executed operation. The rebalance only
tells the user (or an execution layer) what should be bought or sold.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum


class Action(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


@dataclass(frozen=True)
class Trade:
    symbol: str
    action: Action
    shares: Decimal  # always positive; the direction is given by ``action``
    amount: Decimal  # shares * price at the moment of the rebalance

    def __str__(self) -> str:
        return f"{self.action.value} {self.shares:.6f} {self.symbol} (${self.amount:,.2f})"
