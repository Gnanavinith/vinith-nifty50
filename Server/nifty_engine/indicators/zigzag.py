"""Confirmed Zigzag swing pivot detector (no lookahead repainting)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class SwingPivot:
    """A confirmed swing high ('H') or swing low ('L').

    Confirmation Delay Note:
    A pivot at bar `index` is ONLY confirmed after `pivot_length` subsequent
    closed bars (`confirmed_index = index + pivot_length`). Strategies must
    never treat a pivot as known before `confirmed_index` has closed.
    """

    index: int
    confirmed_index: int
    timestamp: pd.Timestamp
    price: float
    kind: Literal["H", "L"]


def zigzag_pivots(df: pd.DataFrame, pivot_length: int = 5) -> list[SwingPivot]:
    """Detect strictly alternating Zigzag swing pivots confirmed after N bars.

    Confirmation delay: `pivot_length` bars (default 5). A bar `i` can only be
    confirmed as a pivot once bar `i + pivot_length` has closed.

    Args:
        df: OHLC DataFrame sorted chronologically.
        pivot_length: Number of left and right bars required to confirm a pivot.

    Returns:
        Strictly alternating list of SwingPivot objects ordered chronologically.
    """
    if pivot_length < 1:
        raise ValueError("pivot_length must be >= 1")
    n = len(df)
    if n < (2 * pivot_length + 1):
        return []

    highs = df["high"].to_numpy(dtype=np.float64)
    lows = df["low"].to_numpy(dtype=np.float64)
    timestamps = df.index

    raw_candidates: list[SwingPivot] = []
    for i in range(pivot_length, n - pivot_length):
        window_high = highs[i - pivot_length : i + pivot_length + 1]
        window_low = lows[i - pivot_length : i + pivot_length + 1]

        is_high = highs[i] == np.max(window_high) and np.sum(window_high == highs[i]) == 1
        is_low = lows[i] == np.min(window_low) and np.sum(window_low == lows[i]) == 1

        # Fallback for flat double-top/bottom: accept if it is the rightmost peak in window
        if not is_high and highs[i] == np.max(window_high):
            right_highs = highs[i + 1 : i + pivot_length + 1]
            if np.all(right_highs < highs[i]):
                is_high = True
        if not is_low and lows[i] == np.min(window_low):
            right_lows = lows[i + 1 : i + pivot_length + 1]
            if np.all(right_lows > lows[i]):
                is_low = True

        if is_high and not is_low:
            raw_candidates.append(
                SwingPivot(
                    index=i,
                    confirmed_index=i + pivot_length,
                    timestamp=timestamps[i],
                    price=float(highs[i]),
                    kind="H",
                )
            )
        elif is_low and not is_high:
            raw_candidates.append(
                SwingPivot(
                    index=i,
                    confirmed_index=i + pivot_length,
                    timestamp=timestamps[i],
                    price=float(lows[i]),
                    kind="L",
                )
            )

    if not raw_candidates:
        return []

    # Enforce strict alternation: H -> L -> H -> L ...
    alternating: list[SwingPivot] = [raw_candidates[0]]
    for cand in raw_candidates[1:]:
        last = alternating[-1]
        if cand.kind != last.kind:
            alternating.append(cand)
        else:
            if cand.kind == "H" and cand.price >= last.price:
                alternating[-1] = cand
            elif cand.kind == "L" and cand.price <= last.price:
                alternating[-1] = cand

    return alternating
