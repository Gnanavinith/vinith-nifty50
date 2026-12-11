"""1H bias detection and 0-100 confluence scorer."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import pandas as pd

from nifty_engine.config import ScoringConfig
from nifty_engine.indicators.ema import ema
from nifty_engine.indicators.vwap import vwap
from nifty_engine.indicators.zigzag import zigzag_pivots
from nifty_engine.strategies.base import CandidateSignal

Bias = Literal["BULLISH", "BEARISH", "NEUTRAL"]


def compute_1h_bias(
    df_1h: pd.DataFrame,
    ema_period: int = 50,
    pivot_length: int = 3,
) -> Bias:
    """Determine 1H market bias from price vs EMA50 + HH-HL / LH-LL swing structure."""
    if df_1h is None or len(df_1h) < max(ema_period, pivot_length * 2 + 1):
        return "NEUTRAL"

    ema50 = ema(df_1h["close"], ema_period)
    last_close = float(df_1h["close"].iloc[-1])
    last_ema = float(ema50.iloc[-1])

    pivots = zigzag_pivots(df_1h, pivot_length=pivot_length)
    highs = [p.price for p in pivots if p.kind == "H"]
    lows = [p.price for p in pivots if p.kind == "L"]

    has_hh_hl = len(highs) >= 2 and len(lows) >= 2 and highs[-1] > highs[-2] and lows[-1] > lows[-2]
    has_lh_ll = len(highs) >= 2 and len(lows) >= 2 and highs[-1] < highs[-2] and lows[-1] < lows[-2]

    if last_close > last_ema and has_hh_hl:
        return "BULLISH"
    if last_close < last_ema and has_lh_ll:
        return "BEARISH"
    return "NEUTRAL"


def extract_key_levels(
    index_frames: dict[str, pd.DataFrame],
    futures_frames: dict[str, pd.DataFrame],
) -> dict[str, float]:
    """Collect PDH, PDL, ORB High/Low, and current VWAP levels for confluence scoring."""
    levels: dict[str, float] = {}

    df_5m = index_frames.get("5m")
    df_1d = index_frames.get("1d")
    if df_5m is not None and not df_5m.empty:
        today = df_5m.index[-1].date()
        if df_1d is not None and not df_1d.empty:
            prev_days = df_1d[df_1d.index.date < today]
            if not prev_days.empty:
                levels["PDH"] = float(prev_days["high"].iloc[-1])
                levels["PDL"] = float(prev_days["low"].iloc[-1])

        today_5m = df_5m[df_5m.index.date == today]
        orb_df = today_5m[
            (today_5m.index.time >= pd.Timestamp("09:15").time())
            & (today_5m.index.time < pd.Timestamp("09:30").time())
        ]
        if len(orb_df) >= 3:
            levels["ORB_HIGH"] = float(orb_df["high"].max())
            levels["ORB_LOW"] = float(orb_df["low"].min())

    fut_5m = futures_frames.get("5m")
    if fut_5m is not None and not fut_5m.empty and fut_5m["volume"].sum() > 0:
        vw = vwap(fut_5m)
        if not pd.isna(vw.iloc[-1]):
            levels["FUT_VWAP"] = float(vw.iloc[-1])
            if df_5m is not None and not df_5m.empty:
                basis = float(fut_5m["close"].iloc[-1]) - float(df_5m["close"].iloc[-1])
                levels["VWAP_SPOT_EQ"] = float(vw.iloc[-1]) - basis

    return levels


@dataclass(frozen=True)
class ScoreBreakdown:
    total: int
    base: int
    trend: int
    second_strategy: int
    key_level: int
    bias: Bias
    matched_levels: list[str]
    agreeing_strategies: list[str]


class ConfluenceScorer:
    """Scores candidate signals (0-100) and filters by bias, min R:R, and min score."""

    def __init__(self, config: ScoringConfig) -> None:
        self.cfg = config
        self._recent_candidates: list[tuple[str, str, pd.Timestamp, int]] = []

    def record_candidate(self, candidate: CandidateSignal, bar_seq: int) -> None:
        """Record a candidate signal for cross-strategy agreement tracking."""
        self._recent_candidates.append(
            (candidate.strategy, candidate.direction, candidate.timestamp, bar_seq)
        )
        # Keep recent window bounded
        if len(self._recent_candidates) > 200:
            self._recent_candidates = self._recent_candidates[-200:]

    def score_candidate(
        self,
        candidate: CandidateSignal,
        bias: Bias,
        key_levels: dict[str, float],
        bar_seq: int,
        batch_candidates: list[CandidateSignal] | None = None,
    ) -> ScoreBreakdown | None:
        """Score a candidate signal; returns None if rejected by R:R, bias, or min score."""
        if candidate.rr_tp2 < self.cfg.min_rr_tp2:
            return None

        trend_agrees = (candidate.direction == "BUY" and bias == "BULLISH") or (
            candidate.direction == "SELL" and bias == "BEARISH"
        )
        allow_counter = bool(candidate.metadata.get("allow_counter_trend", False))
        if not trend_agrees and not allow_counter:
            return None

        base_pts = self.cfg.base_points
        trend_pts = self.cfg.trend_points if trend_agrees else 0

        # Second strategy agrees in same direction within N bars (or same timestamp batch)
        agreeing: list[str] = []
        for strat, direction, ts, seq in self._recent_candidates:
            if strat != candidate.strategy and direction == candidate.direction:
                if abs(bar_seq - seq) <= self.cfg.second_strategy_bar_window:
                    agreeing.append(strat)
        if batch_candidates:
            for other in batch_candidates:
                if other.strategy != candidate.strategy and other.direction == candidate.direction:
                    if other.strategy not in agreeing:
                        agreeing.append(other.strategy)

        second_pts = self.cfg.second_strategy_points if agreeing else 0

        # Key-level confluence (entry or retest/D within tolerance of PDH, PDL, ORB, VWAP)
        matched_levels: list[str] = []
        ref_prices = [candidate.entry]
        if "d_price" in candidate.metadata:
            ref_prices.append(float(candidate.metadata["d_price"]))
        if "retest_extreme" in candidate.metadata:
            ref_prices.append(float(candidate.metadata["retest_extreme"]))

        tol = self.cfg.key_level_tolerance_pct
        for lvl_name, lvl_val in key_levels.items():
            if lvl_name == "FUT_VWAP":
                continue
            if lvl_val <= 0:
                continue
            for px in ref_prices:
                if abs(px - lvl_val) / lvl_val <= tol:
                    matched_levels.append(lvl_name)
                    break

        key_lvl_pts = self.cfg.key_level_points if matched_levels else 0
        total = min(100, base_pts + trend_pts + second_pts + key_lvl_pts)
        if total < self.cfg.min_score:
            return None

        return ScoreBreakdown(
            total=total,
            base=base_pts,
            trend=trend_pts,
            second_strategy=second_pts,
            key_level=key_lvl_pts,
            bias=bias,
            matched_levels=matched_levels,
            agreeing_strategies=agreeing,
        )
