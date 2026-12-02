import os

import pytest

from desk.config import load

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.mark.skipif(not os.path.exists(os.path.join(HERE, "data_cache", "5m", "SOXX.csv")), reason="run `desk fetch`")
def test_backtest_on_cached_data_respects_rules():
    from desk.cli import load_all
    from desk.backtest import run_backtest
    cfg = load(os.path.join(HERE, "config.toml"))
    cfg["data"]["cache_dir"] = os.path.join(HERE, "data_cache")
    bars, daily = load_all(cfg)
    res = run_backtest(bars, cfg, daily.get("^VIX"))
    tr = res.trades
    if len(tr):
        assert tr.groupby("date").size().max() <= 2
        assert (tr.planned_loss <= 0.005 * 110_000).all()
        assert (tr.exit_time.str[11:] <= "15:45").all()
        assert (tr.entry_time.str[11:] >= "10:00").all()
        assert (tr.entry_time.str[11:] < "15:00").all()
