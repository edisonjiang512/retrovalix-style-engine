"""Market clock (NYSE calendar) and market-data providers for the office.

YahooProvider uses free, unofficial Yahoo Finance data through yfinance. It is DELAYED (typically
a few seconds to ~1 minute for ETFs, can be more) and has no bid/ask. Good enough for a paper
desk and alerts, not for real execution. StubProvider is for tests and offline demos.
"""
from __future__ import annotations

import time as _time
from dataclasses import dataclass, field

import pandas as pd

from .. import indicators as ind
from ..calendar import ET, day_schedule, sessions
from ..data import bars as B

ALIASES = {"VIX": "^VIX"}          # display symbol -> Yahoo symbol


def ysym(s: str) -> str:
    s = s.strip().upper()
    return ALIASES.get(s, s)


def dsym(s: str) -> str:
    return {v: k for k, v in ALIASES.items()}.get(s, s)


def market_clock(now: pd.Timestamp, sc: dict) -> dict:
    """Where we are in the NYSE day: status, today's schedule, next open/close (all ET)."""
    now = now.tz_convert(ET) if now.tzinfo else now.tz_localize(ET)
    d = now.date()
    sess = sessions(d - pd.Timedelta(days=12), d + pd.Timedelta(days=12))
    today = d in sess.index
    out = {"now": now.isoformat(), "trading_day": today, "session_date": d.isoformat() if today else None,
           "is_open": False, "status": "CLOSED", "window": None, "half_day": False}
    if today:
        o, c = sess.loc[d, "open"], sess.loc[d, "close"]
        sch = day_schedule(d, o, c, sc)
        out.update(open=o.isoformat(), close=c.isoformat(), half_day=sch.half_day,
                   no_trade_until=sch.no_trade_until.isoformat(), entry_cutoff=sch.entry_cutoff.isoformat(),
                   flat=sch.flat.isoformat(), review=sch.review.isoformat())
        if o <= now < c:
            out.update(is_open=True, status="OPEN", window=sch.window(now))
        elif now < o:
            out["status"] = "PRE-MARKET" if now >= o - pd.Timedelta(hours=5, minutes=30) else "CLOSED"
        else:
            out["status"] = "AFTER HOURS" if now < c + pd.Timedelta(hours=4) else "CLOSED"
    fut = [x for x in sess.index if sess.loc[x, "open"] > now]
    if fut:
        out["next_open"] = sess.loc[fut[0], "open"].isoformat()
    if out["is_open"]:
        out["next_close"] = out["close"]
    past = [x for x in sess.index if sess.loc[x, "close"] <= now]
    out["last_session"] = past[-1].isoformat() if past else None
    return out


def schedule_for(now: pd.Timestamp, sc: dict):
    d = now.date()
    sess = sessions(d - pd.Timedelta(days=3), d + pd.Timedelta(days=3))
    if d not in sess.index:
        return None
    return day_schedule(d, sess.loc[d, "open"], sess.loc[d, "close"], sc)


def _quote_from_1m(sym: str, df: pd.DataFrame, now: pd.Timestamp) -> dict | None:
    if df is None or df.empty:
        return None
    df = df.sort_index()
    last_t = df.index[-1]
    sess = sessions(last_t.date() - pd.Timedelta(days=10), last_t.date() + pd.Timedelta(days=1))
    reg_days = [d for d in sess.index if d <= last_t.date()]
    q = {"symbol": dsym(sym), "ysym": sym, "time": last_t.isoformat(), "price": float(df["close"].iloc[-1]),
         "prev_close": None, "last_close": None, "vwap": None, "price_5m_ago": None, "or_high": None, "or_low": None,
         "day_high": None, "day_low": None, "volume": None, "session": "closed"}
    regs = []
    for d in reg_days:
        o, c = sess.loc[d, "open"], sess.loc[d, "close"]
        r = df[(df.index >= o) & (df.index < c)]
        if len(r):
            regs.append((d, o, c, r))
    if regs:
        d, o, c, r = regs[-1]
        q["last_close"] = float(r["close"].iloc[-1])
        if len(regs) > 1:
            q["prev_close"] = float(regs[-2][3]["close"].iloc[-1])
        is_today = d == now.date()
        live = is_today and o <= now < c and o <= last_t < c
        if live:
            q["session"] = "regular"
        elif last_t >= c:
            q["session"] = "post" if (last_t.date() == now.date() and now < c + pd.Timedelta(hours=4)) else "closed"
        else:
            q["session"] = "closed"
        if not is_today and now.date() in sess.index and now < sess.loc[now.date(), "open"] \
                and last_t.date() == now.date():
            q["session"] = "pre"
        # reference close for the change: the session before the last regular session we have,
        # except pre-market, where it is the last close itself
        if q["session"] == "pre":
            q["prev_close"] = q["last_close"]
        elif len(regs) > 1:
            q["prev_close"] = float(regs[-2][3]["close"].iloc[-1])
        q["display_price"] = q["price"] if q["session"] in ("regular", "pre") else q["last_close"]
        q["ext_price"] = q["price"] if q["session"] in ("post", "closed", "pre") and abs(q["price"] - q["last_close"]) > 1e-9 else None
        q["vwap"] = float(ind.session_vwap(r).iloc[-1]) if r["volume"].sum() > 0 else None
        q["day_high"], q["day_low"] = float(r["high"].max()), float(r["low"].min())
        q["volume"] = float(r["volume"].sum())
        if r.index[-1] >= o + pd.Timedelta(minutes=30):
            rng = r[r.index < o + pd.Timedelta(minutes=30)]
            q["or_high"], q["or_low"] = float(rng["high"].max()), float(rng["low"].min())
        five = r[r.index <= r.index[-1] - pd.Timedelta(minutes=5)]
        q["price_5m_ago"] = float(five["close"].iloc[-1]) if len(five) else None
    else:
        q["display_price"], q["ext_price"] = q["price"], None
    return q


