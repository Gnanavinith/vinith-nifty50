"""Risk management, position sizing, lot-size validation, and blackout/holiday guards."""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from datetime import date, datetime, time

from nifty_engine.brokers.base import IST, BrokerClient
from nifty_engine.config import AppConfig
from nifty_engine.data.candles import is_trading_day

logger = logging.getLogger(__name__)


def _parse_hhmm(value: str) -> time:
    hh, mm = value.strip().split(":")
    return time(int(hh), int(mm))


@dataclass
class DailyRiskState:
    trading_date: date
    signals_emitted: int = 0
    stop_outs: int = 0
    realized_pnl_inr: float = 0.0


class RiskManager:
    """Enforces daily signal caps, stop-out limits, drawdown halt, blackout windows, and lot sizing."""

    def __init__(self, config: AppConfig) -> None:
        self.cfg = config
        self.current_lot_size: int = config.risk.default_lot_size
        self._daily_state: dict[date, DailyRiskState] = {}

    def get_state(self, d: date) -> DailyRiskState:
        if d not in self._daily_state:
            self._daily_state[d] = DailyRiskState(trading_date=d)
        return self._daily_state[d]

    def risk_pct_for_score(self, score: int) -> float:
        if score >= self.cfg.scoring.high_conviction_score:
            return self.cfg.risk.high_score_risk_pct
        return self.cfg.risk.normal_score_risk_pct

    def calculate_lots(
        self,
        entry: float,
        sl: float,
        score: int,
        lot_size: int | None = None,
    ) -> tuple[int, float]:
        """Compute qty_lots = floor((capital * risk_pct) / (abs(entry - sl) * lot_size))."""
        ls = lot_size or self.current_lot_size
        risk_pts = abs(entry - sl)
        if risk_pts <= 1e-9 or ls <= 0:
            return 0, 0.0
        risk_pct = self.risk_pct_for_score(score)
        risk_rupees = self.cfg.risk.capital * risk_pct
        qty_lots = math.floor(risk_rupees / (risk_pts * ls))
        return max(0, int(qty_lots)), risk_pct

    def refresh_lot_size(self, broker: BrokerClient, last_known_lot_size: int | None = None) -> int:
        """Fetch live NIFTY futures lot size from broker and warn if it changed."""
        try:
            fetched = broker.get_lot_size(self.cfg.broker.futures_symbol)
            if fetched > 0:
                expected = last_known_lot_size or self.cfg.risk.default_lot_size
                if fetched != expected:
                    logger.warning(
                        "LOT SIZE CHANGE DETECTED for %s: expected=%d, broker=%d. Updating active lot size.",
                        self.cfg.broker.futures_symbol,
                        expected,
                        fetched,
                    )
                self.current_lot_size = fetched
        except Exception as exc:
            logger.warning(
                "Could not fetch live lot size from broker (%s); using %d",
                exc,
                self.current_lot_size,
            )
        return self.current_lot_size

    def is_blackout(self, now: datetime) -> tuple[bool, str]:
        """Return (True, reason) if `now` falls inside a configured news/event blackout window."""
        now_ist = now.astimezone(IST) if now.tzinfo else now.replace(tzinfo=IST)
        cur_date = now_ist.date().isoformat()
        cur_time = now_ist.time()

        for win in self.cfg.market.blackout_windows:
            if win.date is not None and win.date != cur_date:
                continue
            start_t = _parse_hhmm(win.start)
            end_t = _parse_hhmm(win.end)
            if start_t <= cur_time <= end_t:
                return True, win.reason
        return False, ""

    def can_emit_signal(self, now: datetime) -> tuple[bool, str]:
        """Check holiday, blackout, max daily signals, max stop-outs, and 2% daily loss cap."""
        now_ist = now.astimezone(IST) if now.tzinfo else now.replace(tzinfo=IST)
        d = now_ist.date()

        if not is_trading_day(d, self.cfg.market.holidays):
            return False, f"{d.isoformat()} is a weekend or NSE holiday"

        blacked_out, reason = self.is_blackout(now_ist)
        if blacked_out:
            return False, f"Blackout window active: {reason}"

        state = self.get_state(d)
        if state.signals_emitted >= self.cfg.risk.max_signals_per_day:
            return False, f"Max daily signals ({self.cfg.risk.max_signals_per_day}) reached"

        if state.stop_outs >= self.cfg.risk.max_stop_outs_per_day:
            return False, f"Stopped for the day after {state.stop_outs} stop-outs"

        max_loss_inr = self.cfg.risk.capital * self.cfg.risk.max_daily_loss_pct
        if state.realized_pnl_inr <= -max_loss_inr:
            return False, (
                f"Stopped for the day: simulated daily loss {state.realized_pnl_inr:.2f} INR "
                f"exceeded -{max_loss_inr:.2f} INR"
            )

        return True, "OK"

    def record_signal_emitted(self, d: date) -> None:
        self.get_state(d).signals_emitted += 1

    def record_trade_outcome(self, d: date, is_stop_out: bool, pnl_inr: float) -> None:
        state = self.get_state(d)
        if is_stop_out:
            state.stop_outs += 1
        state.realized_pnl_inr += pnl_inr
