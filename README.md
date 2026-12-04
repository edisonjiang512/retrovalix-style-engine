# Trading Desk V1

A Python "main desk" for the **December 2026 Dynamic Momentum & Leveraged ETF Strategy**:
SOXX tells us when to trade, SOXL amplifies the opportunity, volume confirms the trend,
position sizing controls the loss, and cash is the default.

V1 is **backtest + alerts + paper only**. It never connects to a brokerage account and never
places a real order.

## Run your office

The **office** is a local web app: the desk you work from during the day. It reads as one
cohesive desk with clear groupings — Market Watch, Signal, Trade, Positions & Risk, Alerts,
and Records — each with a title and a one-line purpose, not a stack of heavy numbered cards.
Live watchlist, the live 8-point checklist with a sized proposal and signal sphere, an order
ticket guarded by the fund risk rules, a portfolio whose stops manage themselves, an alert
feed you can tune, a journal of everything, and a strategy lab. Secondary details (the SOXX
chart, Telegram hints, stop/target/note, emergency actions) sit behind disclosures.
Flatten, the kill switch and account reset are in a quiet Emergency panel and always ask
for confirmation. Click a watchlist row to load Trade; B and S set the ticket side.
Everything trades on a **paper account** for now.

```bash
cd trading-desk
python3 -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m desk office                                 # opens http://127.0.0.1:8050
```

Options: `--port 8060`, `--no-browser`, `--data-dir somewhere/`, `--offline` (no internet:
stored closes only). Stop it with Ctrl+C; the paper account, journal and presets are saved in
`office_data/` and come back on the next start.

