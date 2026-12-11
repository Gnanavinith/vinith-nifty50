"""Signal models and lifecycle state machine (PENDING -> ACTIVE -> TP1/TP2/SL/EXPIRED)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

import pandas as pd

from nifty_engine.strategies.base import Direction


class SignalStatus(str, Enum):
    PENDING = "PENDING"
    ACTIVE = "ACTIVE"
    TP1_HIT = "TP1_HIT"
    TP2_HIT = "TP2_HIT"
    SL_HIT = "SL_HIT"
    EXPIRED = "EXPIRED"

    @property
    def is_terminal(self) -> bool:
        return self in {SignalStatus.TP2_HIT, SignalStatus.SL_HIT, SignalStatus.EXPIRED}


@dataclass(frozen=True)
class SignalEvent:
    """Lifecycle transition emitted for Telegram/logging."""

    signal_id: str
    event_type: str
    price: float
    timestamp: pd.Timestamp
    message: str


@dataclass
class Signal:
    """Scored and position-sized NIFTY 50 signal."""

    strategy: str
    direction: Direction
    timeframe: str
    created_at: pd.Timestamp
    entry: float
    sl: float
    tp1: float
    tp2: float
    rr_tp2: float
    score: int
    risk_pct: float
    lots: int
    lot_size: int
    reason: str
    signal_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    status: SignalStatus = SignalStatus.PENDING
    effective_sl: float | None = None
    entry_touched_at: pd.Timestamp | None = None
    tp1_hit_at: pd.Timestamp | None = None
    closed_at: pd.Timestamp | None = None
    close_price: float | None = None
    realized_r: float | None = None
    pnl_inr: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.effective_sl is None:
            self.effective_sl = self.sl

    @property
    def risk_points(self) -> float:
        return abs(self.entry - self.sl)


class SignalTracker:
    """Tracks open signals on each closed bar or tick and emits lifecycle events."""

    def __init__(self, signals: list[Signal] | None = None) -> None:
        self._signals: dict[str, Signal] = {}
        if signals:
            for sig in signals:
                self._signals[sig.signal_id] = sig

    @property
    def open_signals(self) -> list[Signal]:
        return [s for s in self._signals.values() if not s.status.is_terminal]

    @property
    def all_signals(self) -> list[Signal]:
        return list(self._signals.values())

    def add(self, signal: Signal) -> None:
        self._signals[signal.signal_id] = signal

    def evaluate_bar(
        self,
        bar_ts: pd.Timestamp,
        bar_open: float,
        bar_high: float,
        bar_low: float,
        bar_close: float,
    ) -> list[SignalEvent]:
        """Advance all non-terminal signals using a closed OHLC bar."""
        events: list[SignalEvent] = []
        for sig in list(self._signals.values()):
            if sig.status.is_terminal:
                continue
            if bar_ts <= sig.created_at:
                continue
            events.extend(self._step_signal(sig, bar_ts, bar_open, bar_high, bar_low, bar_close))
        return events

    def _step_signal(
        self,
        sig: Signal,
        bar_ts: pd.Timestamp,
        bar_open: float,
        bar_high: float,
        bar_low: float,
        bar_close: float,
    ) -> list[SignalEvent]:
        events: list[SignalEvent] = []
        risk_pts = max(sig.risk_points, 1e-9)

        # 1) PENDING: check harmonic X invalidation, pre-entry TP/SL expiry, or entry touch
        if sig.status == SignalStatus.PENDING:
            if sig.strategy == "harmonic_smc" and "x_price" in sig.metadata:
                x_price = float(sig.metadata["x_price"])
                if (sig.direction == "BUY" and bar_close < x_price) or (
                    sig.direction == "SELL" and bar_close > x_price
                ):
                    sig.status = SignalStatus.EXPIRED
                    sig.closed_at = bar_ts
                    sig.close_price = bar_close
                    sig.realized_r = 0.0
                    sig.pnl_inr = 0.0
                    events.append(
                        SignalEvent(
                            signal_id=sig.signal_id,
                            event_type="EXPIRED",
                            price=bar_close,
                            timestamp=bar_ts,
                            message=(
                                f"EXPIRED [{sig.strategy}] {sig.direction}: "
                                f"harmonic setup invalidated (close {bar_close:.2f} beyond X {x_price:.2f})."
                            ),
                        )
                    )
                    return events

            entry_touched = bar_low <= sig.entry <= bar_high
            if not entry_touched:
                # Cancel if price hits TP1/TP2 or SL without touching entry
                if sig.direction == "BUY":
                    hit_tp_before_entry = bar_high >= sig.tp1 and bar_low > sig.entry
                    hit_sl_before_entry = bar_low <= sig.sl and bar_high < sig.entry
                else:
                    hit_tp_before_entry = bar_low <= sig.tp1 and bar_high < sig.entry
                    hit_sl_before_entry = bar_high >= sig.sl and bar_low > sig.entry

                if hit_tp_before_entry or hit_sl_before_entry:
                    sig.status = SignalStatus.EXPIRED
                    sig.closed_at = bar_ts
                    sig.close_price = bar_close
                    sig.realized_r = 0.0
                    sig.pnl_inr = 0.0
                    reason = "TP" if hit_tp_before_entry else "SL"
                    events.append(
                        SignalEvent(
                            signal_id=sig.signal_id,
                            event_type="EXPIRED",
                            price=bar_close,
                            timestamp=bar_ts,
                            message=(
                                f"EXPIRED [{sig.strategy}] {sig.direction}: "
                                f"price reached {reason} before touching entry {sig.entry:.2f}."
                            ),
                        )
                    )
                    return events
                return events

            # Entry zone touched!
            sig.status = SignalStatus.ACTIVE
            sig.entry_touched_at = bar_ts
            events.append(
                SignalEvent(
                    signal_id=sig.signal_id,
                    event_type="ENTRY_TOUCHED",
                    price=sig.entry,
                    timestamp=bar_ts,
                    message=(
                        f"ENTRY TOUCHED [{sig.strategy}] {sig.direction} @ {sig.entry:.2f} "
                        f"| SL {sig.sl:.2f} | TP1 {sig.tp1:.2f} | TP2 {sig.tp2:.2f}"
                    ),
                )
            )
            # Do not evaluate TP/SL on the same bar if ambiguous unless strictly outside SL first
            return events

        # 2) ACTIVE or TP1_HIT: evaluate SL (conservative first) then TP1/TP2
        cur_sl = sig.effective_sl if sig.effective_sl is not None else sig.sl
        sl_hit = (bar_low <= cur_sl) if sig.direction == "BUY" else (bar_high >= cur_sl)
        if sl_hit:
            prev_status = sig.status
            sig.status = SignalStatus.SL_HIT
            sig.closed_at = bar_ts
            sig.close_price = cur_sl
            if prev_status == SignalStatus.TP1_HIT:
                tp1_r = abs(sig.tp1 - sig.entry) / risk_pts
                sig.realized_r = round(0.5 * tp1_r, 3)
            else:
                sig.realized_r = -1.0
            sig.pnl_inr = round(sig.realized_r * risk_pts * sig.lots * sig.lot_size, 2)
            events.append(
                SignalEvent(
                    signal_id=sig.signal_id,
                    event_type="SL_HIT",
                    price=cur_sl,
                    timestamp=bar_ts,
                    message=(
                        f"SL HIT [{sig.strategy}] {sig.direction} @ {cur_sl:.2f} "
                        f"| Realized: {sig.realized_r:+.2f}R"
                    ),
                )
            )
            return events

        if sig.status == SignalStatus.ACTIVE:
            tp1_hit = (bar_high >= sig.tp1) if sig.direction == "BUY" else (bar_low <= sig.tp1)
            if tp1_hit:
                sig.status = SignalStatus.TP1_HIT
                sig.tp1_hit_at = bar_ts
                sig.effective_sl = sig.entry  # move SL to entry after booking half
                events.append(
                    SignalEvent(
                        signal_id=sig.signal_id,
                        event_type="TP1_HIT",
                        price=sig.tp1,
                        timestamp=bar_ts,
                        message=(
                            f"TP1 HIT [{sig.strategy}] {sig.direction} @ {sig.tp1:.2f} — "
                            f"Book 50% and move SL to entry ({sig.entry:.2f})."
                        ),
                    )
                )

        if sig.status in {SignalStatus.ACTIVE, SignalStatus.TP1_HIT}:
            tp2_hit = (bar_high >= sig.tp2) if sig.direction == "BUY" else (bar_low <= sig.tp2)
            if tp2_hit:
                sig.status = SignalStatus.TP2_HIT
                sig.closed_at = bar_ts
                sig.close_price = sig.tp2
                tp1_r = abs(sig.tp1 - sig.entry) / risk_pts
                tp2_r = abs(sig.tp2 - sig.entry) / risk_pts
                sig.realized_r = round(0.5 * tp1_r + 0.5 * tp2_r, 3)
                sig.pnl_inr = round(sig.realized_r * risk_pts * sig.lots * sig.lot_size, 2)
                events.append(
                    SignalEvent(
                        signal_id=sig.signal_id,
                        event_type="TP2_HIT",
                        price=sig.tp2,
                        timestamp=bar_ts,
                        message=(
                            f"TP2 HIT [{sig.strategy}] {sig.direction} @ {sig.tp2:.2f} "
                            f"| Realized: {sig.realized_r:+.2f}R"
                        ),
                    )
                )

        return events
