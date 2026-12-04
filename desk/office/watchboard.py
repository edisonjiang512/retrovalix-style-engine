"""The Watchlist tab's backend: an editable ticker list, extended-hours cards, big charts, price alerts.

Separate from the desk's own watchlist on purpose (Ed may merge the two later). State lives in
office_data/watchboard.json. Data comes from a pluggable source (desk/office/data_sources); everything
shown (session badge, pre-market / regular / after-hours change, sparkline, chart bars, VWAP) is derived
here from the source's OHLCV bars, so any source that returns bars works.
"""
from __future__ import annotations

import json
import os
import threading
import time

import pandas as pd

from ..calendar import ET
from .data_sources import (DEFAULT_SOURCE, RANGES, MarketDataSource, SourceUnavailable, TTLCache, build_source,
                           source_statuses)
from .data_sources.sessions import (AFTER, CLOSED, PRE, REGULAR, classify, display_day, label_bars,
                                    prev_trading_day, session_bounds)
from .marketdata import dsym, ysym

DEFAULT_SYMBOLS = ["SOXX", "SOXL", "SPY", "QQQ", "NVDA", "AMD", "TSM"]
MAX_SYMBOLS = 30
VIEW_WINDOW = 120                    # seconds a "viewing" ping keeps the fast refresh going
TTL_HISTORY = {"5D": (60, 900), "1M": (300, 1800), "6M": (900, 3600), "1Y": (900, 3600)}   # (extended hours, closed)


def norm_symbol(sym: str) -> str:
    s = dsym(ysym(str(sym)))
    if not s or len(s) > 12 or not all(c.isalnum() or c in ".-^" for c in s):
        raise ValueError(f"invalid symbol '{sym}'")
    return s


def _et(ts) -> pd.Timestamp:
    ts = pd.Timestamp(ts)
    return ts.tz_convert(ET) if ts.tzinfo else ts.tz_localize(ET)


def _r(x, n=4):
    return None if x is None or pd.isna(x) else round(float(x), n)


def _chg(price, ref):
    if price is None or not ref:
        return None
    return {"price": _r(price), "chg": _r(price - ref), "pct": _r(price / ref - 1, 6)}


