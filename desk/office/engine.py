"""The office engine: one object holding the live desk state.

A background thread calls `tick()` every few seconds: pull quotes, manage stops on open paper
positions (act fast), fill working limit orders, run the s.6 alert engine, apply the fund rules
to the marked-to-market NAV, and every minute re-evaluate the 8-point checklist on the latest
closed 5-minute bars. The web server reads `state()` and calls the action methods.
"""
from __future__ import annotations

import json
import os
import threading
import time
from collections import Counter, deque
from dataclasses import fields

import pandas as pd

from .. import config as C
from ..alerts import notifiers as N
from ..alerts.engine import AlertEngine, Tick, replay
from ..backtest import vix_regime
from ..calendar import ET
from ..data import bars as B
from ..live import telegram_feed as TG
from ..risk.fund import FundGuard
from ..risk.sizing import plan_trade
from ..risk.stops import PortfolioState, StopRules, make_scaler
from ..strategy.catalysts import CatalystCalendar
from ..strategy.checklist import ITEMS, build_features, evaluate
from . import lab as L
from . import riskgate
from .journal import Journal
from .marketdata import YahooProvider, market_clock, schedule_for, ysym, dsym
from .paper import OfficePaperBroker
from .watchboard import WatchBoard

# alert type id, label, config key (None = no threshold), threshold kind
ALERT_TYPES = [
    ("soxx_prev_close", "SOXX move vs previous close", "soxx_prev_close", "levels_pct"),
    ("soxx_5min", "SOXX 5-minute move", "soxx_5min", "pct"),
    ("soxx_vwap_cross", "SOXX VWAP cross", None, "flag"),
    ("soxx_or_break", "SOXX opening-range break", None, "flag"),
    ("soxx_rvol", "SOXX relative volume", "soxx_rvol", "levels_x"),
    ("soxl_5min", "SOXL 5-minute move", "soxl_5min", "pct"),
    ("qqq", "QQQ move vs previous close", "qqq_prev_close", "pct"),
    ("vix", "VIX up vs previous close", "vix_prev_close_up", "pct"),
    ("semis", "Key semi move (NVDA AMD AVGO MU TSM INTC)", "semis_prev_close", "pct"),
    ("research", "Research stock move", "research_prev_close", "pct"),
    ("watch", "Watchlist move vs previous close (each step)", "watch_move_alert", "pct"),
    ("price", "Price-level alerts (set from the Watchlist tab)", None, "flag"),
    ("desk", "Desk events: fills, stops, fund rules", None, "flag"),
]
TYPE_IDS = [a[0] for a in ALERT_TYPES]


def alert_type(rule: str) -> str:
    r = rule
    if r.startswith("SOXX +") or r.startswith("SOXX -"):
        return "soxx_prev_close"
    for pre, t in (("SOXX 5-min", "soxx_5min"), ("SOXX VWAP", "soxx_vwap_cross"), ("SOXX opening-range", "soxx_or_break"),
                   ("SOXX RVOL", "soxx_rvol"), ("SOXL 5-min", "soxl_5min"), ("QQQ", "qqq"), ("VIX", "vix"),
                   ("Key semi", "semis"), ("Research", "research"), ("Watchlist", "watch"), ("Price alert", "price")):
        if r.startswith(pre):
            return t
    return "desk"


PUSH_CHANNELS = [("ntfy", "ntfy app", N.NtfyNotifier), ("pushover", "Pushover", N.PushoverNotifier),
                 ("telegram", "Telegram bot", N.TelegramBotNotifier)]

GUARD_FIELDS = [f.name for f in fields(FundGuard) if f.name != "events"]


class _Sink(N.Notifier):
    name = "office"

    def __init__(self, office):
        self.office = office

    def send(self, alert):
        self.office._on_alert(alert)


def _sphere_sessions(feats, cfg, cats, vix) -> list[dict]:
    """Checklist score and would-be decision on every stored 5-minute bar (display only).

    Used by the live signal sphere the same way the replay globe uses backtest bars:
    height = score, around = time of day, colour = decision. Fund state is ignored so a
    current pause or suspension does not repaint the history.
    """
    bm = cfg["data"]["bar_minutes"]
    out = []
    for day, g in feats.groupby(feats.index.date):
        sched = schedule_for(g.index[0], cfg["schedule"])
        uncertain, _ = vix_regime(vix, day, cfg["regime"])
        scores, decs, checks = [], [], []
        for t, row in g.iterrows():
            close_t = t + pd.Timedelta(minutes=bm)
            window = sched.window(close_t) if sched else "closed"
            time_ok = bool(sched and not pd.isna(row["rvol"]) and sched.no_trade_until <= close_t < sched.entry_cutoff)
            cat = cats.active(close_t)
            res = evaluate(row, cfg, time_ok, cat is None, window, uncertain)
            scores.append(int(res.score))
            decs.append({"CASH": 0, "SOXX": 1, "SOXL": 2}[res.decision])
            checks.append(sum(1 << i for i, (k, _) in enumerate(ITEMS) if res.checks[k]))
        out.append({"d": day.isoformat(), "sc": scores, "dc": decs, "ck": checks})
    return out


