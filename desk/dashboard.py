"""Self-contained dark 'trading desk' HTML dashboard (opens offline).

V2 = the retrovalix-style HUD (replay desk, hand-drawn canvas panels, data from `replay_data`) on top, and the
V1 Plotly analytics (equity, drawdown, metrics, intraday chart, journal, alerts, ...) below, restyled.
"""
from __future__ import annotations

import html
import json
import os

import pandas as pd
import plotly.graph_objects as go
from plotly.offline import get_plotlyjs

from .replay_data import bootstrap_mean, build_payload, correlation_matrix
from .strategy.checklist import ITEMS

BG, PANEL, GRID, TXT, DIM = "#060a12", "#0a111c", "#1a2438", "#d3e2f1", "#6b7f95"   # palette sampled from the retrovalix video
GREEN, RED, CYAN, AMBER, VIOLET = "#3de8a8", "#ff3050", "#35d6ff", "#f0b020", "#a58bf5"


def _layout(fig, h=300, **kw):
    margin = kw.pop("margin", dict(l=48, r=14, t=10, b=30))
    fig.update_layout(template="plotly_dark", paper_bgcolor=PANEL, plot_bgcolor=PANEL, height=h,
                      margin=margin, font=dict(family="JetBrains Mono, Menlo, Consolas, monospace",
                                                                    size=11, color=TXT),
                      legend=dict(orientation="h", y=1.08, x=0, bgcolor="rgba(0,0,0,0)", font=dict(size=10)),
                      hovermode="x unified", **kw)
    fig.update_xaxes(gridcolor=GRID, zeroline=False, showline=True, linecolor=GRID)
    fig.update_yaxes(gridcolor=GRID, zeroline=False, showline=True, linecolor=GRID)
    return fig


def _div(fig):
    return fig.to_html(full_html=False, include_plotlyjs=False, config={"displaylogo": False, "responsive": True, "displayModeBar": False})


def equity_fig(res, start_cap, soxx):
    eq = res.equity
    t0 = res.signals[res.signals["rvol"].notna()].index[0]
    eq = eq[eq.index >= t0]
    bh = soxx[soxx.index >= t0]["close"]
    bh = start_cap * bh / soxx[soxx.index >= t0]["open"].iloc[0]
    from plotly.subplots import make_subplots
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(go.Scatter(x=bh.index, y=bh, name="Buy & hold SOXX (right axis)", line=dict(color=DIM, width=1, dash="dot")),
                  secondary_y=True)
    fig.add_trace(go.Scatter(x=eq.index, y=eq, name="Strategy NAV", line=dict(color=GREEN, width=2),
                             fill="tozeroy", fillcolor="rgba(25,230,140,0.06)"))
    fig.add_hline(y=start_cap, line=dict(color=GRID, width=1), secondary_y=False)
    fig.add_hline(y=start_cap * 1.10, line=dict(color=AMBER, width=1, dash="dash"),
                  annotation_text="10% objective", annotation_font_color=AMBER, secondary_y=False)
    fig.update_yaxes(range=[min(eq.min(), start_cap * 0.95) * 0.995, max(eq.max(), start_cap * 1.11)], tickprefix="$",
                     secondary_y=False)
    fig.update_yaxes(tickprefix="$", showgrid=False, secondary_y=True, color=DIM)
    fig.update_xaxes(rangebreaks=[dict(bounds=["sat", "mon"]), dict(bounds=[16, 9.5], pattern="hour")])
    return _layout(fig, 300)


def drawdown_fig(res):
    eq = res.equity
    t0 = res.signals[res.signals["rvol"].notna()].index[0]
    eq = eq[eq.index >= t0]
    dd = eq / eq.cummax() - 1
    fig = go.Figure(go.Scatter(x=dd.index, y=dd * 100, line=dict(color=RED, width=1.5), fill="tozeroy",
                               fillcolor="rgba(255,77,106,0.15)", name="Drawdown %"))
    for lv, c, n in [(-3, AMBER, "3% review"), (-5, RED, "5% suspend")]:
        fig.add_hline(y=lv, line=dict(color=c, width=1, dash="dash"), annotation_text=n, annotation_font_color=c)
    fig.update_yaxes(ticksuffix="%", range=[min(-5.5, dd.min() * 100 - 0.5), 0.3])
    fig.update_xaxes(rangebreaks=[dict(bounds=["sat", "mon"]), dict(bounds=[16, 9.5], pattern="hour")])
    return _layout(fig, 200, showlegend=False)


