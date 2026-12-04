"""The pluggable market-data interface for the Watchlist tab, plus a small TTL cache.

A source only has to hand back OHLCV bars (ET index, columns open/high/low/close/volume):

    fetch_intraday(symbols)        1-minute bars for the last few sessions, pre/after-hours included
    fetch_history(symbol, range)   bars for a chart range (5D, 1M, 6M, 1Y)

Everything else (session labels, pre/regular/after changes, sparklines, alerts) is derived from those
bars in `desk.office.watchboard`, so a new source (Alpaca, Polygon, the fund's broker) only needs these
two methods. Sources report whether they are configured (`status`) from environment variables.
"""
from __future__ import annotations

import os
import threading
import time

import pandas as pd

from ...calendar import ET

COLS = ["open", "high", "low", "close", "volume"]
RANGES = ("1D", "5D", "1M", "6M", "1Y")


class SourceUnavailable(RuntimeError):
    """The source is not configured (missing keys) or not wired up yet."""


class MarketDataSource:
    key = "base"
    label = "Base source"
    delayed = True
    delay_note = ""
    env_keys: tuple[str, ...] = ()       # every one of these must be set to enable the source
    wired = True                         # False for stubs that only reserve the seam

    def enabled(self, env=None) -> tuple[bool, str]:
        env = os.environ if env is None else env
        missing = [k for k in self.env_keys if not env.get(k)]
        if missing:
            return False, "set " + " and ".join(missing)
        if not self.wired:
            return True, "keys found, but this connector is a stub (not wired yet)"
        return True, "ready"

    def status(self, env=None) -> dict:
        ok, why = self.enabled(env)
        return {"key": self.key, "label": self.label, "delayed": self.delayed, "delay_note": self.delay_note,
                "enabled": ok, "wired": self.wired, "reason": why, "env_keys": list(self.env_keys)}

    # -- the two methods a real source implements
    def fetch_intraday(self, symbols: list[str], days: int = 5) -> dict[str, pd.DataFrame]:
        raise NotImplementedError

    def fetch_history(self, symbol: str, range_key: str) -> pd.DataFrame:
        raise NotImplementedError


def tidy(df: pd.DataFrame | None, daily: bool = False) -> pd.DataFrame:
    """Lower-case columns, drop empty rows, ET index, sorted, no duplicates."""
    if df is None or len(df) == 0:
        return pd.DataFrame(columns=COLS, index=pd.DatetimeIndex([], tz=ET))
    d = df.copy()
    d.columns = [str(c).lower() for c in d.columns]
    d = d[[c for c in COLS if c in d.columns]].dropna(subset=["close"])
    for c in COLS:
        if c not in d.columns:
            d[c] = 0.0
    d["volume"] = d["volume"].fillna(0.0)
    idx = pd.DatetimeIndex(d.index)
    d.index = idx.tz_localize(ET) if idx.tz is None else idx.tz_convert(ET)
    d = d[~d.index.duplicated(keep="last")].sort_index()
    return d[COLS].astype(float)


class TTLCache:
    """Tiny thread-safe cache: get-or-fetch with a time-to-live and stale-on-error.

    If a fetch fails and a stale value exists, the stale value is returned and the failure is
    remembered for `backoff` seconds so a flaky network is not hammered."""

    def __init__(self, backoff: float = 20.0, clock=time.time):
        self._d: dict = {}
        self._err: dict = {}
        self._lock = threading.Lock()
        self.backoff = backoff
        self.clock = clock
        self.hits = self.misses = 0

    def get(self, key, ttl: float, fetch):
        now = self.clock()
        with self._lock:
            hit = self._d.get(key)
            if hit and now - hit[0] < ttl:
                self.hits += 1
                return hit[1]
            if now - self._err.get(key, -1e9) < self.backoff and hit:
                return hit[1]
        self.misses += 1
        try:
            val = fetch()
        except Exception:
            with self._lock:
                self._err[key] = self.clock()
            if hit:
                return hit[1]
            raise
        with self._lock:
            self._d[key] = (self.clock(), val)
            self._err.pop(key, None)
        return val

    def age(self, key) -> float | None:
        hit = self._d.get(key)
        return None if not hit else self.clock() - hit[0]

    def clear(self):
        with self._lock:
            self._d.clear()
            self._err.clear()
