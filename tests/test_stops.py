import pandas as pd
import pytest

from desk.risk.stops import DrawdownStopScaler, PortfolioState, StopRules, StopState

SOXL = StopRules(stop=0.02, protect=0.02, trail_trigger=0.03, trail=0.01, target=0.04,
                 time_stop_min=45, time_stop_min_gain=0.005)
T0 = pd.Timestamp("2026-12-01 10:05", tz="America/New_York")


def st(entry=100.0):
    return StopState(entry=entry, entry_time=T0, rules=SOXL, cost=0.001)


def test_initial_stop_and_fill():
    s = st()
    assert s.stop == pytest.approx(98.0)
    f = s.check_bar(99.5, 99.8, 97.5)
    assert f.reason == "protective stop" and f.price == pytest.approx(98.0)


def test_gap_through_stop_fills_at_open():
    s = st()
    f = s.check_bar(97.0, 97.5, 96.0, slip=0.0005)
    assert f.price == pytest.approx(97.0 * 0.9995)


def test_breakeven_plus_costs_at_plus_2pct():
    s = st()
    assert s.check_bar(100, 102.1, 99.9) is None
    s.update_after_bar(102.1)
    assert s.protected and s.stop == pytest.approx(100.1)


def test_trailing_at_plus_3pct_and_never_lowers():
    s = st()
    s.update_after_bar(103.5)
    assert s.trailing and s.stop == pytest.approx(103.5 * 0.99)
    before = s.stop
    s.update_after_bar(101.0)            # lower high must not lower the stop
    assert s.stop == before
    s.raise_stop(90.0)
    assert s.stop == before
    assert all(b >= a for a, b in zip(s.stop_history, s.stop_history[1:]))


def test_target_and_stop_priority():
    s = st()
    assert s.check_bar(101, 104.2, 100.5).reason == "profit target"
    s2 = st()
    assert s2.check_bar(100, 104.5, 97.0).reason == "protective stop"   # both touched: assume worst


def test_time_stop():
    s = st()
    assert not s.time_stop_due(T0 + pd.Timedelta(minutes=40), 100.1)
    assert s.time_stop_due(T0 + pd.Timedelta(minutes=45), 100.4)       # +0.4% < 0.5%
    assert not s.time_stop_due(T0 + pd.Timedelta(minutes=45), 100.6)


def test_drawdown_scaler_tightens_only():
    r = DrawdownStopScaler(at_dd=0.05, floor=0.5).scale("SOXL", SOXL, PortfolioState(nav=97_500, hwm=100_000,
                                                                                     day_start_nav=98_000))
    assert r.stop == pytest.approx(0.015) and r.trail == pytest.approx(0.0075)
