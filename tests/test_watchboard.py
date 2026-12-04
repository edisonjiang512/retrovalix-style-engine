"""Watchlist tab: session classification (incl. half days), market-data adapters, cache, board logic, API."""
import os

import numpy as np
import pandas as pd
import pytest

from desk.config import load
from desk.office.data_sources import (BrokerSource, AlpacaSource, PolygonSource, REGISTRY, YahooSource, build_source,
                                      source_statuses)
from desk.office.data_sources.base import MarketDataSource, SourceUnavailable, TTLCache, tidy
from desk.office.data_sources.sessions import (AFTER, CLOSED, PRE, REGULAR, classify, display_day, label_bars,
                                               prev_trading_day, session_bounds)
from desk.office.data_sources.yahoo import frame_for
from desk.office.watchboard import DEFAULT_SYMBOLS, WatchBoard, build_card, build_chart, norm_symbol, vwap_series

ET = "America/New_York"
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def T(s):
    return pd.Timestamp(s, tz=ET)


# ---------------------------------------------------------------- session classification
@pytest.mark.parametrize("when,want", [
    ("2026-12-01 03:59", CLOSED), ("2026-12-01 04:00", PRE), ("2026-12-01 09:29", PRE),
    ("2026-12-01 09:30", REGULAR), ("2026-12-01 15:59", REGULAR), ("2026-12-01 16:00", AFTER),
    ("2026-12-01 19:59", AFTER), ("2026-12-01 20:00", CLOSED), ("2026-12-01 23:30", CLOSED),
])
def test_classify_regular_day(when, want):
    assert classify(T(when)) == want


@pytest.mark.parametrize("when,want", [          # day after Thanksgiving: close 13:00, after-hours to 17:00
    ("2026-11-27 04:00", PRE), ("2026-11-27 09:30", REGULAR), ("2026-11-27 12:59", REGULAR),
    ("2026-11-27 13:00", AFTER), ("2026-11-27 16:59", AFTER), ("2026-11-27 17:00", CLOSED), ("2026-11-27 19:00", CLOSED),
])
def test_classify_half_day(when, want):
    assert classify(T(when)) == want


def test_half_day_bounds():
    b, n = session_bounds("2026-11-27"), session_bounds("2026-12-01")
    assert b["half_day"] and b["close"] == T("2026-11-27 13:00") and b["post_end"] == T("2026-11-27 17:00")
    assert not n["half_day"] and n["post_end"] == T("2026-12-01 20:00") and n["pre_start"] == T("2026-12-01 04:00")


def test_weekend_and_holiday_are_closed():
    assert session_bounds("2026-12-05") is None and classify(T("2026-12-05 11:00")) == CLOSED     # Saturday
    assert session_bounds("2026-11-26") is None and classify(T("2026-11-26 11:00")) == CLOSED     # Thanksgiving


def test_dst_offsets_follow_new_york():
    assert session_bounds("2026-03-06")["open"].utcoffset() == pd.Timedelta(hours=-5)
    assert session_bounds("2026-03-09")["open"].utcoffset() == pd.Timedelta(hours=-4)           # after the switch
    assert classify(T("2026-03-09 09:30")) == REGULAR


def test_naive_and_utc_inputs_are_read_as_eastern():
    assert classify(pd.Timestamp("2026-12-01 10:00")) == REGULAR
    assert classify(pd.Timestamp("2026-12-01 15:00", tz="UTC")) == REGULAR                       # 10:00 ET


def test_display_day_is_last_session_until_premarket():
    assert display_day(T("2026-12-05 12:00")).isoformat() == "2026-12-04"      # Saturday -> Friday
    assert display_day(T("2026-12-07 03:00")).isoformat() == "2026-12-04"      # Monday before 04:00
    assert display_day(T("2026-12-07 04:00")).isoformat() == "2026-12-07"
    assert display_day(T("2026-12-01 21:00")).isoformat() == "2026-12-01"      # evening keeps showing today
    assert prev_trading_day("2026-11-27").isoformat() == "2026-11-25"          # skips Thanksgiving


