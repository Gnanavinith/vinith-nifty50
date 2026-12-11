"""Abstract broker client interface (Phase 1: READ-ONLY, zero order methods)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Callable
from zoneinfo import ZoneInfo

import pandas as pd

IST = ZoneInfo("Asia/Kolkata")


class BrokerError(Exception):
    """Base exception for broker operations."""


class TokenExpiredError(BrokerError):
    """Raised when daily broker access token is missing or expired."""


class RateLimitError(BrokerError):
    """Raised when broker API rate limits persist after retries."""


class MarketHolidayError(BrokerError):
    """Raised when market data is requested on a closed holiday if strict."""


@dataclass(frozen=True)
class Tick:
    """Normalized market tick."""

    symbol: str
    ltp: float
    volume: int
    timestamp: datetime


@dataclass(frozen=True)
class InstrumentInfo:
    """Normalized broker instrument metadata."""

    symbol: str
    exchange: str
    instrument_token: str
    lot_size: int
    expiry: date | None = None
    instrument_type: str = ""
    name: str = ""


class BrokerClient(ABC):
    """Abstract read-only broker adapter for market data and instrument metadata.

    PHASE 1 SAFETY INVARIANT:
    This interface intentionally contains NO order placement, modification,
    or cancellation methods. All adapters must use read-only data scopes.
    """

    @abstractmethod
    def get_historical_candles(
        self,
        symbol: str,
        interval: str,
        from_dt: datetime,
        to_dt: datetime,
    ) -> pd.DataFrame:
        """Fetch historical OHLCV candles in Asia/Kolkata timezone.

        Returns DataFrame indexed by timezone-aware Asia/Kolkata open timestamp
        with columns: ['open', 'high', 'low', 'close', 'volume'].
        """

    @abstractmethod
    def get_ltp(self, symbol: str) -> float:
        """Fetch the latest traded price for a symbol."""

    @abstractmethod
    async def stream_ticks(
        self,
        symbols: list[str],
        callback: Callable[[Tick], Any],
    ) -> None:
        """Stream live ticks via WebSocket with automatic reconnects."""

    @abstractmethod
    def get_lot_size(self, symbol: str) -> int:
        """Fetch the current contract lot size from the broker instrument list."""
