"""Asyncio signal engine scheduler running on closed candles (Phase 1: signal-only)."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any

import pandas as pd

from nifty_engine.brokers.base import IST, BrokerClient, Tick, TokenExpiredError
from nifty_engine.config import AppConfig
from nifty_engine.data.candles import MarketDataManager, TickBarAggregator, is_trading_day, is_within_session
from nifty_engine.engine.risk import RiskManager
from nifty_engine.engine.scorer import ConfluenceScorer, compute_1h_bias, extract_key_levels
from nifty_engine.engine.signals import Signal, SignalEvent, SignalTracker
from nifty_engine.notify.telegram import TelegramNotifier
from nifty_engine.storage.db import SignalDatabase, create_signal_database
from nifty_engine.strategies import build_strategies
from nifty_engine.strategies.base import CandidateSignal, Strategy, StrategyContext

logger = logging.getLogger(__name__)


class SignalEngine:
    """Coordinates data sync, strategy evaluation, scoring, risk checks, and alerts."""

    def __init__(
        self,
        config: AppConfig,
        broker: BrokerClient,
        db: SignalDatabase | None = None,
        notifier: TelegramNotifier | None = None,
        data_manager: MarketDataManager | None = None,
        strategies: list[Strategy] | None = None,
    ) -> None:
        if config.execution_enabled:
            raise ValueError("Phase 1 safety: execution_enabled must be False.")
        self.config = config
        self.broker = broker
        self.db = db or create_signal_database(config)
        self.notifier = notifier or TelegramNotifier(config.telegram, mode=config.mode, db=self.db)
        self.data_manager = data_manager or MarketDataManager(broker, config)
        self.strategies = strategies if strategies is not None else build_strategies(config)

        self.scorer = ConfluenceScorer(config.scoring)
        self.risk = RiskManager(config)
        self.tracker = SignalTracker(self.db.get_open_signals())
        self.tick_aggregator = TickBarAggregator(interval_minutes=5)

        self._seen_x_pivots: set[str] = {
            s.metadata["x_pivot_key"]
            for s in self.db.list_signals(limit=200)
            if "x_pivot_key" in s.metadata
        }
        self._daily_strategy_counts: dict[tuple[str, str], int] = {}
        self._last_processed_5m: pd.Timestamp | None = None
        self._last_processed_15m: pd.Timestamp | None = None
        self._bar_seq: int = 0
        self._stop_event = asyncio.Event()
        self.status_info: dict[str, Any] = {
            "mode": config.mode,
            "execution_enabled": False,
            "started_at": datetime.now(IST).isoformat(),
            "last_candle_ts": None,
            "last_bias": "NEUTRAL",
            "signals_today": 0,
            "open_signals": len(self.tracker.open_signals),
            "last_error": None,
        }

        # Hydrate today's daily risk counters from DB
        today = datetime.now(IST).date()
        for sig in self.db.list_signals(limit=100, trading_date=today):
            self.risk.record_signal_emitted(today)
            key = (today.isoformat(), sig.strategy)
            self._daily_strategy_counts[key] = self._daily_strategy_counts.get(key, 0) + 1
            if sig.status.value == "SL_HIT" and (sig.realized_r or 0.0) < 0:
                self.risk.record_trade_outcome(today, is_stop_out=True, pnl_inr=sig.pnl_inr or 0.0)
            elif sig.closed_at is not None and sig.pnl_inr is not None:
                self.risk.record_trade_outcome(today, is_stop_out=False, pnl_inr=sig.pnl_inr)

    def refresh_lot_size(self) -> int:
        last_saved = self.db.get_meta("last_lot_size")
        last_int = int(last_saved) if last_saved else None
        lot_size = self.risk.refresh_lot_size(self.broker, last_known_lot_size=last_int)
        self.db.set_meta("last_lot_size", str(lot_size))
        return lot_size

    async def process_closed_snapshot(
        self,
        index_frames: dict[str, pd.DataFrame],
        futures_frames: dict[str, pd.DataFrame],
        now: datetime | None = None,
    ) -> tuple[list[Signal], list[SignalEvent]]:
        """Evaluate closed candles once and emit/update signals & notifications."""
        now_ist = (now or datetime.now(IST)).astimezone(IST)
        now_ts = pd.Timestamp(now_ist)
        df_5m = index_frames.get("5m")
        df_15m = index_frames.get("15m")
        df_1h = index_frames.get("1h")
        if df_5m is None or df_5m.empty:
            return [], []

        latest_5m_ts = df_5m.index[-1]
        latest_15m_ts = df_15m.index[-1] if df_15m is not None and not df_15m.empty else None

        # Only evaluate when a new closed bar arrives
        is_new_5m = self._last_processed_5m is None or latest_5m_ts > self._last_processed_5m
        is_new_15m = latest_15m_ts is not None and (
            self._last_processed_15m is None or latest_15m_ts > self._last_processed_15m
        )
        if not (is_new_5m or is_new_15m):
            return [], []

        self._bar_seq += 1
        events: list[SignalEvent] = []

        # 1) Advance active/pending signals on newly closed 5m bars
        bars_to_eval = (
            df_5m[df_5m.index > self._last_processed_5m]
            if self._last_processed_5m is not None
            else df_5m.iloc[-1:]
        )
        for ts, row in bars_to_eval.iterrows():
            bar_events = self.tracker.evaluate_bar(
                ts,
                float(row["open"]),
                float(row["high"]),
                float(row["low"]),
                float(row["close"]),
            )
            for ev in bar_events:
                events.append(ev)
                sig = next((s for s in self.tracker.all_signals if s.signal_id == ev.signal_id), None)
                if sig is not None:
                    self.db.update_signal(sig)
                    if sig.status.is_terminal:
                        is_stop_out = sig.status.value == "SL_HIT" and (sig.realized_r or 0.0) < 0
                        self.risk.record_trade_outcome(
                            now_ist.date(),
                            is_stop_out=is_stop_out,
                            pnl_inr=sig.pnl_inr or 0.0,
                        )
                await self.notifier.send_event(ev)

        self._last_processed_5m = latest_5m_ts
        if latest_15m_ts is not None:
            self._last_processed_15m = latest_15m_ts

        # 2) Compute bias & key levels
        bias = compute_1h_bias(
            df_1h,
            ema_period=self.config.scoring.bias_ema_period,
            pivot_length=self.config.scoring.bias_pivot_length,
        )
        key_levels = extract_key_levels(index_frames, futures_frames)

        # 3) Check global risk gate (holiday, blackout, daily limits)
        allowed, gate_reason = self.risk.can_emit_signal(now_ist)
        today_str = now_ist.date().isoformat()
        daily_counts = {
            strat: cnt
            for (d_str, strat), cnt in self._daily_strategy_counts.items()
            if d_str == today_str
        }

        ctx = StrategyContext(
            index_frames=index_frames,
            futures_frames=futures_frames,
            now=now_ts,
            daily_trades_by_strategy=daily_counts,
            seen_x_pivots=self._seen_x_pivots,
        )

        # Evaluate strategies matching newly closed timeframes
        candidates: list[CandidateSignal] = []
        for strat in self.strategies:
            if not strat.enabled:
                continue
            tf = getattr(getattr(strat, "cfg", None), "timeframe", "5m")
            if tf == "15m" and not is_new_15m:
                continue
            try:
                found = strat.evaluate(ctx)
                candidates.extend(found)
            except Exception as exc:
                logger.exception("Strategy %s raised error: %s", strat.name, exc)

        for cand in candidates:
            self.scorer.record_candidate(cand, self._bar_seq)

        emitted: list[Signal] = []
        if allowed:
            for cand in candidates:
                still_ok, _ = self.risk.can_emit_signal(now_ist)
                if not still_ok:
                    break
                breakdown = self.scorer.score_candidate(
                    cand,
                    bias=bias,
                    key_levels=key_levels,
                    bar_seq=self._bar_seq,
                    batch_candidates=candidates,
                )
                if breakdown is None:
                    continue

                lots, risk_pct = self.risk.calculate_lots(
                    cand.entry, cand.sl, breakdown.total
                )
                if lots < 1:
                    logger.info(
                        "Skipping %s %s: calculated lots=0 (stop distance %.2f pts)",
                        cand.strategy,
                        cand.direction,
                        cand.risk_points,
                    )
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
                    lot_size=self.risk.current_lot_size,
                    reason=cand.reason,
                    metadata={
                        **cand.metadata,
                        "bias": bias,
                        "score_breakdown": {
                            "base": breakdown.base,
                            "trend": breakdown.trend,
                            "second_strategy": breakdown.second_strategy,
                            "key_level": breakdown.key_level,
                        },
                        "matched_levels": breakdown.matched_levels,
                        "agreeing_strategies": breakdown.agreeing_strategies,
                    },
                )
                self.tracker.add(sig)
                self.db.insert_signal(sig)
                self.risk.record_signal_emitted(now_ist.date())
                key = (today_str, cand.strategy)
                self._daily_strategy_counts[key] = self._daily_strategy_counts.get(key, 0) + 1
                emitted.append(sig)
                await self.notifier.send_signal(sig)
        elif candidates:
            logger.info("Gate blocked %d candidate(s): %s", len(candidates), gate_reason)

        self.status_info.update(
            {
                "last_candle_ts": latest_5m_ts.isoformat(),
                "last_bias": bias,
                "signals_today": self.risk.get_state(now_ist.date()).signals_emitted,
                "open_signals": len(self.tracker.open_signals),
                "last_error": None,
            }
        )
        return emitted, events

    def stop(self) -> None:
        self._stop_event.set()
        if hasattr(self.broker, "stop_stream"):
            self.broker.stop_stream()

    async def _on_tick(self, tick: Tick) -> None:
        closed = self.tick_aggregator.on_tick(tick)
        if closed is not None:
            open_ts, bar = closed
            df = pd.DataFrame([bar]).set_index("timestamp")
            self.data_manager.cache.save(tick.symbol, "5m", df)
            logger.debug("Cached live 5m bar for %s at %s", tick.symbol, open_ts)

    async def run(self) -> None:
        """Main asyncio loop: streams ticks and evaluates strategies on every 5m close."""
        logger.info("Starting NIFTY 50 Signal Engine in %s mode (Phase 1: signal-only)", self.config.mode)
        self.refresh_lot_size()

        ws_task: asyncio.Task | None = None
        if self.config.mode == "live":
            ws_task = asyncio.create_task(
                self.broker.stream_ticks(
                    [self.config.broker.index_symbol, self.config.broker.futures_symbol],
                    self._on_tick,
                )
            )

        async def _subscriber_sync_loop() -> None:
            while not self._stop_event.is_set():
                await self.notifier.sync_subscribers()
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=15.0)
                except asyncio.TimeoutError:
                    pass

        sub_task = asyncio.create_task(_subscriber_sync_loop())

        try:
            while not self._stop_event.is_set():
                now_ist = datetime.now(IST)
                if is_trading_day(now_ist.date(), self.config.market.holidays) and is_within_session(
                    now_ist,
                    session_start=self.config.market.session_start,
                    session_end=self.config.market.session_end,
                ):
                    try:
                        idx_frames, fut_frames = await asyncio.to_thread(
                            self.data_manager.get_market_frames, now_ist
                        )
                        await self.process_closed_snapshot(idx_frames, fut_frames, now=now_ist)
                    except TokenExpiredError as exc:
                        self.status_info["last_error"] = str(exc)
                        logger.error("Broker token expired: %s", exc)
                    except Exception as exc:
                        self.status_info["last_error"] = str(exc)
                        logger.exception("Engine cycle error: %s", exc)

                # Sleep until just after the next 5-minute boundary (+2s buffer for broker close)
                next_min = ((now_ist.minute // 5) + 1) * 5
                next_boundary = now_ist.replace(minute=0, second=2, microsecond=0) + timedelta(
                    minutes=next_min
                )
                sleep_secs = max(1.0, (next_boundary - now_ist).total_seconds())
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=min(sleep_secs, 60.0))
                except asyncio.TimeoutError:
                    pass
        finally:
            for bg_task in (ws_task, sub_task):
                if bg_task is not None and not bg_task.done():
                    bg_task.cancel()
                    try:
                        await bg_task
                    except asyncio.CancelledError:
                        pass
            logger.info("Signal engine shutdown complete.")
