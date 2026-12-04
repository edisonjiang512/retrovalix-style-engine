"""Stubs for the paid / broker market-data feeds. They reserve the seam and the environment keys.

Each is "enabled" in the UI once its keys are set, but none is wired yet: fetching raises
SourceUnavailable until the connector is written. To wire one, implement `fetch_intraday` and
`fetch_history` to return OHLCV frames (see base.py) and set `wired = True`.

  AlpacaSource   env ALPACA_KEY_ID + ALPACA_SECRET_KEY   GET https://data.alpaca.markets/v2/stocks/bars
                 (timeframe=1Min, feed=iex free / sip paid; real-time on the paid SIP feed)
  PolygonSource  env POLYGON_API_KEY                      GET https://api.polygon.io/v2/aggs/ticker/{t}/range/1/minute/...
  BrokerSource   env BROKER_API_KEY                       the fund's trading platform, once chosen
"""
from __future__ import annotations

from .base import MarketDataSource, SourceUnavailable


class _Stub(MarketDataSource):
    wired = False

    def _nope(self):
        raise SourceUnavailable(f"{self.label} connector is a stub (not wired yet). Switch the source back to Yahoo Finance.")

    def fetch_intraday(self, symbols, days=5):
        self._nope()

    def fetch_history(self, symbol, range_key):
        self._nope()


class AlpacaSource(_Stub):
    key = "alpaca"
    label = "Alpaca"
    delayed = False
    delay_note = "real-time on the paid SIP feed; the free IEX feed covers one exchange"
    env_keys = ("ALPACA_KEY_ID", "ALPACA_SECRET_KEY")


class PolygonSource(_Stub):
    key = "polygon"
    label = "Polygon.io"
    delayed = False
    delay_note = "real-time on paid plans; the free plan is end-of-day / 15-min delayed"
    env_keys = ("POLYGON_API_KEY",)


class BrokerSource(_Stub):
    key = "broker"
    label = "Broker feed"
    delayed = False
    delay_note = "the fund's trading platform (not connected: paper only)"
    env_keys = ("BROKER_API_KEY",)
