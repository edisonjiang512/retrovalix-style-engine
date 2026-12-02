# Trading Desk V1

A Python "main desk" for the **December 2026 Dynamic Momentum & Leveraged ETF Strategy**:
SOXX tells us when to trade, SOXL amplifies the opportunity, volume confirms the trend,
position sizing controls the loss, and cash is the default.

V1 is **backtest + alerts + paper only**. It never connects to a brokerage account and never
places a real order.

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
python -m pytest -q             # 32 tests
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
