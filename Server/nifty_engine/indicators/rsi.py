"""Relative Strength Index (RSI) indicator."""

from __future__ import annotations

import numpy as np
import pandas as pd


def rsi(series: pd.Series, period: int = 14) -> pd.Series:
    """Compute Wilder's RSI(period) vectorised with pandas/numpy."""
    if period < 1:
        raise ValueError("RSI period must be >= 1")
    if series.empty:
        return series.astype("float64")

    close = series.astype("float64")
    delta = close.diff()
    gain = delta.clip(lower=0.0).fillna(0.0)
    loss = (-delta).clip(lower=0.0).fillna(0.0)

    avg_gain = gain.ewm(alpha=1.0 / period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, adjust=False).mean()

    with np.errstate(divide="ignore", invalid="ignore"):
        rs = avg_gain / avg_loss
        out = 100.0 - (100.0 / (1.0 + rs))

    out = out.where(avg_loss != 0.0, 100.0)
    both_zero = (avg_gain == 0.0) & (avg_loss == 0.0)
    out = out.where(~both_zero, 50.0)
    if len(out) > 0:
        out.iloc[0] = 50.0
    return out.astype("float64")
