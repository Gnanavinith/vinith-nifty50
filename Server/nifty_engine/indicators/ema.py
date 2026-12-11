"""Exponential Moving Average (EMA) indicator."""

from __future__ import annotations

import pandas as pd


def ema(series: pd.Series, period: int) -> pd.Series:
    """Compute EMA with alpha = 2 / (N + 1)."""
    if period < 1:
        raise ValueError("EMA period must be >= 1")
    if series.empty:
        return series.astype("float64")
    alpha = 2.0 / (period + 1.0)
    return series.astype("float64").ewm(alpha=alpha, adjust=False).mean()
