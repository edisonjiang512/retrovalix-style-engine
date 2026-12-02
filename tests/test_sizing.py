import pytest

from desk.risk.sizing import plan_trade, position_value


def test_spec_soxl_formula_23809_52():
    assert round(position_value(100_000, 0.005, 0.02, 0.001), 2) == 23809.52


def test_spec_calculator_538_shares():
    p = plan_trade("SOXL", 100_000, 44.245, 0.02, 0.04, 0.005, 0.001, alloc_cap=0.238095)
    assert p.shares == 538
    assert p.value == pytest.approx(23803.81, abs=0.005)
    assert p.stop == 43.36 and p.target == 46.01
    assert p.planned_loss == pytest.approx(499.88, abs=0.005)
    assert p.target_profit == pytest.approx(928.35, abs=0.005)


def test_soxx_capped_by_40pct_allocation():
    p = plan_trade("SOXX", 100_000, 100.0, 0.01, 0.02, 0.005, 0.001, alloc_cap=0.40)
    assert p.raw_value == pytest.approx(45454.55, abs=0.01)
    assert p.cap == "allocation" and p.shares == 400


def test_daily_risk_budget_caps_size():
    p = plan_trade("SOXL", 100_000, 50.0, 0.02, 0.04, 0.005, 0.001, alloc_cap=0.238095, risk_budget_left=210.0)
    assert p.cap == "daily_budget"
    assert p.shares * 50 * 0.021 <= 210.0 + 1e-9
    assert plan_trade("SOXL", 100_000, 50.0, 0.02, 0.04, risk_budget_left=0).shares == 0
