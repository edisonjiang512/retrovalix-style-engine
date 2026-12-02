"""Live-mode skeleton: poll free quotes, run the s.6 alert engine, and let the PaperBroker
enforce stops on every update. Paper only. Quotes come from yfinance 1-minute bars (free,
delayed/unofficial; fine for alerts, not for real execution).
"""
from __future__ import annotations

import time as _time

import pandas as pd

from .. import indicators as ind
from ..alerts.engine import AlertEngine, Tick
from ..calendar import ET, sessions


def snapshot(tickers: list[str]) -> dict[str, dict]:
    """Latest regular+pre/post 1-minute data per ticker with VWAP, 5-min-ago price and prev close."""
    import yfinance as yf

    raw = yf.download(" ".join(tickers), period="5d", interval="1m", prepost=True, auto_adjust=False,
                      progress=False, group_by="ticker", threads=True)
    out = {}
    for t in tickers:
        try:
            df = raw[t].dropna(subset=["Close"]) if isinstance(raw.columns, pd.MultiIndex) else raw.dropna()
        except KeyError:
            continue
        if df.empty:
            continue
        df.columns = [c.lower() for c in df.columns]
        df.index = df.index.tz_convert(ET)
        last_t = df.index[-1]
        day = last_t.date()
        sess = sessions(day - pd.Timedelta(days=10), day)
        today_open = sess.loc[day, "open"] if day in sess.index else None
        today_close = sess.loc[day, "close"] if day in sess.index else None
        regular = df[(df.index >= today_open) & (df.index < today_close)] if today_open is not None else df.iloc[0:0]
        prior_days = [d for d in sess.index if d < day]
        prev_close = None
        if prior_days:
            pd_ = prior_days[-1]
            prev = df[(df.index >= sess.loc[pd_, "open"]) & (df.index < sess.loc[pd_, "close"])]
            prev_close = float(prev["close"].iloc[-1]) if len(prev) else None
        in_reg = today_open is not None and today_open <= last_t < today_close
        vw = float(ind.session_vwap(regular).iloc[-1]) if len(regular) else None
        five = df[df.index <= last_t - pd.Timedelta(minutes=5)]
        orr = regular[regular.index < today_open + pd.Timedelta(minutes=30)] if len(regular) else regular
        or_done = len(regular) and last_t >= today_open + pd.Timedelta(minutes=30)
        out[t] = {"time": last_t, "price": float(df["close"].iloc[-1]), "prev_close": prev_close,
                  "price_5m_ago": float(five["close"].iloc[-1]) if len(five) else None, "vwap": vw,
                  "or_high": float(orr["high"].max()) if or_done else None,
                  "or_low": float(orr["low"].min()) if or_done else None,
                  "session": "regular" if in_reg else "extended"}
    return out


class PriceMonitor:
    def __init__(self, cfg: dict, notifiers: list, broker=None):
        self.cfg = cfg
        self.engine = AlertEngine(dict(cfg["alerts"], semis=cfg["data"]["semis"]), notifiers)
        self.broker = broker
        self._side: dict[str, int] = {}

    def poll_once(self) -> dict:
        snap = snapshot(self.cfg["live"]["tickers"])
        for t, s in snap.items():
            if self.broker is not None:
                self.broker.on_quote(t, s["price"], s["time"])      # stops first: act fast
            if s["session"] != "regular":
                continue   # premarket/after-hours kept separate from regular-session alerts (spec s.6)
            side = None if s["vwap"] is None else (1 if s["price"] > s["vwap"] else -1)
            self.engine.on_tick(Tick(t, s["time"], s["price"], s["prev_close"], s["price_5m_ago"], s["vwap"],
                                     self._side.get(t), s["or_high"], s["or_low"], None, s["session"]))
            if side is not None:
                self._side[t] = side
        return snap

    def run(self, iterations: int | None = None):
        n = 0
        while iterations is None or n < iterations:
            self.poll_once()
            n += 1
            if iterations is None or n < iterations:
                _time.sleep(self.cfg["live"]["poll_seconds"])
