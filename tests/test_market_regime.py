"""Tests for IDX Market Regime & Exposure Coach."""

import numpy as np
import pandas as pd

from idx_os.market_regime import analyze_market_regime, count_distribution_days


def _make_series(start_price: float, end_price: float, n: int = 220, spike_dist: bool = False) -> pd.DataFrame:
    dates = pd.bdate_range("2025-01-01", periods=n)
    closes = np.linspace(start_price, end_price, n)
    volumes = np.full(n, 1_000_000.0)
    if spike_dist:
        for idx in range(n - 12, n, 2):
            closes[idx] = closes[idx - 1] * 0.99
            volumes[idx] = volumes[idx - 1] * 1.5
    return pd.DataFrame(
        {
            "date": dates,
            "open": closes,
            "high": closes * 1.01,
            "low": closes * 0.99,
            "close": closes,
            "volume": volumes,
        }
    )


def test_regime_risk_on():
    universe = {
        "IDX_JKSE": _make_series(6800, 7500),
        "BBCA": _make_series(8000, 9500),
        "BBRI": _make_series(4000, 4800),
        "TLKM": _make_series(3000, 3400),
    }
    rep = analyze_market_regime(universe=universe)
    assert rep.regime == "RISK_ON"
    assert rep.pct_above_sma50 == 100.0
    assert rep.jkse_above_sma50 is True
    assert rep.max_equity_exposure_pct == 80


def test_regime_defensive_when_breadth_weak_and_distribution_high():
    universe = {
        "IDX_JKSE": _make_series(7500, 6700, spike_dist=True),
        "BBCA": _make_series(9500, 8200),
        "BBRI": _make_series(4800, 3900),
        "TLKM": _make_series(3400, 2800),
    }
    rep = analyze_market_regime(universe=universe)
    assert rep.regime == "DEFENSIVE"
    assert rep.pct_above_sma50 == 0.0
    assert rep.max_equity_exposure_pct == 30
    assert rep.satellite_allocation_pct == 5
    assert count_distribution_days(universe["IDX_JKSE"]) >= 5