def intraday_fig(res, days):
    sig, tr = res.signals, res.trades
    soxx = res.bars["SOXX"]
    fig = go.Figure()
    per_day = []
    for d in days:
        b = soxx[soxx.index.date == d]
        s = sig[sig.index.date == d]
        n0 = len(fig.data)
        fig.add_trace(go.Candlestick(x=b.index, open=b.open, high=b.high, low=b.low, close=b.close, name="SOXX 5m",
                                     increasing_line_color=GREEN, decreasing_line_color=RED,
                                     increasing_fillcolor=GREEN, decreasing_fillcolor=RED, visible=False))
        fig.add_trace(go.Scatter(x=s.index, y=s.vwap, name="VWAP", line=dict(color=CYAN, width=1.6), visible=False))
        fig.add_trace(go.Scatter(x=s.index, y=s.or_high, name="30-min range high", line=dict(color=AMBER, width=1, dash="dash"), visible=False))
        fig.add_trace(go.Scatter(x=s.index, y=s.or_low, name="30-min range low", line=dict(color=VIOLET, width=1, dash="dash"), visible=False))
        s8 = s[s.score == 8]
        fig.add_trace(go.Scatter(x=s8.index, y=s8.close, mode="markers", name="8/8 checklist", visible=False,
                                 marker=dict(symbol="star", size=9, color=AMBER, line=dict(width=0))))
        t = tr[tr.date == d.isoformat()] if len(tr) else tr
        ex, ey, et, xx, xy, xt = [], [], [], [], [], []
        for _, r in t.iterrows():
            ts = pd.Timestamp(r.entry_time).tz_localize("America/New_York")
            te = pd.Timestamp(r.exit_time).tz_localize("America/New_York")
            if ts in b.index:
                ex.append(ts); ey.append(b.loc[ts, "low"] * 0.998)
                et.append(f"BUY {r.shares} {r.ticker} @ {r.entry_price:.2f}<br>stop {r.planned_stop} / target {r.planned_target}<br>RVOL {r.relative_volume}x")
            if te in b.index:
                xx.append(te); xy.append(b.loc[te, "high"] * 1.002)
                xt.append(f"SELL {r.ticker} @ {r.actual_exit:.2f}<br>{r.exit_reason}<br>net ${r.net_profit:,.2f}")
        fig.add_trace(go.Scatter(x=ex, y=ey, mode="markers", name="Entry", text=et, hoverinfo="text", visible=False,
                                 marker=dict(symbol="triangle-up", size=14, color=GREEN, line=dict(color="#fff", width=1))))
        fig.add_trace(go.Scatter(x=xx, y=xy, mode="markers", name="Exit", text=xt, hoverinfo="text", visible=False,
                                 marker=dict(symbol="triangle-down", size=14, color=RED, line=dict(color="#fff", width=1))))
        per_day.append(range(n0, len(fig.data)))
    total = len(fig.data)
    buttons = []
    for i, d in enumerate(days):
        vis = [False] * total
        for k in per_day[i]:
            vis[k] = True
        buttons.append(dict(label=d.strftime("%a %b %d"), method="update", args=[{"visible": vis}]))
    for k in per_day[0]:
        fig.data[k].visible = True
    fig.update_layout(updatemenus=[dict(buttons=buttons, direction="down", x=1.0, xanchor="right", y=1.16,
                                        bgcolor=PANEL, bordercolor=GRID, font=dict(color=TXT, size=11))],
                      xaxis_rangeslider_visible=False)
    return _layout(fig, 420)


