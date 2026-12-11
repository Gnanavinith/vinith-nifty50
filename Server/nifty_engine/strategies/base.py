"""Base strategy interface and candidate signal model."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Literal

import pandas as pd

Direction = Literal["BUY", "SELL"]


@dataclass
class CandidateSignal:
    """Raw trade setup produced by a strategy prior to global scoring & risk sizing."""

    strategy: str
    direction: Direction
    timeframe: str
    timestamp: pd.Timestamp
    entry: float
    sl: float
    tp1: float
    tp2: float
    reason: str
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def risk_points(self) -> float:
        return abs(self.entry - self.sl)

    @property
    def reward_tp2_points(self) -> float:
        return abs(self.tp2 - self.entry)

    @property
    def rr_tp2(self) -> float:
        risk = self.risk_points
        if risk <= 1e-9:
            return 0.0
        return self.reward_tp2_points / risk


@dataclass
class StrategyContext:
    """Immutable snapshot of closed multi-timeframe candles passed to strategies."""

    index_frames: dict[str, pd.DataFrame]
    futures_frames: dict[str, pd.DataFrame]
    now: pd.Timestamp
    daily_trades_by_strategy: dict[str, int] = field(default_factory=dict)
    seen_x_pivots: set[str] = field(default_factory=set)


class Strategy(ABC):
    """Abstract strategy base class with enabled flag and config parameters."""

    name: str = "base"

    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled

    @abstractmethod
    def evaluate(self, ctx: StrategyContext) -> list[CandidateSignal]:
        """Evaluate closed candles in ctx and return candidate signals (if any)."""
