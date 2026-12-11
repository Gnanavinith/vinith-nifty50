"""Read-only public NIFTY 50 (^NSEI) market data fallback when broker data API is unavailable."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx
import pandas as pd

from nifty_engine.brokers.base import IST
from nifty_engine.data.resample import filter_session_candles

logger = logging.getLogger(__name__)

YAHOO_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/%5ENSEI"


@dataclass(frozen=True)
class LiveQuote:
    symbol: str
    ltp: float
    prev_close: float | None
    change: float | None
    change_pct: float | None
    source: str
    timestamp: datetime


def fetch_yahoo_nifty_5m(
    days: int = 20,
    timeout: float = 10.0,
    http_client: httpx.Client | None = None,
) -> tuple[pd.DataFrame, LiveQuote | None]:
    """Fetch real 5m NIFTY 50 (^NSEI) candles and live LTP from Yahoo Finance chart API.

    Returns (session_filtered_5m_df, LiveQuote | None).
    """
    range_str = f"{max(1, min(days, 59))}d"
    headers = {"User-Agent": "Mozilla/5.0"}
    params = {"interval": "5m", "range": range_str}

    if http_client is not None:
        resp = http_client.get(YAHOO_CHART_URL, params=params, headers=headers, timeout=timeout)
    else:
        with httpx.Client(timeout=timeout) as client:
            resp = client.get(YAHOO_CHART_URL, params=params, headers=headers)

    resp.raise_for_status()
    payload = resp.json()
    results = (payload.get("chart") or {}).get("result") or []
    if not results:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"]), None

    res0: dict[str, Any] = results[0]
    meta = res0.get("meta") or {}
    timestamps = res0.get("timestamp") or []
    quote_list = ((res0.get("indicators") or {}).get("quote") or [{}])
    q = quote_list[0] if quote_list else {}

    opens = q.get("open") or []
    highs = q.get("high") or []
    lows = q.get("low") or []
    closes = q.get("close") or []
    vols = q.get("volume") or []

    rows = []
    for i, ts_sec in enumerate(timestamps):
        if i >= len(closes):
            break
        o, h, l, c = opens[i], highs[i], lows[i], closes[i]
        if None in (o, h, l, c):
            continue
        dt_ist = pd.to_datetime(int(ts_sec), unit="s", utc=True).tz_convert(IST)
        v = vols[i] if i < len(vols) and vols[i] is not None else 0
        rows.append(
            {
                "timestamp": dt_ist,
                "open": float(o),
                "high": float(h),
                "low": float(l),
                "close": float(c),
                "volume": int(v),
            }
        )

    if not rows:
        df = pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    else:
        df = pd.DataFrame(rows).set_index("timestamp").sort_index()
        df = df[~df.index.duplicated(keep="last")]
        df = filter_session_candles(df, session_start="09:15", session_end="15:30")

    ltp_raw = meta.get("regularMarketPrice")
    prev_raw = meta.get("chartPreviousClose") or meta.get("previousClose")
    live_quote: LiveQuote | None = None
    if ltp_raw is not None:
        ltp = float(ltp_raw)
        prev_c = float(prev_raw) if prev_raw is not None else None
        chg = round(ltp - prev_c, 2) if prev_c else None
        chg_pct = round((chg / prev_c) * 100.0, 2) if (chg is not None and prev_c) else None
        mkt_time = meta.get("regularMarketTime")
        q_ts = (
            datetime.fromtimestamp(int(mkt_time), tz=IST)
            if mkt_time
            else datetime.now(IST)
        )
        live_quote = LiveQuote(
            symbol="NIFTY 50",
            ltp=round(ltp, 2),
            prev_close=round(prev_c, 2) if prev_c is not None else None,
            change=chg,
            change_pct=chg_pct,
            source="YAHOO_NSEI",
            timestamp=q_ts,
        )

    return df, live_quote