| Tab / section | What you can do | Live or simulated |
|---|---|---|
| Header | Compact KPI strip: NAV, day P&L, drawdown, exposure, live preset, market status, clock. Values flash when they change. Data age and REFRESH sit in the tab bar, with a B/S shortcut hint | live |
| MARKET WATCH | Prices and New York market hours (OPEN + window, or MARKET CLOSED + next open from the NYSE calendar, incl. half days). Add / remove tickers (default SOXX, SOXL, SPY, QQQ, VIX). Last, change vs previous close, VWAP, 5-minute move, quote age, a short last-price tape. Click a row to load the ticker into Trade. When closed: last regular close + extended-hours price | **live but delayed**: free Yahoo data, polled every 20 s during market hours (2 min when closed) |
| WATCHLIST (own tab, separate from the desk) | Its own editable ticker list (add / remove / drag or ‹ › to reorder; default SOXX, SOXL, SPY, QQQ, NVDA, AMD, TSM; saved in `office_data/watchboard.json`). One card per ticker: a sparkline over the **whole extended day 04:00–20:00 ET** with pre-market and after-hours shaded and a dashed previous-close line, last price, the **regular-session change** and the separate **PRE** and **AFTER** changes, a session badge (PRE / REGULAR / AFTER / CLOSED), volume (regular + extended) and data age. Click a card for the large chart: hover crosshair with time and OHLC, ranges 1D (extended) / 5D / 1M / 6M / 1Y, VWAP on intraday ranges, volume bars, line or candles (keys 1-5 switch range, Esc closes). Per card: 🔔 ALERT (price level, uses the office alert engine: feed, journal, mute, phone push) and → TICKET (loads the ticker into Trade on the Desk tab; you still place the order). Sort by % change (regular or incl. extended) or A-Z, filter by text, UP / DOWN / ALERTS. Shows the active data source and a **DELAYED** label | **live but delayed** (Yahoo): refreshed every ~15 s while pre-market / regular / after-hours and the tab is open, every 5 min when fully closed; up / down flash on change |
| SIGNAL | A retrovalix-style **signal shell**: the animated sphere in the centre (height = points passed, colour = decision, dots = stored 5-minute bars), wired to eight checklist cards that light green or red from the live state. The centre shows the score (e.g. 6/8) and the decision (SOXL / SOXX / CASH), and the shell pulses when a proposal is ready. When the market is closed it stays up on the last evaluated session, dimmed. Below: a SOXX chart with VWAP and the 30-minute range, and SOXL + SOXX plans (entry, stop, target, shares, value, risk). LOAD INTO TICKET fills Trade — you still place the order there | live (re-checked every 60 s). It proposes; **you** place the order |
| TRADE | Place a paper order — checks run before it goes. Buy / sell, market / limit and quantity are on the ticket; stop, target and note sit behind “Show stop, target and note”. SIZE IT fills the largest size the rules allow. B buys, S sells (when you aren't typing). Toasts confirm fills and blocks. Pre-trade checks sit in the same card: red = blocked (kill switch, fund suspended / paused / stopped for the day, max 2 trades, 15-min re-entry wait, one position at a time, no averaging, every entry needs a stop, 0.5% risk per trade, 1% daily loss budget, allocation ceiling, cash, market closed), amber = needs your OK (outside entry windows, midday, checklist disagrees, catalyst, uncertain VIX, stale quote) | **simulated (PAPER)** fills at the last delayed quote + 0.05% cost per side; limit orders rest until touched (day orders) |
| POSITIONS & RISK | Open positions with live P&L, stop, stage (initial → breakeven → trailing), next stop step, target, time held vs time stop; raise a stop by hand (never lower); close one; fund meters (NAV, day P&L vs -1%, drawdown vs 3% / 5%, exposure, trades today, risk budget left); working orders with cancel. **EMERGENCY** is a quiet disclosure (opens if the kill switch is on): KILL SWITCH, FLATTEN ALL, RESET PAPER ACCOUNT — each asks for confirmation | stops are enforced **automatically on every quote**: stop / target / 45-min time stop exits, 15:45 flat rule, 1% daily loss and 3% / 5% drawdown rules exit everything |
| ALERTS | Notifications to investigate — never instructions to trade. Live s.6 alerts plus watchlist moves and desk events (fills, exits, stops, fund rules). SETTINGS: mute any alert type, edit thresholds, repeat cooldown, ESTIMATE NOISE (replays the stored history with your settings: 31.6 alerts/day at the spec thresholds, 18.3/day with VWAP-cross and RVOL muted), phone push status, TEST PUSH. Telegram hints sit in a nested card in this zone (NOT CONFIGURED until the channels are chosen; a parser test box shows how a message would be read: pause, resume, catalyst 14:00, block today, watch NVDA) | live, regular hours only. Phone push works once `NTFY_TOPIC` (or Pushover / Telegram bot variables) is set; shows "not configured" until then. Telegram reading is not connected |
| RECORDS (Journal tab) | Every order, fill, rejection, cancel, stop change, alert, risk event, preset and setting change in SQLite (`office_data/journal.sqlite`), plus a recent-activity strip. Filter by kind, ticker, text and dates; EXPORT CSV | real log of what the office did |
| STRATEGY LAB (own tab) | Edit risk per trade, daily loss, drawdown limits, dynamic stops, checklist points for SOXL, RVOL thresholds, semis, re-entry rule, SOXL/SOXX stop / trail / target / time stop, trading windows, entry cutoff, flat time, midday rules. RUN BACKTEST in the background on stored data; equity curve, stats and trades side by side with the baseline. Save as a named preset; APPLY TO LIVE changes the live desk (signals, sizing, new stops, fund limits) | backtest on stored 5-minute history (~40 tradable sessions today) |
| REPLAY (own tab) | The bar-by-bar Dashboard V2 replay (`results/dashboard.html`) | backtest replay |

**What is paper and what is live.** Prices, the checklist and alerts are live (free, delayed
data). Every order, fill and P&L is a **paper simulation** on a $100,000 paper account. The
office never talks to a broker; the `BrokerAdapter` interface in `desk/office/paper.py` is the
seam where the fund's platform plugs in later.

### Watchlist tab: data sources and limits

The tab reads through a small adapter interface (`desk/office/data_sources/`). A source only
returns OHLCV bars (`fetch_intraday`, `fetch_history`); session labels, changes, sparklines, VWAP
and price alerts are derived in `desk/office/watchboard.py`, so every source behaves the same.

| Source | Key | Needs | Status |
|---|---|---|---|
| Yahoo Finance (default) | `yahoo` | nothing | **works, delayed** (about 1-15 min, no bid/ask). 1-minute bars with `prepost=True`, so pre-market (04:00) and after-hours (to 20:00) are included |
| Alpaca | `alpaca` | `ALPACA_KEY_ID` + `ALPACA_SECRET_KEY` | **stub**: appears in the source list once the keys are set, fetching says "connector not wired yet" |
| Polygon.io | `polygon` | `POLYGON_API_KEY` | **stub**, same |
| Broker feed | `broker` | `BROKER_API_KEY` | **stub**: where the fund's platform plugs in |
| Stored data | `cache` | `--offline` | regular hours only, from `data_cache/` |

Pick the source in the tab's Source menu or in `config.toml` (`[watchboard] source = "yahoo"`,
`symbols`, `refresh_seconds`, `closed_refresh_seconds`). Keys that are not set show as disabled in
the menu with the reason. To wire a real feed, implement the two fetch methods of the stub in
`desk/office/data_sources/stubs.py` (the endpoints are noted in its docstring) and set `wired = True`.

* **Yahoo is not hammered.** One batched request covers all tickers; results are cached
  (15 s during sessions, 5 min when closed, 1-15 min for the 5D to 1Y charts), a failed fetch keeps
  showing the last good data and backs off, the page only polls while the tab is open, and the GET
  endpoints never fetch. A 7-ticker list costs about 4 requests a minute while a session is open.
