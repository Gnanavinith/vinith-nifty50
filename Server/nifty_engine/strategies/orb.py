"""Strategy 2: Opening Range Breakout (5m)."""

from __future__ import annotations

from datetime import time

import pandas as pd

from nifty_engine.config import ORBConfig
from nifty_engine.strategies.base import CandidateSignal, Direction, Strategy, StrategyContext


def _parse_hhmm(value: str) -> time:
    hh, mm = value.strip().split(":")
    return time(int(hh), int(mm))


class ORBStrategy(Strategy):
    """Opening Range Breakout on 5m closed candles (09:15-09:30 range)."""

    name = "orb"

    def __init__(self, config: ORBConfig) -> None:
        super().__init__(enabled=config.enabled)
        self.cfg = config

    def evaluate(self, ctx: StrategyContext) -> list[CandidateSignal]:
        if not self.enabled:
            return []
        if ctx.daily_trades_by_strategy.get(self.name, 0) >= self.cfg.max_trades_per_day:
            return []

        df_5m = ctx.index_frames.get(self.cfg.timeframe)
        if df_5m is None or len(df_5m) < 4:
            return []

        last_ts = df_5m.index[-1]
        today = last_ts.date()
        t_start = _parse_hhmm(self.cfg.range_start)
        t_end = _parse_hhmm(self.cfg.range_end)

        # Must be strictly after the opening range closes (i.e. bar open >= 09:30)
        if last_ts.time() < t_end:
            return []

        today_df = df_5m[df_5m.index.date == today]
        range_df = today_df[(today_df.index.time >= t_start) & (today_df.index.time < t_end)]
        if len(range_df) < 3:  # expect 09:15, 09:20, 09:25
            return []

        orb_high = float(range_df["high"].max())
        orb_low = float(range_df["low"].min())
        orb_mid = (orb_high + orb_low) / 2.0
        if orb_mid <= 0 or orb_high <= orb_low:
            return []

        range_pct = (orb_high - orb_low) / orb_mid
        if range_pct > self.cfg.max_range_pct:
            return []

        # Check overnight gap against previous trading day's close
        prev_days = df_5m[df_5m.index.date < today]
        if not prev_days.empty:
            prev_close = float(prev_days["close"].iloc[-1])
            today_open = float(today_df["open"].iloc[0])
            if prev_close > 0:
                gap_pct = abs(today_open - prev_close) / prev_close
                if gap_pct > self.cfg.max_gap_pct:
                    return []

        # Only trigger on the fresh breakout bar after range completion
        post_range = today_df[today_df.index.time >= t_end]
        if post_range.empty:
            return []

        last_close = float(post_range["close"].iloc[-1])
        prior_post = post_range.iloc[:-1]

        direction: Direction | None = None
        if last_close > orb_high:
            # Ensure no earlier bar already closed above orb_high
            if prior_post.empty or (prior_post["close"] <= orb_high).all():
                direction = "BUY"
        elif last_close < orb_low:
            if prior_post.empty or (prior_post["close"] >= orb_low).all():
                direction = "SELL"

        if direction is None:
            return []

        if self.cfg.sl_mode == "midpoint":
            sl = orb_mid
        else:
            sl = orb_low if direction == "BUY" else orb_high

        risk = abs(last_close - sl)
        if risk <= 1e-6:
            return []

        if direction == "BUY":
            tp1 = last_close + risk
            tp2 = last_close + self.cfg.rr_target * risk
        else:
            tp1 = last_close - risk
            tp2 = last_close - self.cfg.rr_target * risk

        return [
            CandidateSignal(
                strategy=self.name,
                direction=direction,
                timeframe=self.cfg.timeframe,
                timestamp=last_ts,
                entry=round(last_close, 2),
                sl=round(sl, 2),
                tp1=round(tp1, 2),
                tp2=round(tp2, 2),
                reason=(
                    f"ORB {direction} breakout of 09:15-09:30 range "
                    f"[{orb_low:.2f} - {orb_high:.2f}] ({range_pct*100:.2f}%)"
                ),
                metadata={
                    "orb_high": orb_high,
                    "orb_low": orb_low,
                    "orb_mid": orb_mid,
                    "range_pct": round(range_pct, 5),
                    "bar_index": len(df_5m) - 1,
                },
            )
        ]
