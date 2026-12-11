"""Trading strategies registry and exports."""

from __future__ import annotations

from nifty_engine.config import AppConfig
from nifty_engine.strategies.base import CandidateSignal, Direction, Strategy, StrategyContext
from nifty_engine.strategies.btst import BtstStrategy
from nifty_engine.strategies.harmonic import HarmonicSmcStrategy, classify_harmonic_pattern
from nifty_engine.strategies.orb import ORBStrategy
from nifty_engine.strategies.pdh_pdl import PdhPdlStrategy
from nifty_engine.strategies.supertrend_rsi import SupertrendRsiStrategy
from nifty_engine.strategies.vwap_ema import VwapEmaPullbackStrategy


def build_strategies(config: AppConfig) -> list[Strategy]:
    """Instantiate all configured strategies."""
    return [
        HarmonicSmcStrategy(config.strategies.harmonic),
        ORBStrategy(config.strategies.orb),
        VwapEmaPullbackStrategy(config.strategies.vwap_ema),
        SupertrendRsiStrategy(config.strategies.supertrend_rsi),
        PdhPdlStrategy(config.strategies.pdh_pdl),
        BtstStrategy(config.strategies.btst),
    ]


__all__ = [
    "BtstStrategy",
    "CandidateSignal",
    "Direction",
    "HarmonicSmcStrategy",
    "ORBStrategy",
    "PdhPdlStrategy",
    "Strategy",
    "StrategyContext",
    "SupertrendRsiStrategy",
    "VwapEmaPullbackStrategy",
    "build_strategies",
    "classify_harmonic_pattern",
]
