"""Spec s.7 exit engine for one long position. Stops only ever move up.

Sequence (SOXL defaults): -2% protective stop; at +2% raise the stop to entry + costs; at +3%
trail 1% below the highest price (never lowering the stop); +4% take profit; 45-minute time stop
if the gain is below 0.5%. Reversal exits (SOXX VWAP / breakout level) and the 3:45 flat rule
are signalled by the backtester / live desk via `exit_now`.

Dynamic stops (Ed's request): a StopScaler can tighten the rules from portfolio state
(drawdown, correlated exposure). Because the stop is a ratchet, a scaler can only ever tighten.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

import pandas as pd


@dataclass(frozen=True)
class StopRules:
    stop: float
    protect: float
    trail_trigger: float
    trail: float
    target: float
    time_stop_min: int
    time_stop_min_gain: float

    @classmethod
    def from_config(cls, d: dict) -> "StopRules":
        return cls(**{k: d[k] for k in cls.__dataclass_fields__})


# ---------- dynamic stop hooks ----------
@dataclass
class PortfolioState:
    nav: float
    hwm: float
    day_start_nav: float
    open_exposure: dict = field(default_factory=dict)   # ticker -> $ value
    correlations: dict = field(default_factory=dict)     # (a, b) -> rho, optional

    @property
    def drawdown(self) -> float:
        return 0.0 if self.hwm <= 0 else max(0.0, 1 - self.nav / self.hwm)


class StopScaler:
    """Identity scaler. Subclass and override `scale` to make stops move with the portfolio."""
    name = "none"

    def scale(self, ticker: str, rules: StopRules, state: PortfolioState) -> StopRules:
        return rules


class DrawdownStopScaler(StopScaler):
    """Example: tighten stop/trail linearly as drawdown from HWM grows (down to `floor` x at `at_dd`)."""
    name = "drawdown"

    def __init__(self, at_dd: float = 0.05, floor: float = 0.5):
        self.at_dd, self.floor = at_dd, floor

    def scale(self, ticker, rules, state):
        k = 1 - (1 - self.floor) * min(1.0, state.drawdown / self.at_dd)
        return replace(rules, stop=rules.stop * k, trail=rules.trail * k)


class ExposureStopScaler(StopScaler):
    """Example: tighten when other open positions are correlated with this ticker."""
    name = "exposure"

    def __init__(self, floor: float = 0.5):
        self.floor = floor

    def scale(self, ticker, rules, state):
        corr_exp = sum(v * state.correlations.get((ticker, t), 1.0 if t != ticker else 0.0)
                       for t, v in state.open_exposure.items() if t != ticker)
        frac = min(1.0, corr_exp / state.nav) if state.nav else 0.0
        k = 1 - (1 - self.floor) * frac
        return replace(rules, stop=rules.stop * k, trail=rules.trail * k)


def make_scaler(name: str) -> StopScaler:
    return {"none": StopScaler, "drawdown": DrawdownStopScaler, "exposure": ExposureStopScaler}[name]()


# ---------- position stop state ----------
@dataclass
class ExitFill:
    price: float
    reason: str
    stop_ref: float | None = None   # stop price that triggered, for slippage stats


@dataclass
class StopState:
    entry: float
    entry_time: pd.Timestamp
    rules: StopRules
    cost: float = 0.001
    tick: float = 0.01
    stop: float = 0.0
    highest: float = 0.0
    protected: bool = False
    trailing: bool = False
    stop_history: list = field(default_factory=list)

    def __post_init__(self):
        self.stop = round(self.entry * (1 - self.rules.stop), 4)
        self.highest = self.entry
        self.stop_history.append(self.stop)

    @property
    def target(self) -> float:
        return self.entry * (1 + self.rules.target)

    def raise_stop(self, new: float) -> None:
        if new > self.stop:          # never lower a stop
            self.stop = new
            self.stop_history.append(new)

    def check_bar(self, o: float, h: float, l: float, slip: float = 0.0) -> ExitFill | None:
        """Intrabar exits with the stop in force at the start of the bar.

        Conservative ordering: if a bar touches both the stop and the target, assume the stop.
        Gaps through the stop fill at the open.
        """
        if l <= self.stop:
            px = min(o, self.stop) * (1 - slip)
            return ExitFill(px, "trailing stop" if self.trailing else
                            ("breakeven stop" if self.protected else "protective stop"), self.stop)
        if h >= self.target:
            return ExitFill(max(o, self.target) if o >= self.target else self.target, "profit target")
        return None

    def update_after_bar(self, h: float) -> None:
        """Ratchet the stop using this bar's high (applies from the next bar)."""
        self.highest = max(self.highest, h)
        gain = self.highest / self.entry - 1
        if gain >= self.rules.protect:
            self.protected = True
            self.raise_stop(round(self.entry * (1 + self.cost), 4))
        if gain >= self.rules.trail_trigger:
            self.trailing = True
            self.raise_stop(round(self.highest * (1 - self.rules.trail), 4))

    def time_stop_due(self, now: pd.Timestamp, close: float) -> bool:
        if now - self.entry_time < pd.Timedelta(minutes=self.rules.time_stop_min):
            return False
        return close / self.entry - 1 < self.rules.time_stop_min_gain
