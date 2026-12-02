import numpy as np
import pandas as pd
import pytest

from desk import indicators as ind
from desk.calendar import sessions


def make_days(n_days, vol=100.0, start="2026-10-01", half_day_idx=None):
    days = list(sessions("2026-09-01", "2026-12-31").index)
    days = [d for d in days if str(d) >= start][:n_days]
    frames = []
    for i, d in enumerate(days):
        close = "13:00" if i == half_day_idx else "16:00"
        idx = pd.date_range(f"{d} 09:30", f"{d} {close}", freq="5min", inclusive="left", tz="America/New_York")
        frames.append(pd.DataFrame({"open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0, "volume": vol}, index=idx))
    return pd.concat(frames)


def test_vwap_simple():
    idx = pd.date_range("2026-12-01 09:30", periods=2, freq="5min", tz="America/New_York")
    df = pd.DataFrame({"open": [10, 12], "high": [11, 13], "low": [9, 11], "close": [10, 12], "volume": [100, 300]}, index=idx)
    v = ind.session_vwap(df)
    assert v.iloc[0] == pytest.approx(10.0)
    assert v.iloc[1] == pytest.approx((10 * 100 + 12 * 300) / 400)


def test_vwap_resets_each_session_and_slope():
    df = make_days(2)
    df.loc[df.index.date == df.index[-1].date(), ["high", "low", "close"]] += 50
    v = ind.session_vwap(df)
    assert v[df.index.date == df.index[0].date()].iloc[-1] == pytest.approx(100.0)
    assert v.iloc[-1] == pytest.approx(150.0)
    assert not ind.vwap_rising(v, 3).any()     # flat inside each session


def test_rvol_same_slot_20_prior_sessions_no_lookahead():
    df = make_days(21, vol=100.0)
    last = df.index.date == df.index[-1].date()
    t = df.index[last][10]
    df.loc[t, "volume"] = 150.0
    rv = ind.rvol(df, 20, 20)
    assert rv[t] == pytest.approx(1.5)
    assert rv[df.index[last][11]] == pytest.approx(1.0)
    assert rv[df.index.date != df.index[-1].date()].isna().all()   # < 20 prior sessions


def test_rvol_skips_half_day_slots():
    df = make_days(22, half_day_idx=5)
    rv = ind.rvol(df, 20, 20)
    afternoon = df.index[-1].replace(hour=15, minute=0)
    assert rv[afternoon] == pytest.approx(1.0)


def test_opening_range_and_hhhl():
    idx = pd.date_range("2026-12-01 09:30", periods=9, freq="5min", tz="America/New_York")
    hi = [10, 11, 10.5, 10.2, 10.8, 10.9, 11.2, 11.4, 11.6]
    lo = [9, 9.5, 9.6, 9.4, 9.7, 9.8, 10.0, 10.2, 10.4]
    df = pd.DataFrame({"open": lo, "high": hi, "low": lo, "close": hi, "volume": 1.0}, index=idx)
    o = ind.opening_range(df, 30, 5)
    assert o["or_high"].iloc[:6].isna().all()
    assert o["or_high"].iloc[6] == 11 and o["or_low"].iloc[6] == 9.0
    hh = ind.higher_highs_lows(df, 3)
    assert bool(hh.iloc[8]) and not bool(hh.iloc[3])
