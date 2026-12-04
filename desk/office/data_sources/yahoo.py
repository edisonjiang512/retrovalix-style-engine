"""Yahoo Finance (yfinance) source: the default. Free, unofficial and DELAYED.

Intraday uses 1-minute bars with prepost=True, which includes pre-market (04:00) and after-hours
(until 20:00) prints. There is no bid/ask and no SLA: Yahoo may lag or rate-limit, so the board caches
every request and serves the last good data if a fetch fails.
"""
from __future__ import annotations

import pandas as pd

from ..marketdata import ysym
from .base import MarketDataSource, RANGES, tidy

# chart range -> (yfinance period, interval, prepost)
HISTORY = {"5D": ("5d", "15m", True), "1M": ("1mo", "30m", False), "6M": ("6mo", "1d", False), "1Y": ("1y", "1d", False)}


def frame_for(raw: pd.DataFrame, sym: str) -> pd.DataFrame | None:
    """Pick one symbol's OHLCV out of a yfinance download (works for 1 or many tickers)."""
    if raw is None or len(raw) == 0:
        return None
    if isinstance(raw.columns, pd.MultiIndex):
        l0, l1 = raw.columns.get_level_values(0), raw.columns.get_level_values(1)
        if sym in l0:
            return raw[sym]
        if sym in l1:
            return raw.xs(sym, axis=1, level=1)
        return None
    return raw


class YahooSource(MarketDataSource):
    key = "yahoo"
    label = "Yahoo Finance"
    delayed = True
    delay_note = "free, unofficial and delayed (typically 1-15 min, no bid/ask)"

    def _download(self, tickers: list[str], period: str, interval: str, prepost: bool) -> pd.DataFrame:
        import yfinance as yf
        return yf.download(" ".join(tickers), period=period, interval=interval, prepost=prepost, auto_adjust=False,
                           progress=False, group_by="ticker", threads=True)

    def fetch_intraday(self, symbols, days=5):
        ys = {ysym(s): s for s in symbols}
        if not ys:
            return {}
        raw = self._download(sorted(ys), "5d", "1m", True)
        out = {}
        for y, disp in ys.items():
            df = frame_for(raw, y)
            if df is not None:
                t = tidy(df)
                if len(t):
                    out[disp] = t
        return out

    def fetch_history(self, symbol, range_key):
        if range_key not in HISTORY:
            raise ValueError(f"range must be one of {RANGES[1:]}")
        period, interval, pre = HISTORY[range_key]
        y = ysym(symbol)
        df = frame_for(self._download([y], period, interval, pre), y)
        return tidy(df, daily=interval == "1d")
