"""Spec s.8 position sizing and the s.7 trade calculator.

    Position value = NAV x risk budget / (stop distance + trading costs)

then capped by the s.3 allocation ceiling and by the remaining daily risk budget, and rounded
down to whole shares.
"""
from __future__ import annotations

import math
from dataclasses import dataclass


def round_tick(price: float, tick: float = 0.01) -> float:
    return round(round(price / tick) * tick, 10)


def position_value(nav: float, risk_pct: float, stop_pct: float, cost_pct: float) -> float:
    return nav * risk_pct / (stop_pct + cost_pct)


@dataclass
class TradePlan:
    ticker: str
    entry: float
    shares: int
    value: float
    stop: float
    target: float
    planned_loss: float      # incl. cost allowance (positive number)
    target_profit: float     # after cost allowance
    raw_value: float         # formula value before caps
    cap: str                 # which limit bound the size: "risk" | "allocation" | "daily_budget"


def plan_trade(ticker: str, nav: float, entry: float, stop_pct: float, target_pct: float,
               risk_pct: float = 0.005, cost_pct: float = 0.001, alloc_cap: float | None = None,
               risk_budget_left: float | None = None, tick: float = 0.01) -> TradePlan:
    raw = position_value(nav, risk_pct, stop_pct, cost_pct)
    value, cap = raw, "risk"
    if alloc_cap is not None and nav * alloc_cap < value:
        value, cap = nav * alloc_cap, "allocation"
    if risk_budget_left is not None:
        by_budget = max(0.0, risk_budget_left) / (stop_pct + cost_pct)
        if by_budget < value:
            value, cap = by_budget, "daily_budget"
    shares = int(math.floor(value / entry + 1e-9)) if entry > 0 else 0
    pos = shares * entry
    return TradePlan(
        ticker=ticker, entry=entry, shares=shares, value=round(pos, 2),
        stop=round_tick(entry * (1 - stop_pct), tick), target=round_tick(entry * (1 + target_pct), tick),
        planned_loss=round(pos * (stop_pct + cost_pct), 2),
        target_profit=round(pos * (target_pct - cost_pct), 2),
        raw_value=round(raw, 2), cap=cap,
    )
