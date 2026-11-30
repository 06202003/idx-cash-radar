"""Trade Memory, Portfolio State, Signal Postmortem, and Weekly Performance Digest."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from idx_os.config import get_default_paths
from idx_os.risk_gate import PreTradeGateResult

DEFAULT_INITIAL_CAPITAL_IDR = 100_000_000.0

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS portfolio_config (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    initial_capital_idr REAL NOT NULL,
    peak_equity_idr REAL NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker TEXT NOT NULL,
    book TEXT NOT NULL,
    thesis TEXT NOT NULL DEFAULT '',
    entry_date TEXT NOT NULL,
    entry_price REAL NOT NULL,
    stop_loss REAL NOT NULL,
    take_profit REAL NOT NULL,
    lots INTEGER NOT NULL,
    position_idr REAL NOT NULL,
    risk_idr REAL NOT NULL,
    regime_at_entry TEXT NOT NULL,
    cash_coverage_at_entry TEXT,
    flag_acute_liquidity_at_entry INTEGER NOT NULL DEFAULT 0,
    flag_accrual_divergence_at_entry INTEGER NOT NULL DEFAULT 0,
    gate_decision TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'OPEN',
    exit_date TEXT,
    exit_price REAL,
    exit_reason TEXT,
    pnl_idr REAL,
    pnl_pct REAL,
    r_multiple REAL,
    postmortem_note TEXT,
    created_at TEXT NOT NULL
);
"""


def _connect(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or get_default_paths().memory_db
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_SQL)
    return conn


def _ensure_portfolio_row(conn: sqlite3.Connection) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM portfolio_config WHERE id = 1").fetchone()
    if row is None:
        now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            "INSERT INTO portfolio_config (id, initial_capital_idr, peak_equity_idr, updated_at) VALUES (1, ?, ?, ?)",
            (DEFAULT_INITIAL_CAPITAL_IDR, DEFAULT_INITIAL_CAPITAL_IDR, now_str),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM portfolio_config WHERE id = 1").fetchone()
    return row


def set_initial_capital(capital_idr: float, db_path: Path | None = None) -> dict[str, Any]:
    """Sets or resets initial capital and peak equity in portfolio_config."""
    if capital_idr <= 0:
        raise ValueError("capital_idr must be positive.")
    conn = _connect(db_path)
    try:
        now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            """
            INSERT INTO portfolio_config (id, initial_capital_idr, peak_equity_idr, updated_at)
            VALUES (1, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                initial_capital_idr = excluded.initial_capital_idr,
                peak_equity_idr = excluded.peak_equity_idr,
                updated_at = excluded.updated_at
            """,
            (float(capital_idr), float(capital_idr), now_str),
        )
        conn.commit()
    finally:
        conn.close()
    return get_portfolio_state(db_path=db_path)


