"""Unit tests for ORB, VWAP+EMA, Supertrend+RSI, PDH/PDL, and BTST strategies."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from nifty_engine.config import (
    BtstConfig,
    ORBConfig,
    PdhPdlConfig,
    SupertrendRsiConfig,
    VwapEmaConfig,
)
from nifty_engine.data.resample import resample_candles
from nifty_engine.strategies.base import StrategyContext
from nifty_engine.strategies.btst import BtstStrategy
from nifty_engine.strategies.orb import ORBStrategy
from nifty_engine.strategies.pdh_pdl import PdhPdlStrategy
from nifty_engine.strategies.supertrend_rsi import SupertrendRsiStrategy
from nifty_engine.strategies.vwap_ema import VwapEmaPullbackStrategy

IST = "Asia/Kolkata"


def test_orb_breakout_and_filters():
    # Previous day close = 24000, today 09:15-09:30 range = [24000, 24060] (0.25% <= 0.5%)
    idx = pd.DatetimeIndex(
        [
            pd.Timestamp("2026-01-05 15:25", tz=IST),
            pd.Timestamp("2026-01-06 09:15", tz=IST),
            pd.Timestamp("2026-01-06 09:20", tz=IST),
            pd.Timestamp("2026-01-06 09:25", tz=IST),
            pd.Timestamp("2026-01-06 09:30", tz=IST),
        ]
    )
    df = pd.DataFrame(
        {
            "open": [23990.0, 24010.0, 24020.0, 24040.0, 24055.0],
            "high": [24005.0, 24030.0, 24050.0, 24060.0, 24085.0],
            "low": [23980.0, 24000.0, 24015.0, 24030.0, 24050.0],
            "close": [24000.0, 24025.0, 24040.0, 24050.0, 24080.0],
            "volume": [100, 100, 100, 100, 100],
        },
        index=idx,
    )
    strat = ORBStrategy(ORBConfig())
    ctx = StrategyContext(index_frames={"5m": df}, futures_frames={}, now=idx[-1])
    sigs = strat.evaluate(ctx)
    assert len(sigs) == 1
    assert sigs[0].direction == "BUY"
    assert sigs[0].entry == 24080.0
    assert sigs[0].sl == 24000.0
    assert sigs[0].tp2 == pytest.approx(24080.0 + 2 * (24080.0 - 24000.0))

    # Max 1 ORB trade per day
    ctx_done = StrategyContext(
        index_frames={"5m": df},
        futures_frames={},
        now=idx[-1],
        daily_trades_by_strategy={"orb": 1},
    )
    assert strat.evaluate(ctx_done) == []

    # Wide ORB range (> 0.5%) should be skipped
    df_wide = df.copy()
    df_wide.loc[pd.Timestamp("2026-01-06 09:20", tz=IST), "high"] = 24200.0
    assert strat.evaluate(StrategyContext(index_frames={"5m": df_wide}, futures_frames={}, now=idx[-1])) == []


def test_vwap_ema_pullback_and_chop_filter():
    # Steady uptrend for 25 bars, then 1 pullback bar touching EMA21 and bullish recovery
    n = 27
    idx = pd.date_range("2026-01-06 09:15", periods=n, freq="5min", tz=IST)
    closes = [24000.0 + i * 8.0 for i in range(25)] + [24170.0, 24210.0]
    opens = [c - 4.0 for c in closes]
    opens[25] = 24195.0
    closes[25] = 24170.0  # pullback bar
    opens[26] = 24175.0
    closes[26] = 24215.0  # bullish bounce
    highs = [max(o, c) + 5.0 for o, c in zip(opens, closes)]
    lows = [min(o, c) - 5.0 for o, c in zip(opens, closes)]
    lows[25] = 24135.0  # touches EMA21

    idx_df = pd.DataFrame(
        {"open": opens, "high": highs, "low": lows, "close": closes, "volume": 0},
        index=idx,
    )
    fut_df = idx_df.copy()
    fut_df["volume"] = 5000

    strat = VwapEmaPullbackStrategy(VwapEmaConfig())
    sigs = strat.evaluate(
        StrategyContext(index_frames={"5m": idx_df}, futures_frames={"5m": fut_df}, now=idx[-1])
    )
    assert len(sigs) == 1
    assert sigs[0].direction == "BUY"

    # Chop filter: oscillate futures close across VWAP 6 times in last 20 bars
    fut_chop = fut_df.copy()
    for j in range(10, 26):
        fut_chop.iloc[j, fut_chop.columns.get_loc("close")] = 24100.0 + (30.0 if j % 2 == 0 else -30.0)
        fut_chop.iloc[j, fut_chop.columns.get_loc("high")] = fut_chop.iloc[j]["close"] + 5.0
        fut_chop.iloc[j, fut_chop.columns.get_loc("low")] = fut_chop.iloc[j]["close"] - 5.0
    sigs_chop = strat.evaluate(
        StrategyContext(index_frames={"5m": idx_df}, futures_frames={"5m": fut_chop}, now=idx[-1])
    )
    assert sigs_chop == []


def test_supertrend_rsi_requires_1h_alignment():
    # Build 1H uptrend and 15m downtrend flipping up on last bar with RSI > 50
    idx_1h = pd.date_range("2026-01-02 09:15", periods=20, freq="1h", tz=IST)
    c_1h = [23800.0 + i * 25.0 for i in range(20)]
    df_1h = pd.DataFrame(
        {
            "open": c_1h,
            "high": [c + 10.0 for c in c_1h],
            "low": [c - 10.0 for c in c_1h],
            "close": c_1h,
            "volume": 1000,
        },
        index=idx_1h,
    )

    idx_15m = pd.date_range("2026-01-05 09:15", periods=20, freq="15min", tz=IST)
    c_15m = [24200.0 - i * 4.0 for i in range(17)] + [24140.0, 24190.0, 24300.0]
    df_15m = pd.DataFrame(
        {
            "open": c_15m,
            "high": [c + 6.0 for c in c_15m],
            "low": [c - 6.0 for c in c_15m],
            "close": c_15m,
            "volume": 1000,
        },
        index=idx_15m,
    )
    # Find the exact flip_up bar in df_15m
    from nifty_engine.indicators import supertrend
    st = supertrend(df_15m, 10, 3.0)
    flip_bars = np.where(st["flip_up"].to_numpy())[0]
    assert len(flip_bars) >= 1
    flip_i = int(flip_bars[-1])

    strat = SupertrendRsiStrategy(SupertrendRsiConfig())
    sigs = strat.evaluate(
        StrategyContext(
            index_frames={"15m": df_15m.iloc[: flip_i + 1], "1h": df_1h},
            futures_frames={},
            now=idx_15m[flip_i],
        )
    )
    assert len(sigs) == 1
    assert sigs[0].direction == "BUY"

    # Flip 1H to downtrend -> must reject
    c_1h_down = [24500.0 - i * 25.0 for i in range(20)]
    df_1h_down = df_1h.copy()
    df_1h_down["close"] = c_1h_down
    df_1h_down["high"] = [c + 10.0 for c in c_1h_down]
    df_1h_down["low"] = [c - 10.0 for c in c_1h_down]
    sigs_opp = strat.evaluate(
        StrategyContext(
            index_frames={"15m": df_15m.iloc[: flip_i + 1], "1h": df_1h_down},
            futures_frames={},
            now=idx_15m[flip_i],
        )
    )
    assert sigs_opp == []


def test_pdh_pdl_breakout_and_retest():
    # Previous day PDH = 24100, PDL = 23900
    df_1d = pd.DataFrame(
        {
            "open": [23950.0, 24090.0],
            "high": [24100.0, 24160.0],
            "low": [23900.0, 24070.0],
            "close": [24050.0, 24150.0],
            "volume": [1000, 1000],
        },
        index=pd.DatetimeIndex([pd.Timestamp("2026-01-05 09:15", tz=IST), pd.Timestamp("2026-01-06 09:15", tz=IST)]),
    )
    idx_15m = pd.date_range("2026-01-06 09:15", periods=4, freq="15min", tz=IST)
    df_15m = pd.DataFrame(
        {
            "open": [24060.0, 24090.0, 24125.0, 24108.0],
            "high": [24095.0, 24130.0, 24135.0, 24160.0],
            "low": [24055.0, 24085.0, 24098.0, 24105.0],   # bar 2 retests PDH 24100 and holds
            "close": [24090.0, 24125.0, 24108.0, 24155.0],  # bar 1 breaks PDH, bar 3 confirms
            "volume": [1000, 1000, 1000, 1000],
        },
        index=idx_15m,
    )
    strat = PdhPdlStrategy(PdhPdlConfig())
    sigs = strat.evaluate(
        StrategyContext(index_frames={"15m": df_15m, "1d": df_1d}, futures_frames={}, now=idx_15m[-1])
    )
    assert len(sigs) == 1
    assert sigs[0].direction == "BUY"
    assert sigs[0].entry == 24155.0


def test_btst_window_and_warning():
    # 22 previous daily bars rising so today is above daily EMA20 and broke PDH
    prev_dates = pd.date_range("2025-12-01 09:15", periods=22, freq="B", tz=IST)
    df_1d = pd.DataFrame(
        {
            "open": [23500.0 + i * 20.0 for i in range(22)],
            "high": [23550.0 + i * 20.0 for i in range(22)],
            "low": [23480.0 + i * 20.0 for i in range(22)],
            "close": [23540.0 + i * 20.0 for i in range(22)],
            "volume": 1000,
        },
        index=prev_dates,
    )
    today_date = prev_dates[-1] + pd.Timedelta(days=1)
    # Ensure weekday
    while today_date.weekday() >= 5:
        today_date += pd.Timedelta(days=1)

    idx_5m = pd.date_range(today_date.strftime("%Y-%m-%d") + " 09:15", periods=73, freq="5min", tz=IST)
    # Gradual rise from 23980 to 24200 (breaks PDH ~ 23970, closes near high -> close_pos >= 0.8)
    closes = np.linspace(23990.0, 24200.0, len(idx_5m))
    df_5m = pd.DataFrame(
        {
            "open": closes - 2.0,
            "high": closes + 3.0,
            "low": closes - 5.0,
            "close": closes,
            "volume": 1000,
        },
        index=idx_5m,
    )
    strat = BtstStrategy(BtstConfig())

    # Outside window (14:00) -> no signal
    early_now = pd.Timestamp(today_date.strftime("%Y-%m-%d") + " 14:00", tz=IST)
    assert strat.evaluate(StrategyContext(index_frames={"5m": df_5m, "1d": df_1d}, futures_frames={}, now=early_now)) == []

    # Inside window (15:20) -> BUY signal with exit_plan & GIFT Nifty warning
    btst_now = pd.Timestamp(today_date.strftime("%Y-%m-%d") + " 15:20", tz=IST)
    sigs = strat.evaluate(StrategyContext(index_frames={"5m": df_5m, "1d": df_1d}, futures_frames={}, now=btst_now))
    assert len(sigs) == 1
    assert sigs[0].direction == "BUY"
    assert "GIFT Nifty" in sigs[0].metadata["warning"]
    assert "30-60 min" in sigs[0].metadata["exit_plan"]
