"""Supertrend indicator."""

from __future__ import annotations

import numpy as np
import pandas as pd

from nifty_engine.indicators.atr import atr


def supertrend(
    df: pd.DataFrame,
    period: int = 10,
    multiplier: float = 3.0,
) -> pd.DataFrame:
    """Compute Supertrend(period, multiplier).

    Bands = (H + L) / 2 +/- multiplier * ATR(period).
    Returns DataFrame with columns:
    ['supertrend', 'direction', 'upper_band', 'lower_band', 'flip_up', 'flip_down']
    where direction is +1 (bullish) or -1 (bearish).
    """
    if df.empty:
        return pd.DataFrame(
            columns=[
                "supertrend",
                "direction",
                "upper_band",
                "lower_band",
                "flip_up",
                "flip_down",
            ],
            index=df.index,
        )

    high = df["high"].to_numpy(dtype=np.float64)
    low = df["low"].to_numpy(dtype=np.float64)
    close = df["close"].to_numpy(dtype=np.float64)
    atr_vals = atr(df, period=period).to_numpy(dtype=np.float64)

    hl2 = (high + low) / 2.0
    basic_upper = hl2 + multiplier * atr_vals
    basic_lower = hl2 - multiplier * atr_vals

    n = len(df)
    final_upper = basic_upper.copy()
    final_lower = basic_lower.copy()
    direction = np.ones(n, dtype=np.int8)
    st_line = np.empty(n, dtype=np.float64)

    st_line[0] = final_lower[0]
    for i in range(1, n):
        if basic_upper[i] < final_upper[i - 1] or close[i - 1] > final_upper[i - 1]:
            final_upper[i] = basic_upper[i]
        else:
            final_upper[i] = final_upper[i - 1]

        if basic_lower[i] > final_lower[i - 1] or close[i - 1] < final_lower[i - 1]:
            final_lower[i] = basic_lower[i]
        else:
            final_lower[i] = final_lower[i - 1]

        prev_dir = direction[i - 1]
        if prev_dir == 1:
            if close[i] < final_lower[i]:
                direction[i] = -1
                st_line[i] = final_upper[i]
            else:
                direction[i] = 1
                st_line[i] = final_lower[i]
        else:
            if close[i] > final_upper[i]:
                direction[i] = 1
                st_line[i] = final_lower[i]
            else:
                direction[i] = -1
                st_line[i] = final_upper[i]

    dir_series = pd.Series(direction, index=df.index, dtype="int8")
    prev_dir_series = dir_series.shift(1)
    flip_up = (dir_series == 1) & (prev_dir_series == -1)
    flip_down = (dir_series == -1) & (prev_dir_series == 1)

    return pd.DataFrame(
        {
            "supertrend": st_line,
            "direction": direction,
            "upper_band": final_upper,
            "lower_band": final_lower,
            "flip_up": flip_up.fillna(False).to_numpy(),
            "flip_down": flip_down.fillna(False).to_numpy(),
        },
        index=df.index,
    )
