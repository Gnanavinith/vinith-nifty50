"""Strategy 3: VWAP + EMA9/EMA21 Pullback (5m/15m)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from nifty_engine.config import VwapEmaConfig
from nifty_engine.indicators.ema import ema
from nifty_engine.indicators.vwap import vwap
from nifty_engine.indicators.zigzag import zigzag_pivots
from nifty_engine.strategies.base import CandidateSignal, Direction, Strategy, StrategyContext


def count_vwap_crosses(close: pd.Series, vwap_series: pd.Series, lookback: int = 20) -> int:
    """Count how many times price crossed VWAP in the last `lookback` bars."""
    c = close.iloc[-lookback:].to_numpy(dtype=np.float64)
    v = vwap_series.iloc[-lookback:].to_numpy(dtype=np.float64)
    valid = ~np.isnan(c) & ~np.isnan(v)
    c = c[valid]
    v = v[valid]
    if len(c) < 2:
        return 0
    diff = c - v
    signs = np.sign(diff)
    # Remove exact zeros by forward-carrying prior non-zero sign
    for i in range(1, len(signs)):
        if signs[i] == 0:
            signs[i] = signs[i - 1]
    crosses = np.sum((signs[1:] * signs[:-1]) < 0)
    return int(crosses)


class VwapEmaPullbackStrategy(Strategy):
    """VWAP + EMA9/EMA21 pullback strategy with 20-bar VWAP chop filter."""

    name = "vwap_ema"

    def __init__(self, config: VwapEmaConfig) -> None:
        super().__init__(enabled=config.enabled)
        self.cfg = config

    def evaluate(self, ctx: StrategyContext) -> list[CandidateSignal]:
        if not self.enabled:
            return []

        idx_df = ctx.index_frames.get(self.cfg.timeframe)
        if idx_df is None or len(idx_df) < max(self.cfg.ema_slow + 5, self.cfg.chop_lookback):
            return []

        fut_df = ctx.futures_frames.get(self.cfg.timeframe)
        use_futures_vwap = (
            fut_df is not None and not fut_df.empty and fut_df["volume"].sum() > 0
        )

        if use_futures_vwap and fut_df is not None:
            aligned_fut = fut_df.reindex(idx_df.index).ffill()
            fut_vwap = vwap(aligned_fut)
            vwap_close = aligned_fut["close"]
            vwap_low = aligned_fut["low"]
            vwap_high = aligned_fut["high"]
        else:
            if idx_df["volume"].sum() <= 0:
                return []
            fut_vwap = vwap(idx_df)
            vwap_close = idx_df["close"]
            vwap_low = idx_df["low"]
            vwap_high = idx_df["high"]

        if pd.isna(fut_vwap.iloc[-1]):
            return []

        # Chop filter: skip if price crossed VWAP >= chop_max_crosses in last chop_lookback bars
        crosses = count_vwap_crosses(vwap_close, fut_vwap, lookback=self.cfg.chop_lookback)
        if crosses >= self.cfg.chop_max_crosses:
            return []

        ema_fast = ema(idx_df["close"], self.cfg.ema_fast)
        ema_slow = ema(idx_df["close"], self.cfg.ema_slow)

        i = len(idx_df) - 1
        c_open = float(idx_df["open"].iloc[i])
        c_high = float(idx_df["high"].iloc[i])
        c_low = float(idx_df["low"].iloc[i])
        c_close = float(idx_df["close"].iloc[i])
        e9 = float(ema_fast.iloc[i])
        e21 = float(ema_slow.iloc[i])
        f_close = float(vwap_close.iloc[i])
        f_vwap = float(fut_vwap.iloc[i])
        tol = self.cfg.pullback_tolerance_pct

        prev_low = float(idx_df["low"].iloc[i - 1])
        prev_high = float(idx_df["high"].iloc[i - 1])
        prev_e21 = float(ema_slow.iloc[i - 1])
        prev_f_low = float(vwap_low.iloc[i - 1])
        prev_f_high = float(vwap_high.iloc[i - 1])
        prev_f_vwap = float(fut_vwap.iloc[i - 1])

        direction: Direction | None = None
        if f_close > f_vwap and e9 > e21 and c_close > c_open and c_close > e21:
            touched_ema = (c_low <= e21 * (1.0 + tol)) or (prev_low <= prev_e21 * (1.0 + tol))
            touched_vwap = (float(vwap_low.iloc[i]) <= f_vwap * (1.0 + tol)) or (
                not pd.isna(prev_f_vwap) and prev_f_low <= prev_f_vwap * (1.0 + tol)
            )
            if touched_ema or touched_vwap:
                direction = "BUY"
        elif f_close < f_vwap and e9 < e21 and c_close < c_open and c_close < e21:
            touched_ema = (c_high >= e21 * (1.0 - tol)) or (prev_high >= prev_e21 * (1.0 - tol))
            touched_vwap = (float(vwap_high.iloc[i]) >= f_vwap * (1.0 - tol)) or (
                not pd.isna(prev_f_vwap) and prev_f_high >= prev_f_vwap * (1.0 - tol)
            )
            if touched_ema or touched_vwap:
                direction = "SELL"

        if direction is None:
            return []

        if direction == "BUY":
            sl = float(idx_df["low"].iloc[max(0, i - 2) : i + 1].min())
            if sl >= c_close:
                return []
            risk = c_close - sl
            tp1 = c_close + risk
            tp2 = c_close + self.cfg.rr_target * risk
            if self.cfg.tp_mode == "swing":
                pivots = [p for p in zigzag_pivots(idx_df, pivot_length=3) if p.kind == "H" and p.price > c_close]
                if pivots and (pivots[-1].price - c_close) / risk >= 1.5:
                    tp2 = pivots[-1].price
        else:
            sl = float(idx_df["high"].iloc[max(0, i - 2) : i + 1].max())
            if sl <= c_close:
                return []
            risk = sl - c_close
            tp1 = c_close - risk
            tp2 = c_close - self.cfg.rr_target * risk
            if self.cfg.tp_mode == "swing":
                pivots = [p for p in zigzag_pivots(idx_df, pivot_length=3) if p.kind == "L" and p.price < c_close]
                if pivots and (c_close - pivots[-1].price) / risk >= 1.5:
                    tp2 = pivots[-1].price

        return [
            CandidateSignal(
                strategy=self.name,
                direction=direction,
                timeframe=self.cfg.timeframe,
                timestamp=idx_df.index[i],
                entry=round(c_close, 2),
                sl=round(sl, 2),
                tp1=round(tp1, 2),
                tp2=round(tp2, 2),
                reason=(
                    f"VWAP+EMA pullback {direction} (EMA9={e9:.2f}, EMA21={e21:.2f}, "
                    f"VWAP={f_vwap:.2f}, crosses={crosses})"
                ),
                metadata={
                    "ema9": round(e9, 2),
                    "ema21": round(e21, 2),
                    "fut_vwap": round(f_vwap, 2),
                    "vwap_crosses": crosses,
                    "bar_index": i,
                },
            )
        ]
