"""IDX Market Regime, Breadth Analyzer & Exposure Coach."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import pandas as pd

from idx_os.config import OSPaths, get_default_paths
from idx_os.data_bridge import load_universe_ohlcv


@dataclass(frozen=True)
class MarketRegimeReport:
    """Deterministic snapshot of IDX market breadth, JKSE trend, and exposure limits."""

    as_of_date: str
    universe_count: int
    pct_above_sma20: float
    pct_above_sma50: float
    pct_above_sma200: float
    jkse_close: float | None
    jkse_sma50: float | None
    jkse_sma200: float | None
    jkse_above_sma50: bool
    jkse_above_sma200: bool
    distribution_days_25d: int
    regime: str  # RISK_ON | CAUTIOUS | DEFENSIVE
    max_equity_exposure_pct: int
    core_allocation_pct: int
    satellite_allocation_pct: int
    cash_floor_pct: int
    rationale: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _slice_as_of(df: pd.DataFrame, as_of_date: str | None) -> pd.DataFrame:
    if not as_of_date or df.empty:
        return df
    cutoff = pd.to_datetime(as_of_date)
    return df[df["date"] <= cutoff].reset_index(drop=True)


def count_distribution_days(jkse_df: pd.DataFrame, lookback: int = 25) -> int:
    """Counts IBD-style distribution days (close down >= 0.2% on higher volume) in lookback."""
    if jkse_df.empty or len(jkse_df) < 2 or "volume" not in jkse_df.columns:
        return 0
    work = jkse_df.tail(lookback + 1).copy()
    work["ret"] = work["close"].pct_change()
    work["prev_vol"] = work["volume"].shift(1)
    dist = (
        (work["ret"] <= -0.002)
        & (work["volume"] > work["prev_vol"])
        & (work["prev_vol"] > 0)
    )
    return int(dist.sum())


def analyze_market_regime(
    universe: dict[str, pd.DataFrame] | None = None,
    as_of_date: str | None = None,
    paths: OSPaths | None = None,
) -> MarketRegimeReport:
    """Computes market breadth across IDX universe and returns an Exposure Coach regime."""
    data = universe if universe is not None else load_universe_ohlcv(paths or get_default_paths())
    jkse_raw = data.get("IDX_JKSE", pd.DataFrame())
    jkse_df = _slice_as_of(jkse_raw, as_of_date)

    above_20 = 0
    above_50 = 0
    above_200 = 0
    eligible_200 = 0
    counted = 0
    latest_dates: list[pd.Timestamp] = []

    for ticker, raw_df in data.items():
        if ticker == "IDX_JKSE":
            continue
        df = _slice_as_of(raw_df, as_of_date)
        if len(df) < 50:
            continue
        counted += 1
        latest_dates.append(df["date"].iloc[-1])
        close = df["close"].astype(float)
        last_close = float(close.iloc[-1])

        if last_close > float(close.tail(20).mean()):
            above_20 += 1
        if last_close > float(close.tail(50).mean()):
            above_50 += 1
        if len(df) >= 200:
            eligible_200 += 1
            if last_close > float(close.tail(200).mean()):
                above_200 += 1

    pct_20 = round((above_20 / counted) * 100.0, 1) if counted else 0.0
    pct_50 = round((above_50 / counted) * 100.0, 1) if counted else 0.0
    pct_200 = round((above_200 / eligible_200) * 100.0, 1) if eligible_200 else 0.0

    jkse_close: float | None = None
    jkse_sma50: float | None = None
    jkse_sma200: float | None = None
    jkse_above_50 = False
    jkse_above_200 = False
    dist_days = 0

    if not jkse_df.empty:
        latest_dates.append(jkse_df["date"].iloc[-1])
        jc = jkse_df["close"].astype(float)
        jkse_close = round(float(jc.iloc[-1]), 2)
        if len(jkse_df) >= 50:
            jkse_sma50 = round(float(jc.tail(50).mean()), 2)
            jkse_above_50 = jkse_close > jkse_sma50
        if len(jkse_df) >= 200:
            jkse_sma200 = round(float(jc.tail(200).mean()), 2)
            jkse_above_200 = jkse_close > jkse_sma200
        dist_days = count_distribution_days(jkse_df, lookback=25)

    resolved_date = (
        as_of_date
        if as_of_date
        else (max(latest_dates).strftime("%Y-%m-%d") if latest_dates else "N/A")
    )

    rationale: list[str] = []
    if counted == 0:
        regime = "DEFENSIVE"
        max_exp, core_pct, sat_pct = 30, 25, 5
        rationale.append("Tidak ada data breadth universe yang mencukupi; mode defensif otomatis.")
    elif pct_50 >= 60.0 and jkse_above_50 and dist_days <= 3:
        regime = "RISK_ON"
        max_exp, core_pct, sat_pct = 80, 50, 30
        rationale.append(f"Breadth kuat ({pct_50}% > SMA50), JKSE di atas SMA50, dan distribution days rendah ({dist_days}/25H).")
    elif pct_50 < 40.0 or (not jkse_above_50 and dist_days >= 5):
        regime = "DEFENSIVE"
        max_exp, core_pct, sat_pct = 30, 25, 5
        if pct_50 < 40.0:
            rationale.append(f"Breadth melemah ({pct_50}% > SMA50 < 40%).")
        if not jkse_above_50:
            rationale.append("JKSE berada di bawah SMA50.")
        if dist_days >= 5:
            rationale.append(f"Tekanan distribusi tinggi ({dist_days} hari dalam 25 hari bursa terakhir).")
    else:
        regime = "CAUTIOUS"
        max_exp, core_pct, sat_pct = 55, 40, 15
        rationale.append(f"Kondisi campuran: breadth SMA50 {pct_50}%, JKSE > SMA50={jkse_above_50}, distribution days={dist_days}.")

    return MarketRegimeReport(
        as_of_date=resolved_date,
        universe_count=counted,
        pct_above_sma20=pct_20,
        pct_above_sma50=pct_50,
        pct_above_sma200=pct_200,
        jkse_close=jkse_close,
        jkse_sma50=jkse_sma50,
        jkse_sma200=jkse_sma200,
        jkse_above_sma50=jkse_above_50,
        jkse_above_sma200=jkse_above_200,
        distribution_days_25d=dist_days,
        regime=regime,
        max_equity_exposure_pct=max_exp,
        core_allocation_pct=core_pct,
        satellite_allocation_pct=sat_pct,
        cash_floor_pct=100 - max_exp,
        rationale=rationale,
    )
