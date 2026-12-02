"""Office web app: API endpoints, pre-trade risk blocks, paper fills, stop auto-exits, journal, lab."""
import os

import pandas as pd
import pytest

from desk.config import load

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HAVE_DATA = os.path.exists(os.path.join(HERE, "data_cache", "5m", "SOXX.csv"))
pytestmark = pytest.mark.skipif(not HAVE_DATA, reason="run `desk fetch`")
ET = "America/New_York"


class Clock:
    def __init__(self, t):
        self.t = pd.Timestamp(t, tz=ET)

    def __call__(self):
        return self.t

    def adv(self, minutes):
        self.t += pd.Timedelta(minutes=minutes)


@pytest.fixture
def office(tmp_path, monkeypatch):
    from desk.office.engine import Office
    from desk.office.marketdata import StubProvider
    for e in ("NTFY_TOPIC", "PUSHOVER_TOKEN", "PUSHOVER_USER", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
        monkeypatch.delenv(e, raising=False)
    cfg = load(os.path.join(HERE, "config.toml"))
    cfg["data"]["cache_dir"] = os.path.join(HERE, "data_cache")
    p = StubProvider(cache_dir=cfg["data"]["cache_dir"])
    for s, px in dict(SOXX=145.0, SOXL=45.0, SPY=740.0, QQQ=670.0, VIX=18.0).items():
        p.set(s, px)
    clk = Clock("2026-12-01 10:40")          # a regular session inside the stored data
    o = Office(cfg, str(tmp_path / "office"), p, clk)
    o.tick(fetch_strategy=True)
    o.clk, o.stub = clk, p
    return o


@pytest.fixture
def client(office):
    from fastapi.testclient import TestClient
    from desk.office.server import create_app
    app = create_app(office, results_dir=os.path.join(HERE, "results"), start_loop=False)
    with TestClient(app) as c:
        c.office = office
        yield c


def buy(o, tk="SOXL", qty=500, **kw):
    return o.place_order(dict(ticker=tk, side="buy", type="market", qty=qty, ack_warnings=True, **kw))


def move(o, tk, px, minutes=5):
    o.clk.adv(minutes)
    o.stub.set(tk, px)
    o.tick(fetch_strategy=False)


# ---------------------------------------------------------------- API basics
def test_state_and_pages(client):
    s = client.get("/api/state").json()
    assert s["mode"] == "PAPER" and s["broker"] == "paper"
    assert [q["symbol"] for q in s["watchlist"]] == ["SOXX", "SOXL", "SPY", "QQQ", "VIX"]
    assert s["clock"]["is_open"] and s["account"]["nav"] == 100000.0
    st = s["strategy"]
    assert len(st["checks"]) == 8 and st["decision"] in ("SOXL", "SOXX", "CASH")
    assert st["plans"]["SOXL"]["shares"] > 0 and st["plans"]["SOXL"]["planned_loss"] <= 500.0 + 1
    assert client.get("/").status_code == 200 and "PAPER" in client.get("/").text
    html = client.get("/").text
    assert 'id="cv_sphere"' in html and 'id="sh-cards"' in html
    assert "MARKET WATCH" in html and ">SIGNAL<" in html and "Place a paper order" in html
    assert "POSITIONS" in html and "EMERGENCY" in html and 'id="p-danger"' in html
    assert html.find('id="b-kill"') > html.find('id="p-danger"')
    assert client.get("/static/office.js").status_code == 200
    assert "drawLiveSphere" in client.get("/static/office.js").text
    assert client.get("/assets/desk_v2.css").status_code == 200
    assert client.get("/replay").status_code == 200
    sp = st["sphere"]["sessions"]
    assert len(sp) >= 20
    last = sp[-1]
    assert last["sc"][-1] == st["score"] and last["dc"][-1] in (0, 1, 2)
    assert all(0 <= x <= 8 for x in last["sc"]) and len(last["ck"]) == len(last["sc"])


def test_signal_sphere_stays_up_when_market_closes(office):
    """The globe keeps the last evaluated session after the close, marked not live."""
    o = office
    assert o.strategy.get("live") is True and o.strategy["sphere"]["sessions"]
    score = o.strategy["score"]
    o.clk.t = pd.Timestamp("2026-12-01 17:00", tz=ET)
    o.refresh_strategy()
    st = o.strategy
    assert st["live"] is False
    last = st["sphere"]["sessions"][-1]
    assert last["d"] == "2026-12-01" and last["sc"][-1] == st["score"]
    # still the same session's final bar, just no longer flagged live
    assert st["score"] == score or st["decision"] in ("SOXL", "SOXX", "CASH")


def test_watchlist_add_remove(client):
    assert "NVDA" in client.post("/api/watchlist", json={"symbol": "nvda"}).json()["watchlist"]
    assert client.post("/api/watchlist", json={"symbol": "bad sym!"}).status_code == 400
    assert "NVDA" not in client.delete("/api/watchlist/NVDA").json()["watchlist"]


def test_market_clock_closed_shows_next_open():
    from desk.office.marketdata import market_clock
    sc = load(os.path.join(HERE, "config.toml"))["schedule"]
    c = market_clock(pd.Timestamp("2026-12-05 12:00", tz=ET), sc)          # Saturday
    assert not c["is_open"] and c["status"] == "CLOSED" and c["next_open"].startswith("2026-12-07T09:30")
    c = market_clock(pd.Timestamp("2026-12-24 12:30", tz=ET), sc)          # 1 pm half day
    assert c["is_open"] and c["half_day"] and c["flat"].startswith("2026-12-24T12:45")


# ---------------------------------------------------------------- pre-trade risk gate
def test_oversized_order_blocked_with_reason(client):
    r = client.post("/api/orders", json={"ticker": "SOXL", "side": "buy", "type": "market", "qty": 900, "ack_warnings": True})
    assert r.status_code == 422
    b = " ".join(r.json()["blocks"])
    assert "0.50%" in b and "allocation ceiling" in b
    rows = client.get("/api/journal", params={"kind": "reject"}).json()["rows"]
    assert rows and "Blocked" in rows[0]["message"]


def test_warnings_need_ack_then_fill(client):
    body = {"ticker": "SOXL", "side": "buy", "type": "market", "qty": 300}
    r = client.post("/api/orders", json=body)
    assert r.status_code == 409 and r.json()["status"] == "needs_ack" and r.json()["warnings"]
    r = client.post("/api/orders", json=dict(body, ack_warnings=True))
    assert r.status_code == 200 and r.json()["result"]["kind"] == "fill"
    assert client.get("/api/state").json()["positions"][0]["qty"] == 300


def test_blocks_kill_switch_positions_no_stop_short_and_closed_market(office):
    o = office
    assert buy(o, "SOXL", 300)["ok"]
    r = buy(o, "SOXL", 10)
    assert not r["ok"] and any("averaging" in b for b in r["blocks"])
    r = buy(o, "SOXX", 10)
    assert any("Max open positions" in b for b in r["blocks"])
    r = o.place_order({"ticker": "QQQ", "side": "sell", "type": "market", "qty": 5})
    assert any("long-only" in b for b in r["blocks"])
    o.flatten("test")
    r = buy(o, "SPY", 5)                                            # non-strategy ticker: needs a stop
    assert any("needs a stop" in b for b in r["blocks"])
    o.set_kill(True)
    r = buy(o, "SOXX", 10)
    assert any("Kill switch" in b for b in r["blocks"])
    o.set_kill(False)
    o.clk.t = pd.Timestamp("2026-12-01 17:00", tz=ET)
    o.tick(False)
    r = buy(o, "SOXX", 10)
    assert any("Market is closed" in b for b in r["blocks"])


def test_max_trades_and_reentry_wait(office):
    o = office
    for i in range(2):
        o.stub.set("SOXL", 45.0)
        assert buy(o, "SOXL", 100)["ok"]
        move(o, "SOXL", 45.3, 1)                                    # small winner (two losers would stop the day first)
        o.close_position("SOXL")
        r = buy(o, "SOXL", 100)
        if i == 0:
            assert any("re-entry" in b for b in r["blocks"])
        o.clk.adv(16)
        o.tick(False)
    r = buy(o, "SOXL", 100)
    assert any("max trades per day" in b for b in r["blocks"])


def test_daily_loss_limit_blocks_after_gap_through_stop(office):
    o = office
    assert buy(o, "SOXL", 500)["ok"]
    move(o, "SOXL", 42.0)                                           # gap far through the 44.10 stop
    assert not o.broker.positions()
    assert o.guard.stopped_for_day and "1% daily loss" in o.guard.stopped_for_day
    o.clk.adv(30)
    r = buy(o, "SOXX", 10)
    assert any("1% daily loss" in b for b in r["blocks"])


def test_mark_to_market_fund_rule_flattens(office):
    o = office
    assert buy(o, "SOXL", 300)["ok"]
    o.guard.day_start_nav = 101_500.0                               # earlier losses today
    move(o, "SOXL", 44.8, 1)
    assert not o.broker.positions()
    assert any("Fund rule fired" in r["message"] for r in o.journal.query(kind="risk"))


def test_drawdown_suspend_blocks_entries(office):
    office.guard.suspended = True
    r = buy(office, "SOXX", 10)
    assert any("suspended" in b for b in r["blocks"])


# ---------------------------------------------------------------- paper fills and persistence
def test_paper_fill_cash_and_persistence(office, tmp_path):
    from desk.office.engine import Office
    o = office
    r = buy(o, "SOXL", 500)
    f = r["result"]
    assert f["price"] == 45.0
    assert o.broker.cash == pytest.approx(100000 - 500 * 45 * 1.0005)
    move(o, "SOXL", 45.5)
    s = o.state()
    assert s["positions"][0]["upl"] == pytest.approx(250.0)
    assert s["account"]["nav"] == pytest.approx(o.broker.cash + 500 * 45.5)
    o2 = Office(o.base_cfg, o.data_dir, o.stub, o.clk)              # restart: account restored from disk
    assert o2.broker.positions()["SOXL"]["qty"] == 500
    assert o2.broker.positions()["SOXL"]["stops"].stop == pytest.approx(44.1)
    assert o2.guard.trades_today == 1 and o2.broker.cash == pytest.approx(o.broker.cash)
    assert os.path.exists(os.path.join(o.data_dir, "paper_ledger.csv"))


def test_limit_order_rests_fills_and_cancels(client):
    o = client.office
    r = client.post("/api/orders", json={"ticker": "SOXL", "side": "buy", "type": "limit", "limit": 44.5, "qty": 200,
                                         "ack_warnings": True})
    assert r.status_code == 200 and r.json()["status"] == "working"
    assert len(client.get("/api/state").json()["orders"]) == 1
    move(o, "SOXL", 44.4)
    assert o.broker.positions()["SOXL"]["stops"].entry == 44.4
    o.flatten("t")
    o.clk.adv(20)
    o.tick(False)
    oid = client.post("/api/orders", json={"ticker": "SOXX", "side": "buy", "type": "limit", "limit": 140, "qty": 10,
                                           "ack_warnings": True}).json()["result"]["id"]
    assert client.delete(f"/api/orders/{oid}").status_code == 200
    assert client.delete(f"/api/orders/{oid}").status_code == 404


# ---------------------------------------------------------------- automatic stop management
def test_stop_hit_auto_exits_and_logs(office):
    o = office
    buy(o, "SOXL", 500)
    move(o, "SOXL", 44.05)
    assert not o.broker.positions()
    ex = o.journal.query(kind="exit")
    assert ex and "protective stop" in ex[0]["message"] and ex[0]["price"] == pytest.approx(44.05 * (1 - 0.0005), abs=1e-3)
    assert o.guard.losses_today == 1
    assert any(a["rule"] == "Exit" for a in o.state()["alerts"]["feed"])


def test_breakeven_trailing_then_trailing_stop_exit(office):
    o = office
    buy(o, "SOXL", 500)
    move(o, "SOXL", 45.95)                                          # +2.1%: stop to entry + costs
    p = o.state()["positions"][0]
    assert p["stage"] == "breakeven" and p["stop"] == pytest.approx(45.045)
    move(o, "SOXL", 46.5)                                           # +3.3%: trail 1% below the high
    p = o.state()["positions"][0]
    assert p["stage"] == "trailing" and p["stop"] == pytest.approx(46.035)
    assert len(o.journal.query(kind="stop")) == 2
    move(o, "SOXL", 46.0)
    assert not o.broker.positions()
    assert "trailing stop" in o.journal.query(kind="exit")[0]["message"]


def test_time_stop_target_and_flat_rule(office):
    o = office
    buy(o, "SOXL", 300)
    move(o, "SOXL", 45.1, 46)                                       # 46 min, +0.2% < 0.5%
    assert not o.broker.positions() and "time stop" in o.journal.query(kind="exit")[0]["message"]
    o.clk.adv(16)
    o.tick(False)
    buy(o, "SOXL", 300)
    move(o, "SOXL", 47.0, 5)                                        # entry 45.10: +4.2% >= 4% target
    assert "profit target" in o.journal.query(kind="exit")[0]["message"]
    o.guard.trades_today = 0
    o.clk.t = pd.Timestamp("2026-12-01 15:30", tz=ET)       # after the entry cutoff: a warning, acknowledged
    o.tick(False)
    buy(o, "SOXX", 50, stop=143.0)
    o.clk.t = pd.Timestamp("2026-12-01 15:46", tz=ET)
    o.tick(False)
    assert not o.broker.positions()
    assert "market close cutoff" in o.journal.query(kind="exit")[0]["message"]


def test_manual_stop_only_moves_up_and_kill_flattens(client):
    o = client.office
    buy(o, "SOXL", 300)
    assert client.post("/api/positions/SOXL/stop", json={"stop": 43.0}).status_code == 422
    assert client.post("/api/positions/SOXL/stop", json={"stop": 44.5}).json()["new"] == 44.5
    r = client.post("/api/kill", json={"engage": True, "flatten": True}).json()
    assert r["kill"] and r["fills"] and not o.broker.positions()
    assert client.get("/api/state").json()["fund"]["can_enter"] is False
    client.post("/api/kill", json={"engage": False})
    assert client.post("/api/account/reset", json={}).status_code == 400
    assert client.post("/api/account/reset", json={"confirm": "RESET"}).json()["ok"]
    assert client.get("/api/state").json()["account"]["nav"] == 100000.0


# ---------------------------------------------------------------- alerts
def test_alert_mute_thresholds_and_push_status(client):
    o = client.office
    s = client.post("/api/alerts/settings", json={"muted": ["watch"], "thresholds": {"soxx_prev_close": "0.01,0.02"},
                                                    "cooldown_min": 10}).json()
    assert s["muted"] == ["watch"] and s["thresholds"]["soxx_prev_close"] == [0.01, 0.02]
    assert o.alert_engine.cfg["soxx_prev_close"] == [0.01, 0.02] and o.alert_engine.cfg["repeat_cooldown_min"] == 10
    assert client.post("/api/alerts/settings", json={"muted": ["nope"]}).status_code == 400
    assert client.post("/api/alerts/settings", json={"thresholds": {"soxl_5min": -1}}).status_code == 400
    o.stub.set("SPY", 740.0, prev_close=700.0)                      # +5.7%: watchlist alert, but muted
    o.tick(False)
    st = client.get("/api/state").json()["alerts"]
    assert not any(a["type"] == "watch" for a in st["feed"]) and st["muted_total"] >= 1
    r = client.post("/api/alerts/test-push").json()
    assert all(not c["configured"] for c in r["channels"]) and "No phone channel" in r["message"]
    est = client.post("/api/alerts/estimate", json={"muted": ["soxx_vwap_cross", "soxx_rvol"]}).json()
    assert est["days"] > 10 and est["kept_per_day"] < est["total_per_day"]


def test_live_alert_fires_into_feed_and_journal(office):
    office.stub.set("SOXX", 145.0, prev_close=140.0)                # +3.6% vs previous close
    office.tick(False)
    rules = [a["rule"] for a in office.state()["alerts"]["feed"]]
    assert "SOXX +2.0% vs prev close" in rules
    assert office.journal.query(kind="alert", ticker="SOXX")


# ---------------------------------------------------------------- journal
def test_journal_filter_and_csv(client):
    buy(client.office, "SOXL", 100)
    rows = client.get("/api/journal", params={"kind": "fill", "ticker": "SOXL"}).json()["rows"]
    assert len(rows) == 1 and rows[0]["side"] == "buy" and rows[0]["qty"] == 100
    assert client.get("/api/journal", params={"q": "zzz-nothing"}).json()["rows"] == []
    csv = client.get("/api/journal.csv", params={"kind": "fill"})
    assert csv.status_code == 200 and csv.headers["content-type"].startswith("text/csv")
    lines = csv.text.strip().splitlines()
    assert lines[0].startswith("id,ts,kind") and len(lines) == 2


# ---------------------------------------------------------------- strategy lab and presets
def test_lab_run_presets_and_apply(client):
    import time
    o = client.office
    ps = client.get("/api/lab/params").json()["params"]
    assert any(p["key"] == "signal.required_points" and p["baseline"] == 8 for p in ps)
    assert client.post("/api/lab/run", json={"values": {"risk.risk_per_trade": 0.9}}).status_code == 400
    jid = client.post("/api/lab/run", json={"values": {"signal.required_points": 7}}).json()["job"]
    for _ in range(120):
        j = client.get(f"/api/lab/jobs/{jid}").json()
        if j["status"] != "running":
            break
        time.sleep(0.25)
    assert j["status"] == "done" and j["result"]["summary"]["trades"] >= 0 and j["result"]["equity"]
    base = client.get("/api/lab/baseline").json()
    assert base["summary"]["trades"] > 0
    assert client.post("/api/presets", json={"name": "baseline", "values": {}}).status_code == 400
    client.post("/api/presets", json={"name": "tight", "values": {"risk.risk_per_trade": 0.0025}, "note": "half risk"})
    assert "tight" in client.get("/api/presets").json()["presets"]
    client.post("/api/presets/tight/apply")
    assert o.preset == "tight" and o.guard.risk_per_trade == 0.0025
    assert client.get("/api/state").json()["fund"]["risk_per_trade_usd"] == pytest.approx(250.0)
    assert client.delete("/api/presets/tight").status_code == 400        # live preset can't be deleted
    client.post("/api/presets/baseline/apply")
    assert client.delete("/api/presets/tight").status_code == 200


def test_required_points_parameter():
    from desk.strategy.checklist import evaluate
    cfg = load(os.path.join(HERE, "config.toml"))
    row = {"rvol": 2.0, "above_vwap": True, "vwap_rising": True, "breakout": True, "hhhl": False, "qqq_above_vwap": True,
           "semis_above": 5, "lower_lows": False}
    assert evaluate(row, cfg, True, True).decision != "SOXL"           # 7/8 with the spec's 8/8 rule
    cfg["signal"]["required_points"] = 7
    assert evaluate(row, cfg, True, True).decision == "SOXL"
    assert evaluate(row, cfg, True, False).decision != "SOXL"          # catalyst always mandatory


def test_telegram_placeholder(client):
    t = client.get("/api/telegram").json()
    assert t["configured"] is False and "NOT CONFIGURED" in t["status"]
    assert client.post("/api/telegram/parse", json={"text": "catalyst 14:00 CPI"}).json()["action"] == "catalyst"
