import pandas as pd

from desk.alerts.engine import AlertEngine, Tick
from desk.config import load
from desk.live.broker import Order, PaperBroker
from desk.live.telegram_feed import parse
from desk.risk.stops import StopRules
from desk.strategy.catalysts import CatalystCalendar
from desk.strategy.checklist import evaluate
from desk import valuation as V

CFG = load("config.toml")
ROW = dict(above_vwap=True, vwap_rising=True, breakout=True, hhhl=True, rvol=1.8, qqq_above_vwap=True,
           semis_above=5, lower_lows=False)


def test_8_of_8_gives_soxl():
    r = evaluate(ROW, CFG, True, True)
    assert r.score == 8 and r.decision == "SOXL"


def test_moderate_rvol_falls_back_to_soxx():
    r = evaluate(dict(ROW, rvol=1.2), CFG, True, True)
    assert r.decision == "SOXX"
    assert evaluate(dict(ROW, semis_above=3), CFG, True, True).decision == "SOXX"
    assert evaluate(dict(ROW, rvol=0.8), CFG, True, True).decision == "CASH"


def test_below_vwap_lower_lows_is_cash_and_midday_needs_strong():
    assert evaluate(dict(ROW, above_vwap=False, lower_lows=True), CFG, True, True).decision == "CASH"
    assert evaluate(dict(ROW, rvol=1.2), CFG, True, True, window="midday").decision == "CASH"
    assert evaluate(ROW, CFG, True, True, window="midday").decision == "SOXL"
    assert evaluate(ROW, CFG, False, True).decision == "CASH"
    assert evaluate(ROW, CFG, True, True, uncertain=True).decision == "SOXX"


def test_catalyst_window():
    cal = CatalystCalendar.from_config(CFG["catalysts"])
    at = lambda hm: pd.Timestamp(f"2026-12-09 {hm}", tz="America/New_York")
    assert cal.active(at("13:25")) is None
    assert cal.active(at("13:35")) and cal.active(at("14:10"))
    assert cal.active(at("14:15")) is None


def test_alert_prev_close_fires_once_per_level():
    eng = AlertEngine(dict(CFG["alerts"], semis=CFG["data"]["semis"]))
    t = pd.Timestamp("2026-12-01 10:00", tz="America/New_York")
    for k in range(3):
        eng.on_tick(Tick("SOXX", t + pd.Timedelta(minutes=5 * k), 100.6, prev_close=100.0))
    rules = [a["rule"] for a in eng.log]
    assert rules.count("SOXX +0.5% vs prev close") == 1
    eng.on_tick(Tick("SOXL", t, 101.6, price_5m_ago=100.0))
    assert eng.log[-1]["rule"] == "SOXL 5-min move"


def test_valuation_levels_spec_example():
    v = CFG["valuation"]
    assert V.levels(200, v) == {"attractive": 170.0, "high_priority": 150.0, "approaching": 190.0}
    rules = lambda p: [a.rule for a in V.check("X", p, {"base": 200}, v)]
    assert rules(165) == ["Attractive entry candidate"]
    assert rules(149) == ["High-priority research"]
    assert rules(191) == ["Approaching fair value"]
    assert rules(180) == []


def test_paper_broker_enforces_stop(tmp_path):
    b = PaperBroker(ledger_path=str(tmp_path / "l.csv"),
                    stop_rules={"SOXL": StopRules.from_config(CFG["stops"]["SOXL"])})
    t = pd.Timestamp("2026-12-01 10:05", tz="America/New_York")
    assert b.submit(Order("SOXL", "buy", 100, "limit", 44.30), 44.245, t)
    assert b.on_quote("SOXL", 43.80, t) == []
    out = b.on_quote("SOXL", 43.35, t)
    assert out and out[0]["side"] == "sell" and "SOXL" not in b.positions()
    assert b.submit(Order("SOXL", "buy", 10, "limit", 40.0), 44.0, t) is None   # no chase


def test_telegram_parse():
    assert parse("PAUSE all trading").action == "pause"
    i = parse("catalyst 14:00 FOMC")
    assert i.action == "catalyst" and i.arg == "14:00 FOMC"
    assert parse("hello").action == "note"
