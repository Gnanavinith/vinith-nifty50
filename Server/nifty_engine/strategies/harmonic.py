"""Strategy 1: Harmonic + SMC Reversal (15m)."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from nifty_engine.config import HarmonicConfig
from nifty_engine.indicators.atr import atr
from nifty_engine.indicators.rsi import rsi
from nifty_engine.indicators.zigzag import SwingPivot, zigzag_pivots
from nifty_engine.strategies.base import CandidateSignal, Direction, Strategy, StrategyContext


@dataclass(frozen=True)
class HarmonicMatch:
    pattern: str
    direction: Direction
    ab_xa: float
    bc_ab: float
    ad_xa: float
    xc_xa: float
    cd_xc: float
    cd_bc: float
    cd_ab: float


def _in_range(val: float, low: float, high: float, tol: float) -> bool:
    return (low - tol) <= val <= (high + tol)


def _near(val: float, target: float, tol: float) -> bool:
    return abs(val - target) <= tol


def classify_harmonic_pattern(
    x_price: float,
    a_price: float,
    b_price: float,
    c_price: float,
    d_price: float,
    tol: float = 0.05,
    abcd_tol: float = 0.10,
) -> HarmonicMatch | None:
    """Classify 5-point X-A-B-C-D structure against Gartley, Bat, Butterfly, Crab, Cypher, ABCD.

    Bullish structure: X (Low) -> A (High) -> B (Low) -> C (High) -> D (Low)
    Bearish structure: X (High) -> A (Low) -> B (High) -> C (Low) -> D (High)
    """
    is_bullish = (a_price > x_price) and (b_price < a_price) and (c_price > b_price) and (d_price < c_price)
    is_bearish = (a_price < x_price) and (b_price > a_price) and (c_price < b_price) and (d_price > c_price)
    if not (is_bullish or is_bearish):
        return None

    direction: Direction = "BUY" if is_bullish else "SELL"

    xa = abs(a_price - x_price)
    ab = abs(b_price - a_price)
    bc = abs(c_price - b_price)
    cd = abs(d_price - c_price)
    xc = abs(c_price - x_price)
    if min(xa, ab, bc, cd, xc) <= 1e-9:
        return None

    ab_xa = ab / xa
    bc_ab = bc / ab
    ad_xa = (a_price - d_price) / xa if is_bullish else (d_price - a_price) / xa
    xc_xa = xc / xa
    cd_xc = cd / xc
    cd_bc = cd / bc
    cd_ab = cd / ab

    def _make(name: str) -> HarmonicMatch:
        return HarmonicMatch(
            pattern=name,
            direction=direction,
            ab_xa=ab_xa,
            bc_ab=bc_ab,
            ad_xa=ad_xa,
            xc_xa=xc_xa,
            cd_xc=cd_xc,
            cd_bc=cd_bc,
            cd_ab=cd_ab,
        )

    # 1. Gartley: AB/XA 0.618 | BC/AB 0.382-0.886 | AD/XA 0.786
    if _near(ab_xa, 0.618, tol) and _in_range(bc_ab, 0.382, 0.886, tol) and _near(ad_xa, 0.786, tol):
        return _make("Gartley")

    # 2. Bat: AB/XA 0.382-0.50 | BC/AB 0.382-0.886 | AD/XA 0.886
    if _in_range(ab_xa, 0.382, 0.50, tol) and _in_range(bc_ab, 0.382, 0.886, tol) and _near(ad_xa, 0.886, tol):
        return _make("Bat")

    # 3. Butterfly: AB/XA 0.786 | BC/AB 0.382-0.886 | AD/XA 1.272-1.618
    if _near(ab_xa, 0.786, tol) and _in_range(bc_ab, 0.382, 0.886, tol) and _in_range(ad_xa, 1.272, 1.618, tol):
        return _make("Butterfly")

    # 4. Crab: AB/XA 0.382-0.618 | BC/AB 0.382-0.886 | AD/XA 1.618
    if _in_range(ab_xa, 0.382, 0.618, tol) and _in_range(bc_ab, 0.382, 0.886, tol) and _near(ad_xa, 1.618, tol):
        return _make("Crab")

    # 5. Cypher: AB/XA 0.382-0.618 | XC/XA 1.13-1.414 | CD/XC 0.786
    if _in_range(ab_xa, 0.382, 0.618, tol) and _in_range(xc_xa, 1.13, 1.414, tol) and _near(cd_xc, 0.786, tol):
        return _make("Cypher")

    # 6. ABCD: BC/AB 0.382-0.886 | CD/BC 1.272-1.618 | CD/AB ~1.0 (+/- 0.1)
    if _in_range(bc_ab, 0.382, 0.886, tol) and _in_range(cd_bc, 1.272, 1.618, tol) and _near(cd_ab, 1.0, abcd_tol):
        return _make("ABCD")

    return None


class HarmonicSmcStrategy(Strategy):
    """Harmonic + SMC Reversal on 15m closed candles."""

    name = "harmonic_smc"

    def __init__(self, config: HarmonicConfig) -> None:
        super().__init__(enabled=config.enabled)
        self.cfg = config

    def evaluate(self, ctx: StrategyContext) -> list[CandidateSignal]:
        if not self.enabled:
            return []

        df = ctx.index_frames.get(self.cfg.timeframe)
        if df is None or len(df) < max(35, self.cfg.pivot_length * 4):
            return []

        pivots = zigzag_pivots(df, pivot_length=self.cfg.pivot_length)
        if len(pivots) < 5:
            return []

        x, a, b, c, d = pivots[-5:]
        if not self._check_pivot_polarity(x, a, b, c, d):
            return []

        x_dedup_key = f"harmonic:{x.timestamp.isoformat()}"
        if x_dedup_key in ctx.seen_x_pivots:
            return []

        match = classify_harmonic_pattern(
            x.price,
            a.price,
            b.price,
            c.price,
            d.price,
            tol=self.cfg.ratio_tolerance,
            abcd_tol=self.cfg.abcd_cd_ab_tolerance,
        )
        if match is None:
            return []

        last_idx = len(df) - 1
        # D is confirmed at d.confirmed_index; require confirmation candle at/after d.confirmed_index
        if last_idx < d.confirmed_index or last_idx > d.confirmed_index + self.cfg.pivot_length:
            return []

        rsi_series = rsi(df["close"], period=self.cfg.rsi_period)
        atr_series = atr(df, period=self.cfg.atr_period)
        d_rsi = float(rsi_series.iloc[d.index])
        atr_val = float(atr_series.iloc[last_idx])
        if atr_val <= 0:
            return []

        # RSI confluence at D
        if match.direction == "BUY" and d_rsi > self.cfg.rsi_bullish_max:
            return []
        if match.direction == "SELL" and d_rsi < self.cfg.rsi_bearish_min:
            return []

        # Liquidity sweep: D took the lowest low / highest high of the prior 30 bars
        lookback_start = max(0, d.index - self.cfg.sweep_lookback)
        if d.index <= lookback_start:
            return []
        if match.direction == "BUY":
            prior_low = float(df["low"].iloc[lookback_start : d.index].min())
            if d.price > prior_low:
                return []
        else:
            prior_high = float(df["high"].iloc[lookback_start : d.index].max())
            if d.price < prior_high:
                return []

        # Confirmation candle on latest closed 15m bar
        last_bar = df.iloc[last_idx]
        if match.direction == "BUY":
            if not (float(last_bar["close"]) > float(last_bar["open"]) and float(last_bar["close"]) > d.price):
                return []
            entry = float(last_bar["close"])
            sl = d.price - self.cfg.sl_atr_multiplier * atr_val
        else:
            if not (float(last_bar["close"]) < float(last_bar["open"]) and float(last_bar["close"]) < d.price):
                return []
            entry = float(last_bar["close"])
            sl = d.price + self.cfg.sl_atr_multiplier * atr_val

        tp1 = d.price + 0.382 * (a.price - d.price)
        tp2 = d.price + 0.618 * (a.price - d.price)

        # Ensure targets are on the profitable side of entry
        if match.direction == "BUY" and (sl >= entry or tp1 <= entry or tp2 <= tp1):
            return []
        if match.direction == "SELL" and (sl <= entry or tp1 >= entry or tp2 >= tp1):
            return []

        ctx.seen_x_pivots.add(x_dedup_key)
        return [
            CandidateSignal(
                strategy=self.name,
                direction=match.direction,
                timeframe=self.cfg.timeframe,
                timestamp=df.index[last_idx],
                entry=round(entry, 2),
                sl=round(sl, 2),
                tp1=round(tp1, 2),
                tp2=round(tp2, 2),
                reason=(
                    f"{match.pattern} {match.direction} harmonic reversal "
                    f"(AB/XA={match.ab_xa:.3f}, AD/XA={match.ad_xa:.3f}, RSI@D={d_rsi:.1f}, sweep confirmed)"
                ),
                metadata={
                    "pattern": match.pattern,
                    "x_pivot_key": x_dedup_key,
                    "x_price": x.price,
                    "a_price": a.price,
                    "d_price": d.price,
                    "d_rsi": round(d_rsi, 2),
                    "allow_counter_trend": self.cfg.allow_counter_trend,
                    "bar_index": last_idx,
                },
            )
        ]

    @staticmethod
    def _check_pivot_polarity(
        x: SwingPivot, a: SwingPivot, b: SwingPivot, c: SwingPivot, d: SwingPivot
    ) -> bool:
        kinds = (x.kind, a.kind, b.kind, c.kind, d.kind)
        return kinds in (("L", "H", "L", "H", "L"), ("H", "L", "H", "L", "H"))
