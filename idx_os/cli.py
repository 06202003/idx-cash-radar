"""Unified CLI for IDX Trading & Fundamental OS."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Sequence

from idx_os.market_regime import analyze_market_regime
from idx_os.risk_gate import evaluate_pre_trade_gate
from idx_os.trade_memory import (
    close_trade,
    generate_weekly_digest,
    get_portfolio_state,
    list_trades,
    log_trade_entry,
    set_initial_capital,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="idx_os", description="IDX Trading & Fundamental Operating System")
    sub = parser.add_subparsers(dest="command", required=True)

    p_reg = sub.add_parser("regime", help="Analyze IDX market breadth, JKSE trend, and exposure limits")
    p_reg.add_argument("--as-of", dest="as_of_date", default=None, help="Optional cutoff date YYYY-MM-DD")
    p_reg.add_argument("--json", action="store_true", help="Output JSON")

    p_port = sub.add_parser("portfolio", help="View or configure portfolio capital and live exposure")
    p_port.add_argument("--set-capital", type=float, default=None, help="Set initial capital (IDR)")
    p_port.add_argument("--json", action="store_true", help="Output JSON")

    p_gate = sub.add_parser("gate", help="Run Pre-Trade Discipline Gate & Position Sizer")
    p_gate.add_argument("ticker", help="IDX ticker (e.g. BBCA, TOTL)")
    p_gate.add_argument("--entry", type=float, required=True, help="Planned entry price (IDR)")
    p_gate.add_argument("--sl", type=float, default=None, help="Optional stop loss price (IDR)")
    p_gate.add_argument("--tp", type=float, default=None, help="Optional take profit price (IDR)")
    p_gate.add_argument("--book", default="SATELLITE", choices=["CORE", "SATELLITE"])
    p_gate.add_argument("--capital", type=float, default=None, help="Override current equity in IDR")
    p_gate.add_argument("--peak", type=float, default=None, help="Override peak equity in IDR")
    p_gate.add_argument("--risk", type=float, default=0.01, help="Base risk fraction per trade (default 0.01)")
    p_gate.add_argument("--thesis", default="", help="Entry thesis")
    p_gate.add_argument("--live", action="store_true", help="Force live Yahoo Finance OHLCV refresh")
    p_gate.add_argument("--log", action="store_true", help="Log trade to trade_memory if not BLOCKED")
    p_gate.add_argument("--json", action="store_true", help="Output JSON")

    p_close = sub.add_parser("close", help="Close an open trade and record postmortem")
    p_close.add_argument("trade_id", type=int, help="Trade ID from trade_memory")
    p_close.add_argument("--exit", type=float, required=True, help="Exit price (IDR)")
    p_close.add_argument("--date", default=None, help="Exit date YYYY-MM-DD")
    p_close.add_argument("--reason", default="", help="Exit reason (TP/SL/TIME/THESIS_BROKEN)")
    p_close.add_argument("--note", default="", help="Postmortem lesson learned")
    p_close.add_argument("--json", action="store_true", help="Output JSON")

    p_trades = sub.add_parser("trades", help="List trades in trade memory")
    p_trades.add_argument("--status", choices=["OPEN", "CLOSED"], default=None)
    p_trades.add_argument("--json", action="store_true", help="Output JSON")

    p_dig = sub.add_parser("digest", help="Generate weekly postmortem performance digest")
    p_dig.add_argument("--days", type=int, default=7)
    p_dig.add_argument("--as-of", dest="as_of_date", default=None)
    p_dig.add_argument("--json", action="store_true", help="Output JSON")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "regime":
        rep = analyze_market_regime(as_of_date=args.as_of_date)
        if args.json:
            print(json.dumps(rep.to_dict(), indent=2))
        else:
            print(f"[IDX MARKET REGIME @ {rep.as_of_date}] {rep.regime}")
            print(
                f"Breadth ({rep.universe_count} saham): >SMA20={rep.pct_above_sma20}% | "
                f">SMA50={rep.pct_above_sma50}% | >SMA200={rep.pct_above_sma200}%"
            )
            print(
                f"JKSE={rep.jkse_close} (SMA50={rep.jkse_sma50}, DistDays25H={rep.distribution_days_25d})"
            )
            print(
                f"Exposure Coach: Max Equity={rep.max_equity_exposure_pct}% "
                f"(Core={rep.core_allocation_pct}%, Satellite={rep.satellite_allocation_pct}%, Cash>={rep.cash_floor_pct}%)"
            )
            for r in rep.rationale:
                print(f"- {r}")
        return 0

    if args.command == "portfolio":
        state = (
            set_initial_capital(args.set_capital)
            if args.set_capital is not None
            else get_portfolio_state()
        )
        if args.json:
            print(json.dumps(state, indent=2))
        else:
            print(
                f"[PORTFOLIO STATE] Equity=Rp {state['current_equity_idr']:,.0f} "
                f"(Peak=Rp {state['peak_equity_idr']:,.0f}, DD={state['drawdown_pct']}%)"
            )
            print(
                f"Realized PnL=Rp {state['realized_pnl_idr']:,.0f} | Open Trades={state['open_count']} | "
                f"Core={state['open_core_pct']}% | Satellite={state['open_satellite_pct']}% | Total={state['open_total_pct']}%"
            )
        return 0

    if args.command == "gate":
        res = evaluate_pre_trade_gate(
            ticker=args.ticker,
            entry_price=args.entry,
            stop_loss=args.sl,
            take_profit=args.tp,
            book=args.book,
            thesis=args.thesis,
            capital_idr=args.capital,
            peak_equity_idr=args.peak,
            base_risk_pct=args.risk,
            live_refresh=args.live,
        )
        logged_id = None
        if args.log and res.decision != "BLOCKED":
            logged_id = log_trade_entry(res, thesis=args.thesis)

        if args.json:
            payload = res.to_dict()
            if logged_id is not None:
                payload["logged_trade_id"] = logged_id
            print(json.dumps(payload, indent=2))
        else:
            print(f"[PRE-TRADE GATE: {res.ticker} ({res.book})] => {res.decision}")
            print(f"Regime: {res.regime} | Circuit Breaker: {res.circuit_breaker.state} (DD={res.circuit_breaker.drawdown_pct}%)")
            if res.sizing:
                s = res.sizing
                print(
                    f"Sizing: Entry={s.entry_price} | SL={s.stop_loss} ({s.sl_source}) | TP={s.take_profit} | "
                    f"R:R={s.rr_ratio}x | Lots={s.recommended_lots} (Rp {s.position_idr:,.0f}, Risk Rp {s.actual_risk_idr:,.0f})"
                )
            for b in res.blocks:
                print(f"  [BLOCK] {b}")
            for w in res.warnings:
                print(f"  [WARN]  {w}")
            if logged_id is not None:
                print(f"  [LOGGED] Trade ID #{logged_id} saved to trade_memory.")
        return 2 if res.decision == "BLOCKED" else 0

    if args.command == "close":
        closed = close_trade(
            trade_id=args.trade_id,
            exit_price=args.exit,
            exit_date=args.date,
            exit_reason=args.reason,
            postmortem_note=args.note,
        )
        if args.json:
            print(json.dumps(closed, indent=2))
        else:
            print(
                f"[CLOSED #{closed['id']} {closed['ticker']}] Exit={closed['exit_price']} | "
                f"PnL=Rp {closed['pnl_idr']:,.0f} ({closed['pnl_pct']}%) | R={closed['r_multiple']}R"
            )
        return 0

    if args.command == "trades":
        rows = list_trades(status=args.status)
        if args.json:
            print(json.dumps(rows, indent=2))
        else:
            for t in rows:
                print(
                    f"#{t['id']} [{t['status']}] {t['ticker']} ({t['book']}) "
                    f"Entry={t['entry_price']} Lots={t['lots']} Regime={t['regime_at_entry']}"
                )
        return 0

    if args.command == "digest":
        dig = generate_weekly_digest(days=args.days, as_of_date=args.as_of_date)
        if args.json:
            print(json.dumps(dig, indent=2))
        else:
            print(f"[WEEKLY DIGEST {dig['window_start']} .. {dig['window_end']}]")
            print(
                f"Closed={dig['closed_count']} | Open={dig['open_count']} | "
                f"WinRate={dig['win_rate_pct']}% | AvgR={dig['avg_r_multiple']}R | TotalPnL=Rp {dig['total_pnl_idr']:,.0f}"
            )
            for lesson in dig["lessons"]:
                print(f"  - {lesson}")
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