@dataclass
class YahooProvider:
    name: str = "Yahoo Finance (yfinance) - free, unofficial, DELAYED"
    cache_dir: str = "data_cache"
    status: str = "ok"
    last_ok: float = 0.0
    _bars: dict = field(default_factory=dict)

    def quotes(self, symbols: list[str], now: pd.Timestamp) -> dict[str, dict]:
        import yfinance as yf
        ys = sorted({ysym(s) for s in symbols})
        try:
            raw = yf.download(" ".join(ys), period="5d", interval="1m", prepost=True, auto_adjust=False,
                              progress=False, group_by="ticker", threads=True)
        except Exception as e:  # network etc.
            self.status = f"error: {e}"[:200]
            return {}
        out = {}
        for s in ys:
            try:
                df = raw[s] if isinstance(raw.columns, pd.MultiIndex) else raw
            except KeyError:
                continue
            df = df.copy()
            df.columns = [str(c).lower() for c in df.columns]
            df = df.dropna(subset=["close"])
            if df.empty:
                continue
            idx = pd.DatetimeIndex(df.index)
            df.index = idx.tz_localize(ET) if idx.tz is None else idx.tz_convert(ET)
            q = _quote_from_1m(s, df, now)
            if q:
                out[q["symbol"]] = q
        self.status = "ok" if out else "error: no data returned"
        if out:
            self.last_ok = _time.time()
        return out

    def bars5(self, tickers: list[str], now: pd.Timestamp, bar_minutes: int = 5) -> dict[str, pd.DataFrame]:
        """Stored 5-minute history (data_cache) merged in memory with the last 5 days from Yahoo.

        The bar still forming is dropped, so the checklist only sees closed candles. Nothing is
        written to data_cache here (use `desk fetch` or the lab's "update stored data")."""
        cached = B.load(tickers, self.cache_dir, "5m", bar_minutes=bar_minutes)
        try:
            fresh = B._download(tickers, "5m", "5d")
        except Exception as e:
            self.status = f"error (5m bars): {e}"[:200]
            fresh = {}
        out = {}
        for t in tickers:
            df = cached[t]
            if t in fresh and len(fresh[t]):
                df = pd.concat([df, fresh[t].astype(float)])
                df = df[~df.index.duplicated(keep="last")].sort_index()
                df = B.regular_session_only(df, bar_minutes)
            df = df[df.index + pd.Timedelta(minutes=bar_minutes) <= now]
            out[t] = df
        return out

    def daily(self, tickers: list[str]) -> dict[str, pd.DataFrame]:
        out = B.load(tickers, self.cache_dir, "1d")
        try:
            fresh = B._download(tickers, "1d", "1mo")
            for t, df in fresh.items():
                d = df.copy()
                d.index = pd.DatetimeIndex([pd.Timestamp(x.date()) for x in d.index]).tz_localize(ET)
                o = out.get(t)
                if o is not None:
                    o = o.copy()
                    o.index = pd.DatetimeIndex([pd.Timestamp(x.date()) for x in o.index]).tz_localize(ET)
                    d = pd.concat([o, d.astype(float)])
                out[t] = d[~d.index.duplicated(keep="last")].sort_index()
        except Exception:
            pass
        return out


@dataclass
class StubProvider:
    """Offline / test provider: quotes you set by hand; bars and daily from the stored cache."""
    name: str = "STUB (offline test data)"
    cache_dir: str = "data_cache"
    status: str = "ok"
    last_ok: float = 0.0
    prices: dict = field(default_factory=dict)       # symbol -> quote dict overrides
    session: str = "regular"

    def set(self, symbol: str, price: float, **kw):
        q = self.prices.setdefault(symbol, {"symbol": symbol, "ysym": ysym(symbol), "prev_close": price,
                                            "last_close": price, "vwap": None, "price_5m_ago": None,
                                            "or_high": None, "or_low": None, "day_high": price, "day_low": price,
                                            "volume": 0.0})
        q["price"] = float(price)
        q.update(kw)

    def quotes(self, symbols, now):
        out = {}
        for s in symbols:
            s = dsym(ysym(s))
            if s in self.prices:
                q = dict(self.prices[s])
                q.setdefault("session", self.session)
                q["session"] = q.get("session_override", self.session)
                q["time"] = now.isoformat()
                q["display_price"] = q["price"]
                q.setdefault("ext_price", None)
                out[s] = q
        self.last_ok = _time.time()
        return out

    def bars5(self, tickers, now, bar_minutes=5):
        out = B.load(tickers, self.cache_dir, "5m", bar_minutes=bar_minutes)
        return {t: df[df.index + pd.Timedelta(minutes=bar_minutes) <= now] for t, df in out.items()}

    def daily(self, tickers):
        return B.load(tickers, self.cache_dir, "1d")
