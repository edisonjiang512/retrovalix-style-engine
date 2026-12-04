"""Strategy lab: editable parameters, background backtests on stored data, named presets."""
from __future__ import annotations

import json
import os
import threading
import time
import uuid

import pandas as pd

from .. import config as C
from ..backtest import run_backtest
from ..metrics import summarize

# key, label, kind, group, help.  kind: pct (stored as fraction), num, int, bool, time, choice:<a|b>
PARAMS = [
    ("risk.risk_per_trade", "Risk per trade", "pct", "Risk", "Share of NAV lost if the stop is hit (spec 0.5%)"),
    ("risk.daily_loss_limit", "Daily loss limit", "pct", "Risk", "Exit and stop for the day (spec 1%)"),
    ("risk.max_trades_per_day", "Max trades / day", "int", "Risk", "spec 2"),
    ("risk.dd_review", "Drawdown: pause & review", "pct", "Risk", "spec 3% below high-water mark"),
    ("risk.dd_suspend", "Drawdown: suspend", "pct", "Risk", "spec 5%"),
    ("risk.stop_scaler", "Dynamic stops", "choice:none|drawdown|exposure", "Risk", "tighten stops with drawdown / exposure"),
    ("signal.required_points", "Checklist points for SOXL", "int", "Signal", "of 8 (time + catalyst always required)"),
    ("signal.rvol_strong", "RVOL for SOXL", "num", "Signal", "x normal volume (spec 1.5)"),
    ("signal.rvol_moderate", "RVOL for SOXX fallback", "num", "Signal", "x normal volume (99 = no SOXX fallback)"),
    ("signal.semis_min_strong", "Semis above VWAP", "int", "Signal", "of 6 (spec 4)"),
    ("signal.reentry_requires_new_high", "Re-entry needs new high", "bool", "Signal", "close above the high since last entry"),
    ("stops.SOXL.stop", "SOXL stop", "pct", "Stops", "below entry (spec 2%)"),
    ("stops.SOXL.trail_trigger", "SOXL trail starts at", "pct", "Stops", "gain (spec 3%)"),
    ("stops.SOXL.trail", "SOXL trail distance", "pct", "Stops", "below the high (spec 1%)"),
    ("stops.SOXL.target", "SOXL target", "pct", "Stops", "spec 4%"),
    ("stops.SOXL.time_stop_min", "SOXL time stop", "int", "Stops", "minutes (spec 45)"),
    ("stops.SOXX.stop", "SOXX stop", "pct", "Stops", "spec 1%"),
    ("stops.SOXX.trail", "SOXX trail distance", "pct", "Stops", "spec 0.5%"),
    ("stops.SOXX.target", "SOXX target", "pct", "Stops", "spec 2%"),
    ("stops.SOXX.time_stop_min", "SOXX time stop", "int", "Stops", "minutes (spec 45)"),
    ("schedule.no_trade_until", "First entry time", "time", "Windows", "ET (spec 10:00)"),
    ("schedule.primary_end", "Primary window ends", "time", "Windows", "ET (spec 11:30)"),
    ("schedule.midday_end", "Midday window ends", "time", "Windows", "ET (spec 13:30)"),
    ("schedule.entry_cutoff_before_close_min", "Entry cutoff", "int", "Windows", "minutes before close (spec 60)"),
    ("schedule.flat_before_close_min", "Flat by", "int", "Windows", "minutes before close (spec 15)"),
    ("schedule.midday_trading", "Trade midday at all", "bool", "Windows", "false = midday is monitor-only"),
    ("schedule.midday_requires_strong", "Midday: 8/8 only", "bool", "Windows", "no SOXX fallback midday"),
]
KEYS = [p[0] for p in PARAMS]


def get(cfg: dict, key: str):
    node = cfg
    for k in key.split("."):
        node = node[k]
    return node


def to_overrides(values: dict) -> list[str]:
    out = []
    for k, v in values.items():
        if k not in KEYS:
            raise ValueError(f"unknown parameter {k}")
        if isinstance(v, bool):
            v = "true" if v else "false"
        out.append(f"{k}={v}")
    return out


def apply(base: dict, values: dict) -> dict:
    cfg = C.apply_overrides(base, to_overrides(values))
    _validate(cfg)
    return cfg


