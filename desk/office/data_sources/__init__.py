"""Pluggable market-data sources for the Watchlist tab (see base.py for the interface)."""
from __future__ import annotations

import os

from .base import COLS, RANGES, MarketDataSource, SourceUnavailable, TTLCache, tidy
from .cache_source import CacheSource
from .stubs import AlpacaSource, BrokerSource, PolygonSource
from .yahoo import YahooSource

REGISTRY = {c.key: c for c in (YahooSource, AlpacaSource, PolygonSource, BrokerSource, CacheSource)}
DEFAULT_SOURCE = "yahoo"


def build_source(key: str, **kw) -> MarketDataSource:
    """Instantiate a source by key (yahoo, alpaca, polygon, broker, cache)."""
    try:
        cls = REGISTRY[key]
    except KeyError:
        raise ValueError(f"unknown data source '{key}' (choose from {', '.join(REGISTRY)})")
    return cls(**kw) if cls is CacheSource else cls()


def source_statuses(env=None, include_cache: bool = False) -> list[dict]:
    env = os.environ if env is None else env
    out = []
    for k, cls in REGISTRY.items():
        if k == "cache" and not include_cache:
            continue
        out.append((cls() if cls is not CacheSource else cls()).status(env))
    return out
