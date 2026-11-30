"""Deterministic Position Sizer, Drawdown Circuit Breaker, and Pre-Trade Discipline Gate."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import pandas as pd

from idx_os.config import OSPaths, get_default_paths
from idx_os.data_bridge import (
    check_ohlcv_staleness,
    get_broker_flow_snapshot,
    get_fundamental_snapshot,
    get_technical_context,
    get_v2_cone,
    load_ticker_ohlcv,
    round_tick,
)
from idx_os.market_regime import MarketRegimeReport, analyze_market_regime


@dataclass(frozen=True)
class CircuitBreakerStatus:
    """Portfolio drawdown circuit breaker state."""

    current_equity_idr: float
    peak_equity_idr: float
    drawdown_pct: float
    state: str  # NORMAL | CAUTION | HALT
    risk_multiplier: float
    allow_new_satellite: bool
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class PositionSizePlan:
    """IDX lot-aware position sizing plan."""

    ticker: str
    entry_price: int
    stop_loss: int
    take_profit: int
    risk_per_share: int
    rr_ratio: float
    risk_pct_effective: float
    recommended_lots: int
    shares: int
    position_idr: float
    actual_risk_idr: float
    potential_profit_idr: float
    sl_source: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class PreTradeGateResult:
    """Final deterministic verdict from Pre-Trade Discipline Gate."""

    ticker: str
    book: str  # CORE | SATELLITE
    decision: str  # APPROVED | WARN | BLOCKED
    blocks: list[str]
    warnings: list[str]
    sizing: PositionSizePlan | None
    circuit_breaker: CircuitBreakerStatus
    regime: str
    fundamental: dict[str, Any] | None
    technical: dict[str, Any] | None = None
    broker_flow: dict[str, Any] | None = None
    confluence: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def evaluate_drawdown_circuit_breaker(
    current_equity_idr: float,
    peak_equity_idr: float,
) -> CircuitBreakerStatus:
    """Evaluates portfolio drawdown and throttles risk when drawdown deepens."""
    peak = max(float(peak_equity_idr), 1.0)
    curr = max(0.0, float(current_equity_idr))
    dd_pct = max(0.0, ((peak - curr) / peak) * 100.0)
    dd_round = round(dd_pct, 2)

    if dd_pct >= 10.0:
        return CircuitBreakerStatus(
            current_equity_idr=curr,
            peak_equity_idr=peak,
            drawdown_pct=dd_round,
            state="HALT",
            risk_multiplier=0.0,
            allow_new_satellite=False,
            reason=f"Drawdown {dd_round}% >= 10%: hentikan entry Satellite baru sampai kurva ekuitas pulih.",
        )
    if dd_pct >= 5.0:
        return CircuitBreakerStatus(
            current_equity_idr=curr,
            peak_equity_idr=peak,
            drawdown_pct=dd_round,
            state="CAUTION",
            risk_multiplier=0.5,
            allow_new_satellite=True,
            reason=f"Drawdown {dd_round}% (5%-10%): ukuran risiko per trade dipangkas 50%.",
        )
    return CircuitBreakerStatus(
        current_equity_idr=curr,
        peak_equity_idr=peak,
        drawdown_pct=dd_round,
        state="NORMAL",
        risk_multiplier=1.0,
        allow_new_satellite=True,
        reason=f"Drawdown {dd_round}% < 5%: ukuran risiko normal.",
    )


def compute_position_size(
    ticker: str,
    entry_price: float,
    stop_loss: float | None = None,
    take_profit: float | None = None,
    capital_idr: float = 100_000_000.0,
    base_risk_pct: float = 0.01,
    max_alloc_pct: float = 0.25,
    risk_multiplier: float = 1.0,
    ohlcv_df: pd.DataFrame | None = None,
    live_refresh: bool = False,
    paths: OSPaths | None = None,
) -> PositionSizePlan | None:
    """Computes IDX-tick-aligned entry/SL/TP and exact lot count (1 lot = 100 shares)."""
    if entry_price <= 0 or capital_idr <= 0:
        return None

    p = paths or get_default_paths()
    entry = round_tick(entry_price, "nearest", paths=p)

    sl_source = "manual"
    if stop_loss is not None and 0 < stop_loss < entry:
        sl = round_tick(stop_loss, "down", paths=p)
    else:
        df = ohlcv_df if ohlcv_df is not None else load_ticker_ohlcv(ticker, paths=p, live_refresh=live_refresh)
        cone = get_v2_cone(df, horizon_days=5, paths=p) if not df.empty else None
        if cone and cone.get("lo68"):
            ref_close = float(df["close"].iloc[-1])
            cone_ratio = float(cone["lo68"][-1]) / ref_close if ref_close > 0 else 0.95
            cone_ratio = min(max(cone_ratio, 0.85), 0.98)
            sl = round_tick(entry * cone_ratio, "down", paths=p)
            sl_source = "v2_volatility_cone"
        else:
            sl = round_tick(entry * 0.95, "down", paths=p)
            sl_source = "fallback_5pct"

    if sl >= entry:
        sl = max(1, round_tick(entry - 1, "down", paths=p))

    if take_profit is not None and take_profit > entry:
        tp = round_tick(take_profit, "up", paths=p)
    else:
        tp = round_tick(entry + 2 * (entry - sl), "up", paths=p)

    risk_per_share = entry - sl
    reward_per_share = tp - entry
    if risk_per_share <= 0:
        return None

    effective_risk_pct = max(0.0, float(base_risk_pct) * max(0.0, float(risk_multiplier)))
    max_risk_idr = float(capital_idr) * effective_risk_pct
    risk_per_lot = risk_per_share * 100
    cost_per_lot = entry * 100

    lots_by_risk = int(max_risk_idr // risk_per_lot) if risk_per_lot > 0 else 0
    lots_by_alloc = int((float(capital_idr) * max_alloc_pct) // cost_per_lot) if cost_per_lot > 0 else 0
    rec_lots = max(0, min(lots_by_risk, lots_by_alloc))

    return PositionSizePlan(
        ticker=ticker.strip().upper(),
        entry_price=entry,
        stop_loss=sl,
        take_profit=tp,
        risk_per_share=risk_per_share,
        rr_ratio=round(reward_per_share / risk_per_share, 2),
        risk_pct_effective=round(effective_risk_pct * 100.0, 2),
        recommended_lots=rec_lots,
        shares=rec_lots * 100,
        position_idr=float(rec_lots * cost_per_lot),
        actual_risk_idr=float(rec_lots * risk_per_lot),
        potential_profit_idr=float(rec_lots * reward_per_share * 100),
        sl_source=sl_source,
    )


def evaluate_pre_trade_gate(
    ticker: str,
    entry_price: float,
    stop_loss: float | None = None,
    take_profit: float | None = None,
    book: str = "SATELLITE",
    thesis: str = "",
    capital_idr: float | None = None,
    peak_equity_idr: float | None = None,
    base_risk_pct: float = 0.01,
    regime_report: MarketRegimeReport | None = None,
    fundamental: dict[str, Any] | None = None,
    ohlcv_df: pd.DataFrame | None = None,
    portfolio_state: dict[str, Any] | None = None,
    live_refresh: bool = False,
    reference_date: str | None = None,
    paths: OSPaths | None = None,
) -> PreTradeGateResult:
    """Runs deterministic discipline checks including portfolio exposure cap and auto-drawdown."""
    from idx_os.trade_memory import get_portfolio_state

    p = paths or get_default_paths()
    clean_ticker = ticker.strip().upper().replace(".JK", "")
    clean_book = book.strip().upper()
    if clean_book not in ("CORE", "SATELLITE"):
        clean_book = "SATELLITE"

    p_state = portfolio_state if portfolio_state is not None else get_portfolio_state(db_path=p.memory_db)
    resolved_cap = float(capital_idr) if capital_idr is not None else float(p_state["current_equity_idr"])
    resolved_peak = (
        float(peak_equity_idr)
        if peak_equity_idr is not None
        else (resolved_cap if capital_idr is not None else float(p_state["peak_equity_idr"]))
    )

    cb = evaluate_drawdown_circuit_breaker(resolved_cap, resolved_peak)
    reg = regime_report if regime_report is not None else analyze_market_regime(paths=p)
    fund = fundamental if fundamental is not None else get_fundamental_snapshot(clean_ticker, db_path=p.cash_radar_db)
    resolved_ohlcv = ohlcv_df if ohlcv_df is not None else load_ticker_ohlcv(clean_ticker, paths=p, live_refresh=live_refresh)
    tech_ctx = get_technical_context(resolved_ohlcv, paths=p) if not resolved_ohlcv.empty else None
    broker_ctx = get_broker_flow_snapshot(clean_ticker, live_refresh=live_refresh, paths=p) if live_refresh else get_broker_flow_snapshot(clean_ticker, live_refresh=False, paths=p)

    blocks: list[str] = []
    warnings: list[str] = []

    if not thesis.strip():
        warnings.append("Thesis entry kosong: catat alasan masuk sebelum eksekusi.")

    if not resolved_ohlcv.empty:
        is_stale, age_days, last_dt = check_ohlcv_staleness(resolved_ohlcv, reference_date=reference_date)
        if is_stale and age_days is not None:
            warnings.append(f"Data OHLCV {clean_ticker} berumur {age_days} hari (bar terakhir {last_dt}); jalankan --live untuk refresh.")

    if cb.state == "HALT" and clean_book == "SATELLITE":
        blocks.append(cb.reason)
    elif cb.state == "CAUTION":
        warnings.append(cb.reason)

    if reg.regime == "DEFENSIVE" and clean_book == "SATELLITE":
        blocks.append(
            f"Market Regime DEFENSIVE (max satellite {reg.satellite_allocation_pct}%): entry Satellite baru diblokir."
        )
    elif reg.regime == "CAUTIOUS" and clean_book == "SATELLITE":
        warnings.append(
            f"Market Regime CAUTIOUS: batasi total alokasi Satellite <= {reg.satellite_allocation_pct}%."
        )

    if fund is None:
        warnings.append(f"Data XBRL {clean_ticker} belum tersedia di idx_cash_radar.db.")
    else:
        status = str(fund.get("listing_status") or "ACTIVE").upper()
        if status in ("SUSPENDED", "DELISTED"):
            blocks.append(f"Status emiten {clean_ticker} adalah {status}.")
        if int(fund.get("flag_acute_liquidity") or 0) == 1:
            blocks.append(
                f"XBRL FLAG_ACUTE_LIQUIDITY aktif (Cash Coverage={fund.get('cash_coverage_ratio')}, "
                f"periode={fund.get('period_end_date')})."
            )
        if int(fund.get("flag_accrual_divergence") or 0) == 1:
            warnings.append(
                f"XBRL FLAG_ACCRUAL_DIVERGENCE aktif (Sloan={fund.get('sloan_ratio_ttm')}, "
                f"CFO TTM={fund.get('cfo_ttm_idr')})."
            )

    max_alloc = 0.15 if reg.regime == "DEFENSIVE" else 0.25
    sizing = compute_position_size(
        ticker=clean_ticker,
        entry_price=entry_price,
        stop_loss=stop_loss,
        take_profit=take_profit,
        capital_idr=resolved_cap,
        base_risk_pct=base_risk_pct,
        max_alloc_pct=max_alloc,
        risk_multiplier=cb.risk_multiplier,
        ohlcv_df=resolved_ohlcv,
        paths=p,
    )

    if sizing is None:
        blocks.append("Parameter harga/modal tidak valid untuk menghitung position size.")
    else:
        if sizing.recommended_lots <= 0:
            blocks.append("Ukuran posisi 0 lot (modal/risiko terlalu kecil untuk 1 lot atau circuit breaker aktif).")
        if sizing.rr_ratio < 1.5:
            warnings.append(f"Risk:Reward {sizing.rr_ratio}x < 1.5x minimum.")

        # Portfolio-level exposure cap enforcement against open trades
        open_book_idr = float(
            p_state["open_core_idr"] if clean_book == "CORE" else p_state["open_satellite_idr"]
        )
        book_cap_pct = float(
            reg.core_allocation_pct if clean_book == "CORE" else reg.satellite_allocation_pct
        )
        projected_book_pct = ((open_book_idr + sizing.position_idr) / resolved_cap) * 100.0 if resolved_cap > 0 else 0.0
        if projected_book_pct > book_cap_pct:
            blocks.append(
                f"Eksposur buku {clean_book} akan mencapai {projected_book_pct:.1f}% "
                f"(melebihi batas rezim {reg.regime} sebesar {book_cap_pct:.0f}%)."
            )

        projected_total_pct = (
            ((float(p_state["open_total_idr"]) + sizing.position_idr) / resolved_cap) * 100.0
            if resolved_cap > 0
            else 0.0
        )
        if projected_total_pct > reg.max_equity_exposure_pct:
            blocks.append(
                f"Total eksposur ekuitas akan mencapai {projected_total_pct:.1f}% "
                f"(melebihi batas rezim {reg.regime} sebesar {reg.max_equity_exposure_pct}%)."
            )

    if tech_ctx and tech_ctx.get("trend_label") == "DOWNTREND":
        warnings.append(
            f"Tren teknikal {clean_ticker} sedang DOWNTREND (harga {tech_ctx['last_close']} < SMA20 {tech_ctx['sma20']} & SMA50 {tech_ctx['sma50']})."
        )
    if broker_ctx and broker_ctx.get("flow_bias") == "DISTRIBUTION":
        ts = broker_ctx.get("top_seller") or {}
        warnings.append(
            f"Broker Flow Stockbit ({broker_ctx.get('source')}) menunjukkan DISTRIBUTION (top seller {ts.get('broker')} {ts.get('net_m')}M)."
        )

    if blocks:
        decision = "BLOCKED"
    elif warnings:
        decision = "WARN"
    else:
        decision = "APPROVED"

    # Cross-analysis confluence summary across XBRL + Trend/V2 + Broker Flow + Regime
    if fund is None:
        fund_status = "NO_DATA"
    elif int(fund.get("flag_acute_liquidity") or 0) == 1:
        fund_status = "ACUTE_RISK"
    elif int(fund.get("flag_accrual_divergence") or 0) == 1:
        fund_status = "ACCRUAL_WARN"
    else:
        fund_status = "HEALTHY"

    trend_lbl = str((tech_ctx or {}).get("trend_label") or "UNKNOWN")
    flow_lbl = str((broker_ctx or {}).get("flow_bias") or "NO_DATA")
    if fund_status == "ACUTE_RISK" or reg.regime == "DEFENSIVE" or trend_lbl == "DOWNTREND" or flow_lbl == "DISTRIBUTION":
        alignment = "CONFLICT"
    elif fund_status == "HEALTHY" and reg.regime in ("RISK_ON", "CAUTIOUS") and trend_lbl in ("UPTREND", "REBOUND"):
        alignment = "ALIGNED_BULLISH"
    else:
        alignment = "NEUTRAL"

    # Deterministic 5-day scenario & V2 volatility cone outlook
    score = 0
    if trend_lbl == "UPTREND":
        score += 2
    elif trend_lbl == "REBOUND":
        score += 1
    elif trend_lbl == "DOWNTREND":
        score -= 2
    if flow_lbl == "ACCUMULATION":
        score += 1
    elif flow_lbl == "DISTRIBUTION":
        score -= 1
    if reg.regime == "RISK_ON":
        score += 1
    elif reg.regime == "DEFENSIVE":
        score -= 1
    if fund_status == "ACUTE_RISK":
        score -= 2

    if score >= 2:
        bias_5d = "BULLISH_BIAS"
    elif score <= -2:
        bias_5d = "BEARISH_BIAS"
    else:
        bias_5d = "NEUTRAL_BIAS"

    cone5 = (tech_ctx or {}).get("v2_cone_5d") or {}
    lo68 = round_tick(cone5["lo68"], "down", paths=p) if cone5.get("lo68") else None
    hi68 = round_tick(cone5["hi68"], "up", paths=p) if cone5.get("hi68") else None
    lo90 = round_tick(cone5["lo90"], "down", paths=p) if cone5.get("lo90") else None
    hi90 = round_tick(cone5["hi90"], "up", paths=p) if cone5.get("hi90") else None
    tb = (broker_ctx or {}).get("top_buyer")
    anchor_str = f"{tb['broker']} @ Rp {tb['avg_price']} (+{tb['net_m']}M)" if tb else None

    outlook_parts = [f"Bias 5H: {bias_5d}"]
    if lo68 and hi68:
        outlook_parts.append(f"Rentang V2 (69%): Rp {lo68:,}–{hi68:,}".replace(",", "."))
    if lo90 and hi90:
        outlook_parts.append(f"Ekstrem (90%): Rp {lo90:,}–{hi90:,}".replace(",", "."))
    if anchor_str:
        outlook_parts.append(f"Anchor Buyer: {anchor_str}")

    confluence = {
        "fundamental_status": fund_status,
        "technical_trend": trend_lbl,
        "rsi14": (tech_ctx or {}).get("rsi14"),
        "broker_flow": flow_lbl,
        "top_buyer": tb,
        "regime": reg.regime,
        "alignment": alignment,
        "bias_5d": bias_5d,
        "v2_range_68": [lo68, hi68] if lo68 and hi68 else None,
        "v2_range_90": [lo90, hi90] if lo90 and hi90 else None,
        "anchor_buyer": anchor_str,
        "outlook_summary": " | ".join(outlook_parts),
        "summary": (
            f"Fund={fund_status} | Trend={trend_lbl} | Broker={flow_lbl} | Regime={reg.regime} -> {alignment}"
        ),
    }

    return PreTradeGateResult(
        ticker=clean_ticker,
        book=clean_book,
        decision=decision,
        blocks=blocks,
        warnings=warnings,
        sizing=sizing,
        circuit_breaker=cb,
        regime=reg.regime,
        fundamental=fund,
        technical=tech_ctx,
        broker_flow=broker_ctx,
        confluence=confluence,
    )
