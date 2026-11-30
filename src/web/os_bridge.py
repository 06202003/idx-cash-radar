"""Bridge module connecting idx-cash-radar web API to sibling idx-trading-os."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any


def _ensure_os_on_path() -> bool:
    """Adds sibling idx-trading-os to sys.path, or uses installed idx_os package."""
    os_root = Path(__file__).resolve().parents[3] / "idx-trading-os"
    if os_root.exists():
        os_str = str(os_root)
        if os_str not in sys.path:
            sys.path.insert(0, os_str)
        return True
    try:
        import idx_os  # noqa: F401
        return True
    except ImportError:
        return False


def get_os_overview(days: int = 7) -> dict[str, Any]:
    """Returns Market Regime, Portfolio State, Trade Memory, Digest, and Alert-Bot signals."""
    if not _ensure_os_on_path():
        return {
            "available": False,
            "error": "Repositori sibling idx-trading-os tidak ditemukan di environment ini.",
        }

    from idx_os.data_bridge import get_alert_bot_recent_alerts
    from idx_os.market_regime import analyze_market_regime
    from idx_os.trade_memory import generate_weekly_digest, get_portfolio_state, list_trades

    regime = analyze_market_regime()
    portfolio = get_portfolio_state()
    open_trades = list_trades(status="OPEN")
    closed_trades = list_trades(status="CLOSED")[:15]
    digest = generate_weekly_digest(days=days)
    recent_alerts = get_alert_bot_recent_alerts(limit=10)

    return {
        "available": True,
        "regime": regime.to_dict(),
        "portfolio": portfolio,
        "open_trades": open_trades,
        "closed_trades": closed_trades,
        "digest": digest,
        "recent_alerts": recent_alerts,
    }


def run_os_gate(
    ticker: str,
    entry_price: float,
    stop_loss: float | None = None,
    take_profit: float | None = None,
    book: str = "SATELLITE",
    thesis: str = "",
    risk_pct: float = 0.01,
    live_refresh: bool = False,
    log_trade: bool = False,
) -> dict[str, Any]:
    """Evaluates Pre-Trade Gate (XBRL + 5D Forecast + Regime + Sizing) and optionally logs trade."""
    if not _ensure_os_on_path():
        return {
            "available": False,
            "error": "Repositori sibling idx-trading-os tidak ditemukan di environment ini.",
        }

    from idx_os.risk_gate import evaluate_pre_trade_gate
    from idx_os.trade_memory import log_trade_entry

    res = evaluate_pre_trade_gate(
        ticker=ticker,
        entry_price=entry_price,
        stop_loss=stop_loss,
        take_profit=take_profit,
        book=book,
        thesis=thesis,
        base_risk_pct=risk_pct,
        live_refresh=live_refresh,
    )
    payload: dict[str, Any] = {"available": True, **res.to_dict()}

    if log_trade and res.decision != "BLOCKED" and res.sizing is not None:
        trade_id = log_trade_entry(res, thesis=thesis)
        payload["logged_trade_id"] = trade_id
    else:
        payload["logged_trade_id"] = None

    return payload


def update_os_capital(capital_idr: float) -> dict[str, Any]:
    """Sets initial portfolio capital in idx-trading-os trade_memory."""
    if not _ensure_os_on_path():
        return {"available": False, "error": "idx-trading-os tidak tersedia."}
    from idx_os.trade_memory import set_initial_capital

    state = set_initial_capital(capital_idr)
    return {"available": True, "portfolio": state}


def close_os_trade(
    trade_id: int,
    exit_price: float,
    exit_reason: str = "",
    lesson_learned: str = "",
) -> dict[str, Any]:
    """Closes an open trade in idx-trading-os trade_memory."""
    if not _ensure_os_on_path():
        return {"available": False, "error": "idx-trading-os tidak tersedia."}
    from idx_os.trade_memory import close_trade

    closed = close_trade(
        trade_id=trade_id,
        exit_price=exit_price,
        exit_reason=exit_reason,
        lesson_learned=lesson_learned,
    )
    return {"available": True, "trade": closed}
