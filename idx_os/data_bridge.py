"""Data bridge connecting idx-alert-bot OHLCV/risk engines and idx-cash-radar XBRL SQLite."""

from __future__ import annotations

import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from idx_os.config import OSPaths, get_default_paths


def _ensure_alert_bot_on_path(paths: OSPaths) -> bool:
    """Adds idx-alert-bot to sys.path so its verified helpers can be reused directly."""
    bot_str = str(paths.alert_bot_root)
    if paths.alert_bot_root.exists() and bot_str not in sys.path:
        sys.path.insert(0, bot_str)
    return paths.alert_bot_root.exists()


def load_ohlcv_csv(path: Path) -> pd.DataFrame:
    """Loads a standard OHLCV CSV/CSV.GZ file sorted ascending by date."""
    df = pd.read_csv(path)
    if df.empty or "date" not in df.columns or "close" not in df.columns:
        return pd.DataFrame()
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").drop_duplicates(subset=["date"]).reset_index(drop=True)
    for col in ("open", "high", "low", "close", "volume"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df.dropna(subset=["close"])


def fetch_yfinance_ohlcv(ticker: str, period: str = "1y") -> pd.DataFrame:
    """Fetches OHLCV from Yahoo Finance (.JK or ^JKSE) with graceful offline fallback."""
    try:
        import yfinance as yf
    except ImportError:
        return pd.DataFrame()

    clean = ticker.strip().upper().replace(".JK", "")
    yf_symbol = "^JKSE" if clean == "IDX_JKSE" else f"{clean}.JK"
    try:
        hist = yf.Ticker(yf_symbol).history(period=period, auto_adjust=False)
        if hist is None or hist.empty:
            return pd.DataFrame()
        hist = hist.reset_index()
        date_col = "Date" if "Date" in hist.columns else hist.columns[0]
        df = pd.DataFrame(
            {
                "date": pd.to_datetime(hist[date_col]).dt.tz_localize(None),
                "open": pd.to_numeric(hist["Open"], errors="coerce"),
                "high": pd.to_numeric(hist["High"], errors="coerce"),
                "low": pd.to_numeric(hist["Low"], errors="coerce"),
                "close": pd.to_numeric(hist["Close"], errors="coerce"),
                "volume": pd.to_numeric(hist["Volume"], errors="coerce"),
            }
        )
        return df.sort_values("date").drop_duplicates(subset=["date"]).dropna(subset=["close"]).reset_index(drop=True)
    except Exception:
        return pd.DataFrame()


def load_universe_ohlcv(paths: OSPaths | None = None) -> dict[str, pd.DataFrame]:
    """Loads all cached OHLCV series from idx-alert-bot cache (or snapshot fallback)."""
    p = paths or get_default_paths()
    result: dict[str, pd.DataFrame] = {}

    if p.ohlcv_cache_dir.exists():
        for csv_path in sorted(p.ohlcv_cache_dir.glob("*_5y.csv")):
            ticker = csv_path.stem.replace("_5y", "").upper()
            df = load_ohlcv_csv(csv_path)
            if not df.empty:
                result[ticker] = df

    if not result and p.ohlcv_snapshot_dir.exists():
        for gz_path in sorted(p.ohlcv_snapshot_dir.glob("*_10y.csv.gz")):
            ticker = gz_path.name.replace("_10y.csv.gz", "").upper()
            df = load_ohlcv_csv(gz_path)
            if not df.empty:
                result[ticker] = df

    return result


def load_ticker_ohlcv(
    ticker: str,
    paths: OSPaths | None = None,
    live_refresh: bool = False,
) -> pd.DataFrame:
    """Loads OHLCV data for a ticker from local cache/snapshot, with optional yfinance fallback."""
    p = paths or get_default_paths()
    clean = ticker.strip().upper().replace(".JK", "")

    if live_refresh:
        live_df = fetch_yfinance_ohlcv(clean)
        if not live_df.empty:
            return live_df

    cache_file = p.ohlcv_cache_dir / f"{clean}_5y.csv"
    if cache_file.exists():
        return load_ohlcv_csv(cache_file)

    snap_file = p.ohlcv_snapshot_dir / f"{clean}_10y.csv.gz"
    if snap_file.exists():
        return load_ohlcv_csv(snap_file)

    if not live_refresh:
        # Fallback to live fetch only when local cache has no coverage (e.g., WIKA, TOTL)
        return fetch_yfinance_ohlcv(clean)

    return pd.DataFrame()


def check_ohlcv_staleness(
    df: pd.DataFrame,
    reference_date: str | None = None,
    max_stale_days: int = 4,
) -> tuple[bool, int | None, str | None]:
    """Checks whether an OHLCV dataframe's latest bar is older than max_stale_days."""
    if df.empty or "date" not in df.columns:
        return True, None, None
    last_dt = pd.to_datetime(df["date"].iloc[-1]).tz_localize(None)
    ref_dt = (
        pd.to_datetime(reference_date).tz_localize(None)
        if reference_date
        else pd.Timestamp(datetime.now(timezone.utc).date())
    )
    age_days = max(0, int((ref_dt - last_dt).days))
    return age_days > max_stale_days, age_days, last_dt.strftime("%Y-%m-%d")


def get_fundamental_snapshot(ticker: str, db_path: Path | None = None) -> dict[str, Any] | None:
    """Fetches the latest verified XBRL computed metrics for a ticker from idx_cash_radar.db."""
    path = db_path or get_default_paths().cash_radar_db
    if not path.exists():
        return None

    clean = ticker.strip().upper().replace(".JK", "")
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            """
            SELECT
                i.ticker,
                i.company_name,
                i.idx_sub_industry,
                i.listing_status,
                cm.filing_id,
                cm.period_end_date,
                cm.cfo_ttm_idr,
                cm.net_income_ttm_idr,
                cm.sloan_ratio_ttm,
                cm.cash_coverage_ratio,
                cm.debt_free_short_term,
                cm.revenue_contraction_guard,
                cm.flag_accrual_divergence,
                cm.flag_acute_liquidity
            FROM computed_metrics cm
            JOIN issuers i ON i.ticker = cm.ticker
            WHERE cm.ticker = ?
            ORDER BY cm.period_end_date DESC
            LIMIT 1
            """,
            (clean,),
        ).fetchone()
        return dict(row) if row else None
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def get_v2_cone(df: pd.DataFrame, horizon_days: int = 5, paths: OSPaths | None = None) -> dict[str, Any] | None:
    """Computes H1'-validated V2 volatility cone via idx-alert-bot when available."""
    p = paths or get_default_paths()
    if not _ensure_alert_bot_on_path(p):
        return None
    try:
        from src.engine.forecaster import compute_v2_volatility_cone

        return compute_v2_volatility_cone(df, horizon_days=horizon_days)
    except Exception:
        return None