* **Sessions** follow the NYSE calendar: pre-market 04:00 to the open, regular session, after-hours
  to 20:00. On half days (e.g. the day after Thanksgiving) the close is 13:00 and after-hours ends at
  17:00. Weekends and holidays show the last session with a CLOSED badge.
* **Change maths.** Regular = last regular-session price vs the previous close. PRE = last
  pre-market price vs the previous close. AFTER = last after-hours price vs the regular-session
  close. The regular close is the last regular 1-minute bar, so it can differ by a few cents from the
  official closing-auction print.
* **Limits.** Yahoo extended-hours volume is thin and sometimes patchy, so a quiet ticker can have gaps;
  `^VIX` has its own hours; 1M-1Y history is regular hours only (5D includes extended hours); the
  tab keeps up to 30 tickers; price alerts are checked at the refresh cadence (so up to ~15 s late, and
  on delayed data), they are notifications, never orders. Charts are drawn with a small canvas script
  in `desk/office/static/watchlist.js`: no CDN, no libraries, works offline (except the data itself).
* The desk's own watchlist is untouched; the tab is separate on purpose so it can be merged into the
  desk later (`watchlist.js`, `watchlist.css`, `watchboard.py`, `data_sources/` are self-contained).

**Not connected yet:** the broker (waiting for the fund's platform), a real-time quote feed
(Yahoo is free but delayed and has no bid/ask), phone push (pick ntfy, Pushover or a Telegram
bot and set its variables), Telegram reading (needs the channels), automatic order placement
from signals (the desk proposes, you click). The office binds to 127.0.0.1 and has no login:
it is meant for your own computer.

Developer tools: `python scripts/office_smoke.py` exercises every panel over HTTP against a
running office (use a scratch `--data-dir`); `python scripts/office_screenshots.py` captures
`results/office_*.png` through headless Chrome.

## What it does

| Part | What it does | Spec section |
|---|---|---|
| `desk/data/bars.py` | Downloads free 5-minute bars (Yahoo Finance via `yfinance`, no key) for SOXX, SOXL, QQQ, SPY, NVDA, AMD, AVGO, MU, TSM, INTC plus daily VIX. Caches to `data_cache/` and **merges** on every fetch, so history keeps growing past Yahoo's 60-day limit. Keeps regular NYSE hours only. | s.2 |
| `desk/calendar.py` | NYSE sessions, holidays and 1 pm half days (Nov 27 and Dec 24, 2026). Builds the daily schedule in New York time: no trades before 10:00, primary 10:00-11:30, midday 11:30-13:30 (strong setups only), secondary 13:30-cutoff, entry cutoff 15:00, review 15:30, flat by 15:45. On a half day the last three move with the close (12:00 / 12:30 / 12:45). | s.4 |
| `desk/indicators.py` | Session VWAP and its slope, first-30-minute range, higher-highs/higher-lows, RVOL (this bar's volume / median volume of the same 5-minute slot over the 20 prior sessions). | s.5 |
| `desk/strategy/checklist.py` | The 8-point SOXL checklist on SOXX candles. 8/8 = SOXL; breakout + uptrend but weaker evidence (RVOL 1.0-1.5x or only 3 semis above VWAP) = SOXX; anything else, or SOXX under VWAP making lower lows = cash. | s.5 |
| `desk/strategy/catalysts.py` | Catalyst hook (item 8). Scheduled events (FOMC statements are pre-loaded) block leveraged entries 30 min before to 15 min after and close SOXL ahead of them. Manual day blocks. Telegram hints can feed this later. | s.4, s.5 |
| `desk/risk/sizing.py` | Position value = NAV x 0.5% / (stop + 0.1% costs), capped by the allocation ceiling (SOXL 23.8%, SOXX 40%, SOXX 15% in an "uncertain" VIX regime) and by the remaining daily risk budget; whole shares. Also the trade calculator (`desk calc`). | s.3, s.7, s.8 |
| `desk/risk/stops.py` | Stop engine: initial stop, move to entry + costs, trailing stop from the highest price, profit target, 45-minute time stop. A stop can only move up. Includes the **dynamic stop hook** (`StopScaler`) with two examples: tighten as drawdown grows, tighten when other open exposure is correlated. | s.7 |
| `desk/risk/fund.py` | Fund rules: max 2 trades/day, two losses = done for the day, 1% daily loss = exit and stop, 3% below high-water mark = pause for review, 5% = exit and suspend, 15-minute re-entry wait, open-risk budget, 10% monthly-target flag. | s.1, s.8 |
| `desk/backtest.py` | 5-minute event-driven backtest. Signals on SOXX bar close; entry is a limit order on the next bar, valid 5 minutes, never chased. Costs 0.05% per side plus extra slippage on stop/market exits. Writes a full trade journal with rule-compliance checks. | s.5-s.8, s.11 |
| `desk/metrics.py` | Net return, max drawdown, win rate, average win/loss, profit factor, stop slippage, buy-and-hold SOXX/SOXL, and how often each checklist item passes. | s.11 |
| `desk/alerts/` | Alert engine with every s.6 threshold (config-driven), run as a historical replay or live. Notifiers: console and file work now; ntfy, Pushover and Telegram-bot senders are ready but need credentials in environment variables. | s.6 |
| `desk/live/` | Live skeleton: a polling price monitor (free yfinance 1-minute quotes) feeding the alert engine, a `PaperBroker` that checks stops on every quote, a `Broker` interface and an `AlpacaBroker` stub (paper endpoint, not wired). A Telegram instruction parser + Bot API stub. | desk vision |
| `desk/valuation.py` | s.10 research alerts at 85% / 75% / 95% of **your** base fair value, EPS-cut and 5%-day alerts. No fundamentals are built in; `config.toml` has an EXAMPLE row only. | s.10 |
| `desk/office/` | **The office web app** (FastAPI + server-sent events + plain JS): market data and NYSE clock, persistent paper broker behind a `BrokerAdapter` interface, pre-trade risk gate, live loop (stops, alerts, fund rules, checklist), SQLite journal, strategy lab and presets. See "Run your office". | all |
| `desk/dashboard.py`, `desk/replay_data.py`, `desk/assets/` | **Dashboard V2**: one self-contained offline HTML page in the retrovalix-video HUD style: a bar-by-bar **replay desk** (candles + VWAP + opening range, volume by price, model-input cards with sparklines, a checklist "signal shell" sphere, position card with stop / trail / target and live P&L, fund-risk meters, alert feed, signal stack, decision readiness, edge significance) over the V1 Plotly analytics. Every number is the backtest's own output; nothing is simulated. | - |

All thresholds live in `config.toml`. Override anything from the command line, e.g.
`--set risk.stop_scaler=drawdown` or `--set signal.rvol_strong=2.0`.

## How to run

```bash
cd /workspace/trading-desk
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt

python -m desk.cli fetch        # download + merge into data_cache/ (run every few weeks to keep history)
python -m desk.cli backtest     # results/: trade_journal.csv, summary.json, alerts.csv, dashboard.html
python -m desk.cli ablation     # same data, a few rule variants side by side
python -m desk.cli screenshot   # results/dashboard_v2_*.png (headless Chrome)
python scripts/make_compare.py REF.png results/dashboard_v2_desk.png results/compare_retrovalix.png   # optional, needs Pillow
# open results/dashboard.html; replay: space = play/pause, arrows = step, or link to #d=2026-10-27&i=40&play=1&speed=3
python -m desk.cli calc --ticker SOXL --entry 44.245     # 538 shares, $23,803.81, -$499.88 / +$928.35
python -m desk.cli alerts       # alert replay only
python -m desk.cli valuation    # s.10 alerts once you enter fair values
python -m desk.cli live --iterations 3   # paper monitor: quotes, alerts, paper stops (no orders)
python -m desk office          # the office web app (see above)
python -m pytest -q             # 114 tests
```

## Important limits

* **Data.** Yahoo gives only ~60 days of 5-minute bars, and RVOL needs 20 prior sessions, so a
  fresh install can only test about 40 sessions. The cache grows if you fetch regularly. Yahoo
  data is unofficial and has no bid/ask quotes, so fills are modeled from bar prices.
* **Fills are modeled.** A limit buy fills if the next bar trades at or below the limit. With no
  quote data that is optimistic; real SOXL fills will be somewhat worse.
* **Small sample.** ~30 trades over a semiconductor sell-off. Treat results as a check that the
  machinery works, not as proof the edge exists or doesn't.
* **Not advice.** Thresholds are the spec's proposed settings, not validated ones.

## What is needed for live trading

1. **Broker:** pick one with an API (e.g. Alpaca, Interactive Brokers). Wire `AlpacaBroker` (or
   another adapter) against the *paper* account first, place broker-side stop orders in addition
   to the local stop monitor, and run in paper for weeks before any real money.
2. **Real-time data:** a proper quote feed (broker or a paid data API) instead of Yahoo.
3. **Phone push:** easiest is the free ntfy app: pick a private topic, set `NTFY_TOPIC`, add
   `"ntfy"` to `alerts.notifiers`. Pushover or a Telegram bot also work (env vars in
   `desk/alerts/notifiers.py`).
4. **Reading Telegram:** a Telegram bot (token from @BotFather) can read groups/channels you
   control; to read channels you've only joined you need the Telegram user API (api_id/api_hash
   from my.telegram.org, one-time login code). Messages are treated as hints (pause, catalyst,
   watch), never as direct orders.
