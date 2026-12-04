"""Spec s.5: the 8-point SOXL checklist on SOXX 5-minute candles, the SOXX fallback, and cash.

`build_features` computes every input for every SOXX bar (no look-ahead: each row only uses
bars that have closed). `evaluate` turns one row into a ChecklistResult usable both by the
backtester and by the live desk.
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .. import indicators as ind

ITEMS = [
    ("time", "Time is after 10:00 a.m. and before the entry cutoff"),
    ("vwap", "SOXX is above VWAP and VWAP is rising"),
    ("breakout", "SOXX closes above its first 30-minute range"),
    ("hhhl", "Recent five-minute candles show higher highs and higher lows"),
    ("rvol", "Relative volume is at least 1.5x normal"),
    ("qqq", "QQQ is above its VWAP"),
    ("semis", "At least 4 of NVDA, AMD, AVGO, MU, TSM, INTC above VWAP"),
    ("catalyst", "No imminent major catalyst or active risk restriction"),
]


@dataclass
class ChecklistResult:
    checks: dict            # item -> bool
    score: int              # 0..8
    decision: str           # "SOXL" | "SOXX" | "CASH"
    reason: str

    def lines(self) -> list[str]:
        return [f"[{'x' if self.checks[k] else ' '}] {txt}" for k, txt in ITEMS]


def build_features(bars: dict[str, pd.DataFrame], cfg: dict) -> pd.DataFrame:
    d, sg = cfg["data"], cfg["signal"]
    bm = d["bar_minutes"]
    sx = bars[d["signal"]]
    idx = sx.index
    f = pd.DataFrame(index=idx)
    f["close"] = sx["close"]
    f["high"] = sx["high"]
    f["low"] = sx["low"]
    f["vwap"] = ind.session_vwap(sx)
    f["vwap_rising"] = ind.vwap_rising(f["vwap"], sg["vwap_slope_bars"])
    f["above_vwap"] = f["close"] > f["vwap"]
    orr = ind.opening_range(sx, sg["opening_range_min"], bm)
    f = f.join(orr)
    f["breakout"] = orr["or_done"] & (f["close"] > orr["or_high"])
    f["hhhl"] = ind.higher_highs_lows(sx, sg["hhhl_bars"])
    f["lower_lows"] = ind.lower_lows(sx, 2)
    f["rvol"] = ind.rvol(sx, sg["rvol_lookback_sessions"], sg["rvol_min_sessions"])

    def above(t):
        b = bars[t].reindex(idx)
        b = b.groupby(b.index.date).ffill()
        return (b["close"] > ind.session_vwap(bars[t]).reindex(idx).groupby(idx.date).ffill()).fillna(False)

    f["qqq_above_vwap"] = above(d["market"])
    semis = pd.DataFrame({t: above(t) for t in d["semis"]})
    f["semis_above"] = semis.sum(axis=1).astype(int)
    for t in d["semis"]:
        f[f"{t}_above"] = semis[t]
    lev = bars[d["leveraged"]].reindex(idx)
    f["soxl_close"] = lev["close"]
    f["session_high"] = sx["high"].groupby(idx.date).cummax()
    f["decision_time"] = idx + pd.Timedelta(minutes=bm)
    return f


def evaluate(row, cfg: dict, time_ok: bool, catalyst_ok: bool, window: str = "primary",
             uncertain: bool = False) -> ChecklistResult:
    sg = cfg["signal"]
    rv = row["rvol"]
    rv = 0.0 if pd.isna(rv) else float(rv)
    checks = {
        "time": bool(time_ok),
        "vwap": bool(row["above_vwap"] and row["vwap_rising"]),
        "breakout": bool(row["breakout"]),
        "hhhl": bool(row["hhhl"]),
        "rvol": rv >= sg["rvol_strong"],
        "qqq": bool(row["qqq_above_vwap"]),
        "semis": int(row["semis_above"]) >= sg["semis_min_strong"],
        "catalyst": bool(catalyst_ok),
    }
    score = sum(checks.values())
    if not time_ok:
        return ChecklistResult(checks, score, "CASH", "outside entry window")
    if not row["above_vwap"] and row["lower_lows"]:
        return ChecklistResult(checks, score, "CASH", "SOXX below VWAP making lower lows")
    if window == "midday" and not cfg["schedule"].get("midday_trading", True):
        return ChecklistResult(checks, score, "CASH", "midday: monitoring only")
    need = int(sg.get("required_points", 8))   # spec: 8/8; time + catalyst are always mandatory
    if score >= need and checks["time"] and checks["catalyst"] and not uncertain:
        return ChecklistResult(checks, score, "SOXL", f"{score}/8 strong bullish" + ("" if need == 8 else f" (needs {need})"))
    if window == "midday" and cfg["schedule"].get("midday_requires_strong", True):
        return ChecklistResult(checks, score, "CASH", "midday: strong confirmation only")
    # SOXX fallback: breakout + positive trend present, but evidence insufficient for leverage
    moderate = (
        row["above_vwap"] and checks["breakout"] and checks["qqq"]
        and rv >= sg["rvol_moderate"] and int(row["semis_above"]) >= sg["semis_min_moderate"]
    )
    # a catalyst blocks leverage; the fallback to unlevered SOXX is still blocked to stay conservative
    if moderate and catalyst_ok:
        why = "uncertain regime (VIX)" if uncertain and score >= need else f"{score}/8, RVOL {rv:.2f}x"
        return ChecklistResult(checks, score, "SOXX", f"moderate: {why}")
    return ChecklistResult(checks, score, "CASH", f"{score}/8 insufficient")