def score_fig(sm):
    dist = sm["score_distribution"]
    xs = list(range(0, 9))
    ys = [dist.get(x, 0) for x in xs]
    fig = go.Figure(go.Bar(x=xs, y=ys, marker_color=[GREEN if x == 8 else (CYAN if x >= 6 else "#2a4356") for x in xs],
                           text=ys, textposition="outside"))
    fig.update_xaxes(title="checklist score (bars, flat & in window)", dtick=1)
    return _layout(fig, 220, showlegend=False)


def passrate_fig(sm):
    pr = sm["check_pass_rate"]
    labels = {k: t for k, t in ITEMS}
    ks = list(pr)
    fig = go.Figure(go.Bar(y=[labels[k][:38] for k in ks], x=[pr[k] * 100 for k in ks], orientation="h",
                           marker_color=[GREEN if pr[k] > 0.5 else AMBER if pr[k] > 0.25 else RED for k in ks],
                           text=[f"{pr[k]:.0%}" for k in ks], textposition="outside"))
    fig.update_xaxes(range=[0, 115], ticksuffix="%")
    fig.update_yaxes(autorange="reversed")
    return _layout(fig, 260, showlegend=False, margin=dict(l=250, r=14, t=10, b=30))


def _table(df: pd.DataFrame, cls="tbl", max_rows=200, colorize=None):
    df = df.head(max_rows)
    head = "".join(f"<th>{html.escape(str(c))}</th>" for c in df.columns)
    rows = []
    for _, r in df.iterrows():
        tds = []
        for c in df.columns:
            v = r[c]
            st = ""
            if colorize and c in colorize and isinstance(v, (int, float)) and not pd.isna(v):
                st = f' style="color:{GREEN if v > 0 else RED if v < 0 else TXT}"'
            if isinstance(v, float):
                v = f"{v:,.2f}"
            tds.append(f"<td{st}>{html.escape(str(v))}</td>")
        rows.append("<tr>" + "".join(tds) + "</tr>")
    return f'<table class="{cls}"><thead><tr>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table>'


def checklist_panel(res):
    sig = res.signals
    ev = sig[sig["score"].notna()]
    last = ev.iloc[-1]
    best = ev[ev["window"].isin(["primary", "midday", "secondary"])]
    best = best[best["score"] == best["score"].max()].iloc[-1] if len(best) else last

    def block(r, title):
        items = []
        for k, txt in ITEMS:
            ok = bool(r.get(f"chk_{k}", False))
            items.append(f'<div class="chk {"ok" if ok else "no"}"><span>{"&#10003;" if ok else "&#10007;"}</span>{html.escape(txt)}</div>')
        sc = int(r["score"])
        dec = r["decision"]
        col = GREEN if dec == "SOXL" else CYAN if dec == "SOXX" else DIM
        return (f'<div class="chkhead"><b>{title}</b> <span class="mut">{r.name:%Y-%m-%d %H:%M} ET</span></div>'
                f'<div class="score">{sc}/8 <span style="color:{col}">&#9658; {dec}</span></div>'
                f'<div class="mut">{html.escape(str(r["reason"]))} &middot; RVOL {0 if pd.isna(r["rvol"]) else r["rvol"]:.2f}x &middot; semis {int(r["semis_above"])}/6</div>'
                + "".join(items))
    return block(last, "LAST BAR IN DATA"), block(best, "LAST STRONGEST SETUP")


def _asset(name: str) -> str:
    with open(os.path.join(os.path.dirname(__file__), "assets", name), encoding="utf-8") as f:
        return f.read()


