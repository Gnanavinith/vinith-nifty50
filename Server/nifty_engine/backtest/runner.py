"""Historical backtest runner replaying 5m candles through the live strategy/risk code."""

from __future__ import annotations

import pandas as pd

from nifty_engine.config import AppConfig
from nifty_engine.data.resample import candle_close_time, filter_session_candles, resample_candles
from nifty_engine.engine.risk import RiskManager
from nifty_engine.engine.scorer import ConfluenceScorer, compute_1h_bias, extract_key_levels
from nifty_engine.engine.signals import Signal, SignalStatus, SignalTracker
from nifty_engine.backtest.report import BacktestReport, BacktestTrade, build_report
from nifty_engine.strategies import build_strategies
from nifty_engine.strategies.base import CandidateSignal, Strategy, StrategyContext


class BacktestRunner:
    """Replays historical 5m candles through the exact Phase 1 strategy/scorer/risk pipeline."""

    def __init__(
        self,
        config: AppConfig,
        strategies: list[Strategy] | None = None,
    ) -> None:
        self.config = config
        self.strategies = strategies if strategies is not None else build_strategies(config)

    def compute_trade_costs(self, sig: Signal) -> float:
        """Estimate brokerage, STT, exchange txn charges, GST, and slippage in INR."""
        bt = self.config.backtest
        qty = sig.lots * sig.lot_size
        entry_val = sig.entry * qty
        exit_px = sig.close_price if sig.close_price is not None else sig.entry
        exit_val = exit_px * qty

        # Flat brokerage per order (entry + exit)
        brokerage = bt.brokerage_per_order * 2.0
        # STT applies on sell leg in Indian equity/index derivatives
        sell_turnover = exit_val if sig.direction == "BUY" else entry_val
        stt = sell_turnover * bt.stt_sell_pct
        exch = (entry_val + exit_val) * bt.exchange_txn_pct
        gst = (brokerage + exch) * bt.gst_pct
        slippage = 2.0 * bt.slippage_points * qty
        return round(brokerage + stt + exch + gst + slippage, 2)

    def run(
        self,
        index_5m: pd.DataFrame,
        futures_5m: pd.DataFrame | None = None,
        warmup_bars: int = 100,
    ) -> BacktestReport:
        """Replay 5m candles chronologically without lookahead and return BacktestReport."""
        s_start = self.config.market.session_start
        s_end = self.config.market.session_end

        idx_5m = filter_session_candles(index_5m, session_start=s_start, session_end=s_end)
        if idx_5m.empty:
            return build_report([], self.config.backtest.initial_capital)

        fut_5m = (
            filter_session_candles(futures_5m, session_start=s_start, session_end=s_end)
            if futures_5m is not None and not futures_5m.empty
            else pd.DataFrame(columns=idx_5m.columns)
        )

        # Precompute higher timeframes and their exact close timestamps to prevent lookahead
        idx_15m = resample_candles(idx_5m, "15m", session_start=s_start, session_end=s_end)
        idx_1h = resample_candles(idx_5m, "1h", session_start=s_start, session_end=s_end)
        idx_1d = resample_candles(idx_5m, "1d", session_start=s_start, session_end=s_end)

        idx_15m_closes = pd.DatetimeIndex(
            [candle_close_time(ts, "15m", s_end) for ts in idx_15m.index]
        )
        idx_1h_closes = pd.DatetimeIndex(
            [candle_close_time(ts, "1h", s_end) for ts in idx_1h.index]
        )
        idx_1d_closes = pd.DatetimeIndex(
            [candle_close_time(ts, "1d", s_end) for ts in idx_1d.index]
        )

        fut_15m = (
            resample_candles(fut_5m, "15m", session_start=s_start, session_end=s_end)
            if not fut_5m.empty
            else fut_5m
        )
        fut_15m_closes = (
            pd.DatetimeIndex([candle_close_time(ts, "15m", s_end) for ts in fut_15m.index])
            if not fut_15m.empty
            else pd.DatetimeIndex([])
        )

        scorer = ConfluenceScorer(self.config.scoring)
        risk = RiskManager(self.config)
        tracker = SignalTracker()
        seen_x_pivots: set[str] = set()
        daily_strat_counts: dict[tuple[str, str], int] = {}
        last_15m_ts: pd.Timestamp | None = None

        for bar_i in range(len(idx_5m)):
            bar_open_ts = idx_5m.index[bar_i]
            bar_row = idx_5m.iloc[bar_i]
            now_close_ts = candle_close_time(bar_open_ts, "5m", s_end)

            # Update open signals on every closed 5m bar
            events = tracker.evaluate_bar(
                bar_open_ts,
                float(bar_row["open"]),
                float(bar_row["high"]),
                float(bar_row["low"]),
                float(bar_row["close"]),
            )
            for ev in events:
                sig = next((s for s in tracker.all_signals if s.signal_id == ev.signal_id), None)
                if sig is not None and sig.status.is_terminal:
                    is_so = sig.status == SignalStatus.SL_HIT and (sig.realized_r or 0.0) < 0
                    risk.record_trade_outcome(
                        bar_open_ts.date(), is_stop_out=is_so, pnl_inr=sig.pnl_inr or 0.0
                    )

            if bar_i < warmup_bars:
                continue

            cur_idx_5m = idx_5m.iloc[: bar_i + 1]
            cur_idx_15m = idx_15m.loc[idx_15m_closes <= now_close_ts]
            cur_idx_1h = idx_1h.loc[idx_1h_closes <= now_close_ts]
            cur_idx_1d = idx_1d.loc[idx_1d_closes <= now_close_ts]

            cur_fut_5m = fut_5m.loc[fut_5m.index <= bar_open_ts] if not fut_5m.empty else fut_5m
            cur_fut_15m = (
                fut_15m.loc[fut_15m_closes <= now_close_ts] if not fut_15m.empty else fut_15m
            )

            latest_15m = cur_idx_15m.index[-1] if not cur_idx_15m.empty else None
            is_new_15m = latest_15m is not None and (last_15m_ts is None or latest_15m > last_15m_ts)
            if latest_15m is not None:
                last_15m_ts = latest_15m

            idx_frames = {
                "5m": cur_idx_5m,
                "15m": cur_idx_15m,
                "1h": cur_idx_1h,
                "1d": cur_idx_1d,
            }
            fut_frames = {
                "5m": cur_fut_5m,
                "15m": cur_fut_15m,
            }

            allowed, _ = risk.can_emit_signal(now_close_ts.to_pydatetime())
            bias = compute_1h_bias(
                cur_idx_1h,
                ema_period=self.config.scoring.bias_ema_period,
                pivot_length=self.config.scoring.bias_pivot_length,
            )
            key_levels = extract_key_levels(idx_frames, fut_frames)

            today_str = bar_open_ts.date().isoformat()
            d_counts = {
                strat: cnt
                for (d_str, strat), cnt in daily_strat_counts.items()
                if d_str == today_str
            }
            ctx = StrategyContext(
                index_frames=idx_frames,
                futures_frames=fut_frames,
                now=now_close_ts,
                daily_trades_by_strategy=d_counts,
                seen_x_pivots=seen_x_pivots,
            )

            candidates: list[CandidateSignal] = []
            for strat in self.strategies:
                if not strat.enabled:
                    continue
                tf = getattr(getattr(strat, "cfg", None), "timeframe", "5m")
                if tf == "15m" and not is_new_15m:
                    continue
                candidates.extend(strat.evaluate(ctx))

            for cand in candidates:
                scorer.record_candidate(cand, bar_i)

            if not allowed:
                continue

            for cand in candidates:
                still_ok, _ = risk.can_emit_signal(now_close_ts.to_pydatetime())
                if not still_ok:
                    break
                breakdown = scorer.score_candidate(
                    cand,
                    bias=bias,
                    key_levels=key_levels,
                    bar_seq=bar_i,
                    batch_candidates=candidates,
                )
                if breakdown is None:
                    continue

                lots, risk_pct = risk.calculate_lots(cand.entry, cand.sl, breakdown.total)
                if lots < 1:
                    continue

                sig = Signal(
                    strategy=cand.strategy,
                    direction=cand.direction,
                    timeframe=cand.timeframe,
                    created_at=cand.timestamp,
                    entry=cand.entry,
                    sl=cand.sl,
                    tp1=cand.tp1,
                    tp2=cand.tp2,
                    rr_tp2=round(cand.rr_tp2, 3),
                    score=breakdown.total,
                    risk_pct=risk_pct,
                    lots=lots,
                    lot_size=risk.current_lot_size,
                    reason=cand.reason,
                    metadata=dict(cand.metadata),
                )
                tracker.add(sig)
                risk.record_signal_emitted(bar_open_ts.date())
                key = (today_str, cand.strategy)
                daily_strat_counts[key] = daily_strat_counts.get(key, 0) + 1

        # Convert closed/resolved signals into BacktestTrades
        bt_trades: list[BacktestTrade] = []
        for sig in tracker.all_signals:
            if not sig.status.is_terminal:
                # Close remaining open signal at last bar close for mark-to-market reporting
                last_close = float(idx_5m["close"].iloc[-1])
                if sig.status == SignalStatus.PENDING:
                    sig.status = SignalStatus.EXPIRED
                    sig.realized_r = 0.0
                    sig.pnl_inr = 0.0
                else:
                    risk_pts = max(sig.risk_points, 1e-9)
                    sign = 1.0 if sig.direction == "BUY" else -1.0
                    rem_r = sign * (last_close - sig.entry) / risk_pts
                    if sig.status == SignalStatus.TP1_HIT:
                        tp1_r = abs(sig.tp1 - sig.entry) / risk_pts
                        sig.realized_r = round(0.5 * tp1_r + 0.5 * rem_r, 3)
                    else:
                        sig.realized_r = round(rem_r, 3)
                    sig.close_price = last_close
                    sig.closed_at = idx_5m.index[-1]
                    sig.pnl_inr = round(sig.realized_r * risk_pts * sig.lots * sig.lot_size, 2)

            gross_pnl = float(sig.pnl_inr or 0.0)
            costs = 0.0 if sig.status == SignalStatus.EXPIRED else self.compute_trade_costs(sig)
            net_pnl = round(gross_pnl - costs, 2)
            bt_trades.append(
                BacktestTrade(
                    signal_id=sig.signal_id,
                    strategy=sig.strategy,
                    direction=sig.direction,
                    timeframe=sig.timeframe,
                    created_at=sig.created_at.isoformat(),
                    closed_at=sig.closed_at.isoformat() if sig.closed_at else None,
                    entry=sig.entry,
                    sl=sig.sl,
                    tp1=sig.tp1,
                    tp2=sig.tp2,
                    score=sig.score,
                    lots=sig.lots,
                    lot_size=sig.lot_size,
                    status=sig.status.value,
                    realized_r=float(sig.realized_r or 0.0),
                    gross_pnl_inr=round(gross_pnl, 2),
                    costs_inr=costs,
                    net_pnl_inr=net_pnl,
                )
            )

        return build_report(bt_trades, initial_capital=self.config.backtest.initial_capital)