def test_label_bars():
    idx = pd.DatetimeIndex([T("2026-12-01 04:00"), T("2026-12-01 09:29"), T("2026-12-01 09:30"), T("2026-12-01 15:59"),
                            T("2026-12-01 16:00"), T("2026-12-01 19:59"), T("2026-11-27 13:00")])
    assert label_bars(idx) == [0, 0, 1, 1, 2, 2, 2]


# ---------------------------------------------------------------- synthetic bars
def minute_bars(day, f, start="04:00", end="19:59"):
    idx = pd.date_range(f"{day} {start}", f"{day} {end}", freq="1min", tz=ET)
    c = np.array([f(t) for t in idx], dtype=float)
    return pd.DataFrame({"open": c, "high": c + .05, "low": c - .05, "close": c, "volume": 1000.0}, index=idx)


_FRAMES = {}


def two_days(**kw):
    key = tuple(sorted(kw.items()))
    if key not in _FRAMES:
        _FRAMES[key] = _two_days(**kw)
    return _FRAMES[key]


def _two_days(prev="2026-11-30", day="2026-12-01", upto="19:59", pre_px=101.0, reg_px=103.0, post_px=102.5):
    def f(t):
        s = classify(t)
        return 100.0 if t.strftime("%Y-%m-%d") == prev else {PRE: pre_px, REGULAR: reg_px, AFTER: post_px}[s]
    a = minute_bars(prev, lambda t: 100.0 if classify(t) == REGULAR else 99.0)
    b = minute_bars(day, f, end=upto)
    return pd.concat([a, b])


class FakeSource(MarketDataSource):
    key, label, delayed, delay_note = "fake", "Fake feed", True, "test data"

    def __init__(self, **kw):
        self.kw, self.calls, self.hist_calls, self.fail = kw, 0, 0, False

    def fetch_intraday(self, symbols, days=5):
        self.calls += 1
        if self.fail:
            raise RuntimeError("boom")
        df = two_days(**self.kw)
        return {s: df for s in symbols if s != "NOPE"}

    def fetch_history(self, symbol, range_key):
        self.hist_calls += 1
        idx = pd.date_range("2026-06-01", periods=120, freq="B", tz=ET)
        c = np.linspace(90, 110, len(idx))
        return pd.DataFrame({"open": c, "high": c + 1, "low": c - 1, "close": c, "volume": 5e6}, index=idx)


# ---------------------------------------------------------------- cards and charts
def test_card_after_hours_changes():
    c = build_card("XYZ", two_days(), T("2026-12-01 19:59"))
    assert c["badge"] == AFTER and c["has_data"] and c["price"] == 102.5 and c["prev_close"] == 100.0
    assert c["reg"]["price"] == 103.0 and c["reg"]["pct"] == pytest.approx(0.03)          # regular vs previous close
    assert c["pre"]["price"] == 101.0 and c["pre"]["pct"] == pytest.approx(0.01)          # pre-market vs previous close
    assert c["post"]["chg"] == pytest.approx(-0.5) and c["post"]["pct"] == pytest.approx(-0.5 / 103, abs=1e-5)  # after vs regular close
    assert c["total"]["pct"] == pytest.approx(0.025)
    assert c["volume"] == 1000.0 * 390 and c["ext_volume"] > 0
    sk = c["spark"]
    assert (sk["open_min"], sk["close_min"], sk["total_min"]) == (330, 720, 960) and sk["pts"][0][0] == 0


def test_card_during_premarket_has_no_regular_or_after_change():
    c = build_card("XYZ", two_days(upto="08:10"), T("2026-12-01 08:10"))
    assert c["badge"] == PRE and c["reg"] is None and c["post"] is None and c["pre"]["pct"] == pytest.approx(0.01)
    assert c["price"] == 101.0


