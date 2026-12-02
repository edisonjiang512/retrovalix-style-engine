import datetime as dt

import pandas as pd

from desk.calendar import day_schedule, sessions
from desk.config import load
from desk.risk.fund import FundGuard

T = pd.Timestamp("2026-12-01 10:30", tz="America/New_York")


def g(**kw):
    return FundGuard(nav=100_000, **kw)


def test_two_losses_stop_for_day_and_reentry_wait():
    f = g()
    f.on_entry(T); f.on_exit(T, -100)
    ok, why = f.can_enter(T + pd.Timedelta(minutes=10))
    assert not ok and "15-minute" in why
    assert f.can_enter(T + pd.Timedelta(minutes=15))[0]
    f.on_entry(T); f.on_exit(T + pd.Timedelta(minutes=20), -100)
    assert f.can_enter(T + pd.Timedelta(hours=2)) == (False, "two losing trades")
    f.new_session(T + pd.Timedelta(days=1))
    assert f.can_enter(T + pd.Timedelta(days=1))[0]


def test_max_trades_per_day():
    f = g()
    for i in range(2):
        f.on_entry(T); f.on_exit(T, 50)
    assert f.can_enter(T + pd.Timedelta(hours=1)) == (False, "max trades per day")


def test_daily_loss_1pct_exits_and_stops():
    f = g()
    assert f.mark(T, 99_100) is None
    assert f.mark(T, 98_999) == "exit_stop_day"
    assert not f.can_enter(T)[0]


def test_drawdown_review_and_suspend():
    f = g()
    f.daily_loss_limit = 1.0   # isolate drawdown rules
    assert f.mark(T, 96_900) == "exit_pause"
    assert not f.can_enter(T)[0]
    f.new_session(T + pd.Timedelta(days=1))
    assert not f.can_enter(T)[0]                 # still paused 1 extra session
    f.new_session(T + pd.Timedelta(days=2))
    assert f.can_enter(T)[0]
    assert f.mark(T, 94_900) == "exit_suspend"
    f.new_session(T + pd.Timedelta(days=3))
    assert f.can_enter(T) == (False, "suspended (5% drawdown)")


def test_open_risk_budget():
    f = g()
    assert f.risk_budget_left() == 1000
    f.on_exit(T, -600)
    assert f.risk_budget_left(open_risk=300) == 100


def test_half_day_schedule_dec_24_2026():
    cfg = load("config.toml")
    s = sessions("2026-12-24", "2026-12-24")
    d = dt.date(2026, 12, 24)
    sch = day_schedule(d, s.loc[d, "open"], s.loc[d, "close"], cfg["schedule"])
    assert sch.half_day and sch.close.strftime("%H:%M") == "13:00"
    assert sch.entry_cutoff.strftime("%H:%M") == "12:00"
    assert sch.review.strftime("%H:%M") == "12:30"
    assert sch.flat.strftime("%H:%M") == "12:45"
    assert dt.date(2026, 12, 25) not in sessions("2026-12-24", "2026-12-28").index


def test_normal_day_windows():
    cfg = load("config.toml")
    s = sessions("2026-12-01", "2026-12-01")
    d = dt.date(2026, 12, 1)
    sch = day_schedule(d, s.loc[d, "open"], s.loc[d, "close"], cfg["schedule"])
    at = lambda hm: pd.Timestamp(f"2026-12-01 {hm}", tz="America/New_York")
    assert sch.window(at("09:45")) == "opening"
    assert sch.window(at("10:00")) == "primary"
    assert sch.window(at("12:00")) == "midday"
    assert sch.window(at("14:00")) == "secondary"
    assert sch.window(at("15:00")) == "closed_for_entries"
    assert sch.flat.strftime("%H:%M") == "15:45"
