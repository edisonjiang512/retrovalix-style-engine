"""Historical bars from yfinance (free, no key), cached to CSV and merged on every fetch.

Yahoo only serves the last ~60 calendar days of 5-minute bars, so the cache keeps every bar we
have ever downloaded; re-running `desk fetch` regularly grows the history beyond 60 days.
Only regular-session bars (per the NYSE calendar, incl. 1 pm half days) are kept. All in ET.
"""
from __future__ import annotations

import os

import pandas as pd

from ..calendar import ET, sessions

COLS = ["open", "high", "low", "close", "volume"]


def _path(cache_dir: str, ticker: str, interval: str) -> str:
    safe = ticker.replace("^", "IDX_")
    return os.path.join(cache_dir, interval, f"{safe}.csv")


def _read(path: str) -> pd.DataFrame:
    if not os.path.exists(path):
        return pd.DataFrame(columns=COLS)
    df = pd.read_csv(path, index_col=0)
    df.index = pd.to_datetime(df.index, utc=True).tz_convert(ET)
    return df[COLS]


def _download(tickers: list[str], interval: str, period: str) -> dict[str, pd.DataFrame]:
    import yfinance as yf

    raw = yf.download(" ".join(tickers), period=period, interval=interval, prepost=False,
                      auto_adjust=False, progress=False, group_by="ticker", threads=True)
    out = {}
    for t in tickers:
        if isinstance(raw.columns, pd.MultiIndex):
            if t not in raw.columns.get_level_values(0):
                continue
            df = raw[t].copy()
        else:
            df = raw.copy()
        df.columns = [str(c).lower() for c in df.columns]
        df = df[COLS].dropna(subset=["open", "high", "low", "close"])
        idx = pd.DatetimeIndex(df.index)
        df.index = idx.tz_localize(ET) if idx.tz is None else idx.tz_convert(ET)
        out[t] = df
    return out


def regular_session_only(df: pd.DataFrame, bar_minutes: int = 5) -> pd.DataFrame:
    """Drop bars outside NYSE regular hours (handles holidays and early closes)."""
    if df.empty:
        return df
    days = sessions(df.index[0].date(), df.index[-1].date())
    keep = []
    for d, g in df.groupby(df.index.date):
        if d not in days.index:
            continue
        o, c = days.loc[d, "open"], days.loc[d, "close"]
        keep.append(g[(g.index >= o) & (g.index + pd.Timedelta(minutes=bar_minutes) <= c)])
    return pd.concat(keep) if keep else df.iloc[0:0]


def fetch(tickers: list[str], cache_dir: str, interval: str = "5m", period: str = "60d") -> dict[str, pd.DataFrame]:
    """Download, merge into the on-disk cache, and return the merged frames."""
    new = _download(tickers, interval, period)
    out = {}
    for t in tickers:
        p = _path(cache_dir, t, interval)
        old = _read(p)
        df = new.get(t, pd.DataFrame(columns=COLS))
        merged = pd.concat([old, df]) if not old.empty else df
        merged = merged[~merged.index.duplicated(keep="last")].sort_index()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        merged.to_csv(p)
        out[t] = merged
    return out


def load(tickers: list[str], cache_dir: str, interval: str = "5m", start: str = "", end: str = "",
         bar_minutes: int = 5) -> dict[str, pd.DataFrame]:
    out = {}
    for t in tickers:
        df = _read(_path(cache_dir, t, interval))
        if df.empty:
            raise FileNotFoundError(f"no cached {interval} data for {t}; run `desk fetch` first")
        if interval.endswith("m"):
            df = regular_session_only(df, bar_minutes)
        if start:
            df = df[df.index >= pd.Timestamp(start).tz_localize(ET)]
        if end:
            df = df[df.index < pd.Timestamp(end).tz_localize(ET)]
        out[t] = df.astype(float)
    return out
