"""Broker adapter factory and exports."""

from __future__ import annotations

from nifty_engine.brokers.angel import AngelOneBrokerClient
from nifty_engine.brokers.base import (
    BrokerClient,
    BrokerError,
    InstrumentInfo,
    MarketHolidayError,
    RateLimitError,
    Tick,
    TokenExpiredError,
)
from nifty_engine.brokers.dhan import DhanBrokerClient
from nifty_engine.brokers.fyers import FyersBrokerClient
from nifty_engine.brokers.groww import GrowwBrokerClient
from nifty_engine.brokers.upstox import UpstoxBrokerClient
from nifty_engine.brokers.zerodha import ZerodhaBrokerClient
from nifty_engine.config import AppConfig


def create_broker(config: AppConfig) -> BrokerClient:
    """Instantiate the configured read-only broker adapter."""
    name = config.broker.name.lower()
    mapping: dict[str, type[BrokerClient]] = {
        "groww": GrowwBrokerClient,
        "zerodha": ZerodhaBrokerClient,
        "angel": AngelOneBrokerClient,
        "upstox": UpstoxBrokerClient,
        "dhan": DhanBrokerClient,
        "fyers": FyersBrokerClient,
    }
    cls = mapping.get(name)
    if cls is None:
        raise BrokerError(f"Unsupported broker: {name}")
    return cls(config)


__all__ = [
    "BrokerClient",
    "BrokerError",
    "InstrumentInfo",
    "MarketHolidayError",
    "RateLimitError",
    "Tick",
    "TokenExpiredError",
    "GrowwBrokerClient",
    "ZerodhaBrokerClient",
    "AngelOneBrokerClient",
    "UpstoxBrokerClient",
    "DhanBrokerClient",
    "FyersBrokerClient",
    "create_broker",
]