def get_portfolio_state(db_path: Path | None = None) -> dict[str, Any]:
    """Computes live equity, peak equity, drawdown, and open exposure by book."""
    conn = _connect(db_path)
    try:
        cfg = _ensure_portfolio_row(conn)
        initial_cap = float(cfg["initial_capital_idr"])
        stored_peak = float(cfg["peak_equity_idr"])

        realized_pnl = float(
            conn.execute(
                "SELECT COALESCE(SUM(pnl_idr), 0.0) FROM trades WHERE status = 'CLOSED'"
            ).fetchone()[0]
        )
        current_equity = max(0.0, round(initial_cap + realized_pnl, 2))
        peak_equity = max(stored_peak, current_equity)

        if peak_equity > stored_peak:
            now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
            conn.execute(
                "UPDATE portfolio_config SET peak_equity_idr = ?, updated_at = ? WHERE id = 1",
                (peak_equity, now_str),
            )
            conn.commit()

        open_rows = conn.execute(
            "SELECT book, COALESCE(SUM(position_idr), 0.0) AS total_pos, COUNT(*) AS cnt "
            "FROM trades WHERE status = 'OPEN' GROUP BY book"
        ).fetchall()
        open_core_idr = 0.0
        open_sat_idr = 0.0
        open_count = 0
        for r in open_rows:
            open_count += int(r["cnt"])
            if str(r["book"]).upper() == "CORE":
                open_core_idr = float(r["total_pos"])
            else:
                open_sat_idr = float(r["total_pos"])

        total_open_idr = open_core_idr + open_sat_idr
        dd_pct = round(max(0.0, ((peak_equity - current_equity) / peak_equity) * 100.0), 2) if peak_equity > 0 else 0.0

        return {
            "initial_capital_idr": initial_cap,
            "realized_pnl_idr": round(realized_pnl, 2),
            "current_equity_idr": current_equity,
            "peak_equity_idr": peak_equity,
            "drawdown_pct": dd_pct,
            "open_count": open_count,
            "open_core_idr": round(open_core_idr, 2),
            "open_satellite_idr": round(open_sat_idr, 2),
            "open_total_idr": round(total_open_idr, 2),
            "open_core_pct": round((open_core_idr / current_equity) * 100.0, 2) if current_equity > 0 else 0.0,
            "open_satellite_pct": round((open_sat_idr / current_equity) * 100.0, 2) if current_equity > 0 else 0.0,
            "open_total_pct": round((total_open_idr / current_equity) * 100.0, 2) if current_equity > 0 else 0.0,
        }
    finally:
        conn.close()


