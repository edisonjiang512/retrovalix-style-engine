"""Broker adapter interface for the office and a persistent paper broker.

`BrokerAdapter` is what the office talks to. Today the only implementation is
`OfficePaperBroker` (builds on desk.live.broker.PaperBroker): simulated fills at the last
(delayed) quote, costs per side from config, working limit orders, and per-position stop state
(desk.risk.stops.StopState: initial stop, breakeven, trailing, target, time stop). State is
saved to JSON so the paper account survives restarts. A real broker (Alpaca, IBKR, the fund's
platform) plugs in by implementing the same methods; see AlpacaOfficeAdapter.
"""
from __future__ import annotations

from dataclasses import asdict, replace

import pandas as pd

from ..live.broker import PaperBroker
from ..risk.stops import StopRules, StopState

STRATEGY_TICKERS = ("SOXL", "SOXX")


class BrokerAdapter:
    """Interface the office uses. Implement these to plug in a real broker."""
    mode = "PAPER"
    name = "base"

    def account(self, prices: dict) -> dict: raise NotImplementedError
    def positions(self) -> dict: raise NotImplementedError
    def working_orders(self) -> list: raise NotImplementedError
    def place(self, ticker, side, qty, type_, limit, price, t, reason="", stop=None, target=None) -> dict: raise NotImplementedError
    def cancel(self, order_id) -> dict | None: raise NotImplementedError
    def mark(self, ticker, price, t) -> list: raise NotImplementedError
    def check_working(self, ticker, price, t) -> list: raise NotImplementedError


class AlpacaOfficeAdapter(BrokerAdapter):
    """Placeholder for a real broker. Not wired: every call raises. Kept so the seam is visible."""
    mode = "LIVE (not wired)"
    name = "alpaca"

    def _not_wired(self, *a, **k):
        raise NotImplementedError("Real broker adapter is not wired yet; the office runs in PAPER mode")

    account = positions = working_orders = place = cancel = mark = check_working = _not_wired


def _ss_to_dict(ss: StopState) -> dict:
    return {"entry": ss.entry, "entry_time": ss.entry_time.isoformat(), "rules": asdict(ss.rules), "cost": ss.cost,
            "tick": ss.tick, "stop": ss.stop, "highest": ss.highest, "protected": ss.protected,
            "trailing": ss.trailing, "stop_history": list(ss.stop_history)}


def _ss_from_dict(d: dict) -> StopState:
    ss = StopState(entry=d["entry"], entry_time=pd.Timestamp(d["entry_time"]), rules=StopRules(**d["rules"]),
                   cost=d["cost"], tick=d["tick"])
    ss.stop, ss.highest, ss.protected, ss.trailing = d["stop"], d["highest"], d["protected"], d["trailing"]
    ss.stop_history = list(d["stop_history"])
    return ss


def static_rules(entry: float, stop: float, target: float | None) -> StopRules:
    """Stop rules for a non-strategy ticker: fixed stop (and optional target), no trail, no time stop."""
    return StopRules(stop=max(1e-6, 1 - stop / entry), protect=99.0, trail_trigger=99.0, trail=0.0,
                     target=(target / entry - 1) if target else 99.0, time_stop_min=10 ** 7, time_stop_min_gain=-1.0)