def _validate(cfg):
    r = cfg["risk"]
    if not (0 < r["risk_per_trade"] <= 0.05):
        raise ValueError("risk per trade must be between 0 and 5%")
    if not (0 < r["daily_loss_limit"] <= 0.2):
        raise ValueError("daily loss limit must be between 0 and 20%")
    for t in ("SOXL", "SOXX"):
        s = cfg["stops"][t]
        if not (0 < s["stop"] < 0.5):
            raise ValueError(f"{t} stop must be between 0 and 50%")
    if not (1 <= cfg["signal"]["required_points"] <= 8):
        raise ValueError("checklist points must be 1-8")
    if cfg["risk"]["stop_scaler"] not in ("none", "drawdown", "exposure"):
        raise ValueError("dynamic stops must be none, drawdown or exposure")


def param_table(base: dict, active: dict) -> list[dict]:
    return [{"key": k, "label": lb, "kind": kind, "group": grp, "help": h, "baseline": get(base, k),
             "active": get(active, k)} for k, lb, kind, grp, h in PARAMS]


class Lab:
    def __init__(self, base_cfg: dict, data_dir: str, loader):
        self.base = base_cfg
        self.loader = loader            # () -> (bars, daily)
        self.jobs: dict[str, dict] = {}
        self.path = os.path.join(data_dir, "presets.json")
        self._lock = threading.Lock()
        self._baseline = None

    # ---------- presets ----------
    def presets(self) -> dict:
        p = {"baseline": {"values": {}, "note": "config.toml as written (spec settings)", "builtin": True}}
        if os.path.exists(self.path):
            with open(self.path) as f:
                p.update(json.load(f))
        return p

    def save_preset(self, name: str, values: dict, note: str = "", result: dict | None = None) -> dict:
        name = name.strip()
        if not name or name == "baseline" or len(name) > 40:
            raise ValueError("pick a preset name (not 'baseline', max 40 characters)")
        apply(self.base, values)        # validates
        p = {k: v for k, v in self.presets().items() if not v.get("builtin")}
        p[name] = {"values": values, "note": note[:200], "saved": pd.Timestamp.now(tz="America/New_York").isoformat(timespec="seconds"),
                   "result": result}
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open(self.path, "w") as f:
            json.dump(p, f, indent=2, default=str)
        return p[name]

    def delete_preset(self, name: str) -> bool:
        p = {k: v for k, v in self.presets().items() if not v.get("builtin")}
        if name not in p:
            return False
        p.pop(name)
        with open(self.path, "w") as f:
            json.dump(p, f, indent=2, default=str)
        return True

    # ---------- backtests ----------
    def _run(self, values: dict) -> dict:
        cfg = apply(self.base, values)
        bars, daily = self.loader()
        res = run_backtest(bars, cfg, daily.get(cfg["data"]["vix"]))
        sm = summarize(res, cfg["risk"]["starting_capital"])
        eq = res.equity
        t0 = res.signals[res.signals["rvol"].notna()].index[0] if len(res.signals) else None
        if t0 is not None:
            eq = eq[eq.index >= t0]
        daily_eq = eq.groupby(eq.index.date).last()
        keys = ["period", "sessions", "end_nav", "net_return", "max_drawdown", "trades", "trades_per_month", "win_rate",
                "avg_win", "avg_loss", "avg_win_pct", "avg_loss_pct", "profit_factor", "total_costs",
                "buy_hold_SOXX", "buy_hold_SOXL", "days_with_8of8", "exit_reasons", "by_ticker"]
        trades = []
        if len(res.trades):
            cols = ["entry_time", "ticker", "shares", "entry_price", "exit_time", "actual_exit", "exit_reason",
                    "net_profit", "return_pct", "window", "checklist_score"]
            trades = res.trades[cols].to_dict("records")
        return {"summary": {k: sm.get(k) for k in keys},
                "equity": [{"t": str(k), "nav": round(float(v), 2)} for k, v in daily_eq.items()],
                "equity_intraday": [{"t": k.isoformat(), "nav": round(float(v), 2)} for k, v in eq.iloc[::3].items()],
                "trades": trades}

    def baseline(self) -> dict:
        with self._lock:
            if self._baseline is None:
                self._baseline = self._run({})
            return self._baseline

    def submit(self, values: dict, label: str = "") -> str:
        apply(self.base, values)        # validate before queueing
        jid = uuid.uuid4().hex[:8]
        self.jobs[jid] = {"id": jid, "status": "running", "values": values, "label": label, "started": time.time()}

        def work():
            try:
                r = self._run(values)
                self.jobs[jid].update(status="done", result=r, seconds=round(time.time() - self.jobs[jid]["started"], 2))
            except Exception as e:      # surfaced in the UI
                self.jobs[jid].update(status="error", error=str(e))
        threading.Thread(target=work, daemon=True).start()
        return jid
