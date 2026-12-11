"""NSE session-aligned candle resampling and closed-candle filtering."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

IST = ZoneInfo("Asia/Kolkata")
REQUIRED_COLS = ["open", "high", "low", "close", "volume"]


def _parse_hhmm(value: str) -> time:
    hh, mm = value.strip().split(":")
    return time(int(hh), int(mm))


def ensure_ist_index(df: pd.DataFrame) -> pd.DataFrame:
    """Return a sorted copy with a timezone-aware Asia/Kolkata DatetimeIndex."""
    if df.empty:
        out = df.copy()
        for col in REQUIRED_COLS:
            if col not in out.columns:
                out[col] = pd.Series(dtype="float64" if col != "volume" else "int64")
        return out[REQUIRED_COLS]

    out = df.copy()
    idx = pd.to_datetime(out.index)
    if idx.tz is None:
        idx = idx.tz_localize(IST)
    else:
        idx = idx.tz_convert(IST)
    out.index = idx
    out.index.name = "timestamp"
    out = out.sort_index()
    out = out[~out.index.duplicated(keep="last")]
    for col in REQUIRED_COLS:
        if col not in out.columns:
            out[col] = 0
    return out[REQUIRED_COLS]


def filter_session_candles(
    df: pd.DataFrame,
    session_start: str = "09:15",
    session_end: str = "15:30",
) -> pd.DataFrame:
    """Keep only regular NSE session bars (open >= 09:15 and open < 15:30)."""
    out = ensure_ist_index(df)
    if out.empty:
        return out
    t_start = _parse_hhmm(session_start)
    t_end = _parse_hhmm(session_end)
    times = out.index.time
    mask = (times >= t_start) & (times < t_end)
    return out.loc[mask]


def candle_close_time(open_ts: pd.Timestamp, target: str, session_end: str = "15:30") -> pd.Timestamp:
    """Return the exact close timestamp of a candle in Asia/Kolkata."""
    t_end = _parse_hhmm(session_end)
    session_close = open_ts.normalize() + pd.Timedelta(hours=t_end.hour, minutes=t_end.minute)
    key = target.lower()
    if key == "5m":
        raw_close = open_ts + pd.Timedelta(minutes=5)
    elif key == "15m":
        raw_close = open_ts + pd.Timedelta(minutes=15)
    elif key == "1h":
        raw_close = open_ts + pd.Timedelta(minutes=60)
    elif key == "1d":
        return session_close
    else:
        raise ValueError(f"Unsupported timeframe: {target}")
    return min(raw_close, session_close)


def filter_closed_candles(
    df: pd.DataFrame,
    target: str,
    now: datetime | None = None,
    session_end: str = "15:30",
) -> pd.DataFrame:
    """Drop any currently forming (unclosed) candle to prevent repainting."""
    out = ensure_ist_index(df)
    if out.empty or now is None:
        return out

    now_ts = pd.Timestamp(now)
    if now_ts.tzinfo is None:
        now_ts = now_ts.tz_localize(IST)
    else:
        now_ts = now_ts.tz_convert(IST)

    closes = pd.DatetimeIndex(
        [candle_close_time(ts, target=target, session_end=session_end) for ts in out.index]
    )
    return out.loc[closes <= now_ts]


def _bucket_timestamps(
    index: pd.DatetimeIndex,
    bucket_minutes: int,
    session_start: str = "09:15",
) -> pd.DatetimeIndex:
    """Map each candle open timestamp to its NSE-aligned bucket open timestamp."""
    s_time = _parse_hhmm(session_start)
    start_minutes = s_time.hour * 60 + s_time.minute
    mins_of_day = index.hour * 60 + index.minute
    rel_mins = mins_of_day - start_minutes
    bucket_rel = (rel_mins // bucket_minutes) * bucket_minutes
    bucket_total_mins = start_minutes + bucket_rel
    days = index.normalize()
    return days + pd.to_timedelta(bucket_total_mins, unit="m")


def resample_candles(
    df_5m: pd.DataFrame,
    target: str,
    session_start: str = "09:15",
    session_end: str = "15:30",
) -> pd.DataFrame:
    """Resample 5m candles to 5m, 15m, 1h, or 1d aligned to NSE hours (09:15-15:30 IST)."""
    clean = filter_session_candles(df_5m, session_start=session_start, session_end=session_end)
    if clean.empty:
        return clean

    key = target.lower()
    if key == "5m":
        return clean
    if key == "15m":
        buckets = _bucket_timestamps(clean.index, 15, session_start=session_start)
    elif key == "1h":
        buckets = _bucket_timestamps(clean.index, 60, session_start=session_start)
    elif key == "1d":
        s_time = _parse_hhmm(session_start)
        buckets = clean.index.normalize() + pd.Timedelta(hours=s_time.hour, minutes=s_time.minute)
    else:
        raise ValueError(f"Unsupported resample target: {target}")

    grouped = clean.groupby(buckets, sort=True)
    agg = grouped.agg(
        open=("open", "first"),
        high=("high", "max"),
        low=("low", "min"),
        close=("close", "last"),
        volume=("volume", "sum"),
    )
    agg.index.name = "timestamp"
    return agg


def build_multi_timeframe(
    df_5m: pd.DataFrame,
    now: datetime | None = None,
    session_start: str = "09:15",
    session_end: str = "15:30",
) -> dict[str, pd.DataFrame]:
    """Build closed 5m, 15m, 1h, and 1d DataFrames from 5m source candles."""
    closed_5m = filter_closed_candles(
        filter_session_candles(df_5m, session_start=session_start, session_end=session_end),
        target="5m",
        now=now,
        session_end=session_end,
    )
    out: dict[str, pd.DataFrame] = {"5m": closed_5m}
    for tf in ("15m", "1h", "1d"):
        resampled = resample_candles(
            closed_5m, target=tf, session_start=session_start, session_end=session_end
        )
        out[tf] = filter_closed_candles(
            resampled, target=tf, now=now, session_end=session_end
        )
    return out
