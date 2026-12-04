"""Pre-trade checks: the fund risk governor in front of every order ticket.

BLOCKS are hard rules (the order is refused): kill switch, fund suspended / paused / stopped for
the day, max trades per day, 15-minute re-entry wait, one position at a time, no averaging, every
entry needs a stop, 0.5% risk per trade, the remaining 1% daily loss budget, allocation ceilings,
cash, market closed for market orders.
WARNINGS need an explicit acknowledgement: outside the entry windows, the checklist does not
support the trade, catalyst window, uncertain VIX regime, data delayed/stale.
Sells that reduce a position are never blocked by fund rules.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from ..risk.sizing import plan_trade


@dataclass
class OrderRequest:
    ticker: str
    side: str = "buy"               # buy | sell
    type: str = "market"            # market | limit
    qty: int = 0
    limit: float | None = None
    stop: float | None = None
    target: float | None = None
    ack_warnings: bool = False
    reason: str = ""

    @classmethod
    def from_dict(cls, d: dict) -> "OrderRequest":
        def f(x):
            return None if x in (None, "", 0, "0") else float(x)
        return cls(ticker=str(d.get("ticker", "")).upper().strip(), side=str(d.get("side", "buy")).lower(),
                   type=str(d.get("type", "market")).lower(), qty=int(float(d.get("qty") or 0)),
                   limit=f(d.get("limit")), stop=f(d.get("stop")), target=f(d.get("target")),
                   ack_warnings=bool(d.get("ack_warnings")), reason=str(d.get("reason", ""))[:200])


@dataclass
class GateResult:
    blocks: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    plan: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.blocks

    def as_dict(self):
        return {"ok": self.ok, "blocks": self.blocks, "warnings": self.warnings, "plan": self.plan}


def check(office, req: OrderRequest, now: pd.Timestamp) -> GateResult:
    cfg = office.cfg
    rk, ex = cfg["risk"], cfg["execution"]
    g = GateResult()
    tk = req.ticker
    q = office.quotes.get(tk)
    clk = office.clock
    px = (q or {}).get("price")
    entry = req.limit if req.type == "limit" and req.limit else px
    pos = office.broker.positions()
    if not tk:
        g.blocks.append("Enter a ticker.")
        return g
    if req.side not in ("buy", "sell"):
        g.blocks.append("Side must be buy or sell.")
    if req.type not in ("market", "limit"):
        g.blocks.append("Type must be market or limit.")
    if req.type == "limit" and not req.limit:
        g.blocks.append("A limit order needs a limit price.")
    if px is None:
        g.blocks.append(f"No price for {tk}. Add it to the watchlist and wait for a quote.")
    if req.type == "market" and not clk.get("is_open"):
        g.blocks.append("Market is closed: paper market orders only fill during regular hours. "
                        "Use a limit order (it waits for the open) or wait for the open.")
    if req.qty <= 0 and req.side == "buy":
        g.blocks.append("Quantity must be at least 1 share (use SIZE IT for the formula size).")

    nav = office.nav()
    g.plan = {"nav": round(nav, 2), "price": px, "entry": entry}

    if req.side == "sell":
        held = pos.get(tk, {}).get("qty", 0)
        if not held:
            g.blocks.append(f"No {tk} position to sell. The office is long-only (no short selling).")
        elif req.qty > held:
            g.blocks.append(f"Selling {req.qty} but only {held} {tk} held.")
        if req.qty <= 0 and held:
            req.qty = held
        g.plan.update(qty=req.qty, value=round((entry or 0) * req.qty, 2))
        return g

    # ---------- buys ----------
    if office.kill:
        g.blocks.append("Kill switch is ON. Release it before opening new positions.")
    ok, why = office.guard.can_enter(now)
    if not ok:
        g.blocks.append(f"Fund rule: {why}.")
    if tk in pos:
        g.blocks.append(f"Already holding {tk}: no averaging up or down (one entry per position).")
    elif len(pos) >= rk.get("max_open_positions", 1):
        g.blocks.append(f"Max open positions ({rk.get('max_open_positions', 1)}) reached: "
                        f"close {', '.join(pos)} first (never hold SOXL and SOXX together).")
    if any(o["ticker"] == tk and o["side"] == "buy" for o in office.broker.working_orders()):
        g.blocks.append(f"There is already a working buy order for {tk}.")
    if entry is None:
        return g

    rules = office.rules_for(tk)
    stop = req.stop
    if stop is None and rules is not None:
        stop = round(entry * (1 - rules.stop), 2)
        g.warnings.append(f"No stop entered: using the {tk} rule stop {stop:.2f} (-{rules.stop:.2%}).")
    if stop is None:
        g.blocks.append("Every entry needs a stop price.")
        return g
    if stop >= entry:
        g.blocks.append(f"Stop {stop:.2f} must be below the entry {entry:.2f}.")
        return g
    stop_pct = 1 - stop / entry
    cost = rk["cost_allowance"]
    qty = max(0, req.qty)
    value = qty * entry
    loss = qty * (entry - stop) + value * cost
    limit_loss = nav * rk["risk_per_trade"]
    open_risk = office.open_risk()
    budget = office.guard.risk_budget_left(open_risk)
    alloc = cfg["allocation"].get(tk)
    if alloc is not None and tk == "SOXX" and office.strategy.get("uncertain"):
        alloc = cfg["allocation"]["uncertain_SOXX"]
    target_pct = rules.target if rules is not None and rules.target < 9 else 0.0
    sized = plan_trade(tk, nav, entry, stop_pct, target_pct, rk["risk_per_trade"], cost, alloc, budget, ex["tick"])
    g.plan.update(qty=qty, stop=round(stop, 4), stop_pct=round(stop_pct, 5), value=round(value, 2),
                  planned_loss=round(loss, 2), risk_pct_nav=round(loss / nav, 5) if nav else None,
                  risk_limit=round(limit_loss, 2), daily_budget_left=round(budget, 2),
                  max_qty=sized.shares, max_qty_capped_by=sized.cap, alloc_cap=alloc,
                  target=req.target or (round(entry * (1 + rules.target), 2) if rules is not None and rules.target < 9 else None))
    if qty:
        if loss > limit_loss + 1.0:
            g.blocks.append(f"Planned loss ${loss:,.2f} = {loss / nav:.2%} of NAV; the limit is "
                            f"{rk['risk_per_trade']:.2%} (${limit_loss:,.2f}). Max {sized.shares} shares at this stop.")
        if loss > budget + 1.0:
            g.blocks.append(f"Daily loss budget left is ${max(0.0, budget):,.2f} "
                            f"({rk['daily_loss_limit']:.0%} of start-of-day NAV minus losses and open risk); "
                            f"this trade risks ${loss:,.2f}.")
        if alloc is not None and value > nav * alloc + 1.0:
            g.blocks.append(f"{tk} allocation ceiling is {alloc:.1%} of NAV (${nav * alloc:,.0f}); "
                            f"this order is ${value:,.0f}.")
        elif alloc is None and value > nav * 0.40:
            g.warnings.append(f"{tk} has no allocation rule; this order is {value / nav:.0%} of NAV.")
        if value * (1 + ex["cost_per_side"]) > office.broker.cash + 1e-6:
            g.blocks.append(f"Not enough paper cash (${office.broker.cash:,.2f}) for ${value:,.2f}.")

    # ---------- warnings ----------
    w = clk.get("window")
    if clk.get("is_open") and w in ("opening", "closed_for_entries"):
        g.warnings.append("Outside the entry windows (no entries 9:30-10:00 or after the entry cutoff).")
    if clk.get("is_open") and w == "midday":
        g.warnings.append("Midday window (11:30-13:30): the spec only allows strong 8/8 setups.")
    st = office.strategy or {}
    if tk in ("SOXL", "SOXX") and st.get("decision") and st.get("decision") != tk:
        g.warnings.append(f"Checklist says {st.get('decision')} ({st.get('score')}/8: {st.get('reason')}), not {tk}.")
    if st.get("catalyst"):
        g.warnings.append(f"Catalyst window active: {st['catalyst']}.")
    if tk == "SOXL" and st.get("uncertain"):
        g.warnings.append("Uncertain VIX regime: the spec reduces exposure (no SOXL).")
    if q and q.get("age_sec") is not None and q["age_sec"] > 180 and clk.get("is_open"):
        g.warnings.append(f"{tk} quote is {q['age_sec'] // 60} min old (free delayed data).")
    return g