def _payload(res, sm, alerts, daily, cap):
    cfg = res.config
    rk = cfg["risk"]
    tr = res.trades
    pay = build_payload(res, daily or {}, alerts, cfg)
    pay["cfg"] = {"start": cap, "daily_loss": rk["daily_loss_limit"], "dd_review": rk["dd_review"],
                  "dd_suspend": rk["dd_suspend"], "max_trades": rk["max_trades_per_day"],
                  "max_losses": rk["max_losses_per_day"], "risk_per_trade": rk["risk_per_trade"],
                  "monthly_target": rk["monthly_target"]}
    pay["trades"] = [{"d": r.date, "tk": r.ticker, "net": float(r.net_profit),
                      "ret": float(r.net_profit / r.position_value * 100), "mins": int(r.minutes_held),
                      "why": str(r.exit_reason)} for r in tr.itertuples()] if len(tr) else []
    labels = dict(ITEMS)
    pay["pass"] = [{"n": labels[k][:22].replace("Relative volume is at least 1.5x normal", "RVOL >= 1.5x"), "v": float(v)}
                   for k, v in sm["check_pass_rate"].items()]
    short = {"time": "After 10:00 / before cutoff", "vwap": "Above rising VWAP", "breakout": "Above 30-min range",
             "hhhl": "Higher highs / lows", "rvol": "RVOL >= 1.5x", "qqq": "QQQ above VWAP",
             "semis": ">= 4 of 6 semis > VWAP", "catalyst": "No catalyst"}
    pay["pass"] = [{"n": short.get(k, k), "v": float(v)} for k, v in sm["check_pass_rate"].items()]
    pay["corr"] = correlation_matrix(res.bars, ["SOXX", "SOXL", "QQQ", "SPY", "NVDA", "AVGO"])
    pay["boot"] = bootstrap_mean(tr) if len(tr) else {"n": 0}
    pay["fund"] = {"compliance": f"{sm.get('rule_compliance_pass', 0)}/{sm['trades']}"}
    return pay