def log_trade_entry(
    gate_result: PreTradeGateResult,
    thesis: str = "",
    entry_date: str | None = None,
    allow_warn: bool = True,
    db_path: Path | None = None,
) -> int:
    """Records a trade entry with automatic Market Regime and XBRL fundamental snapshot."""
    if gate_result.decision == "BLOCKED":
        raise ValueError(f"Cannot log BLOCKED trade: {'; '.join(gate_result.blocks)}")
    if gate_result.decision == "WARN" and not allow_warn:
        raise ValueError(f"Trade requires warning acknowledgement: {'; '.join(gate_result.warnings)}")
    if gate_result.sizing is None:
        raise ValueError("Missing sizing plan on gate result.")

    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    e_date = entry_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    fund = gate_result.fundamental or {}
    sizing = gate_result.sizing

    conn = _connect(db_path)
    try:
        _ensure_portfolio_row(conn)
        cur = conn.execute(
            """
            INSERT INTO trades (
                ticker, book, thesis, entry_date, entry_price, stop_loss, take_profit,
                lots, position_idr, risk_idr, regime_at_entry, cash_coverage_at_entry,
                flag_acute_liquidity_at_entry, flag_accrual_divergence_at_entry,
                gate_decision, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'OPEN', ?)
            """,
            (
                gate_result.ticker,
                gate_result.book,
                thesis.strip(),
                e_date,
                sizing.entry_price,
                sizing.stop_loss,
                sizing.take_profit,
                sizing.recommended_lots,
                sizing.position_idr,
                sizing.actual_risk_idr,
                gate_result.regime,
                str(fund.get("cash_coverage_ratio")) if fund.get("cash_coverage_ratio") is not None else None,
                int(fund.get("flag_acute_liquidity") or 0),
                int(fund.get("flag_accrual_divergence") or 0),
                gate_result.decision,
                now_str,
            ),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def close_trade(
    trade_id: int,
    exit_price: float,
    exit_date: str | None = None,
    exit_reason: str = "",
    postmortem_note: str = "",
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Closes an open trade and computes deterministic PnL and R-multiple."""
    if exit_price <= 0:
        raise ValueError("exit_price must be positive.")

    conn = _connect(db_path)
    try:
        row = conn.execute("SELECT * FROM trades WHERE id = ?", (trade_id,)).fetchone()
        if not row:
            raise KeyError(f"Trade id {trade_id} not found.")
        if row["status"] == "CLOSED":
            raise ValueError(f"Trade id {trade_id} is already CLOSED.")

        entry_p = float(row["entry_price"])
        sl = float(row["stop_loss"])
        lots = int(row["lots"])
        shares = lots * 100
        pnl_idr = round((exit_price - entry_p) * shares, 2)
        pnl_pct = round(((exit_price - entry_p) / entry_p) * 100.0, 2) if entry_p > 0 else 0.0
        risk_per_share = entry_p - sl
        r_mult = round((exit_price - entry_p) / risk_per_share, 2) if risk_per_share > 0 else 0.0
        x_date = exit_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")

        conn.execute(
            """
            UPDATE trades
            SET status = 'CLOSED',
                exit_date = ?,
                exit_price = ?,
                exit_reason = ?,
                pnl_idr = ?,
                pnl_pct = ?,
                r_multiple = ?,
                postmortem_note = ?
            WHERE id = ?
            """,
            (x_date, exit_price, exit_reason.strip(), pnl_idr, pnl_pct, r_mult, postmortem_note.strip(), trade_id),
        )
        conn.commit()
        updated = conn.execute("SELECT * FROM trades WHERE id = ?", (trade_id,)).fetchone()
        return dict(updated)
    finally:
        conn.close()


def list_trades(status: str | None = None, db_path: Path | None = None) -> list[dict[str, Any]]:
    """Lists recorded trades, optionally filtered by OPEN or CLOSED."""
    conn = _connect(db_path)
    try:
        if status:
            rows = conn.execute(
                "SELECT * FROM trades WHERE status = ? ORDER BY id DESC", (status.upper(),)
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM trades ORDER BY id DESC").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def generate_weekly_digest(
    days: int = 7,
    as_of_date: str | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Produces a deterministic postmortem digest for closed trades in the trailing window."""
    anchor = (
        datetime.strptime(as_of_date, "%Y-%m-%d")
        if as_of_date
        else datetime.now(timezone.utc)
    )
    cutoff = (anchor - timedelta(days=days)).strftime("%Y-%m-%d")
    anchor_str = anchor.strftime("%Y-%m-%d")

    conn = _connect(db_path)
    try:
        closed = conn.execute(
            """
            SELECT * FROM trades
            WHERE status = 'CLOSED' AND exit_date >= ? AND exit_date <= ?
            ORDER BY exit_date ASC
            """,
            (cutoff, anchor_str),
        ).fetchall()
        open_count = int(
            conn.execute("SELECT COUNT(*) FROM trades WHERE status = 'OPEN'").fetchone()[0]
        )
    finally:
        conn.close()

    items = [dict(r) for r in closed]
    if not items:
        return {
            "window_start": cutoff,
            "window_end": anchor_str,
            "closed_count": 0,
            "open_count": open_count,
            "win_rate_pct": 0.0,
            "avg_r_multiple": 0.0,
            "total_pnl_idr": 0.0,
            "by_regime": {},
            "by_book": {},
            "lessons": [],
        }

    wins = sum(1 for t in items if float(t["pnl_idr"] or 0) > 0)
    total_pnl = round(sum(float(t["pnl_idr"] or 0) for t in items), 2)
    avg_r = round(sum(float(t["r_multiple"] or 0) for t in items) / len(items), 2)

    by_regime: dict[str, dict[str, Any]] = {}
    by_book: dict[str, dict[str, Any]] = {}
    lessons: list[str] = []

    for t in items:
        for bucket, key in ((by_regime, t["regime_at_entry"]), (by_book, t["book"])):
            entry = bucket.setdefault(key, {"count": 0, "pnl_idr": 0.0, "wins": 0})
            entry["count"] += 1
            entry["pnl_idr"] = round(entry["pnl_idr"] + float(t["pnl_idr"] or 0), 2)
            if float(t["pnl_idr"] or 0) > 0:
                entry["wins"] += 1

        if t.get("postmortem_note"):
            lessons.append(f"{t['ticker']} ({t['r_multiple']}R): {t['postmortem_note']}")

    return {
        "window_start": cutoff,
        "window_end": anchor_str,
        "closed_count": len(items),
        "open_count": open_count,
        "win_rate_pct": round((wins / len(items)) * 100.0, 1),
        "avg_r_multiple": avg_r,
        "total_pnl_idr": total_pnl,
        "by_regime": by_regime,
        "by_book": by_book,
        "lessons": lessons,
    }