def test_card_regular_and_closed_badges():
    assert build_card("X", two_days(upto="11:00"), T("2026-12-01 11:00"))["badge"] == REGULAR
    c = build_card("X", two_days(), T("2026-12-01 23:00"))
    assert c["badge"] == CLOSED and c["price"] == 102.5            # keeps showing the last session


def test_card_half_day_sparkline_ends_at_17():
    prev = minute_bars("2026-11-25", lambda t: 50.0)
    half = minute_bars("2026-11-27", lambda t: 51.0, end="16:59")
    c = build_card("X", pd.concat([prev, half]), T("2026-11-27 17:30"))
    assert c["half_day"] and c["spark"]["close_min"] == 540 and c["spark"]["total_min"] == 780
    assert c["badge"] == CLOSED and c["prev_close"] == 50.0


def test_card_without_data():
    c = build_card("ZZZ", None, T("2026-12-01 11:00"))
    assert c["has_data"] is False and c["symbol"] == "ZZZ"


def test_vwap_and_1d_chart():
    df = two_days()
    v = vwap_series(df)
    assert len(v) == len(df) and v[-1] == pytest.approx(df["close"].iloc[-959:].mean(), rel=1e-3)
    ch = build_chart("XYZ", "1D", df, T("2026-12-01 19:59"))
    b = ch["bounds"]
    assert b["start"] < b["open"] < b["close"] < b["end"] and (b["end"] - b["start"]) == 16 * 3600 * 1000
    assert ch["prev_close"] == 100.0 and len(ch["vwap"]) == len(ch["bars"]) and ch["extended"]
    assert ch["bars"][0][6] == 0 and ch["bars"][-1][6] == 2 and set(len(r) for r in ch["bars"]) == {7}


def test_symbol_normalising():
    assert norm_symbol(" soxx ") == "SOXX" and norm_symbol("brk.b") == "BRK.B" and norm_symbol("vix") in ("VIX", "^VIX")
    for bad in ("", "A B", "x" * 20, "DROP;TABLE"):
        with pytest.raises(ValueError):
            norm_symbol(bad)


# ---------------------------------------------------------------- adapters
def test_registry_and_default_source():
    assert {"yahoo", "alpaca", "polygon", "broker"} <= set(REGISTRY)
    y = build_source("yahoo")
    assert isinstance(y, YahooSource) and y.delayed and y.enabled({})[0]
    with pytest.raises(ValueError):
        build_source("nope")


def test_keyed_sources_enabled_only_with_their_env_keys():
    assert not AlpacaSource().enabled({})[0]
    assert not AlpacaSource().enabled({"ALPACA_KEY_ID": "k"})[0]                   # needs both keys
    assert AlpacaSource().enabled({"ALPACA_KEY_ID": "k", "ALPACA_SECRET_KEY": "s"})[0]
    assert PolygonSource().enabled({"POLYGON_API_KEY": "p"})[0] and not PolygonSource().enabled({})[0]
    assert not BrokerSource().enabled({})[0] and BrokerSource().enabled({"BROKER_API_KEY": "b"})[0]
    st = {s["key"]: s for s in source_statuses({"POLYGON_API_KEY": "p"})}
    assert st["yahoo"]["enabled"] and st["polygon"]["enabled"] and not st["alpaca"]["enabled"]
    assert "ALPACA_KEY_ID" in st["alpaca"]["reason"]
    assert "cache" not in st


def test_stub_sources_refuse_to_fetch():
    for s in (AlpacaSource(), PolygonSource(), BrokerSource()):
        with pytest.raises(SourceUnavailable):
            s.fetch_intraday(["SPY"])
        with pytest.raises(SourceUnavailable):
            s.fetch_history("SPY", "1M")


def test_frame_for_handles_both_multiindex_orders_and_flat():
    cols = ["Open", "High", "Low", "Close", "Volume"]
    idx = pd.date_range("2026-12-01 09:30", periods=3, freq="1min", tz="UTC")
    a = pd.DataFrame(1.0, index=idx, columns=pd.MultiIndex.from_product([["SPY", "QQQ"], cols]))
    b = pd.DataFrame(1.0, index=idx, columns=pd.MultiIndex.from_product([cols, ["SPY", "QQQ"]]))
    assert list(frame_for(a, "QQQ").columns) == cols and list(frame_for(b, "QQQ").columns) == cols
    assert frame_for(a, "IWM") is None and frame_for(pd.DataFrame(), "SPY") is None
    assert len(frame_for(pd.DataFrame(1.0, index=idx, columns=cols), "SPY")) == 3


