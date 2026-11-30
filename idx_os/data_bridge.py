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


def get_technical_context(df: pd.DataFrame, paths: OSPaths | None = None) -> dict[str, Any] | None:
    """Computes deterministic trend (SMA20/SMA50, RSI14, volume ratio) and V2 cone bounds."""
    if df.empty or len(df) < 20 or "close" not in df.columns:
        return None
    close = df["close"].astype(float)
    last_close = float(close.iloc[-1])
    sma20 = float(close.tail(20).mean())
    sma50 = float(close.tail(50).mean()) if len(close) >= 50 else None

    above_sma20 = last_close > sma20
    above_sma50 = (last_close > sma50) if sma50 is not None else None
    if above_sma20 and (above_sma50 is True or above_sma50 is None):
        trend = "UPTREND" if (sma50 is None or sma20 >= sma50) else "REBOUND"
    elif above_sma20 and above_sma50 is False:
        trend = "REBOUND"
    elif not above_sma20 and above_sma50 is True:
        trend = "PULLBACK"
    else:
        trend = "DOWNTREND"

    # Deterministic 14-day RSI
    delta = close.diff()
    gain = float(delta.clip(lower=0.0).tail(14).mean())
    loss = float((-delta.clip(upper=0.0)).tail(14).mean())
    if loss > 0:
        rs = gain / loss
        rsi14 = round(float(100.0 - (100.0 / (1.0 + rs))), 1)
    else:
        rsi14 = 100.0 if gain > 0 else 50.0

    vol_ratio = None
    if "volume" in df.columns and len(df) >= 20:
        avg_vol = float(df["volume"].astype(float).tail(20).mean())
        if avg_vol > 0:
            vol_ratio = round(float(df["volume"].astype(float).iloc[-1]) / avg_vol, 2)

    cone = get_v2_cone(df, horizon_days=5, paths=paths)
    return {
        "last_close": round(last_close, 2),
        "sma20": round(sma20, 2),
        "sma50": round(sma50, 2) if sma50 is not None else None,
        "rsi14": rsi14,
        "vol_ratio_20d": vol_ratio,
        "trend_label": trend,
        "v2_cone_5d": {
            "lo68": round(float(cone["lo68"][-1]), 2),
            "hi68": round(float(cone["hi68"][-1]), 2),
            "lo90": round(float(cone["lo90"][-1]), 2),
            "hi90": round(float(cone["hi90"][-1]), 2),
        }
        if cone and cone.get("lo68")
        else None,
    }


def get_broker_flow_snapshot(
    ticker: str,
    live_refresh: bool = False,
    paths: OSPaths | None = None,
) -> dict[str, Any] | None:
    """Reads latest Stockbit broker flow from idx_alert_bot.db or live Stockbit API when token is active."""
    p = paths or get_default_paths()
    clean = ticker.strip().upper().replace(".JK", "")

    rows: list[dict[str, Any]] = []
    source = "db"

    # 1. Try local broker_daily_history first
    db_path = p.alert_bot_root / "idx_alert_bot.db"
    if db_path.exists() and not live_refresh:
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        try:
            latest_day = conn.execute(
                "SELECT MAX(day_wib) FROM broker_daily_history WHERE ticker = ?",
                (clean,),
            ).fetchone()
            if latest_day and latest_day[0]:
                day_str = str(latest_day[0])
                db_rows = conn.execute(
                    "SELECT broker_code, side, net_val_idr, avg_price FROM broker_daily_history WHERE ticker = ? AND day_wib = ?",
                    (clean, day_str),
                ).fetchall()
                rows = [dict(r) for r in db_rows]
                source = f"db:{day_str}"
        except sqlite3.Error:
            rows = []
        finally:
            conn.close()

    # 2. Fallback or live_refresh via Stockbit API when token is active
    if (not rows or live_refresh) and _ensure_alert_bot_on_path(p):
        try:
            from src.data.stockbit_feed import fetch_stockbit_broker_summary_for_date
            from src.data.stockbit_token_manager import load_active_token

            tok = load_active_token()
            if tok:
                # Try today and recent days if market hasn't closed / weekend
                for offset in range(0, 4):
                    d_str = (pd.Timestamp.now(tz="Asia/Jakarta") - pd.Timedelta(days=offset)).strftime("%Y-%m-%d")
                    live_rows = fetch_stockbit_broker_summary_for_date(clean, d_str, token=tok)
                    if live_rows:
                        rows = live_rows
                        source = f"stockbit:{d_str}"
                        break
        except Exception:
            pass

    if not rows:
        return None

    buys = sorted([r for r in rows if r.get("side") == "BUY"], key=lambda x: float(x.get("net_val_idr", 0)), reverse=True)
    sells = sorted([r for r in rows if r.get("side") == "SELL"], key=lambda x: float(x.get("net_val_idr", 0)))
    top3_buy = sum(float(r.get("net_val_idr", 0)) for r in buys[:3])
    top3_sell = sum(abs(float(r.get("net_val_idr", 0))) for r in sells[:3])

    if top3_buy > top3_sell * 1.15:
        bias = "ACCUMULATION"
    elif top3_sell > top3_buy * 1.15:
        bias = "DISTRIBUTION"
    else:
        bias = "NEUTRAL"

    return {
        "source": source,
        "flow_bias": bias,
        "top3_buy_idr": round(top3_buy, 0),
        "top3_sell_idr": round(top3_sell, 0),
        "top_buyer": {
            "broker": buys[0]["broker_code"],
            "net_m": round(float(buys[0]["net_val_idr"]) / 1e9, 2),
            "avg_price": round(float(buys[0]["avg_price"])),
        }
        if buys
        else None,
        "top_seller": {
            "broker": sells[0]["broker_code"],
            "net_m": round(float(sells[0]["net_val_idr"]) / 1e9, 2),
            "avg_price": round(float(sells[0]["avg_price"])),
        }
        if sells
        else None,
    }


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
