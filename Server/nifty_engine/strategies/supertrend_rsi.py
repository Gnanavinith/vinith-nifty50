"""Strategy 4: Supertrend(10,3) + RSI (15m/1H)."""

from __future__ import annotations

from nifty_engine.config import SupertrendRsiConfig
from nifty_engine.indicators.rsi import rsi
from nifty_engine.indicators.supertrend import supertrend
from nifty_engine.strategies.base import CandidateSignal, Direction, Strategy, StrategyContext


class SupertrendRsiStrategy(Strategy):
    """15m Supertrend(10,3) flip + RSI(14) filtered by 1H Supertrend agreement."""

    name = "supertrend_rsi"

    def __init__(self, config: SupertrendRsiConfig) -> None:
        super().__init__(enabled=config.enabled)
        self.cfg = config

    def evaluate(self, ctx: StrategyContext) -> list[CandidateSignal]:
        if not self.enabled:
            return []

        df_15m = ctx.index_frames.get(self.cfg.timeframe)
        df_1h = ctx.index_frames.get("1h")
        if df_15m is None or df_1h is None:
            return []
        min_len = max(self.cfg.atr_period, self.cfg.rsi_period) + 2
        if len(df_15m) < min_len or len(df_1h) < self.cfg.atr_period + 1:
            return []

        st_15m = supertrend(df_15m, period=self.cfg.atr_period, multiplier=self.cfg.multiplier)
        st_1h = supertrend(df_1h, period=self.cfg.atr_period, multiplier=self.cfg.multiplier)
        rsi_15m = rsi(df_15m["close"], period=self.cfg.rsi_period)

        last_idx = len(df_15m) - 1
        flip_up = bool(st_15m["flip_up"].iloc[last_idx])
        flip_down = bool(st_15m["flip_down"].iloc[last_idx])
        if not (flip_up or flip_down):
            return []

        cur_rsi = float(rsi_15m.iloc[last_idx])
        dir_1h = int(st_1h["direction"].iloc[-1])
        st_line = float(st_15m["supertrend"].iloc[last_idx])
        entry = float(df_15m["close"].iloc[last_idx])

        direction: Direction | None = None
        if flip_up and cur_rsi > self.cfg.rsi_bullish_min and dir_1h == 1:
            direction = "BUY"
        elif flip_down and cur_rsi < self.cfg.rsi_bearish_max and dir_1h == -1:
            direction = "SELL"

        if direction is None:
            return []

        sl = st_line
        risk = abs(entry - sl)
        if risk <= 1e-6:
            return []
        if direction == "BUY" and sl >= entry:
            return []
        if direction == "SELL" and sl <= entry:
            return []

        if direction == "BUY":
            tp1 = entry + self.cfg.rr_tp1 * risk
            tp2 = entry + self.cfg.rr_tp2 * risk
        else:
            tp1 = entry - self.cfg.rr_tp1 * risk
            tp2 = entry - self.cfg.rr_tp2 * risk

        return [
            CandidateSignal(
                strategy=self.name,
                direction=direction,
                timeframe=self.cfg.timeframe,
                timestamp=df_15m.index[last_idx],
                entry=round(entry, 2),
                sl=round(sl, 2),
                tp1=round(tp1, 2),
                tp2=round(tp2, 2),
                reason=(
                    f"Supertrend(10,3) {direction} flip on 15m with RSI={cur_rsi:.1f} "
                    f"& 1H Supertrend aligned"
                ),
                metadata={
                    "rsi": round(cur_rsi, 2),
                    "supertrend_line": round(st_line, 2),
                    "dir_1h": dir_1h,
                    "bar_index": last_idx,
                },
            )
        ]
