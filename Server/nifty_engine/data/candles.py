"""Local SQLite candle cache, market calendar checks, and live tick aggregation."""

from __future__ import annotations

import logging
import sqlite3
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Iterable

import pandas as pd

from nifty_engine.brokers.base import IST, BrokerClient, Tick
from nifty_engine.config import AppConfig
from nifty_engine.data.public_feed import LiveQuote, fetch_yahoo_nifty_5m
from nifty_engine.data.resample import (
    REQUIRED_COLS,
    build_multi_timeframe,
    ensure_ist_index,
    filter_closed_candles,
    filter_session_candles,
)

logger = logging.getLogger(__name__)


def _parse_hhmm(value: str) -> time:
    hh, mm = value.strip().split(":")
    return time(int(hh), int(mm))


def is_trading_day(d: date, holidays: Iterable[str] = ()) -> bool:
    """Return True if date is a weekday and not listed in NSE holidays."""
    if d.weekday() >= 5:  # Saturday / Sunday
        return False
    return d.isoformat() not in set(holidays)


def is_within_session(
    dt: datetime,
    session_start: str = "09:15",
    session_end: str = "15:30",
) -> bool:
    """Check whether an IST datetime falls inside regular NSE trading hours."""
    dt_ist = dt.astimezone(IST) if dt.tzinfo else dt.replace(tzinfo=IST)
    t = dt_ist.time()
    return _parse_hhmm(session_start) <= t <= _parse_hhmm(session_end)


class CandleCache:
    """Persistent SQLite cache for OHLCV candles keyed by (symbol, interval, timestamp)."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS candles (
                    symbol TEXT NOT NULL,
                    interval TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    open REAL NOT NULL,
                    high REAL NOT NULL,
                    low REAL NOT NULL,
                    close REAL NOT NULL,
                    volume INTEGER NOT NULL,
                    PRIMARY KEY (symbol, interval, timestamp)
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_candles_sym_int_ts ON candles(symbol, interval, timestamp)"
            )

    def save(self, symbol: str, interval: str, df: pd.DataFrame) -> int:
        """Upsert candles into the local SQLite cache."""
        clean = ensure_ist_index(df)
        if clean.empty:
            return 0
        rows = [
            (
                symbol,
                interval,
                ts.isoformat(),
                float(row["open"]),
                float(row["high"]),
                float(row["low"]),
                float(row["close"]),
                int(row["volume"]),
            )
            for ts, row in clean.iterrows()
        ]
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO candles (symbol, interval, timestamp, open, high, low, close, volume)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(symbol, interval, timestamp) DO UPDATE SET
                    open=excluded.open,
                    high=excluded.high,
                    low=excluded.low,
                    close=excluded.close,
                    volume=excluded.volume
                """,
                rows,
            )
        return len(rows)

    def load(
        self,
        symbol: str,
        interval: str,
        from_dt: datetime | None = None,
        to_dt: datetime | None = None,
    ) -> pd.DataFrame:
        """Load cached candles for a symbol and interval in Asia/Kolkata."""
        query = "SELECT timestamp, open, high, low, close, volume FROM candles WHERE symbol = ? AND interval = ?"
        params: list[str] = [symbol, interval]
        if from_dt is not None:
            f_ist = from_dt.astimezone(IST) if from_dt.tzinfo else from_dt.replace(tzinfo=IST)
            query += " AND timestamp >= ?"
            params.append(f_ist.isoformat())
        if to_dt is not None:
            t_ist = to_dt.astimezone(IST) if to_dt.tzinfo else to_dt.replace(tzinfo=IST)
            query += " AND timestamp <= ?"
            params.append(t_ist.isoformat())
        query += " ORDER BY timestamp ASC"

        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()

        if not rows:
            return pd.DataFrame(columns=REQUIRED_COLS)

        df = pd.DataFrame(
            rows, columns=["timestamp", "open", "high", "low", "close", "volume"]
        )
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=False)
        df = df.set_index("timestamp")
        return ensure_ist_index(df)