def get_direction_forecast(
    df: pd.DataFrame,
    horizon_days: int = 5,
    paths: OSPaths | None = None,
) -> dict[str, Any] | None:
    """Computes 5-day walk-forward direction forecast & OOS stats via idx-alert-bot."""
    p = paths or get_default_paths()
    if df.empty or not _ensure_alert_bot_on_path(p):
        return None
    try:
        from src.engine.forecaster import forecast_direction_with_backtest

        # Keep recent ~350 bars for fast walk-forward evaluation in interactive gate calls
        recent_df = df.tail(350).reset_index(drop=True) if len(df) > 350 else df
        return forecast_direction_with_backtest(recent_df, horizon_days=horizon_days)
    except Exception:
        return None


def get_alert_bot_recent_alerts(
    ticker: str | None = None,
    limit: int = 10,
    paths: OSPaths | None = None,
) -> list[dict[str, Any]]:
    """Reads recent alert logs from idx_alert_bot.db for cross-system visibility."""
    p = paths or get_default_paths()
    db_path = p.alert_bot_root / "idx_alert_bot.db"
    if not db_path.exists():
        return []
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        if ticker:
            clean = ticker.strip().upper().replace(".JK", "")
            rows = conn.execute(
                "SELECT * FROM alert_logs WHERE ticker = ? ORDER BY id DESC LIMIT ?",
                (clean, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM alert_logs ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]
    except sqlite3.Error:
        return []
    finally:
        conn.close()


def round_tick(price: float, direction: str = "nearest", paths: OSPaths | None = None) -> int:
    """Rounds a price to the official IDX tick size via idx-alert-bot or standalone fallback."""
    p = paths or get_default_paths()
    if _ensure_alert_bot_on_path(p):
        try:
            from src.engine.risk_manager import round_idx_tick

            return int(round_idx_tick(price, direction=direction))
        except Exception:
            pass

    import math

    val = max(1.0, float(price))
    if val < 200:
        tick = 1
    elif val < 500:
        tick = 2
    elif val < 2000:
        tick = 5
    elif val < 5000:
        tick = 10
    else:
        tick = 25

    if direction == "down":
        return max(1, int(math.floor(val / tick) * tick))
    if direction == "up":
        return max(1, int(math.ceil(val / tick) * tick))
    return max(1, int(round(val / tick) * tick))