def build_card(sym: str, df: pd.DataFrame | None, now) -> dict:
    """One watchlist card from 1-minute bars: last price, regular / pre / after changes, sparkline."""
    now = _et(now)
    day = display_day(now)
    card = {"symbol": sym, "has_data": False, "badge": classify(now), "day": day.isoformat() if day else None}
    b = session_bounds(day) if day else None
    if b is None or df is None or df.empty:
        return card
    d = df[(df.index >= b["pre_start"]) & (df.index < b["post_end"])]
    if d.empty:
        return card
    pre, reg, post = d[d.index < b["open"]], d[(d.index >= b["open"]) & (d.index < b["close"])], d[d.index >= b["close"]]
    pday = prev_trading_day(day)
    pb = session_bounds(pday) if pday else None
    prev_close = None
    if pb is not None:
        pr = df[(df.index >= pb["open"]) & (df.index < pb["close"])]
        if len(pr):
            prev_close = float(pr["close"].iloc[-1])
    last, last_t = float(d["close"].iloc[-1]), d.index[-1]
    reg_last = float(reg["close"].iloc[-1]) if len(reg) else None
    pre_last = float(pre["close"].iloc[-1]) if len(pre) else None
    post_last = float(post["close"].iloc[-1]) if len(post) else None
    five = d["close"].resample("5min").last().dropna()
    t0 = b["pre_start"]
    mins = lambda ts: int((ts - t0).total_seconds() // 60)
    card.update(
        has_data=True, price=_r(last), prev_close=_r(prev_close), half_day=bool(b["half_day"]),
        reg=_chg(reg_last, prev_close), pre=_chg(pre_last, prev_close),
        post=_chg(post_last, reg_last) if reg_last else None,
        total=_chg(last, prev_close),
        volume=float(reg["volume"].sum()), ext_volume=float(pre["volume"].sum() + post["volume"].sum()),
        last_time=last_t.isoformat(), age_sec=max(0, int((now - last_t).total_seconds())),
        spark={"pts": [[mins(t), _r(v)] for t, v in five.items()], "open_min": mins(b["open"]),
               "close_min": mins(b["close"]), "total_min": mins(b["post_end"])})
    return card


def vwap_series(df: pd.DataFrame) -> list:
    """Cumulative VWAP that restarts every session day (typical price x volume)."""
    tp = (df["high"] + df["low"] + df["close"]) / 3
    pv, v = tp * df["volume"], df["volume"]
    days = df.index.date
    cum = pv.groupby(days).cumsum() / v.groupby(days).cumsum().replace(0, float("nan"))
    return [None if pd.isna(x) else round(float(x), 4) for x in cum]


def _bars_payload(df: pd.DataFrame, sess: list[int] | None) -> list:
    out = []
    for i, (t, r) in enumerate(df.iterrows()):
        out.append([int(t.timestamp() * 1000), _r(r["open"]), _r(r["high"]), _r(r["low"]), _r(r["close"]),
                    int(r["volume"]), sess[i] if sess else 1])
    return out


def build_chart(sym: str, rng: str, df: pd.DataFrame, now) -> dict:
    """Bars (+ session flags, VWAP, previous close, bounds) for the big chart."""
    now = _et(now)
    out = {"symbol": sym, "range": rng, "bars": [], "vwap": None, "prev_close": None, "bounds": None,
           "first": None, "last": None, "chg": None, "pct": None, "extended": False, "vwap_label": None}
    if df is None or df.empty:
        return out
    if rng == "1D":
        day = display_day(now)
        b = session_bounds(day)
        d = df[(df.index >= b["pre_start"]) & (df.index < b["post_end"])]
        pday = prev_trading_day(day)
        pb = session_bounds(pday) if pday else None
        if pb is not None:
            pr = df[(df.index >= pb["open"]) & (df.index < pb["close"])]
            out["prev_close"] = _r(pr["close"].iloc[-1]) if len(pr) else None
        if d.empty:
            return out
        d5 = d.resample("5min").agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna(subset=["close"])
        out.update(bars=_bars_payload(d5, label_bars(d5.index)), extended=True,
                   bounds={"start": int(b["pre_start"].timestamp() * 1000), "open": int(b["open"].timestamp() * 1000),
                           "close": int(b["close"].timestamp() * 1000), "end": int(b["post_end"].timestamp() * 1000),
                           "half_day": bool(b["half_day"])})
        if d5["volume"].sum() > 0:
            out["vwap"], out["vwap_label"] = vwap_series(d5), "VWAP (extended session, from 04:00)"
        ref = out["prev_close"] if out["prev_close"] else float(d5["open"].iloc[0])
        out["first"] = _r(ref)
    else:
        d = df
        intraday = rng in ("5D", "1M")
        out["bars"] = _bars_payload(d, label_bars(d.index) if rng == "5D" else None)
        out["extended"] = rng == "5D"
        if intraday and d["volume"].sum() > 0:
            out["vwap"] = vwap_series(d)
            out["vwap_label"] = "VWAP (restarts each day, extended hours included)" if rng == "5D" else "VWAP (restarts each day)"
        out["first"] = _r(d["open"].iloc[0])
        d5 = d
    last = float(d5["close"].iloc[-1])
    out["last"] = _r(last)
    if out["first"]:
        out["chg"], out["pct"] = _r(last - out["first"]), _r(last / out["first"] - 1, 6)
    return out


class WatchBoard:
    def __init__(self, data_dir: str, now_fn=None, cfg: dict | None = None, env=None, source: MarketDataSource | None = None,
                 on_change=None, on_alert=None, log=None, offline: bool = False):
        cfg = cfg or {}
        self.path = os.path.join(data_dir, "watchboard.json")
        self.now = now_fn or (lambda: pd.Timestamp.now(tz=ET))
        self.env = os.environ if env is None else env
        self.on_change, self.on_alert, self.log = on_change or (lambda: None), on_alert, log or (lambda *a, **k: None)
        self.offline = offline
        self.refresh_s = max(5, int(cfg.get("refresh_seconds", 15)))
        self.closed_s = max(30, int(cfg.get("closed_refresh_seconds", 300)))
        self.lock = threading.RLock()
        self.cache = TTLCache()
        self._intraday: dict = {}
        self.cards: dict = {}
        self.error = ""
        self.updated: str | None = None
        self._fetched_at = 0.0
        self._viewed = 0.0
        self._stop = threading.Event()
        self._thread = None
        st = self._read()
        default = [norm_symbol(s) for s in cfg.get("symbols", DEFAULT_SYMBOLS)]
        self.symbols: list[str] = [s for s in st.get("symbols", default) if s][:MAX_SYMBOLS]
        self.alerts: list[dict] = st.get("alerts", [])
        self._next_id = max([a["id"] for a in self.alerts] + [0]) + 1
        self.source, self.source_key = source, ""
        if source is not None:
            self.source_key = source.key
        else:
            key = st.get("source") or cfg.get("source", DEFAULT_SOURCE)
            ok = {s["key"]: s["enabled"] for s in self.statuses()}
            self.source_key = key if ok.get(key) else DEFAULT_SOURCE
            self.source = build_source(self.source_key)

    # ------------------------------------------------------------ persistence
    def _read(self) -> dict:
        try:
            with open(self.path) as f:
                return json.load(f)
        except Exception:
            return {}

    def _save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"symbols": self.symbols, "source": self.source_key, "alerts": self.alerts}, f, indent=1)
        os.replace(tmp, self.path)

    # ------------------------------------------------------------ list editing
    def add(self, sym: str) -> list[str]:
        s = norm_symbol(sym)
        with self.lock:
            if s in self.symbols:
                return self.symbols
            if len(self.symbols) >= MAX_SYMBOLS:
                raise ValueError(f"at most {MAX_SYMBOLS} tickers")
            self.symbols.append(s)
            self._save()
        self.log(f"Watchlist tab + {s}", s)
        self.on_change()
        threading.Thread(target=lambda: self.refresh(force=True), daemon=True).start()
        return self.symbols

    def remove(self, sym: str) -> list[str]:
        s = norm_symbol(sym)
        with self.lock:
            if s in self.symbols:
                self.symbols.remove(s)
                self.cards.pop(s, None)
                self.alerts = [a for a in self.alerts if a["symbol"] != s]
                self._save()
                self.log(f"Watchlist tab - {s}", s)
        self.on_change()
        return self.symbols

    def reorder(self, symbols: list[str]) -> list[str]:
        new = [norm_symbol(s) for s in symbols]
        with self.lock:
            if sorted(new) != sorted(self.symbols) or len(set(new)) != len(new):
                raise ValueError("order must contain exactly the current tickers")
            self.symbols = new
            self._save()
        self.on_change()
        return self.symbols

    # ------------------------------------------------------------ source selection
    def statuses(self) -> list[dict]:
        return source_statuses(self.env, include_cache=self.offline or self.source_key == "cache")

    def set_source(self, key: str) -> dict:
        st = {s["key"]: s for s in self.statuses()}
        if key not in st:
            raise ValueError(f"unknown data source '{key}'")
        if not st[key]["enabled"]:
            raise ValueError(f"{st[key]['label']} is not enabled: {st[key]['reason']}")
        with self.lock:
            self.source = build_source(key)
            self.source_key = key
            self.cache.clear()
            self._intraday, self.cards, self.error, self.updated = {}, {}, "", None
            self._save()
        self.log(f"Watchlist tab data source -> {key}")
        self.on_change()
        threading.Thread(target=lambda: self.refresh(force=True), daemon=True).start()
        return st[key]

    def use_source(self, source: MarketDataSource):
        """Swap in a source object directly (tests, or a connector wired in code)."""
        with self.lock:
            self.source, self.source_key = source, source.key
            self.cache.clear()
            self._intraday, self.cards, self.error, self.updated = {}, {}, "", None

    # ------------------------------------------------------------ refresh
    def _session_open(self, now) -> bool:
        return classify(now) != CLOSED

    def refresh(self, force: bool = False) -> None:
        now = self.now()
        with self.lock:
            syms, src = list(self.symbols), self.source
        if not syms:
            with self.lock:
                self.cards = {}
            self.on_change()
            return
        ttl = 4 if force else (self.refresh_s - 2 if self._session_open(now) else self.closed_s - 5)
        key = ("intraday", src.key, tuple(sorted(syms)))

        def fetch():
            data = src.fetch_intraday(syms)
            self._fetched_at = time.time()
            return data

        try:
            data = self.cache.get(key, ttl, fetch)
            err = ""
        except SourceUnavailable as e:
            data, err = {}, str(e)
        except Exception as e:
            data, err = self._intraday, f"{type(e).__name__}: {e}"[:200]
        with self.lock:
            self.error = err
            if data is not self._intraday:
                self._intraday = data
            self.updated = pd.Timestamp.fromtimestamp(self._fetched_at, tz=ET).isoformat() if self._fetched_at and not err else self.updated
            self.cards = {s: build_card(s, self._intraday.get(s), now) for s in syms}
            for s, c in self.cards.items():
                if not c["has_data"] and not err:
                    c["note"] = "no data returned for this ticker"
            self._check_alerts(now)
        self.on_change()

    # ------------------------------------------------------------ price alerts (raised through the office alert engine)
    def add_alert(self, symbol: str, level: float, direction: str | None = None) -> dict:
        s = norm_symbol(symbol)
        level = float(level)
        if not level > 0:
            raise ValueError("price level must be positive")
        with self.lock:
            if s not in self.symbols:
                raise ValueError(f"{s} is not on the Watchlist tab")
            px = (self.cards.get(s) or {}).get("price")
            if direction not in ("above", "below"):
                if px is None:
                    raise ValueError("no price yet for this ticker; choose above or below")
                direction = "above" if level > px else "below"
            a = {"id": self._next_id, "symbol": s, "level": round(level, 4), "dir": direction,
                 "created": self.now().isoformat(timespec="seconds"), "created_price": px,
                 "triggered": None, "triggered_price": None}
            self._next_id += 1
            self.alerts.append(a)
            self._save()
        self.log(f"Price alert set: {s} {direction} {level:g}", s)
        self.on_change()
        return a

    def remove_alert(self, aid: int) -> bool:
        with self.lock:
            n = len(self.alerts)
            self.alerts = [a for a in self.alerts if a["id"] != aid]
            if len(self.alerts) == n:
                return False
            self._save()
        self.on_change()
        return True

    def _check_alerts(self, now):
        fired = []
        for a in self.alerts:
            if a["triggered"]:
                continue
            px = (self.cards.get(a["symbol"]) or {}).get("price")
            if px is None:
                continue
            if (a["dir"] == "above" and px >= a["level"]) or (a["dir"] == "below" and px <= a["level"]):
                a["triggered"], a["triggered_price"] = now.isoformat(timespec="seconds"), px
                fired.append(a)
        if fired:
            self._save()
            for a in fired:
                msg = f"crossed {a['dir']} {a['level']:g} (last {a['triggered_price']:g})"
                if self.on_alert:
                    self.on_alert({"time": now.strftime("%Y-%m-%d %H:%M"), "ticker": a["symbol"], "rule": "Price alert",
                                   "message": msg, "price": a["triggered_price"], "session": classify(now).lower(),
                                   "priority": "high"})

    # ------------------------------------------------------------ chart
    def chart(self, symbol: str, rng: str) -> dict:
        rng = rng.upper()
        if rng not in RANGES:
            raise ValueError(f"range must be one of {', '.join(RANGES)}")
        s = norm_symbol(symbol)
        now, src = self.now(), self.source
        open_ = self._session_open(now)
        if rng == "1D":
            df = self._intraday.get(s)
            if df is None:
                df = self.cache.get(("intraday1", src.key, s), 10 if open_ else 300, lambda: src.fetch_intraday([s]).get(s))
        else:
            ttl = TTL_HISTORY[rng][0 if open_ else 1]
            df = self.cache.get(("hist", src.key, s, rng), ttl, lambda: src.fetch_history(s, rng))
        out = build_chart(s, rng, df, now)
        out.update(source=src.label, delayed=src.delayed, now=now.isoformat(timespec="seconds"))
        return out

    # ------------------------------------------------------------ payload for the UI
    def touch(self):
        self._viewed = time.time()

    def payload(self) -> dict:
        now = self.now()
        with self.lock:
            src = self.source
            st = src.status(self.env)
            cards = []
            for s in self.symbols:
                c = dict(self.cards.get(s) or {"symbol": s, "has_data": False, "badge": classify(now), "loading": True})
                c["alerts"] = [a for a in self.alerts if a["symbol"] == s]
                cards.append(c)
            day = display_day(now)
            b = session_bounds(day) if day else None
            return {"source": dict(st, label=src.label, delayed=src.delayed, delay_note=src.delay_note),
                    "sources": self.statuses(), "symbols": list(self.symbols), "cards": cards, "alerts": list(self.alerts),
                    "updated": self.updated, "error": self.error, "loading": not self.updated and not self.error,
                    "session": classify(now), "day": day.isoformat() if day else None, "half_day": bool(b and b["half_day"]),
                    "refresh_seconds": self.refresh_s if self._session_open(now) else self.closed_s,
                    "fetch_age_sec": int(time.time() - self._fetched_at) if self._fetched_at else None}

    # ------------------------------------------------------------ background loop
    def _interval(self) -> float:
        now = self.now()
        if self._session_open(now):
            return self.refresh_s if time.time() - self._viewed < VIEW_WINDOW else max(self.refresh_s, 60)
        return self.closed_s

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()

        def run():
            while not self._stop.is_set():
                try:
                    self.refresh()
                except Exception as e:
                    self.error = f"{type(e).__name__}: {e}"[:200]
                self._stop.wait(self._interval())
        self._thread = threading.Thread(target=run, daemon=True, name="watchboard-loop")
        self._thread.start()

    def stop(self):
        self._stop.set()
