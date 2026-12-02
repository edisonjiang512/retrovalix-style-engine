"""Spec s.10 valuation research alerts. NO fundamentals are built in.

Fair value = normalized forward EPS x justified P/E. You enter bear/base/bull fair values per
ticker in config.toml [valuation.fair_values]; this module only compares them with price.
These are research alerts, not purchases.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ValuationAlert:
    ticker: str
    rule: str
    level: float
    price: float
    message: str


def fair_value(normalized_forward_eps: float, justified_pe: float) -> float:
    return normalized_forward_eps * justified_pe


def potential_upside(fair: float, price: float) -> float:
    return fair / price - 1


def levels(base: float, v: dict) -> dict:
    return {"attractive": base * v["attractive"], "high_priority": base * v["high_priority"],
            "approaching": base * v["approaching"]}


def check(ticker: str, price: float, fv: dict, v: dict, day_change: float | None = None) -> list[ValuationAlert]:
    base = float(fv.get("base") or 0)
    out: list[ValuationAlert] = []
    if base > 0:
        lv = levels(base, v)
        if price < lv["high_priority"]:
            out.append(ValuationAlert(ticker, "High-priority research", lv["high_priority"], price,
                                      f"price {price:.2f} below 75% of base fair value {base:.2f}"))
        elif price < lv["attractive"]:
            out.append(ValuationAlert(ticker, "Attractive entry candidate", lv["attractive"], price,
                                      f"price {price:.2f} below 85% of base fair value {base:.2f}"))
        if price >= lv["approaching"]:
            out.append(ValuationAlert(ticker, "Approaching fair value", lv["approaching"], price,
                                      f"price {price:.2f} at/above 95% of base fair value {base:.2f}"))
    eps, prev = float(fv.get("forward_eps") or 0), float(fv.get("prior_forward_eps") or 0)
    if eps > 0 and prev > 0 and eps / prev - 1 <= -v["eps_cut"]:
        out.append(ValuationAlert(ticker, "Fundamental deterioration", prev, eps,
                                  f"forward EPS {prev:.2f} -> {eps:.2f} ({eps / prev - 1:+.1%})"))
    if day_change is not None and abs(day_change) >= 0.05:
        out.append(ValuationAlert(ticker, "Exceptional price movement", 0.05, price, f"{day_change:+.2%} today"))
    return out


def scan(prices: dict[str, float], cfg: dict, day_changes: dict | None = None) -> list[ValuationAlert]:
    v = cfg["valuation"]
    out = []
    for tk, fv in v.get("fair_values", {}).items():
        if tk in prices:
            out += check(tk, prices[tk], fv, v, (day_changes or {}).get(tk))
    return out
