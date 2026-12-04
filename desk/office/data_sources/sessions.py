"""Extended-hours session classification on the NYSE calendar (all times ET).

A trading day has four zones:

    04:00 -> open     PRE       pre-market
    open  -> close    REGULAR   9:30-16:00 (9:30-13:00 on half days)
    close -> +4 h     AFTER     after-hours, until 20:00 (17:00 on half days)
    anything else     CLOSED    overnight, weekends, holidays

Half days (the Friday after Thanksgiving, Dec 24, ...) close at 13:00 and the after-hours
session ends at 17:00, so the drawn session is 04:00-17:00 (780 minutes) instead of 04:00-20:00.
"""
from __future__ import annotations

from datetime import date, time

import pandas as pd

from ...calendar import ET, sessions

PRE_START = time(4, 0)
AFTER_HOURS = 4                      # hours after the close that the extended session runs
PRE, REGULAR, AFTER, CLOSED = "PRE", "REGULAR", "AFTER", "CLOSED"

_SCHED = None


def _schedule() -> pd.DataFrame:
    global _SCHED
    if _SCHED is None:
        _SCHED = sessions("2020-01-01", "2032-12-31")
    return _SCHED


def _et(ts) -> pd.Timestamp:
    ts = pd.Timestamp(ts)
    return ts.tz_convert(ET) if ts.tzinfo else ts.tz_localize(ET)


def session_bounds(day) -> dict | None:
    """pre_start / open / close / post_end for a trading day, or None (weekend, holiday)."""
    d = pd.Timestamp(day).date() if not isinstance(day, date) else day
    sc = _schedule()
    if d not in sc.index:
        return None
    o, c = sc.loc[d, "open"], sc.loc[d, "close"]
    return {"date": d, "pre_start": pd.Timestamp.combine(d, PRE_START).tz_localize(ET), "open": o, "close": c,
            "post_end": c + pd.Timedelta(hours=AFTER_HOURS), "half_day": (c - o) < pd.Timedelta(hours=6)}


def classify(ts) -> str:
    """PRE, REGULAR, AFTER or CLOSED for a moment in time."""
    t = _et(ts)
    b = session_bounds(t.date())
    if b is None:
        return CLOSED
    if b["pre_start"] <= t < b["open"]:
        return PRE
    if b["open"] <= t < b["close"]:
        return REGULAR
    if b["close"] <= t < b["post_end"]:
        return AFTER
    return CLOSED


def prev_trading_day(day) -> date | None:
    d = pd.Timestamp(day).date() if not isinstance(day, date) else day
    sc = _schedule()
    before = [x for x in sc.index if x < d]
    return before[-1] if before else None


def display_day(now) -> date:
    """The session a card draws: today once pre-market has begun, otherwise the last session."""
    t = _et(now)
    b = session_bounds(t.date())
    if b is not None and t >= b["pre_start"]:
        return t.date()
    return prev_trading_day(t.date())


def label_bars(index: pd.DatetimeIndex) -> list[int]:
    """0 = pre-market, 1 = regular, 2 = after-hours for each bar timestamp (1 for unknown days)."""
    out, cache = [], {}
    for t in index:
        d = t.date()
        if d not in cache:
            cache[d] = session_bounds(d)
        b = cache[d]
        out.append(1 if b is None else (0 if t < b["open"] else (1 if t < b["close"] else 2)))
    return out
