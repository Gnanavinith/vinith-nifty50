"""Unit tests for all harmonic pattern ratios and Harmonic + SMC strategy."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from nifty_engine.config import HarmonicConfig
from nifty_engine.strategies.base import StrategyContext
from nifty_engine.strategies.harmonic import HarmonicSmcStrategy, classify_harmonic_pattern

IST = "Asia/Kolkata"


@pytest.mark.parametrize(
    "pattern,x,a,b,c,d,expected_dir",
    [
        # Bullish Gartley: XA=100 (100->200), AB=61.8 (200->138.2), BC=38.2 (138.2->176.4), D=121.4 -> AD/XA=0.786
        ("Gartley", 100.0, 200.0, 138.2, 176.4, 121.4, "BUY"),
        # Bearish Gartley
        ("Gartley", 200.0, 100.0, 161.8, 123.6, 178.6, "SELL"),
        # Bullish Bat: XA=100 (100->200), AB=45 (200->155), BC=27 (155->182), D=111.4 -> AD/XA=0.886
        ("Bat", 100.0, 200.0, 155.0, 182.0, 111.4, "BUY"),
        # Bearish Bat
        ("Bat", 200.0, 100.0, 145.0, 118.0, 188.6, "SELL"),
        # Bullish Butterfly: XA=100 (100->200), AB=78.6 (200->121.4), BC=50 (121.4->171.4), D=72.8 -> AD/XA=1.272
        ("Butterfly", 100.0, 200.0, 121.4, 171.4, 72.8, "BUY"),
        # Bearish Butterfly
        ("Butterfly", 200.0, 100.0, 178.6, 128.6, 227.2, "SELL"),
        # Bullish Crab: XA=100 (100->200), AB=50 (200->150), BC=30 (150->180), D=38.2 -> AD/XA=1.618
        ("Crab", 100.0, 200.0, 150.0, 180.0, 38.2, "BUY"),
        # Bearish Crab
        ("Crab", 200.0, 100.0, 150.0, 120.0, 261.8, "SELL"),
        # Bullish Cypher: XA=100 (100->200), AB=50 (200->150), XC=127.2 (C=227.2, BC=77.2), D=127.24 -> CD/XC=0.786
        ("Cypher", 100.0, 200.0, 150.0, 227.2, 127.24, "BUY"),
        # Bearish Cypher: X=200, A=100, B=150, C=72.8 (XC=127.2), D=172.76
        ("Cypher", 200.0, 100.0, 150.0, 72.8, 172.76, "SELL"),
        # Bullish ABCD (with AB/XA outside standard XABCD patterns e.g. 0.25):
        # X=100, A=300 (XA=200), B=250 (AB=50, AB/XA=0.25), C=280 (BC=30, BC/AB=0.60), D=232 (CD=48, CD/BC=1.60, CD/AB=0.96)
        ("ABCD", 100.0, 300.0, 250.0, 280.0, 232.0, "BUY"),
        # Bearish ABCD: X=300, A=100, B=150 (AB=50), C=120 (BC=30), D=168 (CD=48)
        ("ABCD", 300.0, 100.0, 150.0, 120.0, 168.0, "SELL"),
    ],
)
def test_harmonic_pattern_ratios(pattern, x, a, b, c, d, expected_dir):
    match = classify_harmonic_pattern(x, a, b, c, d, tol=0.05, abcd_tol=0.10)
    assert match is not None
    assert match.pattern == pattern
    assert match.direction == expected_dir


def test_harmonic_ratio_tolerance_rejection():
    # Perturb D far outside Gartley/Bat/Butterfly/Crab/Cypher/ABCD tolerances
    match = classify_harmonic_pattern(100.0, 200.0, 138.2, 176.4, 155.0, tol=0.05, abcd_tol=0.10)
    assert match is None


def test_harmonic_smc_strategy_end_to_end_and_dedup():
    # Build synthetic 15m path producing confirmed pivots for a Bullish Butterfly:
    # X(low)=24000, A(high)=24500, B(low)=24107 (AB/XA=0.786), C(high)=24350 (BC/AB=0.618),
    # D(low)=23864 (AD/XA=1.272, sweeping below X=24000 -> lowest of last 30 bars!).
    # Use pivot_length=3 for clean compact fixture.
    waypoints = [
        (0, 24300.0),
        (5, 24000.0),   # X (low)
        (11, 24500.0),  # A (high)
        (17, 24107.0),  # B (low)
        (23, 24350.0),  # C (high)
        (32, 23864.0),  # D (low - sweeping 30-bar lows + driving RSI down)
        (35, 23940.0),  # D confirmed at bar 32+3=35 with bullish confirmation candle
    ]
    closes = []
    for k in range(len(waypoints) - 1):
        i0, p0 = waypoints[k]
        i1, p1 = waypoints[k + 1]
        steps = i1 - i0
        seg = np.linspace(p0, p1, steps, endpoint=False)
        closes.extend(seg.tolist())
    closes.append(waypoints[-1][1])

    opens = list(closes)
    highs = [c + 2.0 for c in closes]
    lows = [c - 2.0 for c in closes]
    # Pin exact pivot extremes strictly beyond neighbors
    lows[5] = 24000.0
    highs[11] = 24500.0
    lows[17] = 24107.0
    highs[23] = 24350.0
    lows[32] = 23864.0
    # Ensure bars 33-34 stay above 23864 so bar 32 is the true swing low, confirmed at bar 35
    lows[33] = 23880.0
    lows[34] = 23890.0
    # Ensure confirmation bar 35 is cleanly bullish
    opens[35] = 23895.0
    closes[35] = 23940.0
    highs[35] = 23945.0
    lows[35] = 23890.0

    idx = pd.date_range("2026-01-05 09:15", periods=len(closes), freq="15min", tz=IST)
    df_15m = pd.DataFrame(
        {"open": opens, "high": highs, "low": lows, "close": closes, "volume": 1000},
        index=idx,
    )

    cfg = HarmonicConfig(pivot_length=3, rsi_bullish_max=45.0)
    strat = HarmonicSmcStrategy(cfg)
    ctx = StrategyContext(index_frames={"15m": df_15m}, futures_frames={}, now=idx[-1])

    signals = strat.evaluate(ctx)
    assert len(signals) == 1
    sig = signals[0]
    assert sig.direction == "BUY"
    assert sig.metadata["pattern"] == "Butterfly"
    assert sig.entry == pytest.approx(23940.0)
    assert sig.sl < 23864.0
    assert sig.tp1 == pytest.approx(23864.0 + 0.382 * (24500.0 - 23864.0), abs=0.5)
    assert sig.tp2 == pytest.approx(23864.0 + 0.618 * (24500.0 - 23864.0), abs=0.5)

    # Re-evaluating with same seen_x_pivots must de-duplicate!
    signals_again = strat.evaluate(ctx)
    assert signals_again == []
