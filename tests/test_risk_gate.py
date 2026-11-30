"""Tests for Position Sizer, Drawdown Circuit Breaker, and Pre-Trade Discipline Gate."""

from idx_os.market_regime import MarketRegimeReport
from idx_os.risk_gate import (
    compute_position_size,
    evaluate_drawdown_circuit_breaker,
    evaluate_pre_trade_gate,
)


def _mock_regime(regime: str) -> MarketRegimeReport:
    return MarketRegimeReport(
        as_of_date="2026-11-25",
        universe_count=28,
        pct_above_sma20=65.0 if regime == "RISK_ON" else 25.0,
        pct_above_sma50=70.0 if regime == "RISK_ON" else 25.0,
        pct_above_sma200=60.0 if regime == "RISK_ON" else 30.0,
        jkse_close=7400.0,
        jkse_sma50=7200.0 if regime == "RISK_ON" else 7600.0,
        jkse_sma200=7100.0,
        jkse_above_sma50=regime == "RISK_ON",
        jkse_above_sma200=True,
        distribution_days_25d=1 if regime == "RISK_ON" else 6,
        regime=regime,
        max_equity_exposure_pct=80 if regime == "RISK_ON" else 30,
        core_allocation_pct=50 if regime == "RISK_ON" else 25,
        satellite_allocation_pct=30 if regime == "RISK_ON" else 5,
        cash_floor_pct=20 if regime == "RISK_ON" else 70,
        rationale=["test"],
    )


def test_circuit_breaker_tiers():
    assert evaluate_drawdown_circuit_breaker(98_000_000, 100_000_000).state == "NORMAL"
    caution = evaluate_drawdown_circuit_breaker(93_000_000, 100_000_000)
    assert caution.state == "CAUTION"
    assert caution.risk_multiplier == 0.5
    halt = evaluate_drawdown_circuit_breaker(89_000_000, 100_000_000)
    assert halt.state == "HALT"
    assert halt.allow_new_satellite is False


def test_position_sizer_respects_idx_ticks_and_risk():
    plan = compute_position_size(
        ticker="BBCA",
        entry_price=9500,
        stop_loss=9000,
        take_profit=10500,
        capital_idr=100_000_000,
        base_risk_pct=0.01,
    )
    assert plan is not None
    assert plan.entry_price == 9500
    assert plan.stop_loss == 9000
    assert plan.rr_ratio == 2.0
    # 1% of 100M = 1M; risk per lot = 500 * 100 = 50,000 -> 20 lots
    assert plan.recommended_lots == 20
    assert plan.actual_risk_idr == 1_000_000.0


def test_gate_blocks_acute_liquidity_and_defensive_satellite():
    bad_fund = {
        "ticker": "WSKT",
        "listing_status": "ACTIVE",
        "flag_acute_liquidity": 1,
        "flag_accrual_divergence": 0,
        "cash_coverage_ratio": "0.05",
        "period_end_date": "2025-12-31",
    }
    res = evaluate_pre_trade_gate(
        ticker="WSKT",
        entry_price=250,
        stop_loss=230,
        take_profit=300,
        book="SATELLITE",
        thesis="Test bounce",
        regime_report=_mock_regime("DEFENSIVE"),
        fundamental=bad_fund,
    )
    assert res.decision == "BLOCKED"
    assert any("DEFENSIVE" in b for b in res.blocks)
    assert any("FLAG_ACUTE_LIQUIDITY" in b for b in res.blocks)


def test_gate_approves_healthy_core_in_risk_on():
    good_fund = {
        "ticker": "BBCA",
        "listing_status": "ACTIVE",
        "flag_acute_liquidity": 0,
        "flag_accrual_divergence": 0,
        "cash_coverage_ratio": "2.5",
        "period_end_date": "2025-12-31",
    }
    res = evaluate_pre_trade_gate(
        ticker="BBCA",
        entry_price=9500,
        stop_loss=9000,
        take_profit=10500,
        book="CORE",
        thesis="Core banking kas kuat",
        regime_report=_mock_regime("RISK_ON"),
        fundamental=good_fund,
    )
    assert res.decision == "APPROVED"
    assert res.sizing is not None
    assert res.sizing.recommended_lots == 20


def test_gate_blocks_when_portfolio_satellite_cap_exceeded():
    good_fund = {
        "ticker": "TLKM",
        "listing_status": "ACTIVE",
        "flag_acute_liquidity": 0,
        "flag_accrual_divergence": 0,
        "cash_coverage_ratio": "1.5",
        "period_end_date": "2025-12-31",
    }
    # RISK_ON allows 30% Satellite max; already 25% open -> adding ~19M (19%) pushes to 44% -> BLOCKED
    p_state = {
        "current_equity_idr": 100_000_000.0,
        "peak_equity_idr": 100_000_000.0,
        "open_core_idr": 0.0,
        "open_satellite_idr": 25_000_000.0,
        "open_total_idr": 25_000_000.0,
    }
    res = evaluate_pre_trade_gate(
        ticker="TLKM",
        entry_price=3000,
        stop_loss=2850,
        take_profit=3300,
        book="SATELLITE",
        thesis="Breakout",
        regime_report=_mock_regime("RISK_ON"),
        fundamental=good_fund,
        portfolio_state=p_state,
    )
    assert res.decision == "BLOCKED"
    assert any("Eksposur buku SATELLITE" in b for b in res.blocks)


def test_gate_warns_on_stale_ohlcv():
    import pandas as pd

    stale_df = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-11-01", "2026-11-02"]),
            "open": [9400.0, 9450.0],
            "high": [9550.0, 9550.0],
            "low": [9350.0, 9400.0],
            "close": [9500.0, 9500.0],
            "volume": [1_000_000.0, 1_100_000.0],
        }
    )
    good_fund = {
        "ticker": "BBCA",
        "listing_status": "ACTIVE",
        "flag_acute_liquidity": 0,
        "flag_accrual_divergence": 0,
        "cash_coverage_ratio": "2.5",
        "period_end_date": "2025-12-31",
    }
    res = evaluate_pre_trade_gate(
        ticker="BBCA",
        entry_price=9500,
        stop_loss=9000,
        take_profit=10500,
        book="CORE",
        thesis="Core",
        regime_report=_mock_regime("RISK_ON"),
        fundamental=good_fund,
        ohlcv_df=stale_df,
        reference_date="2026-11-27",
    )
    assert res.decision == "WARN"
    assert any("berumur" in w for w in res.warnings)