class Office:
    def __init__(self, cfg: dict, data_dir: str | None = None, provider=None, now_fn=None, config_path: str = "config.toml",
                 watch_source=None):
        self.base_cfg = cfg
        oc = cfg.get("office", {})
        self.data_dir = data_dir or oc.get("data_dir", "office_data")
        os.makedirs(self.data_dir, exist_ok=True)
        self.config_path = config_path
        self.provider = provider or YahooProvider(cache_dir=cfg["data"]["cache_dir"])
        self.now = now_fn or (lambda: pd.Timestamp.now(tz=ET))
        self.lock = threading.RLock()
        self.journal = Journal(os.path.join(self.data_dir, "journal.sqlite"))
        self.state_path = os.path.join(self.data_dir, "state.json")
        self.lab = L.Lab(cfg, self.data_dir, self._load_stored)
        self.version = 0
        self.quotes: dict = {}
        self.strategy: dict = {}
        self.clock: dict = {}
        self.feed: deque = deque(maxlen=200)
        self.alert_counts: Counter = Counter()
        self.muted_counts: Counter = Counter()
        self.push_log: deque = deque(maxlen=20)
        self.telegram_log: deque = deque(maxlen=20)
        self._vwap_side: dict = {}
        self._watch_fired: set = set()
        self._last_strategy = 0.0
        self._stop = threading.Event()
        self._thread = None
        self.loop_error = ""
        st = self._read_state()
        self.preset = st.get("preset", "baseline")
        values = self.lab.presets().get(self.preset, {}).get("values", {})
        try:
            self.cfg = L.apply(cfg, values)
        except Exception:
            self.preset, self.cfg = "baseline", cfg
        self.watchlist = st.get("watchlist") or list(oc.get("watchlist", ["SOXX", "SOXL", "SPY", "QQQ", "VIX"]))
        self.alert_settings = self._default_alert_settings()
        self.alert_settings.update(st.get("alerts", {}))
        self.kill = st.get("kill", False)
        self.session_date = st.get("session_date")
        self.alert_counts_day = st.get("alert_counts_day")
        self.alert_counts.update(st.get("alert_counts", {}))
        self.muted_counts.update(st.get("muted_counts", {}))
        self.broker = self._new_broker()
        self.broker.load_dict(st.get("broker"))
        self.guard = self._new_guard()
        for k, v in (st.get("guard") or {}).items():
            if k in GUARD_FIELDS:
                setattr(self.guard, k, pd.Timestamp(v) if k == "last_exit" and v else v)
        self.cats = CatalystCalendar.from_config(self.cfg.get("catalysts", {}))
        self.alert_engine = AlertEngine(self._alert_cfg(), [_Sink(self)])
        # the Watchlist tab (separate from the desk's own watchlist): own list, own data source
        self.board = WatchBoard(self.data_dir, self.now, cfg.get("watchboard", {}), source=watch_source,
                                on_change=self._board_changed, on_alert=self._board_alert,
                                log=lambda msg, tk=None: self.journal.log("settings", msg, ts=self.now(), ticker=tk),
                                offline=getattr(watch_source, 'key', '') == 'cache')
        if not st:
            self.journal.log("system", f"Office created: paper account ${self.broker.cash:,.2f}", ts=self.now())
        self._save()

    # ------------------------------------------------------------------ setup / persistence
    def _new_broker(self) -> OfficePaperBroker:
        c = self.cfg
        return OfficePaperBroker(cash=c["risk"]["starting_capital"], cost_per_side=c["execution"]["cost_per_side"],
                                 ledger_path=os.path.join(self.data_dir, "paper_ledger.csv"),
                                 stop_slippage=dict(c["execution"]["stop_slippage"]),
                                 cost_allowance=c["risk"]["cost_allowance"], tick=c["execution"]["tick"])

    def _new_guard(self) -> FundGuard:
        g = FundGuard.from_config(self.cfg["risk"], self.cfg["signal"])
        return g

    def _apply_guard_limits(self):
        r, s = self.cfg["risk"], self.cfg["signal"]
        g = self.guard
        g.risk_per_trade, g.max_trades, g.max_losses = r["risk_per_trade"], r["max_trades_per_day"], r["max_losses_per_day"]
        g.daily_loss_limit, g.dd_review, g.dd_suspend = r["daily_loss_limit"], r["dd_review"], r["dd_suspend"]
        g.reentry_wait_min = s["reentry_wait_min"]

    def _read_state(self) -> dict:
        if os.path.exists(self.state_path):
            with open(self.state_path) as f:
                return json.load(f)
        return {}

    def _save(self):
        g = {k: getattr(self.guard, k) for k in GUARD_FIELDS}
        g["last_exit"] = g["last_exit"].isoformat() if g["last_exit"] is not None else None
        st = {"saved": self.now().isoformat(), "preset": self.preset, "watchlist": self.watchlist,
              "alerts": self.alert_settings, "kill": self.kill, "session_date": self.session_date,
              "alert_counts_day": self.alert_counts_day, "alert_counts": dict(self.alert_counts),
              "muted_counts": dict(self.muted_counts), "broker": self.broker.to_dict(), "guard": g}
        tmp = self.state_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(st, f, indent=1, default=str)
        os.replace(tmp, self.state_path)
        self.version += 1

    def _load_stored(self):
        d = self.base_cfg["data"]
        tk = list(dict.fromkeys([d["signal"], d["leveraged"], d["market"], d["broad"]] + d["semis"]))
        bars = B.load(tk, d["cache_dir"], "5m", d.get("start", ""), d.get("end", ""), d["bar_minutes"])
        daily = B.load(tk + [d["vix"]], d["cache_dir"], "1d")
        return bars, daily

    # ------------------------------------------------------------------ alerts config
    def _default_alert_settings(self) -> dict:
        a = self.base_cfg["alerts"]
        oc = self.base_cfg.get("office", {})
        th = {k: a[k] for _, _, k, _ in ALERT_TYPES if k and k in a}
        th["watch_move_alert"] = oc.get("watch_move_alert", 0.02)
        return {"muted": [], "thresholds": th, "cooldown_min": a.get("repeat_cooldown_min", 0),
                "push_live": bool(oc.get("push_live_alerts", False)),
                "push_min_priority": oc.get("push_min_priority", "high")}

    def _alert_cfg(self) -> dict:
        a = dict(self.base_cfg["alerts"])
        a.update({k: v for k, v in self.alert_settings["thresholds"].items() if k != "watch_move_alert"})
        a["repeat_cooldown_min"] = self.alert_settings.get("cooldown_min", 0)
        a["semis"] = self.cfg["data"]["semis"]
        return a

    def update_alert_settings(self, body: dict) -> dict:
        with self.lock:
            s = self.alert_settings
            if "muted" in body:
                bad = [m for m in body["muted"] if m not in TYPE_IDS]
                if bad:
                    raise ValueError(f"unknown alert types {bad}")
                s["muted"] = list(dict.fromkeys(body["muted"]))
            for k, v in (body.get("thresholds") or {}).items():
                if k not in s["thresholds"]:
                    raise ValueError(f"unknown threshold {k}")
                old = s["thresholds"][k]
                if isinstance(old, list):
                    vals = [float(x) for x in (v if isinstance(v, list) else str(v).split(","))]
                    if not vals or any(x <= 0 for x in vals):
                        raise ValueError(f"{k}: thresholds must be positive")
                    s["thresholds"][k] = sorted(vals)
                else:
                    x = float(v)
                    if x <= 0:
                        raise ValueError(f"{k}: threshold must be positive")
                    s["thresholds"][k] = x
            if "cooldown_min" in body:
                s["cooldown_min"] = max(0, int(body["cooldown_min"]))
            if "push_live" in body:
                s["push_live"] = bool(body["push_live"])
            if body.get("push_min_priority") in ("high", "all"):
                s["push_min_priority"] = body["push_min_priority"]
            self.alert_engine.cfg = self._alert_cfg()
            self.journal.log("settings", "Alert settings changed", ts=self.now(), settings=s)
            self._save()
            return s

    def estimate_alerts(self, body: dict | None = None) -> dict:
        """Replay the alert engine over stored 5-minute history with the current (or given) settings."""
        s = json.loads(json.dumps(self.alert_settings))
        if body:
            s["thresholds"].update(body.get("thresholds", {}))
            s["muted"] = body.get("muted", s["muted"])
        cfg = C.apply_overrides(self.base_cfg, [])
        cfg["alerts"].update({k: v for k, v in s["thresholds"].items() if k != "watch_move_alert"})
        cfg["alerts"]["repeat_cooldown_min"] = s.get("cooldown_min", 0)
        bars, daily = self._load_stored()
        df = replay(bars, daily, cfg)
        if df.empty:
            return {"days": 0, "per_day": {}, "total_per_day": 0, "kept_per_day": 0}
        df["type"] = df["rule"].map(alert_type)
        days = df["time"].str[:10].nunique()
        per = (df["type"].value_counts() / days).round(1).to_dict()
        kept = df[~df["type"].isin(s["muted"])]
        return {"days": int(days), "per_day": per, "total_per_day": round(len(df) / days, 1),
                "kept_per_day": round(len(kept) / days, 1),
                "note": "Replay of stored 5-minute bars (each bar close = one tick); live ticks every "
                        "~20 s can fire a little more often."}

    def _on_alert(self, a: dict, kind: str | None = None):
        typ = kind or alert_type(a["rule"])
        a = dict(a, type=typ)
        if typ in self.alert_settings["muted"]:
            self.muted_counts[typ] += 1
            return
        self.alert_counts[typ] += 1
        self.feed.appendleft(a)
        if typ != "desk":
            self.journal.log("alert", f"{a['rule']}: {a['message']}", ts=self.now(), ticker=a.get("ticker"),
                             price=a.get("price"), rule=a["rule"], type=typ, priority=a.get("priority"))
        s = self.alert_settings
        if s.get("push_live") and (a.get("priority") == "high" or s.get("push_min_priority") == "all"):
            self._push(a)

    def _board_changed(self):
        self.version += 1

    def _board_alert(self, a: dict):
        with self.lock:
            self._on_alert(a, kind="price")

    def _desk_event(self, ticker, rule, msg, price=None, priority="default"):
        self._on_alert({"time": self.now().strftime("%Y-%m-%d %H:%M"), "ticker": ticker or "DESK", "rule": rule,
                        "message": msg, "price": price, "session": "desk", "priority": priority}, kind="desk")

    def push_status(self) -> list[dict]:
        out = []
        for name, label, cls in PUSH_CHANNELS:
            missing = [e for e in cls.env if not os.environ.get(e)]
            out.append({"name": name, "label": label, "configured": not missing,
                        "status": "ready" if not missing else "not configured: set " + ", ".join(missing)})
        return out

    def _push(self, a: dict) -> list[dict]:
        res = []
        for name, label, cls in PUSH_CHANNELS:
            n = cls()
            try:
                n.creds()
            except N.NotConfigured:
                continue
            try:
                n.send(a)
                res.append({"channel": name, "ok": True})
            except Exception as e:
                res.append({"channel": name, "ok": False, "error": str(e)[:200]})
        if res:
            self.push_log.appendleft({"time": self.now().isoformat(timespec="seconds"), "alert": a.get("rule"), "results": res})
        return res

    def test_push(self) -> dict:
        a = {"time": self.now().strftime("%Y-%m-%d %H:%M"), "ticker": "TEST", "rule": "Test push",
             "message": "Fund office test notification (paper desk)", "price": 0, "priority": "default"}
        st = self.push_status()
        res = self._push(a) if any(c["configured"] for c in st) else []
        self.journal.log("system", "Phone push test: " + (", ".join(f"{r['channel']} {'ok' if r['ok'] else 'failed'}" for r in res)
                                                         or "no channel configured"), ts=self.now())
        return {"channels": st, "results": res,
                "message": "Sent." if res and all(r["ok"] for r in res) else
                           ("No phone channel is configured. Set NTFY_TOPIC (free ntfy app), or Pushover / "
                            "Telegram bot variables, then restart the office." if not res else "Some channels failed.")}

    # ------------------------------------------------------------------ risk helpers
    def rules_for(self, tk: str) -> StopRules | None:
        if tk not in self.cfg["stops"]:
            return None
        r = StopRules.from_config(self.cfg["stops"][tk])
        sc = make_scaler(self.cfg["risk"].get("stop_scaler", "none"))
        st = PortfolioState(nav=self.nav(), hwm=self.guard.hwm, day_start_nav=self.guard.day_start_nav,
                            open_exposure=self._exposure())
        return sc.scale(tk, r, st)

    def _px(self, tk):
        q = self.quotes.get(tk)
        return q["price"] if q else None

    def _exposure(self) -> dict:
        return {k: v["qty"] * (self._px(k) or v["stops"].entry) for k, v in self.broker.positions().items()}

    def nav(self) -> float:
        return self.broker.cash + sum(self._exposure().values())

    def open_risk(self) -> float:
        return sum(v["qty"] * max(0.0, (self._px(k) or v["stops"].entry) - v["stops"].stop)
                   for k, v in self.broker.positions().items())

    # ------------------------------------------------------------------ the loop
    def symbols(self) -> list[str]:
        d = self.cfg["data"]
        s = list(dict.fromkeys(self.watchlist + [d["signal"], d["leveraged"], d["market"], "VIX"] + d["semis"]
                               + list(self.board.symbols) + list(self.broker.positions()) + [o["ticker"] for o in self.broker.orders]))
        return s

    def tick(self, fetch_strategy: bool | None = None) -> None:
        now = self.now()
        clock = market_clock(now, self.cfg["schedule"])
        quotes = self.provider.quotes(self.symbols(), now)
        with self.lock:
            self.clock = clock
            for s, q in quotes.items():
                try:
                    q["age_sec"] = int((now - pd.Timestamp(q["time"])).total_seconds())
                except Exception:
                    q["age_sec"] = None
                self.quotes[s] = q
            self._roll_session(now, clock)
            if clock["is_open"]:
                self._manage(now, clock)
            self._expire_orders(now, clock)
            self._save()
        due = fetch_strategy if fetch_strategy is not None else \
            (time.time() - self._last_strategy >= self.cfg.get("office", {}).get("strategy_refresh_seconds", 60))
        if due:
            try:
                self.refresh_strategy(now)
            except Exception as e:
                self.strategy = dict(self.strategy, error=str(e)[:300])
            self._last_strategy = time.time()
        self.version += 1

    def _roll_session(self, now, clock):
        sd = clock.get("session_date")
        if sd and sd != self.session_date and now >= pd.Timestamp(clock["open"]) - pd.Timedelta(hours=6):
            prev = self.session_date
            new_month = prev is not None and prev[:7] != sd[:7]
            self.guard.nav = self.guard.nav  # realized NAV carries over
            self.guard.new_session(now, new_month)
            self.session_date = sd
            if self.alert_counts_day != sd:
                self.alert_counts.clear()
                self.muted_counts.clear()
                self.alert_counts_day = sd
                self._watch_fired = set()
            self.journal.log("system", f"New session {sd}: day counters reset, start-of-day NAV "
                                       f"${self.guard.day_start_nav:,.2f}", ts=now)

    def _record_fill(self, f: dict, now, source="manual"):
        if f.get("kind") in ("fill", "exit"):
            msg = f"{f['side'].upper()} {f['qty']} {f['ticker']} @ {f['price']:.2f} ({f['reason']})"
            if f["side"] == "buy":
                self.guard.on_entry(now)
            else:
                self.guard.on_exit(now, f["pnl"])
                msg += f"  P&L {f['pnl']:+,.2f}"
            self.journal.log("exit" if f["kind"] == "exit" else "fill", msg, ts=now, ticker=f["ticker"], side=f["side"],
                             qty=f["qty"], price=f["price"], pnl=f.get("pnl"), reason=f["reason"],
                             order_id=f.get("order_id"), source=source, cash_after=f["cash_after"])
            self._desk_event(f["ticker"], "Exit" if f["kind"] == "exit" else "Fill", msg, f["price"],
                             "high" if f["kind"] == "exit" else "default")
        elif f.get("kind") == "stop":
            msg = f"{f['ticker']} stop raised {f['old']:.2f} -> {f['new']:.2f} ({f['stage']})"
            self.journal.log("stop", msg, ts=now, ticker=f["ticker"], price=f["new"], old=f["old"], stage=f["stage"],
                             source=source)
            self._desk_event(f["ticker"], "Stop moved", msg, f["new"])
        elif f.get("kind") == "cancel":
            self.journal.log("cancel", f"Canceled {f['side']} {f['qty']} {f['ticker']}: {f.get('why', '')}", ts=now,
                             ticker=f["ticker"], side=f["side"], qty=f["qty"], order_id=f.get("id"))

    def _manage(self, now, clock):
        sched = schedule_for(now, self.cfg["schedule"])
        # 1. stops / targets / time stops on every regular-session quote (act fast)
        for tk in list(self.broker.positions()):
            q = self.quotes.get(tk)
            if not q or q.get("session") != "regular":
                continue
            for ev in self.broker.mark(tk, q["price"], now):
                self._record_fill(ev, now, "auto")
        # 2. working limit orders
        for o in list(self.broker.orders):
            q = self.quotes.get(o["ticker"])
            if not q or q.get("session") != "regular":
                continue
            if o["side"] == "buy":
                ok, why = self.guard.can_enter(now)
                if self.kill or not ok or (sched and now >= sched.entry_cutoff):
                    self.broker.cancel(o["id"])
                    self._record_fill(dict(o, kind="cancel", why="kill switch" if self.kill else
                                           (why or "entry cutoff passed")), now)
                    continue
            for ev in self.broker.check_working(o["ticker"], q["price"], now):
                self._record_fill(ev, now, "limit")
        # 3. fund rules on the marked-to-market NAV
        if self.broker.positions():
            action = self.guard.mark(now, self.nav())
            if action:
                why = {"exit_stop_day": "1% daily loss rule", "exit_suspend": "5% drawdown: suspended",
                       "exit_pause": "3% drawdown: pause and review"}[action]
                self.journal.log("risk", f"Fund rule fired: {why}. Exiting all positions.", ts=now)
                self._desk_event(None, "Fund rule", why, priority="high")
                self.flatten(why, now=now, _locked=True)
        # 4. flat before the close
        if sched and now >= sched.flat and self.broker.positions():
            self.journal.log("risk", f"Flat-by-{sched.flat:%H:%M} rule: closing all positions", ts=now)
            self.flatten(f"market close cutoff ({sched.flat:%H:%M})", now=now, _locked=True)
        # 5. alerts (regular session only, spec s.6)
        rv = self.strategy.get("rvol") if self.strategy.get("live") else None
        for s, q in self.quotes.items():
            if q.get("session") != "regular":
                continue
            side = None if not q.get("vwap") else (1 if q["price"] > q["vwap"] else -1)
            self.alert_engine.on_tick(Tick(s, pd.Timestamp(q["time"]), q["price"], q.get("prev_close"),
                                           q.get("price_5m_ago"), q.get("vwap"), self._vwap_side.get(s),
                                           q.get("or_high"), q.get("or_low"), rv if s == "SOXX" else None, "regular"))
            if side is not None:
                self._vwap_side[s] = side
            if s in self.watchlist and q.get("prev_close"):
                thr = self.alert_settings["thresholds"].get("watch_move_alert", 0.02)
                chg = q["price"] / q["prev_close"] - 1
                for k in range(1, int(abs(chg) / thr) + 1 if thr > 0 else 1):
                    key = (clock.get("session_date"), s, chg > 0, k)
                    if key not in self._watch_fired:
                        self._watch_fired.add(key)
                        self._on_alert({"time": now.strftime("%Y-%m-%d %H:%M"), "ticker": s,
                                        "rule": f"Watchlist {'+' if chg > 0 else '-'}{k * thr:.1%} vs prev close",
                                        "message": f"{s} {chg:+.2%} from previous close", "price": round(q['price'], 4),
                                        "session": "regular", "priority": "high" if k * thr >= 0.04 else "default"})

    def _expire_orders(self, now, clock):
        if not self.broker.orders or not clock.get("close"):
            return
        close = pd.Timestamp(clock["close"])
        if now >= close:
            for o in list(self.broker.orders):
                if pd.Timestamp(o["placed"]) < close:
                    self.broker.cancel(o["id"])
                    self._record_fill(dict(o, kind="cancel", why="day order expired at the close"), now)

    # ------------------------------------------------------------------ strategy

    def refresh_strategy(self, now=None):
        now = now or self.now()
        cfg = self.cfg
        d = cfg["data"]
        tk = list(dict.fromkeys([d["signal"], d["leveraged"], d["market"], d["broad"]] + d["semis"]))
        bars = self.provider.bars5(tk, now, d["bar_minutes"])
        daily = self.provider.daily([d["vix"]])
        feats = build_features(bars, cfg)
        row = feats.iloc[-1]
        bar_t = feats.index[-1]
        dec_t = bar_t + pd.Timedelta(minutes=d["bar_minutes"])
        sched = schedule_for(bar_t, cfg["schedule"])
        live = dec_t.date() == now.date() and now - dec_t < pd.Timedelta(minutes=15)
        window = sched.window(dec_t) if sched else "closed"
        trading_day = not pd.isna(row["rvol"])
        time_ok = bool(sched and trading_day and live and sched.no_trade_until <= dec_t < sched.entry_cutoff)
        cat = self.cats.active(dec_t)
        uncertain, regime = vix_regime(daily.get(d["vix"]), dec_t.date(), cfg["regime"])
        res = evaluate(row, cfg, time_ok, cat is None and not self.guard.suspended, window, uncertain)
        semis = {t: bool(row[f"{t}_above"]) for t in d["semis"]}
        rv = None if pd.isna(row["rvol"]) else float(row["rvol"])
        detail = {
            "time": f"decision {dec_t:%H:%M} ET, window: {window}" + ("" if live else " (market closed: last session)"),
            "vwap": f"SOXX {row['close']:.2f} vs VWAP {row['vwap']:.2f}, VWAP {'rising' if row['vwap_rising'] else 'not rising'}",
            "breakout": (f"close {row['close']:.2f} vs 30-min high {row['or_high']:.2f}" if not pd.isna(row["or_high"])
                         else "opening range not complete"),
            "hhhl": f"last {cfg['signal']['hhhl_bars']} candles {'higher highs + higher lows' if row['hhhl'] else 'no'}",
            "rvol": f"RVOL {rv:.2f}x (need {cfg['signal']['rvol_strong']}x)" if rv is not None else "RVOL n/a (needs 20 sessions)",
            "qqq": f"QQQ {'above' if row['qqq_above_vwap'] else 'below'} VWAP",
            "semis": f"{int(row['semis_above'])}/6 above VWAP: " + " ".join(t if v else t.lower() for t, v in semis.items()),
            "catalyst": cat or ("fund suspended" if self.guard.suspended else "none scheduled"),
        }
        with self.lock:
            nav = self.nav()
            budget = self.guard.risk_budget_left(self.open_risk())
            can, why = self.guard.can_enter(now)
            plans = {}
            for t in ("SOXL", "SOXX"):
                q = self.quotes.get(t)
                px = q["price"] if q and live else float(bars[t]["close"].iloc[-1])
                limit = round(px * (1 + cfg["execution"]["limit_buffer"]), 2)
                r = self.rules_for(t)
                cap = cfg["allocation"]["uncertain_SOXX"] if (uncertain and t == "SOXX") else cfg["allocation"][t]
                p = plan_trade(t, nav, limit, r.stop, r.target, cfg["risk"]["risk_per_trade"], cfg["risk"]["cost_allowance"],
                               cap, budget, cfg["execution"]["tick"])
                plans[t] = {"ticker": t, "entry": p.entry, "shares": p.shares, "value": p.value, "stop": p.stop,
                            "target": p.target, "planned_loss": p.planned_loss, "target_profit": p.target_profit,
                            "capped_by": p.cap, "stop_pct": r.stop, "target_pct": r.target,
                            "trail_trigger": r.trail_trigger, "trail": r.trail, "time_stop_min": r.time_stop_min}
            sx = bars[d["signal"]]
            day = sx.index[-1].date()
            today = sx[sx.index.date == day]
            f_today = feats[feats.index.date == day]
            self.strategy = {
                "updated": now.isoformat(timespec="seconds"), "bar_time": bar_t.isoformat(), "decision_time": dec_t.isoformat(),
                "live": bool(live), "window": window, "decision": res.decision, "score": res.score, "reason": res.reason,
                "required_points": cfg["signal"].get("required_points", 8),
                "checks": [{"key": k, "label": lb, "ok": bool(res.checks[k]), "detail": detail[k]} for k, lb in ITEMS],
                "rvol": rv, "uncertain": bool(uncertain), "regime": regime, "catalyst": cat,
                "fund_ok": can, "fund_block": why, "kill": self.kill,
                "proposal": plans.get(res.decision) if res.decision in plans else None, "plans": plans,
                "chart": {"day": day.isoformat(), "or_high": None if pd.isna(row["or_high"]) else float(row["or_high"]),
                          "or_low": None if pd.isna(row["or_low"]) else float(row["or_low"]),
                          "bars": [{"t": i.strftime("%H:%M"), "o": round(r_["open"], 2), "h": round(r_["high"], 2),
                                    "l": round(r_["low"], 2), "c": round(r_["close"], 2), "v": int(r_["volume"]),
                                    "vw": round(float(f_today.loc[i, "vwap"]), 3) if i in f_today.index else None}
                                   for i, r_ in today.iterrows()]},
                "sphere": {"sessions": _sphere_sessions(feats, cfg, self.cats, daily.get(d["vix"]))},
                "stored_sessions": int(len(set(sx.index.date))),
            }
            self.version += 1
        return self.strategy

    # ------------------------------------------------------------------ actions
    def preview(self, body: dict) -> dict:
        with self.lock:
            req = riskgate.OrderRequest.from_dict(body)
            return riskgate.check(self, req, self.now()).as_dict()

    def place_order(self, body: dict) -> dict:
        now = self.now()
        with self.lock:
            req = riskgate.OrderRequest.from_dict(body)
            g = riskgate.check(self, req, now)
            desc = f"{req.side.upper()} {req.qty or ''} {req.ticker} {req.type}" + (f" @ {req.limit:.2f}" if req.limit else "")
            if not g.ok:
                self.journal.log("reject", f"Blocked: {desc} - " + " | ".join(g.blocks), ts=now, ticker=req.ticker,
                                 side=req.side, qty=req.qty, price=req.limit, blocks=g.blocks, warnings=g.warnings)
                return {**g.as_dict(), "ok": False, "status": "blocked"}
            if g.warnings and not req.ack_warnings:
                return {**g.as_dict(), "ok": False, "status": "needs_ack"}
            px = self.quotes[req.ticker]["price"]
            stop = g.plan.get("stop") if req.side == "buy" else None
            rules = self.rules_for(req.ticker) if req.side == "buy" else None
            self.journal.log("order", f"{desc}" + (f" stop {stop:.2f}" if stop else "") +
                             (f" (warnings acknowledged: {'; '.join(g.warnings)})" if g.warnings else ""),
                             ts=now, ticker=req.ticker, side=req.side, qty=req.qty, price=req.limit or px,
                             stop=stop, target=req.target, plan=g.plan, warnings=g.warnings, note=req.reason)
            r = self.broker.place(req.ticker, req.side, req.qty, req.type, req.limit, px, now,
                                  req.reason or "manual ticket", stop, req.target, rules,
                                  strategy=req.ticker in ("SOXL", "SOXX"))
            if r.get("kind") == "fill":
                self._record_fill(r, now)
            else:
                self.journal.log("order", f"Working: {desc} (rests until marketable; day order)", ts=now,
                                 ticker=req.ticker, side=req.side, qty=req.qty, price=req.limit, order_id=r["id"])
            self._save()
            return {**g.as_dict(), "ok": True, "status": r.get("kind"), "result": r}

    def cancel_order(self, oid: str) -> dict | None:
        with self.lock:
            o = self.broker.cancel(oid)
            if o:
                self._record_fill(dict(o, kind="cancel", why="canceled by you"), self.now())
                self._save()
            return o

    def close_position(self, tk: str, reason="closed by you") -> dict:
        now = self.now()
        with self.lock:
            q = self.quotes.get(tk)
            if tk not in self.broker.positions():
                return {"ok": False, "error": f"no {tk} position"}
            if not q:
                return {"ok": False, "error": f"no price for {tk}"}
            f = self.broker.close(tk, q["price"], now, reason + ("" if self.clock.get("is_open") else
                                                                 " (market closed: paper fill at last price)"))
            self._record_fill(f, now)
            self._save()
            return {"ok": True, "fill": f}

    def flatten(self, reason="flatten all", now=None, _locked=False) -> list:
        now = now or self.now()
        with self.lock:
            out = []
            for o in list(self.broker.orders):
                self.broker.cancel(o["id"])
                self._record_fill(dict(o, kind="cancel", why=reason), now)
            for tk in list(self.broker.positions()):
                q = self.quotes.get(tk)
                px = q["price"] if q else self.broker.positions()[tk]["stops"].entry
                f = self.broker.close(tk, px, now, reason, self.broker.stop_slippage.get(tk, 0.0))
                f["kind"] = "exit"
                self._record_fill(f, now)
                out.append(f)
            if not _locked:
                self._save()
            return out

    def set_kill(self, engage: bool, flatten: bool = True) -> dict:
        now = self.now()
        with self.lock:
            fills = []
            if engage:
                self.kill = True
                self.journal.log("kill", "KILL SWITCH ON: new entries blocked" + (", flattening all" if flatten else ""), ts=now)
                self._desk_event(None, "Kill switch", "ON" + (": all positions flattened" if flatten else ""), priority="high")
                if flatten:
                    fills = self.flatten("kill switch", now)
            else:
                self.kill = False
                self.journal.log("kill", "Kill switch released", ts=now)
            self._save()
            return {"kill": self.kill, "fills": fills}

    def move_stop(self, tk: str, new: float) -> dict:
        now = self.now()
        with self.lock:
            ok, why, old = self.broker.raise_stop(tk, float(new))
            if not ok:
                self.journal.log("reject", f"Stop change refused for {tk}: {why}", ts=now, ticker=tk, price=new)
                return {"ok": False, "error": why}
            self._record_fill({"kind": "stop", "ticker": tk, "old": old, "new": float(new), "stage": "manual"}, now)
            self._save()
            return {"ok": True, "old": old, "new": float(new)}

    def add_watch(self, sym: str) -> list:
        s = dsym(ysym(sym))
        if not s or len(s) > 12 or not all(c.isalnum() or c in ".-^" for c in s):
            raise ValueError("invalid symbol")
        with self.lock:
            if s not in self.watchlist:
                self.watchlist.append(s)
                self.journal.log("settings", f"Watchlist + {s}", ts=self.now(), ticker=s)
                self._save()
        return self.watchlist

    def remove_watch(self, sym: str) -> list:
        s = dsym(ysym(sym))
        with self.lock:
            if s in self.watchlist:
                self.watchlist.remove(s)
                self.journal.log("settings", f"Watchlist - {s}", ts=self.now(), ticker=s)
                self._save()
        return self.watchlist

    def apply_preset(self, name: str) -> dict:
        p = self.lab.presets().get(name)
        if p is None:
            raise KeyError(name)
        cfg = L.apply(self.base_cfg, p["values"])
        with self.lock:
            self.cfg, self.preset = cfg, name
            self._apply_guard_limits()
            self.cats = CatalystCalendar.from_config(self.cfg.get("catalysts", {}))
            self.journal.log("preset", f"Live desk now uses preset '{name}'", ts=self.now(), values=p["values"])
            self._desk_event(None, "Preset", f"live desk now uses '{name}' (new trades only; open stops unchanged)")
            self._save()
        try:
            self.refresh_strategy()
        except Exception:
            pass
        return {"preset": name, "values": p["values"]}

    def reset_account(self) -> dict:
        with self.lock:
            if self.broker.positions():
                raise ValueError("flatten all positions before resetting the paper account")
            self.broker = self._new_broker()
            self.guard = self._new_guard()
            self._apply_guard_limits()
            self.session_date = None
            self.journal.log("system", f"Paper account reset to ${self.broker.cash:,.2f}", ts=self.now())
            self._save()
        return {"ok": True}

    def telegram(self) -> dict:
        tok = bool(os.environ.get("TELEGRAM_BOT_TOKEN"))
        chans = self.base_cfg.get("telegram", {}).get("channels", [])
        return {"configured": False, "bot_token": tok, "channels": chans,
                "status": "NOT CONFIGURED - waiting for the channels to read" if not chans else "configured (not polled yet)",
                "how": "Messages will be read as hints (pause, resume, catalyst HH:MM, block today, watch TICKER), "
                       "never as direct orders. Needs a Telegram bot token for groups you control, or your Telegram "
                       "API id/hash for channels you only joined.",
                "log": list(self.telegram_log)}

    def parse_telegram(self, text: str) -> dict:
        i = TG.parse(text)
        r = {"action": i.action, "arg": i.arg, "raw": i.raw[:300]}
        self.telegram_log.appendleft(dict(r, time=self.now().isoformat(timespec="seconds"), test=True))
        return r

    # ------------------------------------------------------------------ state for the UI
    def state(self) -> dict:
        with self.lock:
            now = self.now()
            nav = self.nav()
            g = self.guard
            expo = self._exposure()
            dd = max(0.0, 1 - nav / g.hwm) if g.hwm else 0.0
            can, why = g.can_enter(now)
            pos = []
            for tk, p in self.broker.positions().items():
                ss = p["stops"]
                px = self._px(tk) or ss.entry
                et = pd.Timestamp(ss.entry_time)
                held = int((now - et).total_seconds() // 60)
                pos.append({"ticker": tk, "qty": p["qty"], "entry": round(ss.entry, 4), "entry_time": et.isoformat(),
                            "last": round(px, 4), "value": round(px * p["qty"], 2),
                            "upl": round((px - ss.entry) * p["qty"], 2), "upl_pct": round(px / ss.entry - 1, 5),
                            "stop": round(ss.stop, 4), "stop_dist_pct": round(px / ss.stop - 1, 5) if ss.stop else None,
                            "target": round(ss.target, 4) if ss.rules.target < 9 else None, "highest": round(ss.highest, 4),
                            "stage": "trailing" if ss.trailing else ("breakeven" if ss.protected else "initial"),
                            "stop_history": ss.stop_history[-8:], "minutes_held": held,
                            "time_stop_min": ss.rules.time_stop_min if ss.rules.time_stop_min < 10 ** 6 else None,
                            "risk_to_stop": round(p["qty"] * max(0.0, px - ss.stop), 2),
                            "trail_trigger": round(ss.entry * (1 + ss.rules.trail_trigger), 4) if ss.rules.trail_trigger < 9 else None,
                            "breakeven_at": round(ss.entry * (1 + ss.rules.protect), 4) if ss.rules.protect < 9 else None})
            wl = []
            for s in self.watchlist:
                q = self.quotes.get(s)
                if q:
                    dp = q.get("display_price", q["price"])
                    pc = q.get("prev_close")
                    wl.append(dict(q, chg=(dp - pc) if pc else None, chg_pct=(dp / pc - 1) if pc else None))
                else:
                    wl.append({"symbol": s, "price": None, "session": "waiting"})
            types = [{"id": i, "label": lb, "key": k, "kind": kd, "muted": i in self.alert_settings["muted"],
                      "threshold": self.alert_settings["thresholds"].get(k) if k else None,
                      "today": self.alert_counts.get(i, 0), "muted_today": self.muted_counts.get(i, 0)}
                     for i, lb, k, kd in ALERT_TYPES]
            recent = self.journal.query(kind="order,fill,exit,reject,cancel,stop,risk,kill,preset", limit=14)
            return {
                "version": self.version, "now": now.isoformat(timespec="seconds"), "mode": self.broker.mode,
                "broker": self.broker.name, "preset": self.preset, "clock": self.clock,
                "data": {"provider": self.provider.name, "status": self.provider.status,
                         "age_sec": int(time.time() - self.provider.last_ok) if self.provider.last_ok else None,
                         "poll_seconds": self.cfg.get("office", {}).get("poll_seconds", 20), "loop_error": self.loop_error},
                "watchlist": wl,
                "account": {"nav": round(nav, 2), "cash": round(self.broker.cash, 2), "exposure": round(sum(expo.values()), 2),
                            "exposure_pct": round(sum(expo.values()) / nav, 4) if nav else 0,
                            "by_ticker": {k: round(v, 2) for k, v in expo.items()},
                            "start_nav": self.broker.start_cash, "total_return": round(nav / self.broker.start_cash - 1, 5),
                            "day_start_nav": round(g.day_start_nav, 2), "day_pnl": round(nav - g.day_start_nav, 2),
                            "day_pnl_pct": round(nav / g.day_start_nav - 1, 5) if g.day_start_nav else 0,
                            "hwm": round(g.hwm, 2), "drawdown": round(dd, 5), "realized_nav": round(g.nav, 2),
                            "realized_total": round(self.broker.realized, 2), "open_risk": round(self.open_risk(), 2)},
                "fund": {"can_enter": can and not self.kill, "why": "kill switch on" if self.kill else why,
                         "trades_today": g.trades_today, "max_trades": g.max_trades, "losses_today": g.losses_today,
                         "max_losses": g.max_losses, "stopped_for_day": g.stopped_for_day, "paused": g.pause_left > 0,
                         "suspended": g.suspended, "daily_loss_limit": g.daily_loss_limit,
                         "daily_loss_limit_usd": round(g.day_start_nav * g.daily_loss_limit, 2),
                         "risk_budget_left": round(g.risk_budget_left(self.open_risk()), 2),
                         "risk_per_trade": g.risk_per_trade, "risk_per_trade_usd": round(nav * g.risk_per_trade, 2),
                         "dd_review": g.dd_review, "dd_suspend": g.dd_suspend,
                         "max_open_positions": self.cfg["risk"].get("max_open_positions", 1)},
                "kill": self.kill, "positions": pos, "orders": self.broker.working_orders(),
                "strategy": self.strategy,
                "alerts": {"feed": list(self.feed)[:80], "types": types, "settings": self.alert_settings,
                           "today_total": sum(self.alert_counts.values()), "muted_total": sum(self.muted_counts.values()),
                           "push": self.push_status(), "push_log": list(self.push_log)[:5]},
                "telegram": self.telegram(), "recent": recent, "watchboard": self.board.payload(),
            }

    # ------------------------------------------------------------------ background loop
    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self.board.start()

        def run():
            while not self._stop.is_set():
                t0 = time.time()
                try:
                    self.tick()
                    self.loop_error = ""
                except Exception as e:      # keep the office alive; show the error in the header
                    self.loop_error = f"{type(e).__name__}: {e}"[:300]
                oc = self.cfg.get("office", {})
                wait = oc.get("poll_seconds", 20) if self.clock.get("is_open") else oc.get("closed_poll_seconds", 120)
                self._stop.wait(max(1.0, wait - (time.time() - t0)))
        self._thread = threading.Thread(target=run, daemon=True, name="office-loop")
        self._thread.start()

    def stop(self):
        self._stop.set()
        self.board.stop()