def test_yahoo_source_requests_extended_hours_and_maps_symbols(monkeypatch):
    seen = {}
    cols = ["Open", "High", "Low", "Close", "Volume"]
    idx = pd.date_range("2026-12-01 14:00", periods=4, freq="1min", tz="UTC")       # 09:00 ET, pre-market

    def fake_dl(self, tickers, period, interval, prepost):
        seen.update(tickers=tickers, period=period, interval=interval, prepost=prepost)
        return pd.DataFrame(2.0, index=idx, columns=pd.MultiIndex.from_product([tickers, cols]))
    monkeypatch.setattr(YahooSource, "_download", fake_dl)
    out = YahooSource().fetch_intraday(["SPY", "VIX"])
    assert seen["prepost"] is True and seen["interval"] == "1m" and "^VIX" in seen["tickers"]
    assert set(out) == {"SPY", "VIX"}                                               # keyed by display symbol
    df = out["SPY"]
    assert list(df.columns)[:5] == ["open", "high", "low", "close", "volume"] and str(df.index.tz) == ET
    assert df.index[0] == T("2026-12-01 09:00")


def test_tidy_sorts_dedupes_and_localizes():
    idx = pd.DatetimeIndex(["2026-12-01 15:00", "2026-12-01 14:59", "2026-12-01 15:00"], tz="UTC")
    df = pd.DataFrame({"Open": [1, 2, 3], "High": [1, 2, 3], "Low": [1, 2, 3], "Close": [1, 2, 3], "Volume": [1, 1, 1],
                       "Junk": [0, 0, 0]}, index=idx)
    t = tidy(df)
    assert list(t.index) == [T("2026-12-01 09:59"), T("2026-12-01 10:00")] and "junk" not in t.columns


def test_ttl_cache_hits_expiry_and_stale_on_error():
    now = [0.0]
    c, calls = TTLCache(backoff=30, clock=lambda: now[0]), []

    def ok():
        calls.append(1)
        return len(calls)
    assert c.get("k", 10, ok) == 1 and c.get("k", 10, ok) == 1 and len(calls) == 1      # served from cache
    now[0] = 11
    assert c.get("k", 10, ok) == 2                                                      # expired -> refetched

    def bad():
        calls.append("bad")
        raise RuntimeError("down")
    now[0] = 25
    assert c.get("k", 10, bad) == 2                                                     # stale value on error
    n = len(calls)
    now[0] = 26
    assert c.get("k", 10, bad) == 2 and len(calls) == n                                 # backoff: not hammered again
    now[0] = 70
    with pytest.raises(RuntimeError):
        c.get("fresh", 10, bad)                                                         # nothing stale: error surfaces


# ---------------------------------------------------------------- the board (no network)
@pytest.fixture
def board(tmp_path):
    src, clk = FakeSource(), [T("2026-12-01 11:00")]
    alerts = []
    b = WatchBoard(str(tmp_path), now_fn=lambda: clk[0], cfg={}, env={}, source=src, on_alert=alerts.append)
    b.fake, b.clk, b.alerts_out = src, clk, alerts
    return b


def test_default_list_and_persistence(tmp_path):
    src = FakeSource()
    b = WatchBoard(str(tmp_path), now_fn=lambda: T("2026-12-01 11:00"), cfg={}, env={}, source=src)
    assert b.symbols == DEFAULT_SYMBOLS == ["SOXX", "SOXL", "SPY", "QQQ", "NVDA", "AMD", "TSM"]
    b.remove("TSM"); b.reorder(["SPY", "SOXX", "SOXL", "QQQ", "NVDA", "AMD"]); b.add("avgo")
    b2 = WatchBoard(str(tmp_path), now_fn=lambda: T("2026-12-01 11:00"), cfg={}, env={}, source=src)
    assert b2.symbols == ["SPY", "SOXX", "SOXL", "QQQ", "NVDA", "AMD", "AVGO"]


