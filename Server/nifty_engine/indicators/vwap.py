"""Session-reset Volume Weighted Average Price (VWAP) indicator."""

from __future__ import annotations

from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

IST = ZoneInfo("Asia/Kolkata")


def vwap(df: pd.DataFrame) -> pd.Series:
    """Compute daily-reset VWAP = cumsum(typical_price * volume) / cumsum(volume).

    Resets at the start of each Asia/Kolkata trading day.
    """
    if df.empty:
        return pd.Series(dtype="float64", index=df.index)

    idx = pd.to_datetime(df.index)
    if idx.tz is None:
        idx_ist = idx.tz_localize(IST)
    else:
        idx_ist = idx.tz_convert(IST)

    typical_price = (
        df["high"].astype("float64")
        + df["low"].astype("float64")
        + df["close"].astype("float64")
    ) / 3.0
    vol = df["volume"].astype("float64").clip(lower=0.0)
    pv = typical_price * vol

    session_dates = idx_ist.date
    cum_pv = pv.groupby(session_dates).cumsum()
    cum_vol = vol.groupby(session_dates).cumsum()

    with np.errstate(divide="ignore", invalid="ignore"):
        out = cum_pv / cum_vol
    out = out.where(cum_vol > 0.0, np.nan)
    return pd.Series(out.to_numpy(), index=df.index, dtype="float64")
