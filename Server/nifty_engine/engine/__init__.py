"""Engine package exports."""

from nifty_engine.engine.risk import DailyRiskState, RiskManager
from nifty_engine.engine.scorer import Bias, ConfluenceScorer, ScoreBreakdown, compute_1h_bias, extract_key_levels
from nifty_engine.engine.signals import Signal, SignalEvent, SignalStatus, SignalTracker


def __getattr__(name: str):
    if name == "SignalEngine":
        from nifty_engine.engine.scheduler import SignalEngine

        return SignalEngine
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "Bias",
    "ConfluenceScorer",
    "DailyRiskState",
    "RiskManager",
    "ScoreBreakdown",
    "Signal",
    "SignalEngine",
    "SignalEvent",
    "SignalStatus",
    "SignalTracker",
    "compute_1h_bias",
    "extract_key_levels",
]