def test_list_editing_rules(board):
    assert board.add("spy") == board.symbols and board.symbols.count("SPY") == 1          # no duplicates
    with pytest.raises(ValueError):
        board.reorder(["SPY"])                                                           # must be a permutation
    with pytest.raises(ValueError):
        board.add("bad symbol!")
    for i in range(40):
        try:
            board.add(f"T{i}")
        except ValueError as e:
            assert "at most" in str(e)
            break
    else:
        pytest.fail("the list should be capped")


def test_refresh_builds_cards_and_cache_prevents_refetching(board):
    board.refresh(force=True)
    p = board.payload()
    assert [c["symbol"] for c in p["cards"]] == board.symbols and all(c["has_data"] for c in p["cards"])
    assert p["source"]["key"] == "fake" and p["source"]["delayed"] is True and p["session"] == REGULAR
    assert board.fake.calls == 1                                       # one batched call for all 7 tickers
    for _ in range(5):
        board.refresh()                                                # within the TTL: no new fetch
    assert board.fake.calls == 1


def test_unknown_ticker_has_no_data_but_does_not_break_others(board):
    board.add("NOPE")
    board.refresh(force=True)
    cards = {c["symbol"]: c for c in board.payload()["cards"]}
    assert not cards["NOPE"]["has_data"] and cards["SPY"]["has_data"]


def test_fetch_failure_keeps_last_good_data_and_reports_error(board):
    board.refresh(force=True)
    board.fake.fail = True
    board.cache.clear()
    board.cache._d.clear()
    board.refresh(force=True)
    p = board.payload()
    assert "boom" in p["error"]                                          # error is surfaced
    assert all(c["has_data"] for c in p["cards"])                        # last good data still shown


def test_cadence_is_slower_when_closed(board):
    assert board.payload()["refresh_seconds"] == 15                      # regular session
    board.clk[0] = T("2026-12-01 18:00")
    assert board.payload()["refresh_seconds"] == 15                      # after-hours still live
    board.clk[0] = T("2026-12-05 12:00")
    assert board.payload()["refresh_seconds"] >= 300 and board.payload()["session"] == CLOSED


def test_price_alerts_fire_once_and_infer_direction(board):
    board.refresh(force=True)
    a = board.add_alert("SPY", 110)
    assert a["dir"] == "above" and board.add_alert("SPY", 90)["dir"] == "below"
    assert board.add_alert("SPY", 101, "below")["dir"] == "below"        # explicit direction wins
    board.refresh(force=True)
    assert board.alerts_out == []                                        # last price 102.5 has crossed nothing
    board.fake.kw = dict(reg_px=111.0, post_px=111.0)
    board.cache.clear()
    board.refresh(force=True)
    assert [x["ticker"] for x in board.alerts_out] == ["SPY"] and board.alerts_out[0]["rule"] == "Price alert"
    board.refresh(force=True)
    board.cache.clear()
    board.refresh(force=True)
    assert len(board.alerts_out) == 1                                    # never fires twice
    fired = [x for x in board.payload()["alerts"] if x["triggered"]]
    assert len(fired) == 1 and fired[0]["level"] == 110
    assert board.remove_alert(fired[0]["id"]) and not board.remove_alert(9999)


def test_alert_validation(board):
    with pytest.raises(ValueError):
        board.add_alert("SPY", -1)
    with pytest.raises(ValueError):
        board.add_alert("TSLA", 5, "above")                              # not on the list
    with pytest.raises(ValueError):
        board.add_alert("SPY", 105)                                      # no price yet and no direction given


def test_removing_a_ticker_drops_its_alerts(board):
    board.add_alert("AMD", 5, "above")
    board.remove("AMD")
    assert not any(a["symbol"] == "AMD" for a in board.payload()["alerts"])


