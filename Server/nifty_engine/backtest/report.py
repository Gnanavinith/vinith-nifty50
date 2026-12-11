"""Backtest performance metrics and report formatter."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np


@dataclass
class BacktestTrade:
    signal_id: str
    strategy: str
    direction: str
    timeframe: str
    created_at: str
    closed_at: str | None
    entry: float
    sl: float
    tp1: float
    tp2: float
    score: int
    lots: int
    lot_size: int
    status: str
    realized_r: float
    gross_pnl_inr: float
    costs_inr: float
    net_pnl_inr: float


@dataclass
class StrategyStats:
    strategy: str
    total_signals: int
    closed_trades: int
    expired_signals: int
    wins: int
    losses: int
    win_rate_pct: float
    avg_r: float
    profit_factor: float
    net_pnl_inr: float


@dataclass
class BacktestReport:
    initial_capital: float
    ending_capital: float
    total_signals: int
    closed_trades: int
    expired_signals: int
    win_rate_pct: float
    avg_r: float
    profit_factor: float
    max_drawdown_inr: float
    max_drawdown_pct: float
    total_gross_pnl_inr: float
    total_costs_inr: float
    total_net_pnl_inr: float
    per_strategy: dict[str, StrategyStats] = field(default_factory=dict)
    trades: list[BacktestTrade] = field(default_factory=list)


def _compute_group_stats(name: str, trades: list[BacktestTrade]) -> StrategyStats:
    expired = [t for t in trades if t.status == "EXPIRED"]
    closed = [t for t in trades if t.status != "EXPIRED"]
    wins = [t for t in closed if t.net_pnl_inr > 0]
    losses = [t for t in closed if t.net_pnl_inr <= 0]

    win_rate = (len(wins) / len(closed) * 100.0) if closed else 0.0
    avg_r = float(np.mean([t.realized_r for t in closed])) if closed else 0.0
    gross_win = sum(t.net_pnl_inr for t in wins)
    gross_loss = abs(sum(t.net_pnl_inr for t in losses))
    if gross_loss > 0:
        pf = gross_win / gross_loss
    elif gross_win > 0:
        pf = float("inf")
    else:
        pf = 0.0

    return StrategyStats(
        strategy=name,
        total_signals=len(trades),
        closed_trades=len(closed),
        expired_signals=len(expired),
        wins=len(wins),
        losses=len(losses),
        win_rate_pct=round(win_rate, 2),
        avg_r=round(avg_r, 3),
        profit_factor=round(pf, 3) if pf != float("inf") else float("inf"),
        net_pnl_inr=round(sum(t.net_pnl_inr for t in closed), 2),
    )


def build_report(trades: list[BacktestTrade], initial_capital: float) -> BacktestReport:
    """Compute portfolio and per-strategy metrics from simulated BacktestTrade list."""
    overall = _compute_group_stats("ALL", trades)
    equity = initial_capital
    peak = initial_capital
    max_dd_inr = 0.0
    max_dd_pct = 0.0

    for t in trades:
        if t.status == "EXPIRED":
            continue
        equity += t.net_pnl_inr
        if equity > peak:
            peak = equity
        dd = peak - equity
        if dd > max_dd_inr:
            max_dd_inr = dd
            max_dd_pct = (dd / peak * 100.0) if peak > 0 else 0.0

    by_strat: dict[str, list[BacktestTrade]] = {}
    for t in trades:
        by_strat.setdefault(t.strategy, []).append(t)

    per_strategy = {
        strat: _compute_group_stats(strat, group)
        for strat, group in sorted(by_strat.items())
    }

    closed = [t for t in trades if t.status != "EXPIRED"]
    return BacktestReport(
        initial_capital=round(initial_capital, 2),
        ending_capital=round(equity, 2),
        total_signals=overall.total_signals,
        closed_trades=overall.closed_trades,
        expired_signals=overall.expired_signals,
        win_rate_pct=overall.win_rate_pct,
        avg_r=overall.avg_r,
        profit_factor=overall.profit_factor,
        max_drawdown_inr=round(max_dd_inr, 2),
        max_drawdown_pct=round(max_dd_pct, 2),
        total_gross_pnl_inr=round(sum(t.gross_pnl_inr for t in closed), 2),
        total_costs_inr=round(sum(t.costs_inr for t in closed), 2),
        total_net_pnl_inr=round(sum(t.net_pnl_inr for t in closed), 2),
        per_strategy=per_strategy,
        trades=trades,
    )


def format_report(report: BacktestReport) -> str:
    """Format BacktestReport as a readable CLI summary table."""
    lines = [
        "=== NIFTY 50 BACKTEST REPORT (SIGNAL-ONLY SIMULATION) ===",
        f"Initial Capital : INR {report.initial_capital:,.2f}",
        f"Ending Capital  : INR {report.ending_capital:,.2f}",
        f"Net PnL         : INR {report.total_net_pnl_inr:,.2f} "
        f"(Gross: {report.total_gross_pnl_inr:,.2f}, Costs: {report.total_costs_inr:,.2f})",
        f"Signals         : {report.total_signals} "
        f"(Closed: {report.closed_trades}, Expired: {report.expired_signals})",
        f"Win Rate        : {report.win_rate_pct:.2f}% | Avg R: {report.avg_r:+.3f}R | "
        f"Profit Factor: {report.profit_factor}",
        f"Max Drawdown    : INR {report.max_drawdown_inr:,.2f} ({report.max_drawdown_pct:.2f}%)",
        "",
        "Per-Strategy Breakdown:",
        f"{'Strategy':<18} {'Closed':>6} {'Exp':>4} {'Win%':>7} {'AvgR':>7} {'PF':>7} {'NetPnL(INR)':>14}",
        "-" * 69,
    ]
    for strat, st in report.per_strategy.items():
        pf_str = "inf" if st.profit_factor == float("inf") else f"{st.profit_factor:.2f}"
        lines.append(
            f"{strat:<18} {st.closed_trades:>6} {st.expired_signals:>4} "
            f"{st.win_rate_pct:>6.1f}% {st.avg_r:>+7.3f} {pf_str:>7} {st.net_pnl_inr:>14,.2f}"
        )
    return "\n".join(lines)
