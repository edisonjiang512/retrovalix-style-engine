"""Broker interface, a PaperBroker that enforces stops on every quote, and an Alpaca stub.

V1 never places real orders. AlpacaBroker is a placeholder pointed at the PAPER endpoint; its
methods raise until it is deliberately wired and tested.
"""
from __future__ import annotations

import csv
import os
from dataclasses import dataclass, field

import pandas as pd

from ..risk.stops import StopRules, StopState


@dataclass
class Order:
    ticker: str
    side: str            # "buy" | "sell"
    qty: int
    type: str = "limit"  # "limit" | "market"
    limit: float | None = None
    reason: str = ""


class Broker:
    def account(self) -> dict: raise NotImplementedError
    def positions(self) -> dict: raise NotImplementedError
    def submit(self, order: Order, price: float, t: pd.Timestamp) -> dict | None: raise NotImplementedError
    def on_quote(self, ticker: str, price: float, t: pd.Timestamp) -> list[dict]: raise NotImplementedError


@dataclass
class PaperBroker(Broker):
    cash: float = 100_000.0
    cost_per_side: float = 0.0005
    ledger_path: str = "results/paper_ledger.csv"
    stop_rules: dict = field(default_factory=dict)     # ticker -> StopRules
    _pos: dict = field(default_factory=dict)            # ticker -> {"qty", "stops": StopState}
    fills: list = field(default_factory=list)

    def account(self):
        return {"cash": round(self.cash, 2), "positions": {k: v["qty"] for k, v in self._pos.items()}}

    def positions(self):
        return {k: {"qty": v["qty"], "entry": v["stops"].entry, "stop": v["stops"].stop} for k, v in self._pos.items()}

    def _log(self, row):
        self.fills.append(row)
        os.makedirs(os.path.dirname(self.ledger_path) or ".", exist_ok=True)
        new = not os.path.exists(self.ledger_path)
        with open(self.ledger_path, "a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(row))
            if new:
                w.writeheader()
            w.writerow(row)

    def submit(self, order, price, t):
        if order.type == "limit" and order.limit is not None:
            if (order.side == "buy" and price > order.limit) or (order.side == "sell" and price < order.limit):
                return None            # not marketable: no chase
        cost = self.cost_per_side * price * order.qty
        if order.side == "buy":
            if order.ticker in self._pos:
                return None            # never average down / pyramid in V1
            self.cash -= price * order.qty + cost
            rules = self.stop_rules.get(order.ticker)
            ss = StopState(entry=price, entry_time=t, rules=rules) if rules else None
            self._pos[order.ticker] = {"qty": order.qty, "stops": ss}
        else:
            p = self._pos.pop(order.ticker, None)
            if p is None:
                return None
            self.cash += price * p["qty"] - cost
        row = {"time": str(t), "ticker": order.ticker, "side": order.side, "qty": order.qty,
               "price": round(price, 4), "reason": order.reason, "cash_after": round(self.cash, 2)}
        self._log(row)
        return row

    def on_quote(self, ticker, price, t):
        """Enforce the stop/target immediately on every price update (the 'act fast' rule)."""
        p = self._pos.get(ticker)
        if not p or p["stops"] is None:
            return []
        ss: StopState = p["stops"]
        if price <= ss.stop:
            return [self.submit(Order(ticker, "sell", p["qty"], "market", reason=f"stop {ss.stop:.2f} hit"), price, t)]
        if price >= ss.target:
            return [self.submit(Order(ticker, "sell", p["qty"], "market", reason="profit target"), price, t)]
        ss.update_after_bar(price)
        return []


class AlpacaBroker(Broker):
    """Placeholder for Alpaca's PAPER trading API. Not wired, not tested, sends nothing.

    To wire later: pip install alpaca-py; set ALPACA_API_KEY_ID / ALPACA_API_SECRET_KEY;
    use broker-side stop orders (spec s.7) in addition to the local stop monitor.
    """
    BASE_URL = "https://paper-api.alpaca.markets"

    def __init__(self):
        self.key = os.environ.get("ALPACA_API_KEY_ID")
        self.secret = os.environ.get("ALPACA_API_SECRET_KEY")

    def _not_wired(self, *a, **k):
        raise NotImplementedError("AlpacaBroker is a V1 stub (paper endpoint only); wire and test before use")

    account = positions = submit = on_quote = _not_wired
