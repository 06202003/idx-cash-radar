"""Telegram command handlers bridging idx-alert-bot to sibling idx-trading-os."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from aiogram.types import Message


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


def _fmt_rp(val: float | None) -> str:
    if val is None:
        return "-"
    sign = "-" if val < 0 else ""
    return f"{sign}Rp {int(round(abs(val))):,}".replace(",", ".")


async def cmd_regime(message: Message) -> None:
    """Handles /regime command to show IDX market regime & Core/Satellite exposure caps."""
    if not _ensure_os_on_path():
        await message.answer("⚠️ `idx-trading-os` belum tersedia di workspace ini.")
        return

    from idx_os.market_regime import analyze_market_regime

    rep = analyze_market_regime()
    icon = "🟢" if rep.regime == "RISK_ON" else ("🟡" if rep.regime == "CAUTIOUS" else "🔴")
    lines = [
        f"{icon} *IDX MARKET REGIME* (`{rep.as_of_date}`)",
        f"Status: *{rep.regime}*",
        f"Breadth ({rep.universe_count} saham): `>SMA20 {rep.pct_above_sma20}%` | `>SMA50 {rep.pct_above_sma50}%` | `>SMA200 {rep.pct_above_sma200}%`",
        f"JKSE Trend: `{rep.jkse_trend}` | Dist. Days (25H): `{rep.distribution_days_25d}`",
        f"Batas Ekuitas: *{rep.max_equity_exposure_pct}%* (Core `{rep.core_allocation_pct}%` | Satellite `{rep.satellite_allocation_pct}%`)",
    ]
    if rep.reasons:
        lines.append("")
        lines.extend(f"• {r}" for r in rep.reasons)
    await message.answer("\n".join(lines), parse_mode="Markdown")


async def cmd_gate(message: Message) -> None:
    """Handles /gate <TICKER> <ENTRY> [SL] [TP] [CORE|SATELLITE] [log]."""
    if not _ensure_os_on_path():
        await message.answer("⚠️ `idx-trading-os` belum tersedia di workspace ini.")
        return

    tokens = (message.text or "").strip().split()[1:]
    if len(tokens) < 2:
        await message.answer(
            "Format: `/gate <TICKER> <ENTRY> [SL] [TP] [CORE|SATELLITE] [log]`\n"
            "Contoh:\n"
            "• `/gate BBCA 9500`\n"
            "• `/gate BBCA 9500 9000 10500 CORE log`",
            parse_mode="Markdown",
        )
        return

    ticker = tokens[0].upper().replace(".JK", "")
    try:
        entry = float(tokens[1])
    except ValueError:
        await message.answer("❌ Harga entry harus berupa angka.")
        return

    sl: float | None = None
    tp: float | None = None
    book = "SATELLITE"
    do_log = False
    nums: list[float] = []

    for tok in tokens[2:]:
        up = tok.upper()
        if up in ("CORE", "SATELLITE"):
            book = up
        elif up == "LOG":
            do_log = True
        else:
            try:
                nums.append(float(tok))
            except ValueError:
                pass

    if len(nums) >= 1:
        sl = nums[0]
    if len(nums) >= 2:
        tp = nums[1]

    from idx_os.risk_gate import evaluate_pre_trade_gate
    from idx_os.trade_memory import log_trade_entry

    res = evaluate_pre_trade_gate(
        ticker=ticker,
        entry_price=entry,
        stop_loss=sl,
        take_profit=tp,
        book=book,
    )

    icon = "✅" if res.decision == "APPROVED" else ("⚠️" if res.decision == "WARN" else "⛔")
    lines = [
        f"{icon} *PRE-TRADE GATE: {res.ticker} [{res.book}] -> {res.decision}*",
        f"Regime: `{res.regime}` | Circuit Breaker: `{res.circuit_breaker.state}` (DD `{res.circuit_breaker.drawdown_pct}%`)",
    ]

    if res.confluence:
        cf = res.confluence
        rsi_str = f" (RSI {cf.get('rsi14')})" if cf.get("rsi14") is not None else ""
        lines.extend([
            "",
            f"🔗 *Cross-Analysis ({cf.get('alignment', '-')})*:",
            f"• XBRL: `{cf.get('fundamental_status', '-')}` | Tren: `{cf.get('technical_trend', '-')}{rsi_str}`",
            f"• Broker Flow: `{cf.get('broker_flow', '-')}` | Regime: `{cf.get('regime', '-')}`",
        ])
        if cf.get("v2_range_68"):
            r68 = cf["v2_range_68"]
            r90 = cf.get("v2_range_90")
            lines.append(f"🔭 *Proyeksi 5H* (`{cf.get('bias_5d', '-')}`):")
            lines.append(f"• Normal (68% / ~69% acc): `Rp {r68[0]:,} – {r68[1]:,}`".replace(",", "."))
            if r90:
                lines.append(f"• Ekstrem (90% / ~90% acc): `Rp {r90[0]:,} – {r90[1]:,}`".replace(",", "."))
        if cf.get("anchor_buyer"):
            lines.append(f"• Anchor Buyer: `{cf['anchor_buyer']}`")

    if res.sizing:
        sz = res.sizing
        lines.extend([
            "",
            f"📐 *Position Sizing:*",
            f"• Entry: `{sz.entry_price}` | SL (`{sz.sl_source}`): `{sz.stop_loss}` | TP: `{sz.take_profit}`",
            f"• Lot BEI: *{sz.recommended_lots} lot* (`{_fmt_rp(sz.position_idr)}`)",
            f"• R:R: `{sz.rr_ratio}x` | Risk: `{_fmt_rp(sz.actual_risk_idr)}` (`{sz.risk_pct_effective}%`)",
        ])

    if res.blocks:
        lines.append("")
        lines.append("⛔ *BLOCKED:*")
        lines.extend(f"• {b}" for b in res.blocks)

    if res.warnings:
        lines.append("")
        lines.append("⚠️ *WARNINGS:*")
        lines.extend(f"• {w}" for w in res.warnings)

    if do_log:
        if res.decision != "BLOCKED" and res.sizing is not None:
            tid = log_trade_entry(res)
            lines.append("")
            lines.append(f"💾 Tersimpan ke Trade Memory: *#{tid}*")
        else:
            lines.append("")
            lines.append("❌ Tidak disimpan ke Trade Memory karena status `BLOCKED`.")

    await message.answer("\n".join(lines), parse_mode="Markdown")


async def cmd_trades(message: Message) -> None:
    """Handles /trades command to list open and recent closed trades."""
    if not _ensure_os_on_path():
        await message.answer("⚠️ `idx-trading-os` belum tersedia di workspace ini.")
        return

    from idx_os.trade_memory import get_portfolio_state, list_trades

    state = get_portfolio_state()
    open_trades = list_trades(status="OPEN")
    closed_trades = list_trades(status="CLOSED")[:5]

    lines = [
        f"📒 *TRADE MEMORY* | Ekuitas: `{_fmt_rp(state['current_equity_idr'])}` (DD `{state['drawdown_pct']}%`)",
        f"Eksposur Open: `{state['open_total_pct']}%` (Core `{state['open_core_pct']}%` | Sat `{state['open_satellite_pct']}%`)",
        "",
        f"*Posisi OPEN ({len(open_trades)}):*",
    ]
    if not open_trades:
        lines.append("• Tidak ada posisi terbuka.")
    else:
        for t in open_trades:
            lines.append(
                f"• `#{t['id']}` *{t['ticker']}* [{t['book']}] @ `{t['entry_price']}` x `{t['lots']} lot` (SL `{t['stop_loss']}` / TP `{t['take_profit']}`)"
            )

    if closed_trades:
        lines.append("")
        lines.append("*Riwayat CLOSED (5 terbaru):*")
        for t in closed_trades:
            lines.append(
                f"• `#{t['id']}` *{t['ticker']}* -> `{_fmt_rp(t.get('pnl_idr'))}` (`{t.get('r_multiple', 0)}R` | {t.get('exit_reason') or '-'})"
            )

    await message.answer("\n".join(lines), parse_mode="Markdown")


async def cmd_close(message: Message) -> None:
    """Handles /close <ID> <EXIT_PRICE> [REASON]."""
    if not _ensure_os_on_path():
        await message.answer("⚠️ `idx-trading-os` belum tersedia di workspace ini.")
        return

    tokens = (message.text or "").strip().split()[1:]
    if len(tokens) < 2:
        await message.answer("Format: `/close <ID> <HARGA_EXIT> [TP|SL|TIME]`", parse_mode="Markdown")
        return

    try:
        trade_id = int(tokens[0].lstrip("#"))
        exit_price = float(tokens[1])
    except ValueError:
        await message.answer("❌ ID harus angka bulat dan harga exit harus angka.")
        return

    reason = " ".join(tokens[2:]) if len(tokens) > 2 else ""
    from idx_os.trade_memory import close_trade

    try:
        closed = close_trade(trade_id=trade_id, exit_price=exit_price, exit_reason=reason)
    except ValueError as exc:
        await message.answer(f"❌ {exc}")
        return

    pnl = closed.get("pnl_idr")
    r_mult = closed.get("r_multiple")
    await message.answer(
        f"✅ Trade `#{trade_id}` (*{closed['ticker']}*) ditutup @ `{exit_price}`.\n"
        f"PnL: *{_fmt_rp(pnl)}* (`{r_mult}R`)",
        parse_mode="Markdown",
    )


async def cmd_digest(message: Message) -> None:
    """Handles /digest command to show 7-day postmortem summary."""
    if not _ensure_os_on_path():
        await message.answer("⚠️ `idx-trading-os` belum tersedia di workspace ini.")
        return

    from idx_os.trade_memory import generate_weekly_digest

    d: dict[str, Any] = generate_weekly_digest(days=7)
    lines = [
        f"📊 *WEEKLY POSTMORTEM DIGEST (7 Hari)*",
        f"• Trade Closed: `{d['closed_count']}` | Open: `{d['open_count']}`",
        f"• Win Rate: `{d['win_rate_pct']}%` | Avg R: `{d['avg_r_multiple']}R`",
        f"• Total PnL: *{_fmt_rp(d['total_pnl_idr'])}*",
        f"• Ekuitas: `{_fmt_rp(d['current_equity_idr'])}` (DD `{d['drawdown_pct']}%`)",
    ]
    await message.answer("\n".join(lines), parse_mode="Markdown")
