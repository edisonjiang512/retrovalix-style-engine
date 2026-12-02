"""Spec s.1 / s.8 fund-level protection (all thresholds config-driven)."""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd


@dataclass
class FundGuard:
    nav: float
    risk_per_trade: float = 0.005
    max_trades: int = 2
    max_losses: int = 2
    daily_loss_limit: float = 0.01
    dd_review: float = 0.03
    dd_suspend: float = 0.05
    review_pause_sessions: int = 1
    suspend_is_final: bool = True
    reentry_wait_min: int = 15
    monthly_target: float = 0.10

    hwm: float = 0.0
    day_start_nav: float = 0.0
    month_start_nav: float = 0.0
    trades_today: int = 0
    losses_today: int = 0
    realized_today: float = 0.0
    last_exit: pd.Timestamp | None = None
    stopped_for_day: str | None = None
    pause_left: int = 0
    review_armed: bool = True
    suspended: bool = False
    events: list = field(default_factory=list)

    @classmethod
    def from_config(cls, r: dict, sig: dict) -> "FundGuard":
        return cls(nav=r["starting_capital"], risk_per_trade=r["risk_per_trade"],
                   max_trades=r["max_trades_per_day"], max_losses=r["max_losses_per_day"],
                   daily_loss_limit=r["daily_loss_limit"], dd_review=r["dd_review"],
                   dd_suspend=r["dd_suspend"], review_pause_sessions=r["review_pause_sessions"],
                   suspend_is_final=r["suspend_is_final"], reentry_wait_min=sig["reentry_wait_min"],
                   monthly_target=r["monthly_target"])

    def __post_init__(self):
        self.hwm = self.hwm or self.nav
        self.day_start_nav = self.day_start_nav or self.nav
        self.month_start_nav = self.month_start_nav or self.nav

    def log(self, t, kind, msg):
        self.events.append({"time": t, "event": kind, "detail": msg})

    # ----- session lifecycle -----
    def new_session(self, t: pd.Timestamp, new_month: bool = False) -> None:
        if self.pause_left > 0:
            self.pause_left -= 1
        self.day_start_nav = self.nav
        if new_month:
            self.month_start_nav = self.nav
        self.trades_today = self.losses_today = 0
        self.realized_today = 0.0
        self.stopped_for_day = None
        self.last_exit = None

    # ----- checks -----
    def risk_budget_left(self, open_risk: float = 0.0) -> float:
        """Remaining daily risk budget ($): 1% of start-of-day NAV minus today's realized loss and open risk."""
        lost = max(0.0, -self.realized_today)
        return self.day_start_nav * self.daily_loss_limit - lost - open_risk

    def can_enter(self, t: pd.Timestamp) -> tuple[bool, str]:
        if self.suspended:
            return False, "suspended (5% drawdown)"
        if self.pause_left > 0:
            return False, "paused for strategy review (3% drawdown)"
        if self.stopped_for_day:
            return False, self.stopped_for_day
        if self.trades_today >= self.max_trades:
            return False, "max trades per day"
        if self.last_exit is not None and t < self.last_exit + pd.Timedelta(minutes=self.reentry_wait_min):
            return False, "15-minute re-entry wait"
        return True, ""

    def mark(self, t: pd.Timestamp, nav_mtm: float) -> str | None:
        """Mark-to-market check. Returns an action: 'exit_stop_day' | 'exit_suspend' | 'exit_pause' | None."""
        dd = 1 - nav_mtm / self.hwm if self.hwm else 0.0
        if dd >= self.dd_suspend and not self.suspended:
            self.suspended = True
            self.log(t, "suspend", f"{dd:.2%} below high-water mark: exit and suspend pending client review")
            return "exit_suspend"
        if dd >= self.dd_review and self.review_armed and not self.suspended:
            self.review_armed = False
            self.pause_left = self.review_pause_sessions + 1   # rest of today + N sessions
            self.log(t, "review", f"{dd:.2%} below high-water mark: pause and strategy review")
            return "exit_pause"
        day = nav_mtm / self.day_start_nav - 1
        if day <= -self.daily_loss_limit and not self.stopped_for_day:
            self.stopped_for_day = "1% daily loss: exit and stop"
            self.log(t, "daily_loss", f"day P&L {day:.2%}: exit positions and stop trading")
            return "exit_stop_day"
        return None

    def on_entry(self, t):
        self.trades_today += 1

    def on_exit(self, t: pd.Timestamp, pnl: float) -> None:
        self.nav += pnl
        self.realized_today += pnl
        self.last_exit = t
        if pnl < 0:
            self.losses_today += 1
            self.log(t, "loss", f"losing trade {pnl:,.2f}: record and reassess setup")
            if self.losses_today >= self.max_losses and not self.stopped_for_day:
                self.stopped_for_day = "two losing trades"
                self.log(t, "two_losses", "two losing trades: stop trading for the day")
        if self.nav > self.hwm:
            self.hwm = self.nav
            self.review_armed = True
        if self.nav / self.month_start_nav - 1 >= self.monthly_target:
            self.log(t, "monthly_target", "10% monthly profit reached: review preserving profits")
        self.mark(t, self.nav)
