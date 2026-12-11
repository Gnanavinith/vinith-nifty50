"""Upstox v2 read-only stub adapter (Phase 1: data only)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable

import pandas as pd

from nifty_engine.brokers.base import BrokerClient, Tick
from nifty_engine.config import AppConfig


class UpstoxBrokerClient(BrokerClient):
    """Stub adapter for Upstox v2 Market Data API (read-only scope)."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config

    def get_historical_candles(
        self, symbol: str, interval: str, from_dt: datetime, to_dt: datetime
    ) -> pd.DataFrame:
        raise NotImplementedError("Upstox adapter is a stub; implement or select zerodha.")

    def get_ltp(self, symbol: str) -> float:
        raise NotImplementedError("Upstox adapter is a stub; implement or select zerodha.")

    async def stream_ticks(self, symbols: list[str], callback: Callable[[Tick], Any]) -> None:
        raise NotImplementedError("Upstox adapter is a stub; implement or select zerodha.")

    def get_lot_size(self, symbol: str) -> int:
        raise NotImplementedError("Upstox adapter is a stub; implement or select zerodha.")
