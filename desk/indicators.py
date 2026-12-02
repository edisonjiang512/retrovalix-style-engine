"""Session indicators on 5-minute bars: VWAP, VWAP slope, opening range, HH/HL, RVOL."""
from __future__ import annotations

import numpy as np
import pandas as pd


def session_vwap(df: pd.DataFrame) -> pd.Series:
    """Cumulative intraday VWAP using the typical price (H+L+C)/3, reset every session."""
    tp = (df["high"] + df["low"] + df["close"]) / 3.0
    day = df.index.date
    pv = (tp * df["volume"]).groupby(day).cumsum()
    vv = df["volume"].groupby(day).cumsum()
    vwap = pv / vv.replace(0, np.nan)
    return vwap.fillna(tp)


def vwap_rising(vwap: pd.Series, bars: int) -> pd.Series:
    """True when VWAP is above its value `bars` bars earlier in the same session."""
    prev = vwap.groupby(vwap.index.date).shift(bars)
    return (vwap > prev).fillna(False)


def opening_range(df: pd.DataFrame, minutes: int = 30, bar_minutes: int = 5) -> pd.DataFrame:
    """First-N-minute high/low per session, only known once the range has completed.

    Returns columns or_high, or_low and or_done (True from the first bar after the range).
    """
    n = minutes // bar_minutes
    day = pd.Series(df.index.date, index=df.index)
    pos = day.groupby(day).cumcount()
    in_rng = pos < n
    hi = df["high"].where(in_rng).groupby(day).transform("max")
    lo = df["low"].where(in_rng).groupby(day).transform("min")
    done = pos >= n
    return pd.DataFrame({"or_high": hi.where(done), "or_low": lo.where(done), "or_done": done})


def higher_highs_lows(df: pd.DataFrame, bars: int = 3) -> pd.Series:
    """Last `bars` candles each make a higher high AND a higher low than the one before (same session)."""
    day = df.index.date
    ok = pd.Series(True, index=df.index)
    for k in range(bars - 1):
        h0 = df["high"].groupby(day).shift(k)
        h1 = df["high"].groupby(day).shift(k + 1)
        l0 = df["low"].groupby(day).shift(k)
        l1 = df["low"].groupby(day).shift(k + 1)
        ok &= (h0 > h1) & (l0 > l1)
    return ok.fillna(False)


def lower_lows(df: pd.DataFrame, bars: int = 2) -> pd.Series:
    day = df.index.date
    ok = pd.Series(True, index=df.index)
    for k in range(bars - 1):
        ok &= df["low"].groupby(day).shift(k) < df["low"].groupby(day).shift(k + 1)
    return ok.fillna(False)


def rvol(df: pd.DataFrame, lookback: int = 20, min_sessions: int = 10) -> pd.Series:
    """Current 5-minute volume / median volume of the SAME time slot over the prior `lookback` sessions.

    Uses only earlier sessions (no look-ahead). NaN until `min_sessions` prior sessions exist.
    """
    slot = df.index.strftime("%H:%M")
    vol = df["volume"].copy()
    wide = pd.DataFrame({"d": df.index.date, "s": slot, "v": vol.values}).pivot_table(
        index="d", columns="s", values="v", aggfunc="first")
    # per time slot, median of the previous `lookback` sessions that HAD that slot
    # (half days such as Nov 27 have no afternoon slots; skip them instead of leaving gaps)
    med = pd.DataFrame({c: wide[c].dropna().shift(1).rolling(lookback, min_periods=min_sessions).median()
                        for c in wide.columns}).reindex(wide.index)
    lookup = med.stack()
    keys = list(zip(df.index.date, slot))
    base = pd.Series([lookup.get(k, np.nan) for k in keys], index=df.index)
    return vol / base.replace(0, np.nan)


def prev_close_map(df: pd.DataFrame) -> pd.Series:
    """Per-bar previous-session close (from the last 5-minute bar of the prior session)."""
    last = df["close"].groupby(df.index.date).last()
    prev = last.shift(1)
    return pd.Series(df.index.date, index=df.index).map(prev)