class OfficePaperBroker(PaperBroker, BrokerAdapter):
    mode = "PAPER"
    name = "paper"

    def __init__(self, cash: float = 100_000.0, cost_per_side: float = 0.0005, ledger_path: str = "office_data/paper_ledger.csv",
                 stop_rules: dict | None = None, stop_slippage: dict | None = None, cost_allowance: float = 0.001,
                 tick: float = 0.01, start_cash: float | None = None):
        super().__init__(cash=cash, cost_per_side=cost_per_side, ledger_path=ledger_path, stop_rules=stop_rules or {})
        self.stop_slippage = stop_slippage or {}
        self.cost_allowance = cost_allowance
        self.tick = tick
        self.start_cash = start_cash if start_cash is not None else cash
        self.orders: list[dict] = []          # working (resting) limit orders
        self.realized: float = 0.0
        self.next_id = 1

    # ---------- persistence ----------
    def to_dict(self) -> dict:
        return {"cash": self.cash, "start_cash": self.start_cash, "realized": self.realized, "next_id": self.next_id,
                "orders": self.orders,
                "positions": {k: {"qty": v["qty"], "entry_time": v["entry_time"], "stops": _ss_to_dict(v["stops"]),
                                  "strategy": v.get("strategy", False)} for k, v in self._pos.items()}}

    def load_dict(self, d: dict | None) -> None:
        if not d:
            return
        self.cash, self.start_cash = d["cash"], d.get("start_cash", d["cash"])
        self.realized, self.next_id = d.get("realized", 0.0), d.get("next_id", 1)
        self.orders = d.get("orders", [])
        self._pos = {k: {"qty": v["qty"], "entry_time": v["entry_time"], "stops": _ss_from_dict(v["stops"]),
                         "strategy": v.get("strategy", False)} for k, v in d.get("positions", {}).items()}

    def _new_id(self) -> str:
        i = self.next_id
        self.next_id += 1
        return f"P{i:05d}"

    # ---------- views ----------
    def positions(self) -> dict:
        return self._pos

    def working_orders(self) -> list:
        return list(self.orders)

    def account(self, prices: dict) -> dict:
        mv = sum(v["qty"] * prices.get(k, v["stops"].entry) for k, v in self._pos.items())
        return {"cash": round(self.cash, 2), "market_value": round(mv, 2), "equity": round(self.cash + mv, 2),
                "realized": round(self.realized, 2), "mode": self.mode, "broker": self.name}

    # ---------- execution ----------
    def _fill(self, ticker, side, qty, px, t, reason, stop=None, target=None, rules=None, strategy=False) -> dict:
        cost = self.cost_per_side * px * qty
        pnl = None
        if side == "buy":
            self.cash -= px * qty + cost
            r = rules or self.stop_rules.get(ticker)
            if r is None:
                r = static_rules(px, stop if stop else px * 0.98, target)
            if target:
                r = replace(r, target=target / px - 1)
            ss = StopState(entry=px, entry_time=t, rules=r, cost=self.cost_allowance, tick=self.tick)
            if stop:
                ss.stop = round(float(stop), 4)
                ss.stop_history = [ss.stop]
            self._pos[ticker] = {"qty": qty, "stops": ss, "entry_time": t.isoformat(), "strategy": strategy}
        else:
            p = self._pos[ticker]
            entry = p["stops"].entry
            self.cash += px * qty - cost
            pnl = (px - entry) * qty - self.cost_per_side * qty * (entry + px)
            self.realized += pnl
            p["qty"] -= qty
            if p["qty"] <= 0:
                self._pos.pop(ticker)
        row = {"time": t.isoformat(), "ticker": ticker, "side": side, "qty": qty, "price": round(px, 4),
               "reason": reason, "cash_after": round(self.cash, 2)}
        self._log(row)
        out = dict(row, kind="fill", pnl=None if pnl is None else round(pnl, 2))
        return out

    def place(self, ticker, side, qty, type_, limit, price, t, reason="", stop=None, target=None, rules=None,
              strategy=False) -> dict:
        """Market orders fill now at `price`. Marketable limits fill at the better of price/limit;
        others rest as working day orders until marketable or canceled."""
        oid = self._new_id()
        if type_ == "market" or (side == "buy" and price <= limit) or (side == "sell" and price >= limit):
            px = price if type_ == "market" else (min(price, limit) if side == "buy" else max(price, limit))
            f = self._fill(ticker, side, qty, px, t, reason, stop, target, rules, strategy)
            f["order_id"] = oid
            return f
        o = {"id": oid, "ticker": ticker, "side": side, "qty": qty, "type": "limit", "limit": limit, "stop": stop,
             "target": target, "reason": reason, "placed": t.isoformat(), "strategy": strategy,
             "rules": asdict(rules) if rules else None}
        self.orders.append(o)
        return dict(o, kind="working", order_id=oid)

    def cancel(self, order_id: str) -> dict | None:
        for o in self.orders:
            if o["id"] == order_id:
                self.orders.remove(o)
                return o
        return None

    def check_working(self, ticker, price, t) -> list:
        out = []
        for o in [o for o in self.orders if o["ticker"] == ticker]:
            if (o["side"] == "buy" and price <= o["limit"]) or (o["side"] == "sell" and price >= o["limit"]):
                self.orders.remove(o)
                if o["side"] == "sell" and (ticker not in self._pos or self._pos[ticker]["qty"] < o["qty"]):
                    out.append(dict(o, kind="cancel", why="position no longer held"))
                    continue
                px = min(price, o["limit"]) if o["side"] == "buy" else max(price, o["limit"])
                rules = StopRules(**o["rules"]) if o.get("rules") else None
                f = self._fill(ticker, o["side"], o["qty"], px, t, o["reason"] or "limit filled", o.get("stop"),
                               o.get("target"), rules, o.get("strategy", False))
                f["order_id"] = o["id"]
                out.append(f)
        return out

    def close(self, ticker, price, t, reason, slip: float = 0.0) -> dict | None:
        p = self._pos.get(ticker)
        if not p:
            return None
        return self._fill(ticker, "sell", p["qty"], price * (1 - slip), t, reason)

    def mark(self, ticker, price, t) -> list:
        """Act-fast stop management on every regular-session quote: stop / target / time stop exits,
        then ratchet (breakeven, trailing). Returns fill and stop-change events."""
        p = self._pos.get(ticker)
        if not p:
            return []
        ss: StopState = p["stops"]
        slip = self.stop_slippage.get(ticker, 0.0)
        if price <= ss.stop:
            kind = "trailing stop" if ss.trailing else ("breakeven stop" if ss.protected else "protective stop")
            f = self.close(ticker, price, t, f"{kind} {ss.stop:.2f} hit", slip)
            return [dict(f, kind="exit", stop_ref=ss.stop)]
        if price >= ss.target:
            return [dict(self.close(ticker, price, t, "profit target"), kind="exit")]
        if ss.time_stop_due(t, price):
            return [dict(self.close(ticker, price, t, f"time stop ({ss.rules.time_stop_min} min, gain below "
                                                      f"{ss.rules.time_stop_min_gain:.2%})", slip), kind="exit")]
        old = ss.stop
        ss.update_after_bar(price)
        if ss.stop > old:
            stage = "trailing" if ss.trailing else "breakeven"
            return [{"kind": "stop", "ticker": ticker, "old": old, "new": ss.stop, "stage": stage,
                     "time": t.isoformat()}]
        return []

    def raise_stop(self, ticker: str, new: float) -> tuple[bool, str, float]:
        p = self._pos.get(ticker)
        if not p:
            return False, f"no {ticker} position", 0.0
        ss = p["stops"]
        old = ss.stop
        if new <= old:
            return False, f"stops only move up (current {old:.2f})", old
        ss.raise_stop(round(float(new), 4))
        return True, "", old
