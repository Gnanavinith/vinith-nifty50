"""Strategy 6: BTST (Buy Today Sell Tomorrow / STBT) evaluated 15:15-15:25 IST."""

from __future__ import annotations

from datetime import time

from nifty_engine.config import BtstConfig
from nifty_engine.indicators.ema import ema
from nifty_engine.strategies.base import CandidateSignal, Direction, Strategy, StrategyContext


def _parse_hhmm(value: str) -> time:
    hh, mm = value.strip().split(":")
    return time(int(hh), int(mm))


class BtstStrategy(Strategy):
    """End-of-day BTST/STBT continuation signal evaluated between 15:15 and 15:25 IST."""

    name = "btst"

    EXIT_PLAN = "Exit within first 30-60 min next trading day (09:15-10:15 IST); SL = day extreme."
    GLOBAL_CUES_WARNING = "WARNING: Overnight gap risk — check GIFT Nifty & global cues before open."

    def __init__(self, config: BtstConfig) -> None:
        super().__init__(enabled=config.enabled)
        self.cfg = config

    def evaluate(self, ctx: StrategyContext) -> list[CandidateSignal]:
        if not self.enabled:
            return []
        if ctx.daily_trades_by_strategy.get(self.name, 0) >= 1:
            return []

        t_now = ctx.now.time()
        if not (_parse_hhmm(self.cfg.eval_start) <= t_now <= _parse_hhmm(self.cfg.eval_end)):
            return []

        df_5m = ctx.index_frames.get("5m")
        df_1d = ctx.index_frames.get("1d")
        if df_5m is None or df_1d is None or df_5m.empty or len(df_1d) < 2:
            return []

        today = ctx.now.date()
        today_5m = df_5m[df_5m.index.date == today]
        if today_5m.empty:
            return []

        prev_days = df_1d[df_1d.index.date < today]
        if len(prev_days) < 1:
            return []

        pdh = float(prev_days["high"].iloc[-1])
        pdl = float(prev_days["low"].iloc[-1])

        today_high = float(today_5m["high"].max())
        today_low = float(today_5m["low"].min())
        today_close = float(today_5m["close"].iloc[-1])
        day_range = today_high - today_low
        if day_range <= 1e-6:
            return []

        close_pos = (today_close - today_low) / day_range

        # Build daily closes up to today (using live today_close for current day)
        daily_closes = prev_days["close"].copy()
        daily_closes.loc[today_5m.index[0]] = today_close
        daily_ema20 = float(ema(daily_closes, self.cfg.daily_ema_period).iloc[-1])

        direction: Direction | None = None
        if (
            close_pos >= self.cfg.bullish_close_pos_min
            and today_close > daily_ema20
            and today_high > pdh
        ):
            direction = "BUY"
        elif (
            close_pos <= self.cfg.bearish_close_pos_max
            and today_close < daily_ema20
            and today_low < pdl
        ):
            direction = "SELL"

        if direction is None:
            return []

        sl = today_low if direction == "BUY" else today_high
        risk = abs(today_close - sl)
        if risk <= 1e-6:
            return []

        if direction == "BUY":
            tp1 = today_close + self.cfg.rr_tp1 * risk
            tp2 = today_close + self.cfg.rr_tp2 * risk
        else:
            tp1 = today_close - self.cfg.rr_tp1 * risk
            tp2 = today_close - self.cfg.rr_tp2 * risk

        return [
            CandidateSignal(
                strategy=self.name,
                direction=direction,
                timeframe="5m",
                timestamp=today_5m.index[-1],
                entry=round(today_close, 2),
                sl=round(sl, 2),
                tp1=round(tp1, 2),
                tp2=round(tp2, 2),
                reason=(
                    f"BTST {direction} (close_pos={close_pos:.2f}, "
                    f"close={today_close:.2f} vs EMA20={daily_ema20:.2f}, PDH/PDL break). "
                    f"{self.EXIT_PLAN} {self.GLOBAL_CUES_WARNING}"
                ),
                metadata={
                    "close_position": round(close_pos, 3),
                    "daily_ema20": round(daily_ema20, 2),
                    "pdh": pdh,
                    "pdl": pdl,
                    "exit_plan": self.EXIT_PLAN,
                    "warning": self.GLOBAL_CUES_WARNING,
                    "bar_index": len(df_5m) - 1,
                },
            )
        ]
