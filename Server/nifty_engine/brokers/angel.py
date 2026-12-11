"""Angel One SmartAPI read-only stub adapter (Phase 1: data only)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable

import pandas as pd

from nifty_engine.brokers.base import BrokerClient, Tick
from nifty_engine.config import AppConfig


class AngelOneBrokerClient(BrokerClient):
    """Stub adapter for Angel One SmartAPI (read-only scope).

    Implement using SmartAPI historical candle / LTP / SmartWebSocketV2 endpoints
    when switching `broker.name: angel` in config.yaml.
    """

    def __init__(self, config: AppConfig) -> None:
        self.config = config

    def get_historical_candles(
        self, symbol: str, interval: str, from_dt: datetime, to_dt: datetime
    ) -> pd.DataFrame:
        raise NotImplementedError("Angel One SmartAPI adapter is a stub; implement or select zerodha.")

    def get_ltp(self, symbol: str) -> float:
        raise NotImplementedError("Angel One SmartAPI adapter is a stub; implement or select zerodha.")

    async def stream_ticks(self, symbols: list[str], callback: Callable[[Tick], Any]) -> None:
        raise NotImplementedError("Angel One SmartAPI adapter is a stub; implement or select zerodha.")

    def get_lot_size(self, symbol: str) -> int:
        raise NotImplementedError("Angel One SmartAPI adapter is a stub; implement or select zerodha.")
