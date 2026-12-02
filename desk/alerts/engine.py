"""Spec s.6 price & volume alerts. One engine for historical replay and for the live monitor.

Alerts are notifications to investigate, never instructions to trade. Regular-session only;
premarket quotes are tagged separately by the live monitor.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .. import indicators as ind


@dataclass
class Tick:
    ticker: str
    time: pd.Timestamp
    price: float
    prev_close: float | None = None
    price_5m_ago: float | None = None
    vwap: float | None = None
    prev_vwap_side: int | None = None      # +1 above / -1 below on the previous tick
    or_high: float | None = None
    or_low: float | None = None
    rvol: float | None = None
    session: str = "regular"


@dataclass
class AlertEngine:
    cfg: dict
    notifiers: list = field(default_factory=list)
    log: list = field(default_factory=list)
    _fired: set = field(default_factory=set)
    _day = None
    _last_rvol: dict = field(default_factory=dict)
    _last_time: dict = field(default_factory=dict)

    def _emit(self, tick: Tick, rule: str, msg: str, key=None, priority="default"):
        if key is not None:
            k = (tick.time.date(), tick.ticker, key)
            if k in self._fired:
                return
            self._fired.add(k)
        else:
            cd = self.cfg.get("repeat_cooldown_min", 0)
            lt = self._last_time.get((tick.ticker, rule))
            if cd and lt is not None and tick.time - lt < pd.Timedelta(minutes=cd):
                return
            self._last_time[(tick.ticker, rule)] = tick.time
        a = {"time": tick.time.strftime("%Y-%m-%d %H:%M"), "ticker": tick.ticker, "rule": rule,
             "message": msg, "price": round(tick.price, 4), "session": tick.session, "priority": priority}
        self.log.append(a)
        for n in self.notifiers:
            n.send(a)

    def on_tick(self, k: Tick) -> None:
        a = self.cfg
        sym = k.ticker
        chg = (k.price / k.prev_close - 1) if k.prev_close else None
        m5 = (k.price / k.price_5m_ago - 1) if k.price_5m_ago else None
        semis = set(self.cfg.get("semis", []))
        research = set(a.get("research", []))
        if sym == "SOXX":
            if chg is not None:
                for lv in a["soxx_prev_close"]:
                    if chg >= lv:
                        self._emit(k, f"SOXX +{lv:.1%} vs prev close", f"{chg:+.2%} from previous close", ("pc+", lv))
                    if chg <= -lv:
                        self._emit(k, f"SOXX -{lv:.1%} vs prev close", f"{chg:+.2%} from previous close", ("pc-", lv))
            if m5 is not None and abs(m5) >= a["soxx_5min"]:
                self._emit(k, "SOXX 5-min move", f"{m5:+.2%} within five minutes")
            if a.get("soxx_vwap_cross") and k.vwap and k.prev_vwap_side is not None:
                side = 1 if k.price > k.vwap else -1
                if side != k.prev_vwap_side:
                    self._emit(k, "SOXX VWAP cross", f"crossed {'above' if side > 0 else 'below'} VWAP {k.vwap:.2f}")
            if a.get("soxx_or_break") and k.or_high:
                if k.price > k.or_high:
                    self._emit(k, "SOXX opening-range breakout", f"above 30-min high {k.or_high:.2f}", "orh")
                if k.price < k.or_low:
                    self._emit(k, "SOXX opening-range breakdown", f"below 30-min low {k.or_low:.2f}", "orl")
            if k.rvol is not None and not pd.isna(k.rvol):
                prev = self._last_rvol.get(sym, 0.0)
                for lv in a["soxx_rvol"]:
                    if k.rvol >= lv > prev:
                        self._emit(k, f"SOXX RVOL > {lv}x", f"relative volume {k.rvol:.2f}x",
                                   priority="high" if lv >= 2 else "default")
                self._last_rvol[sym] = k.rvol
        if sym == "SOXL" and m5 is not None and abs(m5) >= a["soxl_5min"]:
            self._emit(k, "SOXL 5-min move", f"{m5:+.2%} within five minutes", priority="high")
        if sym == "QQQ" and chg is not None and abs(chg) >= a["qqq_prev_close"]:
            self._emit(k, "QQQ 1% vs prev close", f"{chg:+.2%} from previous close", ("qqq", chg > 0))
        if sym in ("^VIX", "VIX") and chg is not None and chg >= a["vix_prev_close_up"]:
            self._emit(k, "VIX +10% risk review", f"{chg:+.2%} from previous close", "vix", priority="high")
        if sym in semis and chg is not None and abs(chg) >= a["semis_prev_close"]:
            self._emit(k, "Key semi 3% move", f"{chg:+.2%} from previous close", ("semi", chg > 0))
        if sym in research and chg is not None and abs(chg) >= a["research_prev_close"]:
            self._emit(k, "Research stock 5% move", f"{chg:+.2%} from previous close", ("res", chg > 0))


def replay(bars: dict[str, pd.DataFrame], daily: dict[str, pd.DataFrame], cfg: dict, notifiers=None,
           start=None) -> pd.DataFrame:
    """Run the alert engine over historical 5-minute bars (each bar close = one tick)."""
    acfg = dict(cfg["alerts"], semis=cfg["data"]["semis"])
    eng = AlertEngine(acfg, notifiers or [])
    frames = []
    for sym, df in bars.items():
        vw = ind.session_vwap(df)
        orr = ind.opening_range(df, cfg["signal"]["opening_range_min"], cfg["data"]["bar_minutes"])
        rv = ind.rvol(df, cfg["signal"]["rvol_lookback_sessions"], cfg["signal"]["rvol_min_sessions"]) \
            if sym == "SOXX" else pd.Series(index=df.index, dtype=float)
        pc = _prev_close(df, daily.get(sym))
        side = (df["close"] > vw).astype(int) * 2 - 1
        prev_side = side.groupby(df.index.date).shift(1)
        p5 = df["close"].groupby(df.index.date).shift(1)
        t = pd.DataFrame({"ticker": sym, "price": df["close"], "pc": pc, "p5": p5, "vwap": vw,
                          "ps": prev_side, "orh": orr["or_high"], "orl": orr["or_low"], "rvol": rv})
        t["time"] = df.index + pd.Timedelta(minutes=cfg["data"]["bar_minutes"])
        frames.append(t)
    allt = pd.concat(frames).sort_values("time", kind="stable")
    if start:
        allt = allt[allt["time"] >= pd.Timestamp(start).tz_localize(allt["time"].dt.tz)]
    for r in allt.itertuples(index=False):
        eng.on_tick(Tick(r.ticker, r.time, r.price, _nz(r.pc), _nz(r.p5), _nz(r.vwap),
                         None if pd.isna(r.ps) else int(r.ps), _nz(r.orh), _nz(r.orl), _nz(r.rvol)))
    vix = daily.get(cfg["data"]["vix"])
    if vix is not None and len(vix) > 1:
        v = vix.copy()
        v["pc"] = v["close"].shift(1)
        lo = allt["time"].min().normalize() if len(allt) else None
        for ts, row in v.iterrows():
            if lo is not None and (ts < lo or ts.date() > allt["time"].max().date()):
                continue
            eng.on_tick(Tick("^VIX", ts + pd.Timedelta(hours=16), row["close"], _nz(row["pc"]), session="daily close"))
    return pd.DataFrame(eng.log)


def _nz(x):
    return None if x is None or pd.isna(x) else float(x)


def _prev_close(df: pd.DataFrame, daily: pd.DataFrame | None) -> pd.Series:
    days = pd.Series(df.index.date, index=df.index)
    if daily is not None and len(daily):
        dc = daily["close"].copy()
        dc.index = dc.index.date
        prev = dc.shift(1)
        return days.map(prev)
    return ind.prev_close_map(df)
