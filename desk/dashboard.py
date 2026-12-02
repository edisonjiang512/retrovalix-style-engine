"""Self-contained dark 'trading desk' HTML dashboard (Plotly, inlined JS - opens offline)."""
from __future__ import annotations

import html
import json

import pandas as pd
import plotly.graph_objects as go
from plotly.offline import get_plotlyjs

from .strategy.checklist import ITEMS

BG, PANEL, GRID, TXT, DIM = "#05080c", "#0a1118", "#16222d", "#cfe3f1", "#6f8798"
GREEN, RED, CYAN, AMBER, VIOLET = "#19e68c", "#ff4d6a", "#29d3ff", "#ffb020", "#a78bfa"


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


def build(res, sm: dict, alerts: pd.DataFrame, valuation: list, out_path: str, sample_days: int = 8):
    cfg = res.config
    cap = cfg["risk"]["starting_capital"]
    tr = res.trades
    tdays = sorted({pd.Timestamp(x).date() for x in tr["date"]}) if len(tr) else []
    days = list(reversed(tdays[-sample_days:])) or [res.signals.index[-1].date()]
    last_day = res.signals.index[-1].date()
    if last_day not in days:
        days = days + [last_day]
    chk_last, chk_best = checklist_panel(res)

    def kpi(label, val, color=TXT):
        return f'<div class="kpi"><div class="kl">{label}</div><div class="kv" style="color:{color}">{val}</div></div>'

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
    page = f"""<!doctype html><html><head><meta charset="utf-8"><title>Trading Desk V1</title>
<script>{get_plotlyjs()}</script>
<style>
*{{box-sizing:border-box}} body{{margin:0;background:{BG};color:{TXT};font:12px 'JetBrains Mono',Menlo,Consolas,monospace}}
.top{{display:flex;align-items:center;gap:14px;padding:8px 14px;border-bottom:1px solid {GRID};background:#070d13}}
.logo{{background:{CYAN};color:#000;font-weight:800;padding:3px 7px;border-radius:3px}}
.ttl{{font-weight:700;letter-spacing:1px}} .mut{{color:{DIM}}} .live{{color:{GREEN}}}
.strip{{display:flex;gap:0;border-bottom:1px solid {GRID};overflow-x:auto}}
.kpi{{padding:8px 16px;border-right:1px solid {GRID};min-width:120px}} .kl{{color:{DIM};font-size:10px;letter-spacing:1px}} .kv{{font-size:20px;font-weight:700}}
.grid{{display:grid;grid-template-columns:repeat(12,1fr);gap:8px;padding:8px}}
.p{{background:{PANEL};border:1px solid {GRID};border-radius:4px;overflow:hidden}}
.ph{{display:flex;justify-content:space-between;padding:6px 10px;border-bottom:1px solid {GRID};font-size:11px;letter-spacing:1px;color:{CYAN}}}
.ph span.tag{{color:{AMBER}}} .pb{{padding:8px 10px}}
.c3{{grid-column:span 3}} .c4{{grid-column:span 4}} .c5{{grid-column:span 5}} .c6{{grid-column:span 6}} .c7{{grid-column:span 7}} .c8{{grid-column:span 8}} .c9{{grid-column:span 9}} .c12{{grid-column:span 12}}
table{{width:100%;border-collapse:collapse;font-size:11px}} td,th{{padding:3px 6px;border-bottom:1px solid #111c26;text-align:left;white-space:nowrap}}
th{{color:{DIM};font-weight:500;position:sticky;top:0;background:{PANEL}}} .scroll{{max-height:330px;overflow:auto}}
.chk{{padding:3px 0;display:flex;gap:8px}} .chk span{{width:14px;font-weight:800}} .ok span{{color:{GREEN}}} .no span{{color:{RED}}} .no{{color:{DIM}}}
.score{{font-size:26px;font-weight:800;margin:4px 0}} .chkhead{{margin-bottom:2px}}
.note{{color:{DIM};padding:6px 14px 14px;font-size:11px}}
</style></head><body>
<div class="top"><span class="logo">TD</span><span class="ttl">TRADING DESK // SOXX SIGNAL &#8594; SOXL MOMENTUM</span>
<span class="mut">V1 backtest replay &middot; 5-min bars &middot; ET</span><span style="flex:1"></span>
<span class="live">&#9679; PAPER / BACKTEST ONLY</span><span class="mut">generated {gen}</span></div>
<div class="strip">{kpis}</div>
<div class="grid">
 <div class="p c8"><div class="ph">EQUITY CURVE <span class="tag">vs buy &amp; hold SOXX</span></div>{figs['eq']}</div>
 <div class="p c4"><div class="ph">METRICS <span class="tag">spec s.11</span></div><div class="pb scroll"><table>{mt}</table></div></div>
 <div class="p c8"><div class="ph">DRAWDOWN FROM HIGH-WATER MARK <span class="tag">3% review / 5% suspend</span></div>{figs['dd']}</div>
 <div class="p c4"><div class="ph">EXIT REASONS</div><div class="pb scroll" style="max-height:190px"><table>{exits}</table></div></div>
 <div class="p c9"><div class="ph">SOXX INTRADAY &middot; VWAP &middot; 30-MIN RANGE &middot; ENTRIES/EXITS <span class="tag">pick a day &#9660;</span></div>{figs['intra']}</div>
 <div class="p c3"><div class="ph">SOXL CHECKLIST <span class="tag">spec s.5</span></div><div class="pb">{chk_last}<hr style="border-color:{GRID}">{chk_best}</div></div>
 <div class="p c5"><div class="ph">CHECKLIST SCORE DISTRIBUTION</div>{figs['score']}</div>
 <div class="p c7"><div class="ph">HOW OFTEN EACH CHECK PASSES</div>{figs['pass']}</div>
 <div class="p c12"><div class="ph">TRADE JOURNAL <span class="tag">spec s.11 &middot; full CSV in results/</span></div><div class="pb scroll">{jt}</div></div>
 <div class="p c8"><div class="ph">ALERT LOG <span class="tag">spec s.6 historical replay &middot; newest first</span></div><div class="pb scroll">{alert_tbl}</div></div>
 <div class="p c4"><div class="ph">ALERTS BY RULE</div><div class="pb scroll"><table>{ac}</table></div></div>
 <div class="p c6"><div class="ph">FUND-LEVEL EVENTS <span class="tag">spec s.8</span></div><div class="pb scroll">{fund_tbl}</div></div>
 <div class="p c6"><div class="ph">VALUATION WATCH <span class="tag">spec s.10 &middot; your numbers only</span></div><div class="pb scroll">{vt}</div></div>
</div>
<div class="note">Hypothetical backtest on free Yahoo Finance 5-minute bars, with modeled costs (0.05%/side) and stop slippage. Not a forecast or advice. No live orders are placed by this engine.</div>
</body></html>"""
    with open(out_path, "w") as f:
        f.write(page)
    return out_path
