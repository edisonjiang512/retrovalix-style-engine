"""Spec s.11 evaluation metrics + signal-frequency diagnostics."""
from __future__ import annotations

import numpy as np
import pandas as pd


def max_drawdown(eq: pd.Series) -> float:
    if eq.empty:
        return 0.0
    return float((eq / eq.cummax() - 1).min())


def summarize(res, start_capital: float) -> dict:
    tr, eq, sig = res.trades, res.equity, res.signals
    cfg = res.config
    out: dict = {}
    trade_days = sig[sig["window"] != ""].index.normalize().unique()
    tradable = sig[sig["rvol"].notna()]
    t0 = tradable.index[0] if len(tradable) else sig.index[0]
    t1 = sig.index[-1]
    eq_t = eq[eq.index >= t0]
    end_nav = float(eq.iloc[-1]) if len(eq) else start_capital
    out["period"] = f"{t0:%Y-%m-%d} to {t1:%Y-%m-%d}"
    out["sessions"] = int(tradable.index.normalize().nunique())
    out["start_nav"] = start_capital
    out["end_nav"] = round(end_nav, 2)
    out["net_return"] = round(end_nav / start_capital - 1, 5)
    out["max_drawdown"] = round(max_drawdown(pd.concat([pd.Series([start_capital]), eq_t])), 5)
    n = len(tr)
    out["trades"] = n
    if n:
        wins, losses = tr[tr.net_profit > 0], tr[tr.net_profit <= 0]
        out["win_rate"] = round(len(wins) / n, 4)
        out["avg_win"] = round(wins.net_profit.mean(), 2) if len(wins) else 0.0
        out["avg_loss"] = round(losses.net_profit.mean(), 2) if len(losses) else 0.0
        out["avg_win_pct"] = round(wins.return_pct.mean(), 5) if len(wins) else 0.0
        out["avg_loss_pct"] = round(losses.return_pct.mean(), 5) if len(losses) else 0.0
        gp, gl = wins.net_profit.sum(), -losses.net_profit.sum()
        out["profit_factor"] = round(gp / gl, 3) if gl > 0 else None
        out["total_costs"] = round(tr.costs.sum(), 2)
        sl = tr.stop_slippage_pct.dropna()
        out["stop_exits"] = int(len(sl))
        out["avg_stop_slippage_pct"] = round(float(sl.mean()), 5) if len(sl) else None
        out["max_stop_slippage_pct"] = round(float(sl.max()), 5) if len(sl) else None
        out["by_ticker"] = {k: {"trades": int(len(v)), "net": round(v.net_profit.sum(), 2),
                                "win_rate": round((v.net_profit > 0).mean(), 3)} for k, v in tr.groupby("ticker")}
        out["exit_reasons"] = tr.exit_reason.value_counts().to_dict()
        out["rule_compliance_pass"] = int((tr.rule_compliance == "Pass").sum())
    months = max(out["sessions"] / 21.0, 1e-9)
    out["trades_per_month"] = round(n / months, 1)
    # buy & hold over the same tradable window
    for tk in ("SOXX", "SOXL"):
        b = res.bars[tk]
        b = b[b.index >= t0]
        out[f"buy_hold_{tk}"] = round(float(b["close"].iloc[-1] / b["open"].iloc[0] - 1), 5)
    # signal diagnostics (bars where the strategy was flat and allowed to look)
    look = tradable[tradable["window"].isin(["primary", "midday", "secondary"]) & tradable["score"].notna()]
    out["signal_bars_evaluated"] = int(len(look))
    out["bars_8of8"] = int((look["score"] == 8).sum())
    out["days_with_8of8"] = int(look[look["score"] == 8].index.normalize().nunique())
    out["days_with_soxx_signal"] = int(look[look["decision"] == "SOXX"].index.normalize().nunique())
    out["score_distribution"] = {int(k): int(v) for k, v in look["score"].value_counts().sort_index().items()}
    chk = [c for c in look.columns if c.startswith("chk_")]
    out["check_pass_rate"] = {c[4:]: round(float(look[c].mean()), 3) for c in chk}
    out["orders_canceled"] = int((sig["order"] == "canceled").sum())
    out["fund_events"] = res.fund_events["event"].value_counts().to_dict() if len(res.fund_events) else {}
    return out


def format_table(s: dict) -> str:
    rows = [
        ("Period", s["period"]), ("Tradable sessions", s["sessions"]),
        ("Start / end NAV", f"${s['start_nav']:,.0f} -> ${s['end_nav']:,.2f}"),
        ("Net return", f"{s['net_return']:+.2%}"), ("Max drawdown", f"{s['max_drawdown']:.2%}"),
        ("Trades", s["trades"]), ("Trades / month (21 sessions)", s["trades_per_month"]),
    ]
    if s["trades"]:
        rows += [
            ("Win rate", f"{s['win_rate']:.1%}"),
            ("Avg win", f"${s['avg_win']:,.2f} ({s['avg_win_pct']:+.2%})"),
            ("Avg loss", f"${s['avg_loss']:,.2f} ({s['avg_loss_pct']:+.2%})"),
            ("Profit factor", s["profit_factor"]),
            ("Total costs", f"${s['total_costs']:,.2f}"),
            ("Stop exits / avg slippage", f"{s['stop_exits']} / {s['avg_stop_slippage_pct'] or 0:.3%}"),
            ("Rule compliance", f"{s['rule_compliance_pass']}/{s['trades']} pass"),
        ]
    rows += [("Buy & hold SOXX", f"{s['buy_hold_SOXX']:+.2%}"), ("Buy & hold SOXL", f"{s['buy_hold_SOXL']:+.2%}"),
             ("Days with an 8/8 bar", s["days_with_8of8"]), ("Bars 8/8 / evaluated", f"{s['bars_8of8']} / {s['signal_bars_evaluated']}")]
    w = max(len(r[0]) for r in rows)
    return "\n".join(f"{k:<{w}}  {v}" for k, v in rows)
