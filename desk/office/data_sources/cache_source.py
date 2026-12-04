"""Offline source: the stored 5-minute bars in data_cache (regular hours only, no pre/after-hours)."""
from __future__ import annotations

import pandas as pd

from ...data import bars as B
from .base import MarketDataSource, RANGES, SourceUnavailable, tidy


class CacheSource(MarketDataSource):
    key = "cache"
    label = "Stored cache (offline)"
    delayed = True
    delay_note = "last stored 5-minute bars from data_cache; regular hours only, no pre-market / after-hours"

    def __init__(self, cache_dir: str = "data_cache"):
        self.cache_dir = cache_dir

    def _load(self, sym, tf):
        try:
            return B.load([sym], self.cache_dir, tf)[sym]
        except Exception as e:
            raise SourceUnavailable(f"no stored {tf} bars for {sym}: {e}")

    def fetch_intraday(self, symbols, days=5):
        out = {}
        for s in symbols:
            try:
                df = tidy(self._load(s, "5m"))
            except SourceUnavailable:
                continue
            if len(df):
                last = sorted(set(df.index.date))[-days:]
                out[s] = df[[d in last for d in df.index.date]]
        return out

    def fetch_history(self, symbol, range_key):
        if range_key not in RANGES[1:]:
            raise ValueError(f"range must be one of {RANGES[1:]}")
        if range_key in ("5D", "1M"):
            df = tidy(self._load(symbol, "5m"))
            keep = sorted(set(df.index.date))[-(5 if range_key == "5D" else 22):]
            df = df[[d in keep for d in df.index.date]]
            return df.resample("30min").agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna(subset=["close"]) if range_key == "1M" else df
        df = tidy(self._load(symbol, "1d"), daily=True)
        return df.iloc[-(126 if range_key == "6M" else 252):]
