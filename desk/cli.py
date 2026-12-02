"""Command line entry point.

    desk fetch                         download + cache 5m bars (and daily) for the universe
    desk backtest [--set k=v ...]      run backtest, write journal/metrics/alerts/dashboard to results/
    desk ablation                      robustness variants (costs, SOXL-only, no midday, ...)
    desk alerts                        replay the s.6 alert engine over cached data
    desk calc --ticker SOXL --entry 44.245 [--nav 100000]   s.7 trade calculator
    desk valuation                     s.10 valuation alerts from config fair values (latest close)
    desk live [--iterations N]         paper live monitor (quotes -> alerts, PaperBroker stops)
    desk screenshot                    PNG screenshots of the dashboard (headless Chrome)
    desk office [--port 8050] [--no-browser] [--offline]   the fund office web app (paper trading)
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess

import pandas as pd

from . import config as C
from .alerts import notifiers as N
from .alerts.engine import replay
from .backtest import run_backtest
from .data import bars as B
from .metrics import format_table, summarize
from .risk.sizing import plan_trade
from . import valuation as V


def universe(cfg):
    d = cfg["data"]
    return list(dict.fromkeys([d["signal"], d["leveraged"], d["market"], d["broad"]] + d["semis"]))


def load_all(cfg):
    d = cfg["data"]
    tk = universe(cfg)
    bars = B.load(tk, d["cache_dir"], "5m", d.get("start", ""), d.get("end", ""), d["bar_minutes"])
    daily = B.load(tk + [d["vix"]], d["cache_dir"], "1d")
    return bars, daily


def cmd_fetch(cfg):
    d = cfg["data"]
    tk = universe(cfg)
    m = B.fetch(tk, d["cache_dir"], "5m", "60d")
    B.fetch(tk + [d["vix"]], d["cache_dir"], "1d", "1y")
    for t, df in m.items():
        print(f"{t:5s} {len(df):5d} bars  {df.index[0]:%Y-%m-%d %H:%M} -> {df.index[-1]:%Y-%m-%d %H:%M} ET")


def run(cfg, out="results", quiet=False, dashboard=True):
    bars, daily = load_all(cfg)
    res = run_backtest(bars, cfg, daily.get(cfg["data"]["vix"]))
    sm = summarize(res, cfg["risk"]["starting_capital"])
    if not quiet:
        print(format_table(sm))
    if out:
        os.makedirs(out, exist_ok=True)
        res.trades.to_csv(os.path.join(out, "trade_journal.csv"), index=False)
        res.equity.rename("nav").to_csv(os.path.join(out, "equity.csv"))
        res.signals.to_csv(os.path.join(out, "signals.csv"))
        res.fund_events.to_csv(os.path.join(out, "fund_events.csv"), index=False)
        with open(os.path.join(out, "summary.json"), "w") as f:
            json.dump(sm, f, indent=2, default=str)
        log = os.path.join(out, "alerts.jsonl")
        if os.path.exists(log):
            os.remove(log)
        t0 = res.signals[res.signals["rvol"].notna()].index[0].date().isoformat()
        alerts = replay(bars, daily, cfg, N.build(["file"], log), start=t0)
        alerts.to_csv(os.path.join(out, "alerts.csv"), index=False)
        vals = V.scan({t: float(df["close"].iloc[-1]) for t, df in bars.items()}, cfg)
        if dashboard:
            p = os.path.join(out, "dashboard.html")
            from .dashboard import build
            build(res, sm, alerts, vals, p, daily=daily)
            print(f"\ndashboard: {os.path.abspath(p)}")
        print(f"journal:   {os.path.abspath(os.path.join(out, 'trade_journal.csv'))}  ({len(res.trades)} trades)")
        print(f"alerts:    {len(alerts)} replayed alerts -> {os.path.abspath(log)}")
    return res, sm


ABLATIONS = {
    "baseline (spec settings)": [],
    "zero costs & slippage": ["execution.cost_per_side=0", "execution.stop_slippage.SOXL=0",
                              "execution.stop_slippage.SOXX=0"],
    "double costs (0.2% round trip)": ["execution.cost_per_side=0.001"],
    "SOXL only (no SOXX fallback)": ["signal.rvol_moderate=99"],
    "no midday trades": ["schedule.midday_trading=false"],
    "midday allows SOXX fallback": ["schedule.midday_requires_strong=false"],
    "re-entry without new high": ["signal.reentry_requires_new_high=false"],
    "RVOL >= 2.0 for SOXL": ["signal.rvol_strong=2.0"],
    "HH/HL over 2 candles": ["signal.hhhl_bars=2"],
    "drawdown stop scaler": ["risk.stop_scaler=drawdown"],
}


def cmd_ablation(cfg, out):
    bars, daily = load_all(cfg)
    rows = []
    for name, ov in ABLATIONS.items():
        c = C.apply_overrides(cfg, ov)
        res = run_backtest(bars, c, daily.get(c["data"]["vix"]))
        s = summarize(res, c["risk"]["starting_capital"])
        rows.append({"variant": name, "trades": s["trades"], "net_return": f"{s['net_return']:+.2%}",
                     "max_dd": f"{s['max_drawdown']:.2%}", "win_rate": f"{s.get('win_rate', 0):.1%}",
                     "profit_factor": s.get("profit_factor"), "avg_win_pct": f"{s.get('avg_win_pct', 0):+.2%}",
                     "avg_loss_pct": f"{s.get('avg_loss_pct', 0):+.2%}"})
    df = pd.DataFrame(rows)
    print(df.to_string(index=False))
    os.makedirs(out, exist_ok=True)
    df.to_csv(os.path.join(out, "ablation.csv"), index=False)


def cmd_alerts(cfg, out):
    bars, daily = load_all(cfg)
    os.makedirs(out, exist_ok=True)
    log = os.path.join(out, "alerts.jsonl")
    if os.path.exists(log):
        os.remove(log)
    a = replay(bars, daily, cfg, N.build(["file"], log))
    print(a["rule"].value_counts().to_string())
    print(a.tail(15).to_string(index=False))


def cmd_calc(cfg, ticker, entry, nav):
    r = cfg["stops"][ticker]
    p = plan_trade(ticker, nav, entry, r["stop"], r["target"], cfg["risk"]["risk_per_trade"],
                   cfg["risk"]["cost_allowance"], cfg["allocation"][ticker], None, cfg["execution"]["tick"])
    print(f"{ticker} entry ${entry:,.4f}  NAV ${nav:,.2f}  risk {cfg['risk']['risk_per_trade']:.2%}")
    print(f"  formula value      ${p.raw_value:,.2f}  (cap: {p.cap})")
    print(f"  initial stop       ${p.stop:,.2f}  (-{r['stop']:.0%})")
    print(f"  profit target      ${p.target:,.2f}  (+{r['target']:.0%})")
    print(f"  maximum shares     {p.shares}")
    print(f"  position value     ${p.value:,.2f}")
    print(f"  planned loss incl. costs  -${p.planned_loss:,.2f}")
    print(f"  target profit after costs +${p.target_profit:,.2f}")


def cmd_valuation(cfg):
    bars, daily = load_all(cfg)
    prices = {t: float(df["close"].iloc[-1]) for t, df in bars.items()}
    al = V.scan(prices, cfg)
    if not al:
        print("No valuation alerts. Enter bear/base/bull fair values in config.toml [valuation.fair_values].")
    for a in al:
        print(f"{a.ticker:6s} {a.rule:28s} {a.message}")


def cmd_live(cfg, iterations):
    from .live.broker import PaperBroker
    from .live.monitor import PriceMonitor
    from .risk.stops import StopRules
    broker = PaperBroker(cash=cfg["risk"]["starting_capital"], cost_per_side=cfg["execution"]["cost_per_side"],
                         stop_rules={t: StopRules.from_config(cfg["stops"][t]) for t in ("SOXL", "SOXX")})
    mon = PriceMonitor(cfg, N.build(cfg["alerts"]["notifiers"], cfg["alerts"]["alert_log"]), broker)
    for i in range(iterations):
        snap = mon.poll_once()
        print(f"--- poll {i + 1}/{iterations}")
        for t, s in snap.items():
            pc = s["prev_close"]
            chg = f"{s['price'] / pc - 1:+.2%}" if pc else "n/a"
            print(f"  {t:5s} {s['price']:>10.2f}  {chg:>7s} vs prev close  [{s['session']}] {s['time']:%Y-%m-%d %H:%M} ET")
        if i + 1 < iterations:
            import time
            time.sleep(cfg["live"]["poll_seconds"])
    print("account:", broker.account())


SHOTS = [  # (file, window size, URL hash): replay states to capture (day and bar index)
    ("dashboard_v2_desk.png", "1600,1960", ""),                       # default: latest session, SOXX position open
    ("dashboard_v2_soxl_hold.png", "1600,1960", "#d=2026-10-27&i=40"),   # SOXL position open, trailing stop
    ("dashboard_v2_fund_stop.png", "1600,1960", "#d=2026-10-13&i=50"),   # two losses -> stopped for the day
    ("dashboard_v2_cash.png", "1600,1960", "#d=2026-11-18&i=30"),        # flat, checklist failing
    ("dashboard_v2_full.png", "1600,5600", ""),                          # desk + analytics
]


def cmd_screenshot(out):
    html = os.path.abspath(os.path.join(out, "dashboard.html"))
    chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
    if not chrome:
        raise SystemExit("no headless Chrome/Chromium found")
    for name, size, frag in SHOTS:
        p = os.path.abspath(os.path.join(out, name))
        subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
                        f"--window-size={size}", "--virtual-time-budget=8000", f"--screenshot={p}",
                        f"file://{html}{frag}"], check=True, capture_output=True)
        print(p)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="desk")
    ap.add_argument("cmd", choices=["fetch", "backtest", "ablation", "alerts", "calc", "valuation", "live", "screenshot", "office"])
    ap.add_argument("--config", default="config.toml")
    ap.add_argument("--set", action="append", default=[], help="override, e.g. --set risk.stop_scaler=drawdown")
    ap.add_argument("--out", default="results")
    ap.add_argument("--ticker", default="SOXL")
    ap.add_argument("--entry", type=float, default=44.245)
    ap.add_argument("--nav", type=float, default=100000.0)
    ap.add_argument("--iterations", type=int, default=1)
    ap.add_argument("--host", default=None)
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--offline", action="store_true", help="office without internet: stored closes, no live quotes")
    ap.add_argument("--data-dir", default=None, help="office state folder (default office_data/)")
    a = ap.parse_args(argv)
    cfg = C.load(a.config, a.set)
    if a.cmd == "fetch":
        cmd_fetch(cfg)
    elif a.cmd == "backtest":
        run(cfg, a.out)
    elif a.cmd == "ablation":
        cmd_ablation(cfg, a.out)
    elif a.cmd == "alerts":
        cmd_alerts(cfg, a.out)
    elif a.cmd == "calc":
        cmd_calc(cfg, a.ticker, a.entry, a.nav)
    elif a.cmd == "valuation":
        cmd_valuation(cfg)
    elif a.cmd == "live":
        cmd_live(cfg, a.iterations)
    elif a.cmd == "screenshot":
        cmd_screenshot(a.out)
    elif a.cmd == "office":
        from .office.server import run as run_office
        run_office(cfg, a.host, a.port, not a.no_browser, a.data_dir, a.out, a.offline)


if __name__ == "__main__":
    main()
