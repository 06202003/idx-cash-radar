"""Tests for Trade Memory, Closing, and Weekly Postmortem Digest."""

import pytest

from idx_os.market_regime import MarketRegimeReport
from idx_os.risk_gate import evaluate_pre_trade_gate
from idx_os.trade_memory import (
    close_trade,
    generate_weekly_digest,
    get_portfolio_state,
    list_trades,
    log_trade_entry,
    set_initial_capital,
)


def _risk_on_regime() -> MarketRegimeReport:
    return MarketRegimeReport(
        as_of_date="2026-11-25",
        universe_count=28,
        pct_above_sma20=70.0,
        pct_above_sma50=70.0,
        pct_above_sma200=65.0,
        jkse_close=7500.0,
        jkse_sma50=7200.0,
        jkse_sma200=7000.0,
        jkse_above_sma50=True,
        jkse_above_sma200=True,
        distribution_days_25d=1,
        regime="RISK_ON",
        max_equity_exposure_pct=80,
        core_allocation_pct=50,
        satellite_allocation_pct=30,
        cash_floor_pct=20,
        rationale=["test"],
    )


def test_log_close_and_weekly_digest(tmp_path):
    db_file = tmp_path / "memory.db"
    fund = {
        "ticker": "BBCA",
        "listing_status": "ACTIVE",
        "flag_acute_liquidity": 0,
        "flag_accrual_divergence": 0,
        "cash_coverage_ratio": "3.0",
        "period_end_date": "2025-12-31",
    }
    gate = evaluate_pre_trade_gate(
        ticker="BBCA",
        entry_price=9500,
        stop_loss=9000,
        take_profit=10500,
        book="CORE",
        thesis="Kas kuat",
        regime_report=_risk_on_regime(),
        fundamental=fund,
    )
    trade_id = log_trade_entry(gate, thesis="Kas kuat", entry_date="2026-11-20", db_path=db_file)
    assert len(list_trades(status="OPEN", db_path=db_file)) == 1

    closed = close_trade(
        trade_id=trade_id,
        exit_price=10500,
        exit_date="2026-11-26",
        exit_reason="TP",
        postmortem_note="Disiplin ikut target",
        db_path=db_file,
    )
    assert closed["status"] == "CLOSED"
    assert closed["r_multiple"] == 2.0
    assert closed["pnl_idr"] == 2_000_000.0

    dig = generate_weekly_digest(days=7, as_of_date="2026-11-27", db_path=db_file)
    assert dig["closed_count"] == 1
    assert dig["win_rate_pct"] == 100.0
    assert dig["avg_r_multiple"] == 2.0
    assert dig["total_pnl_idr"] == 2_000_000.0


def test_blocked_trade_cannot_be_logged(tmp_path):
    db_file = tmp_path / "memory.db"
    bad_fund = {
        "ticker": "WSKT",
        "listing_status": "SUSPENDED",
        "flag_acute_liquidity": 1,
        "flag_accrual_divergence": 0,
    }
    gate = evaluate_pre_trade_gate(
        ticker="WSKT",
        entry_price=250,
        regime_report=_risk_on_regime(),
        fundamental=bad_fund,
    )
    assert gate.decision == "BLOCKED"
    with pytest.raises(ValueError):
        log_trade_entry(gate, db_path=db_file)


def test_portfolio_state_tracks_equity_peak_and_drawdown(tmp_path):
    db_file = tmp_path / "memory.db"
    st0 = set_initial_capital(100_000_000.0, db_path=db_file)
    assert st0["current_equity_idr"] == 100_000_000.0
    assert st0["drawdown_pct"] == 0.0

    good_fund = {
        "ticker": "BBCA",
        "listing_status": "ACTIVE",
        "flag_acute_liquidity": 0,
        "flag_accrual_divergence": 0,
        "cash_coverage_ratio": "3.0",
        "period_end_date": "2025-12-31",
    }
    gate = evaluate_pre_trade_gate(
        ticker="BBCA",
        entry_price=9500,
        stop_loss=9000,
        take_profit=10500,
        book="CORE",
        thesis="Kas kuat",
        regime_report=_risk_on_regime(),
        fundamental=good_fund,
        portfolio_state=st0,
    )
    tid = log_trade_entry(gate, thesis="Kas kuat", entry_date="2026-11-20", db_path=db_file)
    st_open = get_portfolio_state(db_path=db_file)
    assert st_open["open_count"] == 1
    assert st_open["open_core_idr"] == 19_000_000.0

    # Close at a loss: 20 lots * (6500 - 9500) * 100 = -6,000,000 -> equity 94M -> 6% DD
    close_trade(tid, exit_price=6500, exit_date="2026-11-25", exit_reason="SL", db_path=db_file)
    st_loss = get_portfolio_state(db_path=db_file)
    assert st_loss["current_equity_idr"] == 94_000_000.0
    assert st_loss["peak_equity_idr"] == 100_000_000.0
    assert st_loss["drawdown_pct"] == 6.0

