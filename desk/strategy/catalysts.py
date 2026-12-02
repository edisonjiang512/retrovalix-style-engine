"""Catalyst hook: scheduled high-impact events (and manual blocks) that disable leveraged entries.

Spec s.4: avoid leveraged exposure immediately before a scheduled release and wait at least
15 minutes afterward. Spec s.5 checklist item 8: "No imminent major catalyst or active risk
restriction". Later, Telegram hints or a news feed can call `add_event` / `block_day` live.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from ..calendar import ET


@dataclass
class CatalystCalendar:
    before_min: int = 30
    after_min: int = 15
    events: list[tuple[pd.Timestamp, str]] = field(default_factory=list)
    blocked_days: set = field(default_factory=set)

    @classmethod
    def from_config(cls, c: dict) -> "CatalystCalendar":
        cal = cls(before_min=c.get("before_min", 30), after_min=c.get("after_min", 15))
        for e in c.get("events", []):
            d, t, *label = e.split(" ")
            cal.add_event(pd.Timestamp(f"{d} {t}").tz_localize(ET), " ".join(label))
        for d in c.get("manual_block_dates", []):
            cal.block_day(pd.Timestamp(d).date())
        return cal

    def add_event(self, ts: pd.Timestamp, label: str = "") -> None:
        self.events.append((ts, label))

    def block_day(self, day) -> None:
        self.blocked_days.add(day)

    def active(self, t: pd.Timestamp) -> str | None:
        """Return the event label if `t` is inside a restricted window, else None."""
        if t.date() in self.blocked_days:
            return "manual block"
        for ts, label in self.events:
            if ts - pd.Timedelta(minutes=self.before_min) <= t < ts + pd.Timedelta(minutes=self.after_min):
                return label or "catalyst"
        return None
