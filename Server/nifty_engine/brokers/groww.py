"""Groww Trading API v1 read-only adapter (Phase 1: market data only)."""

from __future__ import annotations

import asyncio
import csv
import hashlib
import inspect
import io
import logging
import random
import time
from datetime import date, datetime, timedelta
from typing import Any, Callable

import httpx
import pandas as pd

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

_INTERVAL_MINUTES_MAP = {
    "1m": 1,
    "5m": 5,
    "10m": 10,
    "15m": 15,
    "30m": 30,
    "1h": 60,
    "60m": 60,
    "4h": 240,
    "1d": 1440,
    "day": 1440,
}


class GrowwBrokerClient(BrokerClient):
    """Read-only Groww Trading API v1 adapter.

    Uses:
    - GET https://api.groww.in/v1/live-data/quote (Accept: application/json, X-API-VERSION: 1.0)
    - GET https://api.groww.in/v1/historical/candle/range
    - GET https://growwapi-assets.groww.in/instruments/instrument.csv
    """

    BASE_URL = "https://api.groww.in/v1"
    INSTRUMENTS_CSV_URL = "https://growwapi-assets.groww.in/instruments/instrument.csv"
    API_VERSION = "1.0"

    def __init__(
        self,
        config: AppConfig,
        http_client: httpx.Client | None = None,
        poll_interval_seconds: float = 2.0,
    ) -> None:
        self.config = config
        self.api_key = config.broker_api_key
        self.api_secret = config.broker_api_secret
        self.access_token = config.broker_access_token
        self.max_retries = config.broker.max_retries
        self.backoff_base = config.broker.backoff_base_seconds
        self.timeout = config.broker.request_timeout_seconds
        self.poll_interval_seconds = poll_interval_seconds
        self._client = http_client or httpx.Client(timeout=self.timeout)
        self._instruments_cache: dict[str, tuple[InstrumentInfo, str]] = {}
        self._instruments_loaded_date: date | None = None
        self._stop_stream = False

    def authenticate(self, force: bool = False) -> str:
        """Return active Bearer access token, exchanging API key + secret if needed."""
        if self.access_token and not force:
            return self.access_token
        if not (self.api_key and self.api_secret):
            raise TokenExpiredError(
                "Missing BROKER_ACCESS_TOKEN (or BROKER_API_KEY + BROKER_API_SECRET) in .env for Groww API."
            )

        ts = str(int(time.time()))
        checksum = hashlib.sha256((self.api_secret + ts).encode("utf-8")).hexdigest()
        url = f"{self.BASE_URL}/token/api/access"
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
            "X-API-VERSION": self.API_VERSION,
        }
        payload = {
            "key_type": "approval",
            "checksum": checksum,
            "timestamp": ts,
        }
        resp = self._client.post(url, headers=headers, json=payload)
        if resp.status_code in (401, 403):
            raise TokenExpiredError(
                f"Groww token exchange rejected (HTTP {resp.status_code}): {resp.text}"
            )
        if resp.status_code >= 400:
            raise BrokerError(f"Groww token exchange failed ({resp.status_code}): {resp.text}")

        data = resp.json()
        token = (
            data.get("token")
            or (data.get("payload") or {}).get("token")
            or data.get("access_token")
        )
        if not token:
            raise BrokerError(f"Groww token exchange did not return a token: {data}")
        self.access_token = str(token)
        logger.info("Exchanged Groww API key/secret for daily access token.")
        return self.access_token

    def _auth_headers(self) -> dict[str, str]:
        token = self.authenticate()
        return {
            "Accept": "application/json",
            "Authorization": f"Bearer {token}",
            "X-API-VERSION": self.API_VERSION,
        }

    def _request_with_retry(
        self,
        method: str,
        url: str,
        use_auth: bool = True,
        **kwargs: Any,
    ) -> httpx.Response:
        headers = dict(kwargs.pop("headers", {}))
        if use_auth:
            headers = {**self._auth_headers(), **headers}

        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                resp = self._client.request(method, url, headers=headers, **kwargs)
            except httpx.RequestError as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    delay = self.backoff_base * (2**attempt) + random.uniform(0.0, 0.3)
                    logger.warning("Groww network error (%s), retrying in %.2fs", exc, delay)
                    time.sleep(delay)
                    continue
                raise BrokerError(f"Groww request failed after retries: {exc}") from exc

            if resp.status_code == 401:
                raise TokenExpiredError(
                    "Groww access token expired or unauthorized (HTTP 401). "
                    "Regenerate BROKER_ACCESS_TOKEN or refresh API key/secret."
                )
            if resp.status_code == 403:
                if "forbidden" in resp.text.lower():
                    raise BrokerError(
                        "Groww HTTP 403 Forbidden: token is active but lacks Market Data "
                        "(live-data / historical) API subscription/permissions on Groww."
                    )
                raise TokenExpiredError(
                    f"Groww access token unauthorized (HTTP 403): {resp.text}"
                )

            if resp.status_code == 429 or resp.status_code >= 500:
                if attempt < self.max_retries:
                    delay = self.backoff_base * (2**attempt) + random.uniform(0.0, 0.4)
                    logger.warning(
                        "Groww HTTP %s on %s, backing off %.2fs",
                        resp.status_code,
                        url,
                        delay,
                    )
                    time.sleep(delay)
                    continue
                if resp.status_code == 429:
                    raise RateLimitError(f"Groww rate limit exceeded on {url}")
                raise BrokerError(f"Groww server error {resp.status_code}: {resp.text}")

            if resp.status_code >= 400:
                raise BrokerError(f"Groww API error {resp.status_code}: {resp.text}")
            return resp

        raise BrokerError(f"Groww request failed: {last_exc}")

    def load_instruments(self, force: bool = False) -> dict[str, tuple[InstrumentInfo, str]]:
        """Download Groww instruments CSV and index CASH & FNO contracts."""
        today = datetime.now(IST).date()
        if not force and self._instruments_cache and self._instruments_loaded_date == today:
            return self._instruments_cache

        resp = self._request_with_retry("GET", self.INSTRUMENTS_CSV_URL, use_auth=False)
        reader = csv.DictReader(io.StringIO(resp.text))
        cache: dict[str, tuple[InstrumentInfo, str]] = {}
        nifty_futures: list[tuple[InstrumentInfo, str]] = []

        for row in reader:
            exchange = (row.get("exchange") or "").strip().upper()
            segment = (row.get("segment") or "CASH").strip().upper()
            trading_symbol = (
                row.get("trading_symbol") or row.get("tradingsymbol") or ""
            ).strip()
            groww_symbol = (row.get("groww_symbol") or "").strip()
            name = (row.get("name") or row.get("underlying_symbol") or "").strip()
            underlying = (row.get("underlying_symbol") or name).strip()
            inst_type = (row.get("instrument_type") or "").strip().upper()
            token = str(row.get("exchange_token") or row.get("instrument_token") or "").strip()

            lot_raw = row.get("lot_size") or "1"
            try:
                lot_size = int(float(lot_raw))
            except ValueError:
                lot_size = 1

            exp_str = (row.get("expiry_date") or row.get("expiry") or "").strip()
            exp_date: date | None = None
            if exp_str:
                try:
                    exp_date = date.fromisoformat(exp_str[:10])
                except ValueError:
                    exp_date = None

            if not trading_symbol:
                continue

            info = InstrumentInfo(
                symbol=trading_symbol,
                exchange=exchange or "NSE",
                instrument_token=token or groww_symbol,
                lot_size=lot_size,
                expiry=exp_date,
                instrument_type=inst_type,
                name=name,
            )
            entry = (info, segment)
            cache[f"{exchange}:{segment}:{trading_symbol}"] = entry
            if groww_symbol:
                cache[groww_symbol] = entry
            if trading_symbol not in cache or segment == "CASH":
                cache[trading_symbol] = entry

            is_nifty_fut = (
                exchange == "NSE"
                and segment == "FNO"
                and inst_type == "FUT"
                and (underlying == "NIFTY" or name == "NIFTY" or trading_symbol.startswith("NIFTY"))
                and not trading_symbol.startswith("NIFTYNXT")
                and not trading_symbol.startswith("NIFTYIT")
                and exp_date is not None
                and exp_date >= today
            )
            if is_nifty_fut:
                nifty_futures.append(entry)

        if nifty_futures:
            nifty_futures.sort(key=lambda item: item[0].expiry or date.max)
            cache[self.config.broker.futures_symbol] = nifty_futures[0]
            cache["NIFTY_FUT_CURRENT"] = nifty_futures[0]

        self._instruments_cache = cache
        self._instruments_loaded_date = today
        return cache

    def resolve_instrument(self, symbol: str) -> tuple[InstrumentInfo, str]:
        """Resolve symbol alias to (InstrumentInfo, Groww segment 'CASH'|'FNO')."""
        norm = symbol.strip()
        if norm in {"NIFTY 50", "NIFTY", "NSE:NIFTY", "NSE:NIFTY 50"}:
            # Always ensure NIFTY 50 maps cleanly to Groww CASH NIFTY index
            try:
                instruments = self.load_instruments()
                if "NSE:CASH:NIFTY" in instruments:
                    return instruments["NSE:CASH:NIFTY"]
            except Exception:
                pass
            return (
                InstrumentInfo(
                    symbol="NIFTY",
                    exchange="NSE",
                    instrument_token="NIFTY",
                    lot_size=self.config.risk.default_lot_size,
                    instrument_type="IDX",
                    name="NIFTY 50",
                ),
                "CASH",
            )

        instruments = self.load_instruments()
        if norm in instruments:
            return instruments[norm]
        if f"NSE:FNO:{norm}" in instruments:
            return instruments[f"NSE:FNO:{norm}"]
        if f"NSE:CASH:{norm}" in instruments:
            return instruments[f"NSE:CASH:{norm}"]
        raise BrokerError(f"Unknown Groww instrument symbol: {symbol}")

    def get_lot_size(self, symbol: str) -> int:
        info, _ = self.resolve_instrument(symbol)
        return info.lot_size

    def get_quote(self, symbol: str) -> dict[str, Any]:
        """Fetch Groww /v1/live-data/quote payload for a symbol."""
        info, segment = self.resolve_instrument(symbol)
        url = f"{self.BASE_URL}/live-data/quote"
        params = {
            "exchange": info.exchange,
            "segment": segment,
            "trading_symbol": info.symbol,
        }
        resp = self._request_with_retry("GET", url, params=params)
        data = resp.json()
        payload = data.get("payload", data)
        if not isinstance(payload, dict) or "last_price" not in payload:
            raise BrokerError(f"Unexpected Groww quote response for {symbol}: {data}")
        return payload

    def get_ltp(self, symbol: str) -> float:
        payload = self.get_quote(symbol)
        return float(payload["last_price"])

    def get_historical_candles(
        self,
        symbol: str,
        interval: str,
        from_dt: datetime,
        to_dt: datetime,
    ) -> pd.DataFrame:
        interval_mins = _INTERVAL_MINUTES_MAP.get(interval.lower())
        if interval_mins is None:
            raise ValueError(f"Unsupported Groww candle interval: {interval}")

        info, segment = self.resolve_instrument(symbol)
        from_ist = from_dt.astimezone(IST) if from_dt.tzinfo else from_dt.replace(tzinfo=IST)
        to_ist = to_dt.astimezone(IST) if to_dt.tzinfo else to_dt.replace(tzinfo=IST)

        # Groww restricts intraday minute queries to short lookback chunks (~14 days safe)
        chunk_days = 14 if interval_mins <= 15 else 90
        all_rows: list[dict[str, Any]] = []
        cursor = from_ist

        while cursor < to_ist:
            chunk_end = min(to_ist, cursor + timedelta(days=chunk_days))
            params = {
                "exchange": info.exchange,
                "segment": segment,
                "trading_symbol": info.symbol,
                "start_time": cursor.strftime("%Y-%m-%d %H:%M:%S"),
                "end_time": chunk_end.strftime("%Y-%m-%d %H:%M:%S"),
                "interval_in_minutes": str(interval_mins),
            }
            url = f"{self.BASE_URL}/historical/candle/range"
            resp = self._request_with_retry("GET", url, params=params)
            data = resp.json()
            payload = data.get("payload", data)
            candles = payload.get("candles", []) if isinstance(payload, dict) else []

            for c in candles:
                raw_ts = c[0]
                if isinstance(raw_ts, (int, float)):
                    # Handle epoch seconds or milliseconds
                    unit = "ms" if raw_ts > 1e12 else "s"
                    ts = pd.to_datetime(raw_ts, unit=unit, utc=True).tz_convert(IST)
                else:
                    ts = pd.Timestamp(raw_ts)
                    ts = ts.tz_localize(IST) if ts.tzinfo is None else ts.tz_convert(IST)

                all_rows.append(
                    {
                        "timestamp": ts,
                        "open": float(c[1]),
                        "high": float(c[2]),
                        "low": float(c[3]),
                        "close": float(c[4]),
                        "volume": int(c[5]) if len(c) > 5 and c[5] is not None else 0,
                    }
                )
            cursor = chunk_end + timedelta(seconds=1)

        if not all_rows:
            return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])

        df = pd.DataFrame(all_rows).set_index("timestamp").sort_index()
        return df[~df.index.duplicated(keep="last")]

    def stop_stream(self) -> None:
        self._stop_stream = True

    async def stream_ticks(
        self,
        symbols: list[str],
        callback: Callable[[Tick], Any],
    ) -> None:
        """Poll Groww /v1/live-data/quote to emit normalized Tick objects with backoff."""
        self._auth_headers()
        self._stop_stream = False
        delay = self.poll_interval_seconds

        while not self._stop_stream:
            try:
                now_ist = datetime.now(IST)
                for sym in symbols:
                    if self._stop_stream:
                        break
                    quote = await asyncio.to_thread(self.get_quote, sym)
                    tick = Tick(
                        symbol=sym,
                        ltp=float(quote["last_price"]),
                        volume=int(quote.get("volume") or 0),
                        timestamp=now_ist,
                    )
                    res = callback(tick)
                    if inspect.isawaitable(res):
                        await res
                delay = self.poll_interval_seconds
                await asyncio.sleep(self.poll_interval_seconds)
            except asyncio.CancelledError:
                raise
            except TokenExpiredError:
                raise
            except Exception as exc:
                if self._stop_stream:
                    break
                logger.warning("Groww quote stream error (%s); backing off %.1fs", exc, delay)
                await asyncio.sleep(delay)
                delay = min(delay * 2.0, self.config.broker.ws_reconnect_max_delay)