def build(res, sm: dict, alerts: pd.DataFrame, valuation: list, out_path: str, sample_days: int = 8, daily: dict | None = None):
    cfg = res.config
    cap = cfg["risk"]["starting_capital"]
    tr = res.trades
    tdays = sorted({pd.Timestamp(x).date() for x in tr["date"]}) if len(tr) else []
    days = list(reversed(tdays[-sample_days:])) or [res.signals.index[-1].date()]
    last_day = res.signals.index[-1].date()
    if last_day not in days:
        days = days + [last_day]
    chk_last, chk_best = checklist_panel(res)
    pay = _payload(res, sm, alerts, daily, cap)

    def kpi(label, val, color=TXT):
        return f'<div class="kpi"><div class="kl">{label}</div><div class="kv2" style="color:{color}">{val}</div></div>'

    nr = sm["net_return"]
    kpis = "".join([
        kpi("NAV", f"${sm['end_nav']:,.0f}", GREEN if nr >= 0 else RED),
        kpi("NET RETURN", f"{nr:+.2%}", GREEN if nr >= 0 else RED),
        kpi("MAX DD", f"{sm['max_drawdown']:.2%}", RED),
        kpi("TRADES", sm["trades"]),
        kpi("WIN RATE", f"{sm.get('win_rate', 0):.1%}"),
        kpi("PROFIT FACTOR", sm.get("profit_factor") or "-"),
        kpi("B&H SOXX", f"{sm['buy_hold_SOXX']:+.2%}", GREEN if sm['buy_hold_SOXX'] >= 0 else RED),
        kpi("B&H SOXL", f"{sm['buy_hold_SOXL']:+.2%}", GREEN if sm['buy_hold_SOXL'] >= 0 else RED),
        kpi("8/8 DAYS", f"{sm['days_with_8of8']}/{sm['sessions']}", AMBER),
    ])
    metrics = [
        ("Period (ET)", sm["period"]), ("Tradable sessions", sm["sessions"]),
        ("Start NAV", f"${cap:,.0f}"), ("End NAV", f"${sm['end_nav']:,.2f}"),
        ("Net return", f"{nr:+.2%}"), ("Max drawdown", f"{sm['max_drawdown']:.2%}"),
        ("Trades / month", sm["trades_per_month"]), ("Win rate", f"{sm.get('win_rate', 0):.1%}"),
        ("Avg win", f"${sm.get('avg_win', 0):,.2f} ({sm.get('avg_win_pct', 0):+.2%})"),
        ("Avg loss", f"${sm.get('avg_loss', 0):,.2f} ({sm.get('avg_loss_pct', 0):+.2%})"),
        ("Profit factor", sm.get("profit_factor")), ("Costs paid", f"${sm.get('total_costs', 0):,.2f}"),
        ("Stop exits", sm.get("stop_exits", 0)),
        ("Avg stop slippage", f"{(sm.get('avg_stop_slippage_pct') or 0):.3%}"),
        ("Rule compliance", f"{sm.get('rule_compliance_pass', 0)}/{sm['trades']} pass"),
        ("Orders canceled (no chase)", sm["orders_canceled"]),
    ]
    for tk, v in sm.get("by_ticker", {}).items():
        metrics.append((f"{tk} trades / net", f"{v['trades']} / ${v['net']:,.2f}"))
    mt = "".join(f"<tr><td>{k}</td><td>{html.escape(str(v))}</td></tr>" for k, v in metrics)
    exits = "".join(f"<tr><td>{html.escape(k)}</td><td>{v}</td></tr>" for k, v in sm.get("exit_reasons", {}).items())
    fe = res.fund_events
    fund_tbl = _table(fe.assign(time=fe["time"].astype(str).str[:16]), max_rows=60) if len(fe) else "<div class='mut'>none</div>"
    al = alerts.copy() if len(alerts) else pd.DataFrame(columns=["time", "ticker", "rule", "message"])
    alert_counts = al["rule"].value_counts() if len(al) else pd.Series(dtype=int)
    ac = "".join(f"<tr><td>{html.escape(k)}</td><td>{v}</td></tr>" for k, v in alert_counts.items())
    alert_tbl = _table(al.sort_values("time", ascending=False)[["time", "ticker", "rule", "message"]], max_rows=80)
    jcols = ["entry_time", "ticker", "relative_volume", "entry_price", "planned_stop", "planned_target", "shares",
             "actual_exit", "exit_reason", "net_profit", "rule_compliance"]
    jt = _table(tr[jcols].iloc[::-1] if len(tr) else pd.DataFrame(columns=jcols), colorize={"net_profit"})
    vt = _table(pd.DataFrame([vars(v) for v in valuation])) if valuation else \
        "<div class='mut'>No valuations entered. Add bear/base/bull fair values per ticker in config.toml [valuation.fair_values]. (EXAMPLE row only.)</div>"

    figs = {
        "eq": _div(equity_fig(res, cap, res.bars["SOXX"])), "dd": _div(drawdown_fig(res)),
        "intra": _div(intraday_fig(res, days)), "score": _div(score_fig(sm)), "pass": _div(passrate_fig(sm)),
    }
    gen = pd.Timestamp.now(tz="America/New_York").strftime("%Y-%m-%d %H:%M ET")
    net = float(tr["net_profit"].sum()) if len(tr) else 0.0
    avg_trade = float(tr["net_profit"].mean()) if len(tr) else 0.0
    avg_hold = float(tr["minutes_held"].mean()) if len(tr) else 0.0
    ncol = "glow-g" if net >= 0 else "glow-r"
    data_json = json.dumps(pay, separators=(",", ":")).replace("</", "<\\/")
    bottom = (f"PNL <b class=\"{'g' if net >= 0 else 'r'}\">{net:+,.0f}</b> &nbsp;&middot;&nbsp; WIN RATE <b>{sm.get('win_rate', 0):.1%}</b>"
              f" &nbsp;&middot;&nbsp; PROFIT FACTOR <b>{sm.get('profit_factor') or '-'}</b> &nbsp;&middot;&nbsp; TRADES <b>{sm['trades']}</b>"
              f" &nbsp;&middot;&nbsp; B&amp;H SOXX <b>{sm['buy_hold_SOXX']:+.1%}</b> &nbsp;&middot;&nbsp; SOXX / SOXL / QQQ / SPY / NVDA / AMD / AVGO / MU / TSM / INTC"
              " &nbsp;&middot;&nbsp; 5-MIN BARS &nbsp;&middot;&nbsp; SOXX TELLS US WHEN TO TRADE &middot; SOXL AMPLIFIES &middot; VOLUME CONFIRMS &middot; SIZING CONTROLS LOSS &middot; CASH IS DEFAULT"
              " &nbsp;&middot;&nbsp; BACKTEST / PAPER ONLY &nbsp;&middot;&nbsp; ")
    page = f"""<!doctype html><html><head><meta charset="utf-8"><title>Trading Desk V2</title>
<meta name="viewport" content="width=1600">
<script>{get_plotlyjs()}</script>
<style>{_asset('desk_v2.css')}</style></head><body>
<div class="top"><span class="logo">TD</span>
 <div class="brand"><small>SOXX SIGNAL &rarr; SOXL MOMENTUM &middot; DECEMBER MANDATE</small><b>TRADING DESK <i>//</i> MOMENTUM BOT</b></div>
 <div class="hk"><div><small>SOXX <span class="rtag" style="font-size:8px"></span></small><b id="hk_soxx"></b></div><div><small>SOXL</small><b id="hk_soxl"></b></div>
 <div><small>CHECKLIST</small><b id="hk_score"></b></div><div><small>RVOL</small><b id="hk_rvol"></b></div><div><small>NAV</small><b id="hk_nav"></b></div>
 <div class="clock" id="clk"></div></div></div>
<div class="ctl"><span class="rtag" id="rstat">PAUSED</span><span class="mut">REPLAY DAY</span><select id="daysel"></select>
 <button id="b_start" title="first bar">&#9198;</button><button id="b_prev" title="back one bar (left arrow)">&#9664;</button>
 <button id="playbtn" class="play">&#9654; PLAY</button><button id="b_next" title="forward one bar (right arrow)">&#9654;</button><button id="b_end" title="last bar">&#9197;</button>
 <select id="speed"><option value="1">1x (0.7 s / bar)</option><option value="3">3x</option><option value="8">8x</option><option value="20">20x</option></select>
 <input id="scrub" type="range" min="0" max="77" value="0"><span class="mut">space = play / pause &middot; arrows = step &middot; every number below is the backtest's own output for that bar</span></div>
<div class="mq"><span class="chip">LIVE FEED</span><div class="tr" id="mq1"></div></div>
<div class="desk">
 <div class="col" style="grid-column:span 3">
  <div class="p"><div class="ph"><span class="t">Fund &middot; backtest P&amp;L</span><span class="tag k">PAPER ONLY</span></div><div class="pb">
   <div class="sub">SOXX signal &rarr; SOXL &middot; {sm['sessions']} sessions &middot; {html.escape(str(sm['period']))}</div>
   <div class="sub" style="margin-top:8px">NET P&amp;L SINCE START</div><div class="big {ncol}">{net:+,.0f}<span style="font-size:18px">&nbsp;USD</span></div>
   <div class="sub" style="margin-top:4px"><span class="{'g' if nr >= 0 else 'r'}">&#9650; {nr:+.2%}</span> &nbsp; AVG TRADE {avg_trade:+,.0f}</div>
   <div class="stats"><div><small>TRADES</small><b>{sm['trades']}</b></div><div><small>WIN RATE</small><b>{sm.get('win_rate', 0):.1%}</b></div><div><small>PROFIT FACTOR</small><b>{sm.get('profit_factor') or '-'}</b></div><div><small>AVG HOLD</small><b>{avg_hold:.0f}m</b></div></div>
   <div class="stats" style="border:0;margin-top:2px"><div><small>AVG WIN</small><b class="g">{sm.get('avg_win_pct', 0):+.2%}</b></div><div><small>AVG LOSS</small><b class="r">{sm.get('avg_loss_pct', 0):+.2%}</b></div><div><small>MAX DD</small><b class="r">{sm['max_drawdown']:.2%}</b></div><div><small>B&amp;H SOXX</small><b class="r">{sm['buy_hold_SOXX']:+.1%}</b></div></div>
  </div></div>
  <div class="p"><div class="ph"><span class="t">P&amp;L per trade</span><span class="tag ok" id="pnl_live">&#9679; REPLAY DAY MARKED</span></div><canvas id="cv_pnlhist" data-h="168"></canvas></div>
 </div>
 <div class="col" style="grid-column:span 3">
  <div class="p"><div class="ph"><span class="t" id="t_price">SOXX / 5M</span><span class="tag" id="t_price2"></span></div><canvas id="cv_price" data-h="262"></canvas></div>
  <div class="p"><div class="ph"><span class="t">Volume by price</span><span class="tag k">OHLCV &middot; NO LEVEL 2</span></div><canvas id="cv_vol" data-h="196"></canvas></div>
 </div>
 <div class="col" style="grid-column:span 6">
  <div class="p"><div class="ph"><span class="t">Equity &middot; risk estimator</span><span class="tag ok" id="nav_now"></span></div>
   <div style="display:grid;grid-template-columns:1fr 36%"><canvas id="cv_nav" data-h="206"></canvas>
   <div style="border-left:1px solid var(--line)"><canvas id="cv_tbars" data-h="103"></canvas><div style="border-top:1px solid var(--line)"><canvas id="cv_dloss" data-h="103"></canvas></div></div></div></div>
  <div class="p"><div class="ph"><span class="t">VWAP edge &middot; relative volume</span><span class="tag">SIGNAL INPUTS</span></div>
   <div style="display:grid;grid-template-columns:1fr 112px"><canvas id="cv_edge" data-h="252"></canvas>
   <div id="ro" style="border-left:1px solid var(--line);display:flex;flex-direction:column;justify-content:space-around;padding:6px 10px"></div></div></div>
 </div>
 <div class="p" style="grid-column:span 12"><div class="ph"><span class="t">Signal shell &middot; model inputs &rarr; checklist &rarr; fill orbit</span><span class="tag">REPLAY</span></div>
  <div class="shell" id="shell"><svg class="wires" id="wires"></svg>
   <div class="inputs" id="inputs"></div>
   <div class="center"><canvas id="cv_sphere" data-h="560"></canvas>
    <div class="cap2">CELESTIAL SURVEY &middot; EVERY 5-MIN BAR IN THE BACKTEST<br>dot = one bar &middot; height = checklist score &middot; around = time of day &middot; colour = decision</div>
    <div class="cap">MARKETABLE LIMITS &middot; MOMENTUM LONG<br>ENTRY = LIMIT ON NEXT BAR, VALID 5 MIN, NEVER CHASED<br>2 TRADES / DAY &middot; 0.5% NAV RISK &middot; FLAT BY 15:45</div>
    <div class="leg"></div><div class="legt" style="top:146px">SOXL</div><div class="legt" style="top:222px">SOXX</div><div class="legt" style="top:296px">CASH</div></div>
   <div class="orbit" id="orbit"></div></div></div>
 <div class="p" style="grid-column:span 8"><div class="ph"><span class="t">Fund risk meters &middot; spec s.1 / s.8</span><span class="tag am">RULES ENFORCED IN THE BACKTEST</span></div>
  <div class="meters" id="meters"></div><div class="fstate" id="fstate"></div></div>
 <div class="p" style="grid-column:span 4"><div class="ph"><span class="t">Alert feed &middot; spec s.6</span><span class="tag k" id="al_n"></span></div><div class="alerts" id="alerts"></div></div>
 <div class="p" style="grid-column:span 6"><div class="ph"><span class="t">Edge significance</span><span class="tag">FULL BACKTEST</span></div>
  <div style="display:grid;grid-template-columns:1fr 1fr">
   <div style="border-right:1px solid var(--line);border-bottom:1px solid var(--line)"><div class="sub" style="padding:5px 9px">5-min return correlation ({pay['corr']['n']} bars)</div><canvas id="cv_corr" data-h="160"></canvas></div>
   <div style="border-bottom:1px solid var(--line)"><div class="sub" style="padding:5px 9px">How often each check passes (flat, in window)</div><canvas id="cv_pass" data-h="160"></canvas></div>
   <div style="border-right:1px solid var(--line)"><div class="sub" style="padding:5px 9px">Cumulative net P&amp;L by instrument</div><canvas id="cv_cum" data-h="170"></canvas></div>
   <div><div class="sub" style="padding:5px 9px">Posterior &middot; mean net return per trade (bootstrap, n={pay['boot'].get('n', 0)})</div><canvas id="cv_boot" data-h="170"></canvas></div>
  </div></div>
 <div class="p" style="grid-column:span 6"><div class="ph"><span class="t">Signal decision</span><span class="tag" id="st_head"></span></div>
  <div class="sub" style="padding:6px 10px 0">Signal stack &middot; each checklist input pushes toward SOXL (right) or cash (left)</div><div class="sstack" id="sstack"></div>
  <div class="dmix"><div id="dw"></div><div><div class="sub" style="text-align:center">State space</div><canvas id="cv_tri" data-h="136"></canvas></div><div><div class="sub">Decisions so far today</div><div id="dmix"></div></div></div>
  <div class="chips" id="dchips"></div></div>
</div>
<div class="mq" style="border-top:1px solid var(--line)"><span class="chip" style="background:#1a2438">DESK</span><div class="tr" style="animation-duration:80s">{bottom}{bottom}</div></div>
<div class="sec">ANALYTICS <span>full-backtest charts and tables from V1 (unchanged data, restyled)</span></div>
<div class="strip">{kpis}</div>
<div class="grid">
 <div class="p c8"><div class="ph"><span class="t">EQUITY CURVE</span><span class="tag k">vs buy &amp; hold SOXX</span></div>{figs['eq']}</div>
 <div class="p c4"><div class="ph"><span class="t">METRICS</span><span class="tag k">spec s.11</span></div><div class="pb scroll"><table>{mt}</table></div></div>
 <div class="p c8"><div class="ph"><span class="t">DRAWDOWN FROM HIGH-WATER MARK</span><span class="tag k">3% review / 5% suspend</span></div>{figs['dd']}</div>
 <div class="p c4"><div class="ph"><span class="t">EXIT REASONS</span></div><div class="pb scroll" style="max-height:190px"><table>{exits}</table></div></div>
 <div class="p c9"><div class="ph"><span class="t">SOXX INTRADAY &middot; VWAP &middot; 30-MIN RANGE &middot; ENTRIES/EXITS</span><span class="tag k">pick a day &#9660;</span></div>{figs['intra']}</div>
 <div class="p c3"><div class="ph"><span class="t">SOXL CHECKLIST</span><span class="tag k">spec s.5</span></div><div class="pb">{chk_last}<hr style="border-color:{GRID}">{chk_best}</div></div>
 <div class="p c5"><div class="ph"><span class="t">CHECKLIST SCORE DISTRIBUTION</span></div>{figs['score']}</div>
 <div class="p c7"><div class="ph"><span class="t">HOW OFTEN EACH CHECK PASSES</span></div>{figs['pass']}</div>
 <div class="p c12"><div class="ph"><span class="t">TRADE JOURNAL</span><span class="tag k">spec s.11 &middot; full CSV in results/</span></div><div class="pb scroll">{jt}</div></div>
 <div class="p c8"><div class="ph"><span class="t">ALERT LOG</span><span class="tag k">spec s.6 historical replay &middot; newest first</span></div><div class="pb scroll">{alert_tbl}</div></div>
 <div class="p c4"><div class="ph"><span class="t">ALERTS BY RULE</span></div><div class="pb scroll"><table>{ac}</table></div></div>
 <div class="p c6"><div class="ph"><span class="t">FUND-LEVEL EVENTS</span><span class="tag k">spec s.8</span></div><div class="pb scroll">{fund_tbl}</div></div>
 <div class="p c6"><div class="ph"><span class="t">VALUATION WATCH</span><span class="tag k">spec s.10 &middot; your numbers only</span></div><div class="pb scroll">{vt}</div></div>
</div>
<div class="note">Hypothetical backtest on free Yahoo Finance 5-minute bars, with modeled costs (0.05%/side) and stop slippage; generated {gen}. Not a forecast or advice. No live orders are placed by this engine. The replay desk re-plays stored backtest bars; it is not a live feed. Flow, momentum and tracking panels are derived from OHLCV only (no tape / Level 2).</div>
<script id="deskdata" type="application/json">{data_json}</script>
<script>{_asset('desk_v2.js')}</script>
</body></html>"""
    with open(out_path, "w") as f:
        f.write(page)
    return out_path
