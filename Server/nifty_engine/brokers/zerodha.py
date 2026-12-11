"""Zerodha Kite Connect v3 read-only adapter (Phase 1: data only)."""

from __future__ import annotations

import asyncio
import csv
import inspect
import io
import json
import logging
import random
import struct
import time
from datetime import date, datetime
from typing import Any, Callable

import httpx
import pandas as pd
import websockets

from nifty_engine.brokers.base import (
    IST,
    BrokerClient,
    BrokerError,
    InstrumentInfo,
    RateLimitError,
    Tick,
    TokenExpiredError,
)
from nifty_engine.config import AppConfig

logger = logging.getLogger(__name__)

_INTERVAL_MAP = {
    "1m": "minute",
    "3m": "3minute",
    "5m": "5minute",
    "10m": "10minute",
    "15m": "15minute",
    "30m": "30minute",
    "1h": "60minute",
    "60m": "60minute",
    "1d": "day",
    "day": "day",
}


class ZerodhaBrokerClient(BrokerClient):
    """Read-only Zerodha Kite Connect adapter.

    Supports:
    - Historical candles for NIFTY 50 index and current-month NIFTY futures
    - Instrument master lookup and live lot size inspection
    - LTP queries with retry/backoff on 429 rate limits
    - KiteTicker WebSocket binary packet parsing & exponential-backoff reconnect
    - Daily access token expiry detection
    """

    BASE_URL = "https://api.kite.trade"
    WS_URL = "wss://ws.kite.trade"

    def __init__(self, config: AppConfig, http_client: httpx.Client | None = None) -> None:
        self.config = config
        self.api_key = config.broker_api_key
        self.access_token = config.broker_access_token
        self.max_retries = config.broker.max_retries
        self.backoff_base = config.broker.backoff_base_seconds
        self.ws_max_delay = config.broker.ws_reconnect_max_delay
        self.timeout = config.broker.request_timeout_seconds
        self._client = http_client or httpx.Client(timeout=self.timeout)
        self._instruments_cache: dict[str, InstrumentInfo] = {}
        self._instruments_loaded_date: date | None = None
        self._stop_ws = False

    def _auth_headers(self) -> dict[str, str]:
        if not self.api_key or not self.access_token:
            raise TokenExpiredError(
                "Missing BROKER_API_KEY or BROKER_ACCESS_TOKEN in .env. "
                "Generate a daily Zerodha access token via Kite login."
            )
        return {
            "X-Kite-Version": "3",
            "Authorization": f"token {self.api_key}:{self.access_token}",
        }

    def _request_with_retry(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        url = f"{self.BASE_URL}{path}"
        headers = kwargs.pop("headers", {})
        headers = {**self._auth_headers(), **headers}

        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                resp = self._client.request(method, url, headers=headers, **kwargs)
            except httpx.RequestError as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    delay = self.backoff_base * (2**attempt) + random.uniform(0.0, 0.3)
                    logger.warning("Zerodha network error (%s), retrying in %.2fs", exc, delay)
                    time.sleep(delay)
                    continue
                raise BrokerError(f"Zerodha request failed after retries: {exc}") from exc

            if resp.status_code == 403:
                raise TokenExpiredError(
                    "Zerodha access token expired or invalid (HTTP 403). "
                    "Re-authenticate today and update BROKER_ACCESS_TOKEN."
                )
            if resp.status_code == 429 or resp.status_code >= 500:
                if attempt < self.max_retries:
                    delay = self.backoff_base * (2**attempt) + random.uniform(0.0, 0.4)
                    logger.warning(
                        "Zerodha HTTP %s on %s, backing off %.2fs",
                        resp.status_code,
                        path,
                        delay,
                    )
                    time.sleep(delay)
                    continue
                if resp.status_code == 429:
                    raise RateLimitError(f"Zerodha rate limit exceeded on {path}")
                raise BrokerError(f"Zerodha server error {resp.status_code}: {resp.text}")

            if resp.status_code >= 400:
                body = resp.text
                if "TokenException" in body:
                    raise TokenExpiredError(f"Zerodha TokenException: {body}")
                raise BrokerError(f"Zerodha API error {resp.status_code}: {body}")
            return resp

        raise BrokerError(f"Zerodha request failed: {last_exc}")

    def load_instruments(self, force: bool = False) -> dict[str, InstrumentInfo]:
        """Download and index NSE/NFO instruments, caching for the current trading day."""
        today = datetime.now(IST).date()
        if not force and self._instruments_cache and self._instruments_loaded_date == today:
            return self._instruments_cache

        resp = self._request_with_retry("GET", "/instruments")
        reader = csv.DictReader(io.StringIO(resp.text))
        cache: dict[str, InstrumentInfo] = {}
        nifty_futures: list[InstrumentInfo] = []

        for row in reader:
            exchange = (row.get("exchange") or "").strip()
            tradingsymbol = (row.get("tradingsymbol") or "").strip()
            name = (row.get("name") or "").strip()
            inst_type = (row.get("instrument_type") or "").strip()
            token = str(row.get("instrument_token") or "").strip()
            lot_raw = row.get("lot_size") or "1"
            try:
                lot_size = int(float(lot_raw))
            except ValueError:
                lot_size = 1

            exp_str = (row.get("expiry") or "").strip()
            exp_date: date | None = None
            if exp_str:
                try:
                    exp_date = date.fromisoformat(exp_str)
                except ValueError:
                    exp_date = None

            info = InstrumentInfo(
                symbol=tradingsymbol,
                exchange=exchange,
                instrument_token=token,
                lot_size=lot_size,
                expiry=exp_date,
                instrument_type=inst_type,
                name=name,
            )
            cache[f"{exchange}:{tradingsymbol}"] = info
            if tradingsymbol not in cache:
                cache[tradingsymbol] = info

            if (
                exchange == "NFO"
                and inst_type == "FUT"
                and name == "NIFTY"
                and exp_date is not None
                and exp_date >= today
            ):
                nifty_futures.append(info)

        if nifty_futures:
            nifty_futures.sort(key=lambda item: item.expiry or date.max)
            cache[self.config.broker.futures_symbol] = nifty_futures[0]
            cache["NIFTY_FUT_CURRENT"] = nifty_futures[0]

        self._instruments_cache = cache
        self._instruments_loaded_date = today
        return cache

    def resolve_instrument(self, symbol: str) -> InstrumentInfo:
        """Resolve a configured alias or trading symbol to InstrumentInfo."""
        instruments = self.load_instruments()
        if symbol in instruments:
            return instruments[symbol]
        if f"NSE:{symbol}" in instruments:
            return instruments[f"NSE:{symbol}"]
        if f"NFO:{symbol}" in instruments:
            return instruments[f"NFO:{symbol}"]

        # Fallback token for NIFTY 50 index if instrument list was not fetched in offline tests
        if symbol == "NIFTY 50":
            return InstrumentInfo(
                symbol="NIFTY 50",
                exchange="NSE",
                instrument_token="256265",
                lot_size=self.config.risk.default_lot_size,
                instrument_type="EQ",
                name="NIFTY 50",
            )
        raise BrokerError(f"Unknown instrument symbol: {symbol}")

    def get_lot_size(self, symbol: str) -> int:
        info = self.resolve_instrument(symbol)
        return info.lot_size

    def get_ltp(self, symbol: str) -> float:
        info = self.resolve_instrument(symbol)
        query_key = f"{info.exchange}:{info.symbol}"
        resp = self._request_with_retry("GET", "/quote/ltp", params={"i": query_key})
        payload = resp.json()
        data = payload.get("data", {})
        if query_key not in data:
            raise BrokerError(f"LTP missing for {query_key} in Zerodha response")
        return float(data[query_key]["last_price"])

    def get_historical_candles(
        self,
        symbol: str,
        interval: str,
        from_dt: datetime,
        to_dt: datetime,
    ) -> pd.DataFrame:
        kite_interval = _INTERVAL_MAP.get(interval.lower(), interval)
        info = self.resolve_instrument(symbol)

        from_ist = from_dt.astimezone(IST) if from_dt.tzinfo else from_dt.replace(tzinfo=IST)
        to_ist = to_dt.astimezone(IST) if to_dt.tzinfo else to_dt.replace(tzinfo=IST)

        params = {
            "from": from_ist.strftime("%Y-%m-%d %H:%M:%S"),
            "to": to_ist.strftime("%Y-%m-%d %H:%M:%S"),
            "oi": "0",
        }
        path = f"/instruments/historical/{info.instrument_token}/{kite_interval}"
        resp = self._request_with_retry("GET", path, params=params)
        payload = resp.json()
        candles = payload.get("data", {}).get("candles", [])
        if not candles:
            return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])

        rows = []
        for row in candles:
            ts = pd.Timestamp(row[0])
            if ts.tzinfo is None:
                ts = ts.tz_localize(IST)
            else:
                ts = ts.tz_convert(IST)
            rows.append(
                {
                    "timestamp": ts,
                    "open": float(row[1]),
                    "high": float(row[2]),
                    "low": float(row[3]),
                    "close": float(row[4]),
                    "volume": int(row[5]),
                }
            )
        df = pd.DataFrame(rows).set_index("timestamp").sort_index()
        df = df[~df.index.duplicated(keep="last")]
        return df

    def stop_stream(self) -> None:
        self._stop_ws = True

    @staticmethod
    def parse_kite_binary_packet(
        data: bytes,
        token_to_symbol: dict[int, str],
        now: datetime | None = None,
    ) -> list[Tick]:
        """Parse KiteTicker binary WebSocket frame into normalized Tick objects."""
        if len(data) < 2:
            return []
        num_packets = struct.unpack(">H", data[0:2])[0]
        offset = 2
        ticks: list[Tick] = []
        ts_now = now or datetime.now(IST)

        for _ in range(num_packets):
            if offset + 2 > len(data):
                break
            pkt_len = struct.unpack(">H", data[offset : offset + 2])[0]
            offset += 2
            if offset + pkt_len > len(data) or pkt_len < 8:
                break
            pkt = data[offset : offset + pkt_len]
            offset += pkt_len

            token, raw_ltp = struct.unpack(">II", pkt[0:8])
            ltp = raw_ltp / 100.0
            volume = 0
            if pkt_len >= 28:
                # Quote/full packet stores volume traded at bytes 16..20
                volume = struct.unpack(">I", pkt[16:20])[0]
            symbol = token_to_symbol.get(token, str(token))
            ticks.append(Tick(symbol=symbol, ltp=ltp, volume=volume, timestamp=ts_now))
        return ticks

    async def stream_ticks(
        self,
        symbols: list[str],
        callback: Callable[[Tick], Any],
    ) -> None:
        """Connect to KiteTicker WebSocket and stream ticks with backoff reconnect."""
        self._auth_headers()  # validate token before opening stream
        token_to_symbol: dict[int, str] = {}
        tokens: list[int] = []
        for sym in symbols:
            info = self.resolve_instrument(sym)
            tok = int(info.instrument_token)
            tokens.append(tok)
            token_to_symbol[tok] = sym

        ws_url = f"{self.WS_URL}?api_key={self.api_key}&access_token={self.access_token}"
        self._stop_ws = False
        delay = 1.0

        while not self._stop_ws:
            try:
                async with websockets.connect(ws_url, ping_interval=20, ping_timeout=10) as ws:
                    delay = 1.0
                    await ws.send(json.dumps({"a": "subscribe", "v": tokens}))
                    await ws.send(json.dumps({"a": "mode", "v": ["quote", tokens]}))
                    logger.info("Zerodha WebSocket connected for tokens: %s", tokens)

                    async for msg in ws:
                        if self._stop_ws:
                            break
                        if isinstance(msg, bytes):
                            for tick in self.parse_kite_binary_packet(msg, token_to_symbol):
                                res = callback(tick)
                                if inspect.isawaitable(res):
                                    await res
                        elif isinstance(msg, str):
                            logger.debug("Zerodha WS text frame: %s", msg)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if self._stop_ws:
                    break
                logger.warning("Zerodha WebSocket disconnected (%s); reconnecting in %.1fs", exc, delay)
                await asyncio.sleep(delay)
                delay = min(delay * 2.0, self.ws_max_delay)
