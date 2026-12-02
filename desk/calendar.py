"""NYSE session calendar (holidays, 1 pm half days) and the spec s.4 schedule, all in ET."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from functools import lru_cache

import pandas as pd

ET = "America/New_York"


@lru_cache(maxsize=8)
def _schedule(start: str, end: str) -> pd.DataFrame:
    import pandas_market_calendars as mcal

    s = mcal.get_calendar("XNYS").schedule(start_date=start, end_date=end)
    out = pd.DataFrame({
        "open": s["market_open"].dt.tz_convert(ET),
        "close": s["market_close"].dt.tz_convert(ET),
    })
    out.index = [d.date() for d in s.index]
    return out


def sessions(start, end) -> pd.DataFrame:
    """Trading sessions between two dates (inclusive), index = date, columns open/close (ET)."""
    return _schedule(str(start), str(end))


def _hm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


@dataclass(frozen=True)
class DaySchedule:
    day: date
    open: pd.Timestamp
    close: pd.Timestamp
    no_trade_until: pd.Timestamp
    primary_end: pd.Timestamp
    midday_end: pd.Timestamp
    entry_cutoff: pd.Timestamp
    review: pd.Timestamp
    flat: pd.Timestamp

    @property
    def half_day(self) -> bool:
        return (self.close - self.open) < pd.Timedelta(hours=6)

    def window(self, t: pd.Timestamp) -> str:
        """Which s.4 window a decision time falls in."""
        if t < self.no_trade_until:
            return "opening"
        if t >= self.entry_cutoff:
            return "closed_for_entries"
        if t < self.primary_end:
            return "primary"
        if t < self.midday_end:
            return "midday"
        return "secondary"


def day_schedule(day: date, open_ts: pd.Timestamp, close_ts: pd.Timestamp, sc: dict) -> DaySchedule:
    def at(hm):
        return pd.Timestamp(datetime.combine(day, _hm(hm))).tz_localize(ET)

    cutoff = close_ts - pd.Timedelta(minutes=sc["entry_cutoff_before_close_min"])
    return DaySchedule(
        day=day, open=open_ts, close=close_ts,
        no_trade_until=at(sc["no_trade_until"]),
        primary_end=min(at(sc["primary_end"]), cutoff),
        midday_end=min(at(sc["midday_end"]), cutoff),
        entry_cutoff=cutoff,
        review=close_ts - pd.Timedelta(minutes=sc["review_before_close_min"]),
        flat=close_ts - pd.Timedelta(minutes=sc["flat_before_close_min"]),
    )