def test_source_switching_needs_keys(tmp_path):
    env = {}
    b = WatchBoard(str(tmp_path), now_fn=lambda: T("2026-12-01 11:00"), cfg={}, env=env, source=FakeSource())
    with pytest.raises(ValueError):
        b.set_source("alpaca")                                           # keys missing
    with pytest.raises(ValueError):
        b.set_source("bogus")
    env.update(ALPACA_KEY_ID="k", ALPACA_SECRET_KEY="s")
    b.set_source("alpaca")                                               # allowed now, but the connector is a stub
    b.refresh(force=True)
    p = b.payload()
    assert p["source"]["key"] == "alpaca" and "stub" in p["error"] and not any(c["has_data"] for c in p["cards"])
    b.set_source("yahoo")
    assert b.payload()["source"]["key"] == "yahoo"


def test_chart_ranges_and_history_cache(board):
    board.refresh(force=True)
    one = board.chart("SPY", "1d")
    assert one["range"] == "1D" and one["bounds"] and one["vwap"] and one["source"] == "Fake feed"
    m = board.chart("SPY", "1M")
    assert m["bounds"] is None and len(m["bars"]) == 120 and m["range"] == "1M"
    for _ in range(3):
        board.chart("SPY", "1M")
    assert board.fake.hist_calls == 1                                    # history is cached
    with pytest.raises(ValueError):
        board.chart("SPY", "10Y")


# ---------------------------------------------------------------- API through the office
HAVE_DATA = os.path.exists(os.path.join(HERE, "data_cache", "5m", "SOXX.csv"))


