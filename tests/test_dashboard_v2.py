"""Replay-desk payload + HTML: real data only, consistent with the backtest, and the page's own JS self-test passes."""
import json
import os
import re
import shutil
import subprocess

import pandas as pd
import pytest

from desk.config import load

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HAVE_DATA = os.path.exists(os.path.join(HERE, "data_cache", "5m", "SOXX.csv"))
pytestmark = pytest.mark.skipif(not HAVE_DATA, reason="run `desk fetch`")


@pytest.fixture(scope="module")
def run():
    from desk.backtest import run_backtest
    from desk.cli import load_all
    cfg = load(os.path.join(HERE, "config.toml"))
    cfg["data"]["cache_dir"] = os.path.join(HERE, "data_cache")
    bars, daily = load_all(cfg)
    res = run_backtest(bars, cfg, daily.get("^VIX"))
    return cfg, res, daily


def test_payload_is_columnar_consistent_and_matches_backtest(run):
    from desk.replay_data import build_payload
    cfg, res, daily = run
    p = build_payload(res, daily, pd.DataFrame(columns=["time", "ticker", "rule", "message", "price"]), cfg)
    assert len(p["days"]) >= 20
    sig = res.signals
    for D in p["days"]:
        n = D["n"]
        for k, v in D.items():
            if isinstance(v, list) and k not in ("events", "alerts"):
                assert len(v) == n, k
        g = sig[sig.index.date == pd.Timestamp(D["date"]).date()]
        # the checklist recomputed for every bar equals the backtest's own score on the bars it evaluated
        for s_bt, s_pl in zip(g["score"], D["score"]):
            if pd.notna(s_bt):
                assert int(s_bt) == s_pl
        # position columns exist exactly while the backtest held a position, and the stop never moves down
        held = g["pos_ticker"].notna().tolist()
        assert [x is not None for x in D["pt"]] == held
        stops = [x for x in D["pst"] if x is not None]
        # stop only ratchets within one position
        for a, b, ha, hb, ea, eb in zip(D["pst"], D["pst"][1:], held, held[1:], D["pe"], D["pe"][1:]):
            if ha and hb and ea == eb:
                assert b >= a - 1e-9
        assert all(isinstance(e["i"], int) and 0 <= e["i"] < n for e in D["events"])
    json.dumps(p, allow_nan=False)    # no NaN / Infinity leaks into the page


def test_every_trade_is_an_entry_and_exit_event(run):
    from desk.replay_data import build_payload
    cfg, res, daily = run
    p = build_payload(res, daily, pd.DataFrame(columns=["time", "ticker", "rule", "message", "price"]), cfg)
    n_entry = sum(1 for D in p["days"] for e in D["events"] if e["k"] == "ENTRY")
    n_exit = sum(1 for D in p["days"] for e in D["events"] if e["k"] == "EXIT")
    assert n_entry == n_exit == len(res.trades)


def test_bootstrap_and_corr_are_deterministic(run):
    from desk.replay_data import bootstrap_mean, correlation_matrix
    cfg, res, _ = run
    assert bootstrap_mean(res.trades) == bootstrap_mean(res.trades)
    m = correlation_matrix(res.bars, ["SOXX", "SOXL", "QQQ"])["m"]
    assert all(abs(m[i][i] - 1) < 1e-9 for i in range(3))


@pytest.mark.skipif(not (shutil.which("google-chrome") or shutil.which("chromium")), reason="no headless Chrome")
def test_html_builds_offline_and_js_selftest_passes(run, tmp_path):
    from desk.dashboard import build
    from desk.metrics import summarize
    cfg, res, daily = run
    sm = summarize(res, cfg["risk"]["starting_capital"])
    out = str(tmp_path / "dash.html")
    build(res, sm, pd.DataFrame(columns=["time", "ticker", "rule", "message", "price"]), [], out, daily=daily)
    html = open(out, encoding="utf-8").read()
    assert 'id="deskdata"' in html
    assert not re.search(r'(src|href)="https?://', re.sub(r'<script.*?</script>', '', html, flags=re.S)), "page must be self-contained / offline"
    chrome = shutil.which("google-chrome") or shutil.which("chromium")
    dom = subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--virtual-time-budget=30000",
                          "--dump-dom", f"file://{out}#selftest=1"], capture_output=True, text=True, timeout=120).stdout
    assert "SELFTEST OK" in dom, re.findall(r"<title>[^<]*</title>", dom)
