"""Average True Range (ATR) indicator."""

from __future__ import annotations

import numpy as np
import pandas as pd


def true_range(df: pd.DataFrame) -> pd.Series:
    """Compute vectorised True Range from OHLC DataFrame."""
    if df.empty:
        return pd.Series(dtype="float64", index=df.index)
    high = df["high"].astype("float64")
    low = df["low"].astype("float64")
    prev_close = df["close"].astype("float64").shift(1)

    tr1 = high - low
    tr2 = (high - prev_close).abs()
    tr3 = (low - prev_close).abs()
    return pd.Series(
        np.maximum(tr1, np.maximum(tr2.fillna(0.0), tr3.fillna(0.0))),
        index=df.index,
        dtype="float64",
    )


def atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """Compute Wilder's ATR(period) using RMA smoothing (alpha = 1/period)."""
    if period < 1:
        raise ValueError("ATR period must be >= 1")
    tr = true_range(df)
    if tr.empty:
        return tr
    return tr.ewm(alpha=1.0 / period, adjust=False).mean()
