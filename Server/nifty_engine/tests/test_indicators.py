"""Unit tests for all vectorised indicators (EMA, ATR, RSI, VWAP, Supertrend, Zigzag)."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from nifty_engine.indicators import atr, ema, rsi, supertrend, true_range, vwap, zigzag_pivots

IST = ZoneInfo("Asia/Kolkata")


def _make_df(closes: list[float], highs=None, lows=None, opens=None, vols=None, start="2026-01-05 09:15", freq="5min"):
    idx = pd.date_range(start=start, periods=len(closes), freq=freq, tz=IST)
    c = np.array(closes, dtype=float)
    h = np.array(highs, dtype=float) if highs is not None else c + 5.0
    l = np.array(lows, dtype=float) if lows is not None else c - 5.0
    o = np.array(opens, dtype=float) if opens is not None else c
    v = np.array(vols, dtype=int) if vols is not None else np.full(len(closes), 1000)
    return pd.DataFrame({"open": o, "high": h, "low": l, "close": c, "volume": v}, index=idx)


def test_ema_alpha_formula():
    s = pd.Series([10.0, 20.0, 30.0, 40.0])
    out = ema(s, period=3)
    # alpha = 2 / (3 + 1) = 0.5
    # e0 = 10; e1 = 0.5*20 + 0.5*10 = 15; e2 = 0.5*30 + 0.5*15 = 22.5; e3 = 0.5*40 + 0.5*22.5 = 31.25
    np.testing.assert_allclose(out.to_numpy(), [10.0, 15.0, 22.5, 31.25], atol=1e-9)


def test_atr_and_true_range():
    df = _make_df(
        closes=[100.0, 105.0, 102.0],
        highs=[102.0, 108.0, 106.0],
        lows=[98.0, 101.0, 99.0],
    )
    tr = true_range(df)
    # bar 0: 102-98=4
    # bar 1: max(108-101=7, |108-100|=8, |101-100|=1) = 8
    # bar 2: max(106-99=7, |106-105|=1, |99-105|=6) = 7
    np.testing.assert_allclose(tr.to_numpy(), [4.0, 8.0, 7.0], atol=1e-9)
    a = atr(df, period=2)
    # alpha=0.5: 4.0, 6.0, 6.5
    np.testing.assert_allclose(a.to_numpy(), [4.0, 6.0, 6.5], atol=1e-9)


def test_rsi_bounds_and_momentum():
    up = pd.Series([100.0 + i * 2.0 for i in range(30)])
    down = pd.Series([200.0 - i * 2.0 for i in range(30)])
    flat = pd.Series([100.0] * 20)
    assert rsi(up, 14).iloc[-1] > 95.0
    assert rsi(down, 14).iloc[-1] < 5.0
    assert rsi(flat, 14).iloc[-1] == pytest.approx(50.0)


def test_vwap_daily_reset():
    idx = pd.DatetimeIndex(
        [
            pd.Timestamp("2026-01-05 09:15", tz=IST),
            pd.Timestamp("2026-01-05 09:20", tz=IST),
            pd.Timestamp("2026-01-06 09:15", tz=IST),
        ]
    )
    df = pd.DataFrame(
        {
            "open": [100.0, 110.0, 200.0],
            "high": [100.0, 110.0, 200.0],
            "low": [100.0, 110.0, 200.0],
            "close": [100.0, 110.0, 200.0],
            "volume": [100, 300, 50],
        },
        index=idx,
    )
    vw = vwap(df)
    # Day 1 bar 1: 100; bar 2: (100*100 + 110*300) / 400 = 43000/400 = 107.5
    # Day 2 bar 1 resets to 200.0
    np.testing.assert_allclose(vw.to_numpy(), [100.0, 107.5, 200.0], atol=1e-9)


def test_supertrend_flip_detection():
    # Start in downtrend then rally strongly to force flip_up, then sell off for flip_down
    closes = [100.0 - i * 2.0 for i in range(15)] + [72.0 + i * 8.0 for i in range(12)] + [150.0 - i * 10.0 for i in range(10)]
    highs = [c + 2.0 for c in closes]
    lows = [c - 2.0 for c in closes]
    df = _make_df(closes, highs=highs, lows=lows)
    st = supertrend(df, period=10, multiplier=3.0)
    assert st["flip_up"].any()
    assert st["flip_down"].any()
    assert set(st["direction"].unique()).issubset({-1, 1})


def test_zigzag_pivots_alternation_and_confirmation_delay():
    # Construct clear alternating peaks and troughs separated by >= 5 bars
    # Peak at idx 6 (val 120), Trough at idx 13 (val 80), Peak at idx 20 (val 130)
    closes = [
        100, 103, 106, 110, 114, 117, 120, 116, 112, 108, 102, 95, 88, 80,
        85, 92, 100, 108, 115, 122, 130, 125, 118, 110, 105, 100,
    ]
    df = _make_df(closes, highs=[c + 1 for c in closes], lows=[c - 1 for c in closes])
    pivots = zigzag_pivots(df, pivot_length=5)
    assert len(pivots) == 3
    assert [p.kind for p in pivots] == ["H", "L", "H"]
    assert [p.index for p in pivots] == [6, 13, 20]
    # Confirmation delay must equal pivot_length=5
    for p in pivots:
        assert p.confirmed_index == p.index + 5

    # Ensure slicing before confirmation index (e.g. up to bar 24, before idx 20+5=25) does NOT confirm idx 20
    early_pivots = zigzag_pivots(df.iloc[:25], pivot_length=5)
    assert [p.index for p in early_pivots] == [6, 13]
