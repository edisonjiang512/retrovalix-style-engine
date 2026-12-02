"""Event-driven 5-minute backtester for the spec s.5-s.8 SOXX/SOXL strategy.

Timing (no look-ahead): a signal is evaluated when a SOXX bar closes; the entry is a limit order
on the NEXT bar of the traded ETF, valid for 5 minutes (one bar), never chased. Stops/targets are
checked intrabar against the stop in force at the bar's start; signal-based exits (VWAP reversal,
breakout failure, time stop, fund rules, catalyst) fill at the next bar's open.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .calendar import day_schedule, sessions
from .risk.fund import FundGuard
from .risk.sizing import plan_trade
from .risk.stops import PortfolioState, StopRules, StopState, make_scaler
from .strategy.catalysts import CatalystCalendar
from .strategy.checklist import build_features, evaluate


@dataclass
class Position:
    ticker: str
    shares: int
    entry: float
    entry_time: pd.Timestamp
    stops: StopState
    plan: object
    meta: dict
    breakout_level: float
    below_count: int = 0
    pending_exit: str | None = None
    nav_at_entry: float = 0.0


@dataclass
class BacktestResult:
    trades: pd.DataFrame
    equity: pd.Series
    signals: pd.DataFrame
    fund_events: pd.DataFrame
    config: dict
    bars: dict = field(default_factory=dict)


def vix_regime(vix: pd.DataFrame | None, day, rg: dict) -> tuple[bool, str]:
    if vix is None or vix.empty:
        return False, "no VIX data"
    prior = vix[vix.index.date < day]["close"]
    if len(prior) < 2:
        return False, "insufficient VIX history"
    last, before = prior.iloc[-1], prior.iloc[-2]
    chg = last / before - 1
    if chg >= rg["uncertain_vix_change"] or last >= rg["uncertain_vix_level"]:
        return True, f"VIX {last:.2f} ({chg:+.1%} prior day)"
    return False, f"VIX {last:.2f} ({chg:+.1%} prior day)"


def run_backtest(bars: dict[str, pd.DataFrame], cfg: dict, vix: pd.DataFrame | None = None,
                 trade_start: str | None = None) -> BacktestResult:
    d, sc, rk, ex = cfg["data"], cfg["schedule"], cfg["risk"], cfg["execution"]
    bm = d["bar_minutes"]
    feats = build_features(bars, cfg)
    guard = FundGuard.from_config(rk, cfg["signal"])
    cats = CatalystCalendar.from_config(cfg.get("catalysts", {}))
    scaler = make_scaler(rk.get("stop_scaler", "none"))
    rules = {t: StopRules.from_config(cfg["stops"][t]) for t in ("SOXL", "SOXX")}
    alloc = cfg["allocation"]
    cost_side, cost_allow = ex["cost_per_side"], rk["cost_allowance"]
    slip = ex["stop_slippage"]
    inst = {"SOXL": bars[d["leveraged"]], "SOXX": bars[d["signal"]]}

    days = sessions(feats.index[0].date(), feats.index[-1].date())
    first_trade_day = pd.Timestamp(trade_start).date() if trade_start else None
    trades, equity, sig_rows = [], {}, []
    prev_month = None

    for day, g in feats.groupby(feats.index.date):
        if day not in days.index:
            continue
        sched = day_schedule(day, days.loc[day, "open"], days.loc[day, "close"], sc)
        trading_day = (first_trade_day is None or day >= first_trade_day) and g["rvol"].notna().any()
        guard.new_session(g.index[0], new_month=(prev_month is not None and day.month != prev_month))
        prev_month = day.month
        uncertain, regime_note = vix_regime(vix, day, cfg["regime"])
        pos: Position | None = None
        pending = None           # dict(ticker, limit, plan, meta)
        reentry_level = None
        last_entry_time = None

        for t, row in g.iterrows():
            close_t = t + pd.Timedelta(minutes=bm)
            # ---------- 1. pending entry order on this bar ----------
            if pending is not None:
                b = inst[pending["ticker"]].loc[t] if t in inst[pending["ticker"]].index else None
                filled = None
                if b is not None and t < sched.entry_cutoff:
                    if b["open"] <= pending["limit"]:
                        filled = b["open"]
                    elif b["low"] <= pending["limit"]:
                        filled = pending["limit"]
                if filled is None:
                    pending["meta"]["note"] = "limit not filled in 5 min: canceled (no chase)"
                    sig_rows[-1]["order"] = "canceled"
                else:
                    tk = pending["ticker"]
                    st = PortfolioState(nav=guard.nav, hwm=guard.hwm, day_start_nav=guard.day_start_nav)
                    r = scaler.scale(tk, rules[tk], st)
                    ss = StopState(entry=filled, entry_time=t, rules=r, cost=cost_allow, tick=ex["tick"])
                    pos = Position(tk, pending["plan"].shares, filled, t, ss, pending["plan"], pending["meta"],
                                   breakout_level=pending["meta"]["breakout_level"], nav_at_entry=guard.nav)
                    guard.on_entry(t)
                    last_entry_time = t
                    sig_rows[-1]["order"] = f"filled {filled:.2f}"
                pending = None

            # ---------- 2. exits on this bar ----------
            if pos is not None:
                b = inst[pos.ticker].loc[t] if t in inst[pos.ticker].index else None
                fill = None
                if b is not None:
                    s = slip[pos.ticker]
                    if t >= sched.flat:
                        fill = (b["open"] * (1 - s), "market close cutoff", None)
                    elif pos.pending_exit:
                        fill = (b["open"] * (1 - s), pos.pending_exit, None)
                    else:
                        ef = pos.stops.check_bar(b["open"], b["high"], b["low"], s)
                        if ef:
                            fill = (ef.price, ef.reason, ef.stop_ref)
                        else:
                            pos.stops.update_after_bar(b["high"])
                if fill:
                    trades.append(_close_trade(pos, t, fill, cost_side, guard, sched, cfg))
                    reentry_level = max(feats.loc[pos.entry_time:t, "high"].max(), row["or_high"] or 0)
                    pos = None

            # ---------- 3. decisions at the bar close ----------
            window = sched.window(close_t)
            cat = cats.active(close_t)
            rec = {"time": t, "decision_time": close_t, "window": window, "regime": "uncertain" if uncertain else "normal",
                   "catalyst": cat or "", "fund_block": "", "order": ""}
            if pos is not None:
                pb = inst[pos.ticker].loc[t] if t in inst[pos.ticker].index else None
                px = pb["close"] if pb is not None else pos.entry
                mtm = guard.nav + pos.shares * (px - pos.entry) - cost_side * pos.shares * pos.entry
                action = guard.mark(close_t, mtm)
                if action:
                    pos.pending_exit = {"exit_stop_day": "1% daily loss rule", "exit_suspend": "5% drawdown suspension",
                                        "exit_pause": "3% drawdown review"}[action]
                elif row["close"] < row["vwap"]:
                    pos.pending_exit = "trend reversal: SOXX closed below VWAP"
                else:
                    pos.below_count = pos.below_count + 1 if row["close"] < pos.breakout_level else 0
                    if pos.below_count >= 2:
                        pos.pending_exit = "trend reversal: 2 closes below breakout level"
                    elif pos.stops.time_stop_due(close_t, px):
                        pos.pending_exit = "time stop (45 min, gain below threshold)"
                    elif pos.ticker == "SOXL" and cat:
                        pos.pending_exit = f"catalyst ahead: {cat}"
                equity[close_t] = mtm
                rec.update({"decision": "HOLD " + pos.ticker, "score": None, "reason": pos.pending_exit or "in position",
                            "pos_ticker": pos.ticker, "pos_shares": pos.shares, "pos_entry": round(pos.entry, 4),
                            "pos_entry_time": pos.entry_time.strftime("%H:%M"),
                            "pos_stop": round(pos.stops.stop, 4), "pos_target": round(pos.stops.target, 4),
                            "pos_px": round(float(px), 4), "pos_upl": round(float(mtm - guard.nav), 2),
                            "pos_stage": "trailing" if pos.stops.trailing else
                                         ("breakeven" if pos.stops.protected else "initial")})
            else:
                equity[close_t] = guard.nav
                time_ok = trading_day and sched.no_trade_until <= close_t < sched.entry_cutoff
                res = evaluate(row, cfg, time_ok, cat is None and not guard.suspended, window, uncertain)
                rec.update({"decision": res.decision, "score": res.score, "reason": res.reason,
                            **{f"chk_{k}": v for k, v in res.checks.items()}})
                if res.decision != "CASH" and pending is None:
                    ok, why = guard.can_enter(close_t)
                    if ok and reentry_level is not None and cfg["signal"]["reentry_requires_new_high"] \
                            and row["close"] <= reentry_level:
                        ok, why = False, "re-entry needs a new confirmed breakout"
                    if not ok:
                        rec["fund_block"] = why
                    else:
                        tk = res.decision
                        ib = inst[tk].loc[t]
                        limit = round(ib["close"] * (1 + ex["limit_buffer"]), 2)
                        cap = alloc["uncertain_SOXX"] if (uncertain and tk == "SOXX") else alloc[tk]
                        st = PortfolioState(nav=guard.nav, hwm=guard.hwm, day_start_nav=guard.day_start_nav)
                        r = scaler.scale(tk, rules[tk], st)
                        plan = plan_trade(tk, guard.nav, limit, r.stop, r.target, rk["risk_per_trade"], cost_allow,
                                          cap, guard.risk_budget_left(0.0), ex["tick"])
                        if plan.shares > 0:
                            lvl = row["or_high"] if reentry_level is None else reentry_level
                            pending = {"ticker": tk, "limit": limit, "plan": plan,
                                       "meta": {"signal_time": t, "reason": res.reason, "score": res.score,
                                                "rvol": float(row["rvol"]), "window": window,
                                                "regime": regime_note, "uncertain": uncertain,
                                                "breakout_level": float(lvl), "trade_no": guard.trades_today + 1,
                                                "risk_budget_left": guard.risk_budget_left(0.0),
                                                "semis_above": int(row["semis_above"])}}
                            rec["order"] = f"limit {tk} {plan.shares} @ {limit:.2f}"
                        else:
                            rec["fund_block"] = "risk budget exhausted"
            # fund-risk state at this bar close (for the dashboard's replay meters)
            rec.update({"nav": round(float(equity[close_t]), 2), "day_start_nav": round(guard.day_start_nav, 2),
                        "hwm": round(guard.hwm, 2), "trades_today": guard.trades_today,
                        "losses_today": guard.losses_today,
                        "fund_state": ("suspended" if guard.suspended else "paused" if guard.pause_left > 0
                                       else guard.stopped_for_day or "")})
            sig_rows.append(rec)

        if pos is not None:   # safety: should be flat already
            b = inst[pos.ticker].loc[:g.index[-1]].iloc[-1]
            trades.append(_close_trade(pos, g.index[-1], (b["close"], "end of data", None), cost_side, guard, sched, cfg))

    tr = pd.DataFrame(trades)
    eq = pd.Series(equity).sort_index()
    signals = pd.DataFrame(sig_rows).set_index("time")
    signals = signals.join(feats[["close", "vwap", "or_high", "or_low", "rvol", "semis_above", "qqq_above_vwap"]])
    return BacktestResult(tr, eq, signals, pd.DataFrame(guard.events), cfg, bars)


def _close_trade(pos: Position, t, fill, cost_side, guard: FundGuard, sched, cfg) -> dict:
    px, reason, stop_ref = fill
    gross = pos.shares * (px - pos.entry)
    costs = cost_side * pos.shares * (pos.entry + px)
    net = gross - costs
    guard.on_exit(t, net)
    rk = cfg["risk"]
    plan = pos.plan
    hist = pos.stops.stop_history
    checks = {
        "entry_window": cfg["schedule"]["no_trade_until"] <= pos.entry_time.strftime("%H:%M")
        and pos.entry_time < sched.entry_cutoff,
        "risk_le_budget": plan.planned_loss <= rk["risk_per_trade"] * pos.nav_at_entry + 1.0,
        "trades_le_max": pos.meta["trade_no"] <= rk["max_trades_per_day"],
        "alloc_cap": plan.value <= cfg["allocation"][pos.ticker] * pos.nav_at_entry + 1.0,
        "flat_by_cutoff": t <= sched.flat,
        "stop_never_lowered": all(b >= a for a, b in zip(hist, hist[1:])),
        "loss_within_plan": net >= -1.25 * plan.planned_loss,
    }
    fails = [k for k, v in checks.items() if not v]
    return {
        "date": pos.entry_time.date().isoformat(),
        "entry_time": pos.entry_time.strftime("%Y-%m-%d %H:%M"),
        "ticker": pos.ticker,
        "entry_reason": f"Opening-range breakout ({pos.meta['reason']})",
        "relative_volume": round(pos.meta["rvol"], 2),
        "market_conditions": ("Uncertain" if pos.meta["uncertain"] else
                              ("Strong bullish" if pos.ticker == "SOXL" else "Moderately bullish"))
                             + f"; {pos.meta['regime']}; {pos.meta['semis_above']}/6 semis > VWAP",
        "window": pos.meta["window"],
        "checklist_score": pos.meta["score"],
        "shares": pos.shares,
        "position_value": round(pos.shares * pos.entry, 2),
        "entry_price": round(pos.entry, 4),
        "planned_stop": round(hist[0], 2),          # from the actual fill price
        "planned_target": round(pos.stops.target, 2),
        "planned_loss": plan.planned_loss,
        "size_capped_by": plan.cap,
        "exit_time": t.strftime("%Y-%m-%d %H:%M"),
        "actual_exit": round(px, 4),
        "exit_reason": reason,
        "minutes_held": int((t - pos.entry_time).total_seconds() // 60),
        "gross_pnl": round(gross, 2),
        "costs": round(costs, 2),
        "net_profit": round(net, 2),
        "return_pct": round(px / pos.entry - 1, 5),
        "stop_trigger": stop_ref,
        "stop_slippage_pct": round(1 - px / stop_ref, 5) if stop_ref else None,
        "final_stop": round(hist[-1], 4),
        "nav_after": round(guard.nav, 2),
        "rule_compliance": "Pass" if not fails else "Fail: " + ", ".join(fails),
    }