class TickBarAggregator:
    """Aggregates live ticks into 5-minute OHLCV candles without repainting."""

    def __init__(self, interval_minutes: int = 5) -> None:
        self.interval_minutes = interval_minutes
        self._active: dict[str, dict] = {}
        self._last_cum_vol: dict[str, int] = {}

    def _bucket_open(self, ts: datetime) -> pd.Timestamp:
        ts_ist = ts.astimezone(IST) if ts.tzinfo else ts.replace(tzinfo=IST)
        minute_floor = (ts_ist.minute // self.interval_minutes) * self.interval_minutes
        return pd.Timestamp(
            year=ts_ist.year,
            month=ts_ist.month,
            day=ts_ist.day,
            hour=ts_ist.hour,
            minute=minute_floor,
            tz=IST,
        )

    def on_tick(self, tick: Tick) -> tuple[pd.Timestamp, dict] | None:
        """Ingest a tick; returns (closed_open_ts, bar_dict) if the previous bucket just closed."""
        bucket = self._bucket_open(tick.timestamp)
        prev_vol = self._last_cum_vol.get(tick.symbol)
        if prev_vol is None or tick.volume < prev_vol:
            vol_delta = 0
        else:
            vol_delta = tick.volume - prev_vol
        self._last_cum_vol[tick.symbol] = tick.volume

        closed_bar: tuple[pd.Timestamp, dict] | None = None
        current = self._active.get(tick.symbol)
        if current is not None and current["timestamp"] != bucket:
            closed_bar = (current["timestamp"], dict(current))
            current = None

        if current is None:
            self._active[tick.symbol] = {
                "timestamp": bucket,
                "open": tick.ltp,
                "high": tick.ltp,
                "low": tick.ltp,
                "close": tick.ltp,
                "volume": vol_delta,
            }
        else:
            current["high"] = max(current["high"], tick.ltp)
            current["low"] = min(current["low"], tick.ltp)
            current["close"] = tick.ltp
            current["volume"] += vol_delta

        return closed_bar


class MarketDataManager:
    """Coordinates broker historical fetches, local cache, and multi-TF building."""

    def __init__(self, broker: BrokerClient, config: AppConfig, cache: CandleCache | None = None) -> None:
        self.broker = broker
        self.config = config
        self.cache = cache or CandleCache(config.market.candle_cache_path)
        self.last_source: str = "CACHE"
        self.last_broker_warning: str | None = None
        self.last_live_quote: LiveQuote | None = None

    def sync_5m_candles(
        self,
        symbol: str,
        now: datetime | None = None,
        lookback_days: int | None = None,
    ) -> pd.DataFrame:
        """Load cached 5m candles and top up missing recent bars from broker (or public fallback)."""
        now_ist = (now or datetime.now(IST)).astimezone(IST)
        days = lookback_days or self.config.market.warmup_days
        from_dt = now_ist - timedelta(days=days)

        cached = self.cache.load(symbol, "5m", from_dt=from_dt, to_dt=now_ist)
        fetch_from = from_dt
        if not cached.empty:
            # Overlap by 1 day to repair any partial last bar on restart
            fetch_from = max(from_dt, cached.index[-1].to_pydatetime() - timedelta(days=1))

        try:
            fresh = self.broker.get_historical_candles(symbol, "5m", fetch_from, now_ist)
            fresh = filter_closed_candles(
                filter_session_candles(
                    fresh,
                    session_start=self.config.market.session_start,
                    session_end=self.config.market.session_end,
                ),
                target="5m",
                now=now_ist,
                session_end=self.config.market.session_end,
            )
            if not fresh.empty:
                self.cache.save(symbol, "5m", fresh)
                self.last_source = self.config.broker.name.upper()
                self.last_broker_warning = None
                if cached.empty:
                    combined = fresh
                else:
                    combined = pd.concat([cached, fresh])
                    combined = combined[~combined.index.duplicated(keep="last")].sort_index()
                return combined
        except Exception as exc:
            logger.warning("Broker 5m fetch failed for %s (%s); checking fallback/cache", symbol, exc)
            if symbol == self.config.broker.index_symbol:
                self.last_broker_warning = str(exc)

        if symbol == self.config.broker.index_symbol and self.config.market.public_fallback:
            try:
                fb_df, fb_quote = fetch_yahoo_nifty_5m(
                    days=days,
                    timeout=self.config.broker.request_timeout_seconds,
                )
                if fb_quote is not None:
                    self.last_live_quote = fb_quote
                fb_closed = filter_closed_candles(
                    fb_df,
                    target="5m",
                    now=now_ist,
                    session_end=self.config.market.session_end,
                )
                if not fb_closed.empty:
                    self.cache.save(symbol, "5m", fb_closed)
                    self.last_source = "YAHOO_NSEI"
                    if cached.empty:
                        return fb_closed
                    combined = pd.concat([cached, fb_closed])
                    return combined[~combined.index.duplicated(keep="last")].sort_index()
            except Exception as fb_exc:
                logger.warning("Public ^NSEI fallback failed (%s); using cached data", fb_exc)

        return cached

    def get_market_frames(
        self,
        now: datetime | None = None,
    ) -> tuple[dict[str, pd.DataFrame], dict[str, pd.DataFrame]]:
        """Fetch & build closed multi-timeframe frames for NIFTY index and NIFTY futures."""
        now_ist = (now or datetime.now(IST)).astimezone(IST)
        idx_5m = self.sync_5m_candles(self.config.broker.index_symbol, now=now_ist)
        fut_5m = self.sync_5m_candles(self.config.broker.futures_symbol, now=now_ist)

        idx_frames = build_multi_timeframe(
            idx_5m,
            now=now_ist,
            session_start=self.config.market.session_start,
            session_end=self.config.market.session_end,
        )
        fut_frames = build_multi_timeframe(
            fut_5m,
            now=now_ist,
            session_start=self.config.market.session_start,
            session_end=self.config.market.session_end,
        )
        return idx_frames, fut_frames
