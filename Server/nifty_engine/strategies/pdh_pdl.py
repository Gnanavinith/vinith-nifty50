"""Strategy 5: Previous Day High / Low (PDH/PDL) Breakout + Retest (15m)."""

from __future__ import annotations

from nifty_engine.config import PdhPdlConfig
from nifty_engine.strategies.base import CandidateSignal, Direction, Strategy, StrategyContext


class PdhPdlStrategy(Strategy):
    """Break of PDH/PDL followed by a holding retest and confirming 15m close."""

    name = "pdh_pdl"

    def __init__(self, config: PdhPdlConfig) -> None:
        super().__init__(enabled=config.enabled)
        self.cfg = config

    def evaluate(self, ctx: StrategyContext) -> list[CandidateSignal]:
        if not self.enabled:
            return []

        df_15m = ctx.index_frames.get(self.cfg.timeframe)
        df_1d = ctx.index_frames.get("1d")
        if df_15m is None or df_1d is None or df_15m.empty or len(df_1d) < 2:
            return []

        today = df_15m.index[-1].date()
        prev_days = df_1d[df_1d.index.date < today]
        if prev_days.empty:
            return []

        pdh = float(prev_days["high"].iloc[-1])
        pdl = float(prev_days["low"].iloc[-1])

        today_15m = df_15m[df_15m.index.date == today]
        if len(today_15m) < 3:
            return []

        last_bar = today_15m.iloc[-1]
        last_close = float(last_bar["close"])
        last_open = float(last_bar["open"])
        tol = self.cfg.retest_tolerance_pct
        lookback = today_15m.iloc[max(0, len(today_15m) - 1 - self.cfg.max_retest_bars) : -1]
        if len(lookback) < 2:
            return []

        signals: list[CandidateSignal] = []

        # Bullish PDH break + retest hold + confirming bullish close
        if last_close > last_open and last_close > pdh:
            breakout_mask = lookback["close"] > pdh
            if breakout_mask.any():
                first_break_pos = int(breakout_mask.to_numpy().argmax())
                after_break = lookback.iloc[first_break_pos + 1 :]
                retest_bars = after_break if not after_break.empty else lookback.iloc[-1:]
                # Retest touched near/at PDH and held (no full breakdown close far below PDH)
                touched_pdh = (retest_bars["low"] <= pdh * (1.0 + tol)).any()
                held_pdh = (retest_bars["close"] >= pdh * (1.0 - tol)).all()
                if touched_pdh and held_pdh:
                    retest_low = min(float(retest_bars["low"].min()), float(last_bar["low"]))
                    sl = retest_low * (1.0 - self.cfg.sl_buffer_pct)
                    risk = last_close - sl
                    if risk > 1e-6:
                        signals.append(
                            CandidateSignal(
                                strategy=self.name,
                                direction="BUY",
                                timeframe=self.cfg.timeframe,
                                timestamp=df_15m.index[-1],
                                entry=round(last_close, 2),
                                sl=round(sl, 2),
                                tp1=round(last_close + risk, 2),
                                tp2=round(last_close + self.cfg.rr_target * risk, 2),
                                reason=f"PDH ({pdh:.2f}) breakout + retest hold confirmed on 15m",
                                metadata={
                                    "pdh": pdh,
                                    "pdl": pdl,
                                    "retest_extreme": round(retest_low, 2),
                                    "bar_index": len(df_15m) - 1,
                                },
                            )
                        )

        # Bearish PDL break + retest hold + confirming bearish close
        if last_close < last_open and last_close < pdl:
            breakout_mask = lookback["close"] < pdl
            if breakout_mask.any():
                first_break_pos = int(breakout_mask.to_numpy().argmax())
                after_break = lookback.iloc[first_break_pos + 1 :]
                retest_bars = after_break if not after_break.empty else lookback.iloc[-1:]
                touched_pdl = (retest_bars["high"] >= pdl * (1.0 - tol)).any()
                held_pdl = (retest_bars["close"] <= pdl * (1.0 + tol)).all()
                if touched_pdl and held_pdl:
                    retest_high = max(float(retest_bars["high"].max()), float(last_bar["high"]))
                    sl = retest_high * (1.0 + self.cfg.sl_buffer_pct)
                    risk = sl - last_close
                    if risk > 1e-6:
                        signals.append(
                            CandidateSignal(
                                strategy=self.name,
                                direction="SELL",
                                timeframe=self.cfg.timeframe,
                                timestamp=df_15m.index[-1],
                                entry=round(last_close, 2),
                                sl=round(sl, 2),
                                tp1=round(last_close - risk, 2),
                                tp2=round(last_close - self.cfg.rr_target * risk, 2),
                                reason=f"PDL ({pdl:.2f}) breakdown + retest hold confirmed on 15m",
                                metadata={
                                    "pdh": pdh,
                                    "pdl": pdl,
                                    "retest_extreme": round(retest_high, 2),
                                    "bar_index": len(df_15m) - 1,
                                },
                            )
                        )

        return signals