@pytest.fixture
def wclient(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from desk.office.engine import Office
    from desk.office.marketdata import StubProvider
    from desk.office.server import create_app
    for e in ("NTFY_TOPIC", "PUSHOVER_TOKEN", "PUSHOVER_USER", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
        monkeypatch.delenv(e, raising=False)
    cfg = load(os.path.join(HERE, "config.toml"))
    cfg["data"]["cache_dir"] = os.path.join(HERE, "data_cache")
    p = StubProvider(cache_dir=cfg["data"]["cache_dir"])
    for s, px in dict(SOXX=145.0, SOXL=45.0, SPY=740.0, QQQ=670.0, VIX=18.0).items():
        p.set(s, px)
    clk = pd.Timestamp("2026-12-01 10:40", tz=ET)
    src = FakeSource()
    o = Office(cfg, str(tmp_path / "office"), p, lambda: clk, watch_source=src)
    o.tick(fetch_strategy=True)
    o.fake = src
    with TestClient(create_app(o, results_dir=os.path.join(HERE, "results"), start_loop=False)) as c:
        c.office = o
        yield c


needs_data = pytest.mark.skipif(not HAVE_DATA, reason="run `desk fetch`")


@needs_data
def test_api_state_and_defaults(wclient):
    w = wclient.get("/api/watchboard").json()
    assert w["symbols"] == DEFAULT_SYMBOLS and w["source"]["delayed"] is True
    assert [s["key"] for s in w["sources"]] == ["yahoo", "alpaca", "polygon", "broker"]
    wclient.post("/api/watchboard/refresh")
    w = wclient.get("/api/watchboard").json()
    assert all(c["has_data"] for c in w["cards"]) and w["session"] == REGULAR
    assert wclient.get("/api/state").json()["watchboard"]["symbols"] == DEFAULT_SYMBOLS
    assert wclient.post("/api/watchboard/viewing").json() == {"ok": True}


@needs_data
def test_api_does_not_change_the_desk(wclient):
    before = [q["symbol"] for q in wclient.get("/api/state").json()["watchlist"]]
    wclient.post("/api/watchboard/symbols", json={"symbol": "AVGO"})
    wclient.delete("/api/watchboard/symbols/SPY")
    after = wclient.get("/api/state").json()
    assert [q["symbol"] for q in after["watchlist"]] == before == ["SOXX", "SOXL", "SPY", "QQQ", "VIX"]
    assert "AVGO" in wclient.office.symbols()                           # board tickers are quoted for the order ticket


@needs_data
def test_api_edit_list(wclient):
    r = wclient.post("/api/watchboard/symbols", json={"symbol": "avgo"})
    assert r.status_code == 200 and r.json()["symbols"][-1] == "AVGO"
    assert wclient.post("/api/watchboard/symbols", json={"symbol": "no way!"}).status_code == 400
    new = ["AVGO"] + [s for s in DEFAULT_SYMBOLS]
    assert wclient.put("/api/watchboard/order", json={"symbols": new}).json()["symbols"] == new
    assert wclient.put("/api/watchboard/order", json={"symbols": ["SPY"]}).status_code == 400
    assert "SPY" not in wclient.delete("/api/watchboard/symbols/SPY").json()["symbols"]
    assert wclient.get("/api/watchboard").json()["symbols"][0] == "AVGO"
    assert wclient.get("/api/state").json()["version"] >= 1


@needs_data
def test_api_chart(wclient):
    wclient.post("/api/watchboard/refresh")
    for rng in ("1D", "5D", "1M", "6M", "1Y"):
        r = wclient.get("/api/watchboard/chart/SPY", params={"range": rng})
        assert r.status_code == 200 and r.json()["range"] == rng and r.json()["bars"]
    assert wclient.get("/api/watchboard/chart/SPY", params={"range": "9Y"}).status_code == 400


@needs_data
def test_api_source_switch_needs_keys(wclient, monkeypatch):
    monkeypatch.delenv("POLYGON_API_KEY", raising=False)
    r = wclient.post("/api/watchboard/source", json={"source": "polygon"})
    assert r.status_code == 400 and "POLYGON_API_KEY" in r.json()["detail"]


@needs_data
def test_api_price_alert_flows_into_the_office_alerts(wclient):
    o = wclient.office
    wclient.post("/api/watchboard/refresh")
    r = wclient.post("/api/watchboard/alerts", json={"symbol": "SPY", "level": 110})
    assert r.status_code == 200 and r.json()["alert"]["dir"] == "above"
    assert wclient.post("/api/watchboard/alerts", json={"symbol": "SPY", "level": "x"}).status_code == 400
    o.fake.kw = dict(reg_px=111.0, post_px=111.0)
    o.board.cache.clear()
    wclient.post("/api/watchboard/refresh")
    st = wclient.get("/api/state").json()
    feed = st["alerts"]["feed"] if isinstance(st["alerts"], dict) else st["alerts"]
    hit = [a for a in feed if a.get("rule") == "Price alert"]
    assert hit and hit[0]["ticker"] == "SPY" and hit[0]["type"] == "price"
    assert wclient.delete("/api/watchboard/alerts/9999").status_code == 404


@needs_data
def test_api_price_alerts_can_be_muted_like_other_types(wclient):
    o = wclient.office
    o.alert_settings["muted"] = ["price"]
    wclient.post("/api/watchboard/refresh")
    wclient.post("/api/watchboard/alerts", json={"symbol": "SPY", "level": 110})
    o.fake.kw = dict(reg_px=111.0, post_px=111.0)
    o.board.cache.clear()
    wclient.post("/api/watchboard/refresh")
    assert not [a for a in list(o.feed) if a.get("rule") == "Price alert"]
    assert o.muted_counts["price"] == 1


def test_pages_serve_the_watchlist_tab(wclient=None):
    html = open(os.path.join(HERE, "desk", "office", "static", "index.html")).read()
    assert 'data-v="watchlist"' in html and 'id="v-watchlist"' in html and "watchlist.js" in html and "watchlist.css" in html
    for f in ("watchlist.js", "watchlist.css"):
        assert os.path.getsize(os.path.join(HERE, "desk", "office", "static", f)) > 1000
    assert "http://" not in open(os.path.join(HERE, "desk", "office", "static", "watchlist.js")).read().replace("http://127", "")
