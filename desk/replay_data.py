"""Builds the JSON payload for the dashboard's bar-by-bar replay desk.

Everything here is computed from the backtest result and the cached bars: no synthetic values.
The payload is columnar (one array per field per session) so the offline HTML stays small.

Fields that are *derived display metrics* (not engine inputs) are defined once here:
    vd    SOXX close vs session VWAP, %
    mom   3-bar (15 min) SOXX % change
    acc   change of `mom` vs the previous bar (pp)
    flow  volume-weighted close-location pressure over 6 bars, -100..+100 (OHLCV proxy for order flow;
          there is no tape / Level 2 in the free data)
    trk   SOXL since-open return minus 3x SOXX since-open return (pp): how well the ETF is tracking 3x
    rs    SOXX/SPY ratio vs previous close, % (semis relative strength, spec Tier 2)
    qd    QQQ close vs QQQ session VWAP, %
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import indicators as ind
from .backtest import vix_regime
from .calendar import day_schedule, sessions
from .strategy.checklist import ITEMS, build_features, evaluate
from .strategy.catalysts import CatalystCalendar

SEMIS_ORDER = None


def _r(x, n=4):
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), n)


def _col(s: pd.Series, n=4):
    return [_r(v, n) if pd.notna(v) else None for v in s.astype(float)]


def tradable_days(res) -> list:
    sig = res.signals
    return sorted({d for d, g in sig.groupby(sig.index.date) if g["rvol"].notna().any()})


def _flow(df: pd.DataFrame, n: int = 6) -> pd.Series:
    rng = (df["high"] - df["low"]).replace(0, np.nan)
    clv = ((df["close"] - df["low"]) - (df["high"] - df["close"])) / rng
    num = (clv.fillna(0) * df["volume"]).groupby(df.index.date).transform(lambda s: s.rolling(n, min_periods=1).sum())
    den = df["volume"].groupby(df.index.date).transform(lambda s: s.rolling(n, min_periods=1).sum())
    return 100 * num / den.replace(0, np.nan)


def build_payload(res, daily: dict, alerts: pd.DataFrame, cfg: dict) -> dict:
    d = cfg["data"]
    bars = res.bars
    feats = build_features(bars, cfg)
    sig = res.signals
    sx = bars[d["signal"]]
    idx = sx.index
    semis = list(d["semis"])
    cats = CatalystCalendar.from_config(cfg.get("catalysts", {}))
    days_tbl = sessions(idx[0].date(), idx[-1].date())

    def aligned(tk, col="close"):
        b = bars[tk].reindex(idx)
        return b.groupby(b.index.date)[col].ffill()

    qqq = bars[d["market"]]
    qvw = ind.session_vwap(qqq).reindex(idx).groupby(idx.date).ffill()
    qd = (aligned(d["market"]) / qvw - 1) * 100
    spy_c = aligned(d["broad"])
    spy_prev = ind.prev_close_map(bars[d["broad"]]).reindex(idx)
    sx_prev = ind.prev_close_map(sx)
    rs = ((sx["close"] / spy_c) / (sx_prev / spy_prev) - 1) * 100
    soxl = aligned(d["leveraged"])
    soxl_open = bars[d["leveraged"]]["open"].groupby(bars[d["leveraged"]].index.date).transform("first").reindex(idx)
    soxl_open = soxl_open.groupby(idx.date).ffill()
    sx_open = sx["open"].groupby(idx.date).transform("first")
    trk = (soxl / soxl_open - 1) * 100 - 3 * (sx["close"] / sx_open - 1) * 100
    mom = sx["close"].groupby(idx.date).transform(lambda s: s.pct_change(3)) * 100
    acc = mom.groupby(idx.date).diff()
    flow = _flow(sx)
    vd = (sx["close"] / feats["vwap"] - 1) * 100
    day_chg = (sx["close"] / sx_prev - 1) * 100

    vix = daily.get(d["vix"])
    out_days = []
    al = alerts.copy() if len(alerts) else pd.DataFrame(columns=["time", "ticker", "rule", "message", "priority"])
    fe = res.fund_events.copy() if len(res.fund_events) else pd.DataFrame(columns=["time", "event", "detail"])
    if len(fe):
        fe["time"] = pd.to_datetime(fe["time"], utc=True).dt.tz_convert("America/New_York")
    tr = res.trades

    for day in tradable_days(res):
        g = sig[sig.index.date == day]
        f = feats.loc[g.index]
        sched = day_schedule(day, days_tbl.loc[day, "open"], days_tbl.loc[day, "close"], cfg["schedule"])
        uncertain, regime_note = vix_regime(vix, day, cfg["regime"])
        vix_last = vix_chg = None
        if vix is not None:
            prior = vix[vix.index.date < day]["close"]
            if len(prior) >= 2:
                vix_last, vix_chg = float(prior.iloc[-1]), float(prior.iloc[-1] / prior.iloc[-2] - 1) * 100
        # checklist for EVERY bar (the backtest skips it while a position is open)
        chk_mask, score, would = [], [], []
        for t, row in f.iterrows():
            close_t = t + pd.Timedelta(minutes=d["bar_minutes"])
            cat = cats.active(close_t)
            time_ok = sched.no_trade_until <= close_t < sched.entry_cutoff
            r = evaluate(row, cfg, time_ok, cat is None, sched.window(close_t), uncertain)
            chk_mask.append(sum((1 << i) for i, (k, _) in enumerate(ITEMS) if r.checks[k]))
            score.append(r.score)
            would.append(r.decision)
        sf = np.zeros(len(f), dtype=int)
        for i, tk in enumerate(semis):
            sf += f[f"{tk}_above"].astype(int).values << i
        ix = g.index
        pos = g["pos_ticker"].notna()

        def pc(name, n=4):
            return _col(g[name], n) if name in g else [None] * len(g)

        dec_t = (ix + pd.Timedelta(minutes=d["bar_minutes"]))
        keys = [x.strftime("%Y-%m-%d %H:%M") for x in dec_t]
        # events (entries / exits / stop raises / cancels / blocks / fund events)
        events = []
        pos_idx = {t: i for i, t in enumerate(ix)}
        tt = tr[tr["date"] == day.isoformat()] if len(tr) else tr
        for _, r in tt.iterrows():
            ti = pd.Timestamp(r.entry_time).tz_localize("America/New_York")
            xi = pd.Timestamp(r.exit_time).tz_localize("America/New_York")
            if ti in pos_idx:
                events.append({"i": pos_idx[ti], "k": "ENTRY", "tone": "g", "ticker": r.ticker,
                               "txt": f"BUY {int(r.shares)} {r.ticker} @ {r.entry_price:.2f}",
                               "sub": f"stop {r.planned_stop:.2f} / target {r.planned_target:.2f} / RVOL {r.relative_volume:.2f}x"})
            if xi in pos_idx:
                events.append({"i": pos_idx[xi], "k": "EXIT", "tone": "g" if r.net_profit > 0 else "r", "ticker": r.ticker,
                               "txt": f"SELL {r.ticker} @ {r.actual_exit:.2f}  net ${r.net_profit:,.2f}",
                               "sub": str(r.exit_reason), "val": float(r.net_profit)})
        ps = g["pos_stop"].values
        stg = g["pos_stage"].values
        for i in range(1, len(g)):
            if pos.iloc[i] and pos.iloc[i - 1] and ps[i] > ps[i - 1] + 1e-9:
                events.append({"i": i, "k": "STOP", "tone": "b", "ticker": g["pos_ticker"].iloc[i],
                               "txt": f"STOP RAISED {ps[i-1]:.2f} -> {ps[i]:.2f}", "sub": f"stage: {stg[i]} (stops only move up)"})
        for i, (t, r) in enumerate(g.iterrows()):
            if r["order"] == "canceled":
                events.append({"i": min(i + 1, len(g) - 1), "k": "CANCEL", "tone": "a", "ticker": "",
                               "txt": "LIMIT CANCELED", "sub": "not filled in 5 min, never chased"})
            if isinstance(r["fund_block"], str) and r["fund_block"]:
                events.append({"i": i, "k": "BLOCK", "tone": "a", "ticker": "", "txt": "ENTRY BLOCKED",
                               "sub": r["fund_block"]})
            if r["decision"] in ("SOXL", "SOXX") and not pos.iloc[i]:
                events.append({"i": i, "k": "SIGNAL", "tone": "c", "ticker": r["decision"],
                               "txt": f"SIGNAL {r['decision']} {int(r['score'])}/8", "sub": str(r["reason"])})
        for _, r in fe[(fe["time"].dt.date == day)].iterrows() if len(fe) else []:
            tm = r["time"].floor("5min")
            j = pos_idx.get(tm - pd.Timedelta(minutes=d["bar_minutes"]))
            if j is None:
                j = len(g) - 1
            events.append({"i": j, "k": "FUND", "tone": "r" if r["event"] != "monthly_target" else "g", "ticker": "",
                           "txt": f"FUND RULE: {r['event']}", "sub": str(r["detail"])})
        events.sort(key=lambda e: e["i"])
        # alerts for the day, anchored to bar index by decision time
        a = al[al["time"].isin(keys)]
        kix = {k: i for i, k in enumerate(keys)}
        alr = [{"i": kix[r.time], "tk": r.ticker, "rule": r.rule, "msg": r.message,
                "p": float(r.price) if pd.notna(r.price) else None}
               for r in a.itertuples(index=False)]
        out_days.append({
            "date": day.isoformat(), "n": len(g),
            "t": [x.strftime("%H:%M") for x in dec_t], "ts": [x.strftime("%H:%M") for x in ix],
            "o": _col(sx["open"].loc[ix], 3), "h": _col(sx["high"].loc[ix], 3), "l": _col(sx["low"].loc[ix], 3),
            "c": _col(sx["close"].loc[ix], 3), "v": [int(x) for x in sx["volume"].loc[ix]],
            "vwap": _col(f["vwap"], 3), "orh": _col(f["or_high"], 3), "orl": _col(f["or_low"], 3),
            "rvol": _col(f["rvol"], 2), "semis": [int(x) for x in f["semis_above"]], "sf": [int(x) for x in sf],
            "qa": [int(x) for x in f["qqq_above_vwap"]], "qd": _col(qd.loc[ix], 3),
            "vd": _col(vd.loc[ix], 3), "mom": _col(mom.loc[ix], 3), "acc": _col(acc.loc[ix], 3),
            "flow": _col(flow.loc[ix], 1), "trk": _col(trk.loc[ix], 3), "rs": _col(rs.loc[ix], 3),
            "chg": _col(day_chg.loc[ix], 3), "sl": _col(soxl.loc[ix], 3),
            "chk": chk_mask, "score": score, "would": would,
            "dec": list(g["decision"]), "win": list(g["window"]), "reason": [str(x) for x in g["reason"]],
            "blk": [x if isinstance(x, str) else "" for x in g["fund_block"]],
            "cat": [x if isinstance(x, str) else "" for x in g["catalyst"]],
            "nav": _col(g["nav"], 2), "dsn": float(g["day_start_nav"].iloc[0]), "hwm": _col(g["hwm"], 2),
            "td": [int(x) for x in g["trades_today"]], "ld": [int(x) for x in g["losses_today"]],
            "fs": [x if isinstance(x, str) else "" for x in g["fund_state"]],
            "pt": [x if isinstance(x, str) else None for x in g["pos_ticker"]],
            "psh": [None if pd.isna(x) else int(x) for x in g["pos_shares"]],
            "pe": pc("pos_entry"), "pst": pc("pos_stop"), "ptg": pc("pos_target"), "ppx": pc("pos_px"),
            "pu": pc("pos_upl", 2), "pg": [x if isinstance(x, str) else None for x in g["pos_stage"]],
            "pet": [x if isinstance(x, str) else None for x in g["pos_entry_time"]],
            "vix": _r(vix_last, 2), "vixc": _r(vix_chg, 1), "uncertain": bool(uncertain),
            "events": events, "alerts": alr,
            "prev_close": _r(float(sx_prev.loc[ix[0]]), 3),
        })
    return {"days": out_days, "items": [t for _, t in ITEMS], "semis": semis}


def correlation_matrix(bars: dict, tickers: list[str]) -> dict:
    rets = {}
    for tk in tickers:
        c = bars[tk]["close"]
        rets[tk] = c.groupby(c.index.date).pct_change()
    df = pd.DataFrame(rets).dropna()
    m = df.corr()
    return {"tk": tickers, "m": [[_r(m.loc[a, b], 2) for b in tickers] for a in tickers], "n": int(len(df))}


def bootstrap_mean(trades: pd.DataFrame, n_boot: int = 20000, seed: int = 7) -> dict:
    """Bootstrap distribution of the mean net trade return (net P&L / position value)."""
    if len(trades) < 2:
        return {"n": int(len(trades))}
    x = (trades["net_profit"] / trades["position_value"]).values * 100
    rng = np.random.default_rng(seed)
    means = rng.choice(x, size=(n_boot, len(x)), replace=True).mean(axis=1)
    hist, edges = np.histogram(means, bins=48)
    return {"n": int(len(x)), "mean": _r(x.mean(), 3), "lo": _r(np.percentile(means, 2.5), 3),
            "hi": _r(np.percentile(means, 97.5), 3), "p_pos": _r((means > 0).mean(), 3),
            "hist": [int(h) for h in hist], "edges": [_r(e, 3) for e in edges]}
