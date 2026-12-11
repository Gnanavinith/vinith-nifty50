"""Integration and safety tests for Phase 1 enforcement, resampling, scorer, risk, tracker, DB, API, Telegram, broker, and backtester."""

from __future__ import annotations

import asyncio
import math
import struct
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from nifty_engine.api.health import create_app
from nifty_engine.backtest import BacktestRunner, format_report
from nifty_engine.brokers import BrokerClient, GrowwBrokerClient, TokenExpiredError, ZerodhaBrokerClient
from nifty_engine.config import AppConfig, BlackoutWindow, load_config
from nifty_engine.data.public_feed import fetch_yahoo_nifty_5m
from nifty_engine.data.resample import build_multi_timeframe, resample_candles
from nifty_engine.engine.risk import RiskManager
from nifty_engine.engine.scorer import ConfluenceScorer, compute_1h_bias
from nifty_engine.engine.signals import Signal, SignalStatus, SignalTracker
from nifty_engine.notify.telegram import TelegramNotifier, format_signal_message
from nifty_engine.storage.db import MongoSignalStore, SignalDatabase
from nifty_engine.strategies.base import CandidateSignal

IST = ZoneInfo("Asia/Kolkata")


def test_phase1_execution_safety_enforced(monkeypatch):
    # Config refuses execution_enabled=True
    with pytest.raises(ValueError, match="PHASE 1 SAFETY"):
        AppConfig(execution_enabled=True)

    monkeypatch.setenv("EXECUTION_ENABLED", "true")
    with pytest.raises(ValueError, match="PHASE 1 SAFETY"):
        load_config()

    # BrokerClient exposes NO order placement/modification/cancellation methods
    forbidden = {"place_order", "modify_order", "cancel_order", "create_order", "submit_order"}
    assert forbidden.isdisjoint(set(dir(BrokerClient)))
    assert forbidden.isdisjoint(set(dir(ZerodhaBrokerClient)))
    assert forbidden.isdisjoint(set(dir(GrowwBrokerClient)))


def test_nse_resample_and_closed_candle_filter():
    # Full NSE day 09:15..15:25 (75 bars of 5m)
    idx = pd.date_range("2026-01-05 09:15", "2026-01-05 15:25", freq="5min", tz=IST)
    df_5m = pd.DataFrame(
        {
            "open": np.arange(len(idx), dtype=float) + 24000.0,
            "high": np.arange(len(idx), dtype=float) + 24005.0,
            "low": np.arange(len(idx), dtype=float) + 23995.0,
            "close": np.arange(len(idx), dtype=float) + 24002.0,
            "volume": 100,
        },
        index=idx,
    )
    # 1H candles must align to 09:15, 10:15, 11:15, 12:15, 13:15, 14:15, 15:15
    df_1h = resample_candles(df_5m, "1h")
    assert [t.strftime("%H:%M") for t in df_1h.index] == [
        "09:15", "10:15", "11:15", "12:15", "13:15", "14:15", "15:15"
    ]

    # At 09:30:01, closed 5m bars are 09:15, 09:20, 09:25; closed 15m bar is 09:15; closed 1h is empty!
    now = datetime(2026, 1, 5, 9, 30, 1, tzinfo=IST)
    frames = build_multi_timeframe(df_5m, now=now)
    assert len(frames["5m"]) == 3
    assert len(frames["15m"]) == 1
    assert len(frames["1h"]) == 0
    assert len(frames["1d"]) == 0


def test_scorer_bias_and_position_sizing():
    # Build 60 1H bars with clear HH-HL uptrend above EMA50
    idx_1h = pd.date_range("2025-12-15 09:15", periods=60, freq="1h", tz=IST)
    base = np.linspace(23500.0, 24200.0, 60)
    # Add two clear swing peaks and troughs large enough to create HH-HL pivots
    wave = np.sin(np.linspace(0, 4 * np.pi, 60)) * 120.0
    closes = base + wave
    df_1h = pd.DataFrame(
        {"open": closes, "high": closes + 10.0, "low": closes - 10.0, "close": closes, "volume": 100},
        index=idx_1h,
    )
    bias = compute_1h_bias(df_1h, ema_period=50, pivot_length=3)
    assert bias == "BULLISH"

    cfg = AppConfig()
    scorer = ConfluenceScorer(cfg.scoring)
    cand = CandidateSignal(
        strategy="orb",
        direction="BUY",
        timeframe="5m",
        timestamp=idx_1h[-1],
        entry=24200.0,
        sl=24150.0,   # 50 pts risk
        tp1=24250.0,
        tp2=24300.0,  # R:R = 2.0 >= 1.5
        reason="Test ORB",
    )
    # Score: 40 base + 20 trend + 20 key_level (PDH=24200) = 80
    bd = scorer.score_candidate(cand, bias="BULLISH", key_levels={"PDH": 24200.0}, bar_seq=10)
    assert bd is not None
    assert bd.total == 80

    risk = RiskManager(cfg)
    # Capital=500000, score=80 -> 1% risk = 5000 INR; risk_pts=50, lot_size=75 -> 50*75=3750 -> floor(5000/3750)=1 lot
    lots_80, pct_80 = risk.calculate_lots(24200.0, 24150.0, score=80)
    assert pct_80 == 0.01
    assert lots_80 == 1

    # Score=65 -> 0.5% risk = 2500 INR; stop=20 pts -> 20*75=1500 -> floor(2500/1500)=1 lot
    lots_65, pct_65 = risk.calculate_lots(24200.0, 24180.0, score=65)
    assert pct_65 == 0.005
    assert lots_65 == 1


def test_risk_gates_blackout_holiday_and_daily_stops():
    cfg = AppConfig()
    cfg.market.holidays = ["2026-01-26"]
    cfg.market.blackout_windows = [BlackoutWindow(date="2026-01-05", start="11:00", end="12:00", reason="RBI")]
    risk = RiskManager(cfg)

    ok_hol, _ = risk.can_emit_signal(datetime(2026, 1, 26, 10, 0, tzinfo=IST))
    assert not ok_hol

    ok_blk, reason_blk = risk.can_emit_signal(datetime(2026, 1, 5, 11, 30, tzinfo=IST))
    assert not ok_blk and "RBI" in reason_blk

    d = date(2026, 1, 5)
    t_ok = datetime(2026, 1, 5, 13, 0, tzinfo=IST)
    assert risk.can_emit_signal(t_ok)[0]

    # Stop after 2 stop-outs
    risk.record_trade_outcome(d, is_stop_out=True, pnl_inr=-2000.0)
    risk.record_trade_outcome(d, is_stop_out=True, pnl_inr=-2000.0)
    assert not risk.can_emit_signal(t_ok)[0]


def test_signal_tracker_tp1_tp2_and_harmonic_expiry(tmp_path):
    t0 = pd.Timestamp("2026-01-05 10:00", tz=IST)
    sig = Signal(
        strategy="orb",
        direction="BUY",
        timeframe="5m",
        created_at=t0,
        entry=24100.0,
        sl=24050.0,
        tp1=24150.0,
        tp2=24200.0,
        rr_tp2=2.0,
        score=80,
        risk_pct=0.01,
        lots=1,
        lot_size=75,
        reason="Test",
    )
    tracker = SignalTracker([sig])

    # Bar 1 touches entry
    ev1 = tracker.evaluate_bar(t0 + pd.Timedelta(minutes=5), 24105, 24110, 24095, 24105)
    assert [e.event_type for e in ev1] == ["ENTRY_TOUCHED"]
    assert sig.status == SignalStatus.ACTIVE

    # Bar 2 hits TP1 -> moves SL to entry
    ev2 = tracker.evaluate_bar(t0 + pd.Timedelta(minutes=10), 24105, 24155, 24102, 24150)
    assert [e.event_type for e in ev2] == ["TP1_HIT"]
    assert sig.status == SignalStatus.TP1_HIT
    assert sig.effective_sl == 24100.0

    # Bar 3 hits TP2
    ev3 = tracker.evaluate_bar(t0 + pd.Timedelta(minutes=15), 24150, 24205, 24148, 24202)
    assert [e.event_type for e in ev3] == ["TP2_HIT"]
    assert sig.status == SignalStatus.TP2_HIT
    assert sig.realized_r == pytest.approx(1.5)  # 0.5*1.0 + 0.5*2.0

    # Harmonic invalidation beyond X
    harm_sig = Signal(
        strategy="harmonic_smc",
        direction="BUY",
        timeframe="15m",
        created_at=t0,
        entry=24000.0,
        sl=23950.0,
        tp1=24100.0,
        tp2=24200.0,
        rr_tp2=4.0,
        score=80,
        risk_pct=0.01,
        lots=1,
        lot_size=75,
        reason="Harmonic",
        metadata={"x_price": 23980.0},
    )
    t_harm = SignalTracker([harm_sig])
    ev_exp = t_harm.evaluate_bar(t0 + pd.Timedelta(minutes=15), 23990, 23995, 23970, 23975)
    assert [e.event_type for e in ev_exp] == ["EXPIRED"]
    assert harm_sig.status == SignalStatus.EXPIRED

    # SQLite DB persistence round-trip
    db = SignalDatabase(tmp_path / "signals.sqlite")
    db.insert_signal(sig)
    db.insert_signal(harm_sig)
    loaded = db.list_signals(limit=10)
    assert len(loaded) == 2


def test_telegram_formatting_and_failure_isolation():
    cfg = AppConfig()
    sig = Signal(
        strategy="orb",
        direction="BUY",
        timeframe="5m",
        created_at=pd.Timestamp("2026-01-05 09:35", tz=IST),
        entry=24100.0,
        sl=24050.0,
        tp1=24150.0,
        tp2=24200.0,
        rr_tp2=2.0,
        score=80,
        risk_pct=0.01,
        lots=1,
        lot_size=75,
        reason="ORB test",
    )
    msg = format_signal_message(sig)
    assert msg.startswith("orb | BUY | 24100.00 | 24050.00 | 24150.00 | 24200.00 | 2.00 | 80 | 1")

    # Simulate broken Telegram endpoint -> must return False and NOT raise
    def fail_handler(request):
        raise httpx.ConnectError("network down", request=request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(fail_handler))
    cfg.telegram.enabled = True
    cfg.telegram.bot_token = "tok"
    cfg.telegram.chat_id = "123"
    notifier = TelegramNotifier(cfg.telegram, http_client=client)
    res = asyncio.run(notifier.send_signal(sig))
    assert res is False


def test_fastapi_health_get_head_and_status(tmp_path, monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    cfg = AppConfig()
    cfg.market.candle_cache_path = str(tmp_path / "candles.sqlite")
    cfg.market.public_fallback = False
    cfg.storage.sqlite_path = str(tmp_path / "api.sqlite")
    db = SignalDatabase(cfg.storage.sqlite_path)
    app = create_app(db=db, config=cfg)
    client = TestClient(app)

    r_get = client.get("/health")
    assert r_get.status_code == 200
    assert r_get.json()["execution_enabled"] is False

    r_head = client.head("/health")
    assert r_head.status_code == 200

    r_root_head = client.head("/")
    assert r_root_head.status_code == 200

    r_status = client.get("/status")
    assert r_status.status_code == 200
    assert r_status.json()["phase"] == 1

    # React UI HTML & built bundle assets
    r_ui = client.get("/")
    assert r_ui.status_code == 200
    assert "NIFTY 50 Signal Engine" in r_ui.text
    assert '<div id="root"></div>' in r_ui.text

    import re
    m = re.search(r'src="(/assets/[^"]+\.js)"', r_ui.text)
    assert m is not None
    r_js = client.get(m.group(1))
    assert r_js.status_code == 200

    # Dashboard overview, demo candles, and demo backtest API
    r_ov = client.get("/api/overview")
    assert r_ov.status_code == 200
    assert len(r_ov.json()["strategies"]) == 6
    assert r_ov.json()["execution_enabled"] is False

    r_cd = client.get("/api/candles?timeframe=15m&demo=true")
    assert r_cd.status_code == 200
    assert r_cd.json()["is_demo"] is True
    assert len(r_cd.json()["candles"]) > 0

    r_ncd = client.get("/api/nifty/candles?tf=15m&demo=true")
    assert r_ncd.status_code == 200
    assert r_ncd.json()["is_demo"] is True
    assert len(r_ncd.json()["candles"]) > 0
    assert isinstance(r_ncd.json()["candles"][0]["time"], int)

    r_bt = client.post("/api/backtest", json={"use_demo": True, "days": 6})
    assert r_bt.status_code == 200
    assert r_bt.json()["is_demo"] is True
    assert "win_rate_pct" in r_bt.json()

    # Telegram test endpoint when token missing
    cfg_no_tg = AppConfig()
    cfg_no_tg.telegram.bot_token = ""
    cfg_no_tg.telegram.chat_id = ""
    app_no_tg = create_app(db=db, config=cfg_no_tg)
    r_tg = TestClient(app_no_tg).post("/api/telegram/test")
    assert r_tg.status_code == 200
    assert r_tg.json()["ok"] is False


def test_zerodha_adapter_token_expiry_retry_and_binary_tick():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if request.url.path == "/instruments":
            csv_body = (
                "instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange\n"
                "256265,1001,NIFTY 50,NIFTY 50,0,,0,0.05,1,EQ,INDICES,NSE\n"
                "999001,3902,NIFTY26DECFUT,NIFTY,0,2099-12-31,0,0.05,75,FUT,NFO-FUT,NFO\n"
            )
            return httpx.Response(200, text=csv_body)
        if request.url.path == "/quote/ltp":
            if calls["n"] == 2:
                return httpx.Response(429, text="rate limited")
            return httpx.Response(200, json={"data": {"NSE:NIFTY 50": {"last_price": 24321.5}}})
        return httpx.Response(403, text="TokenException")

    cfg = AppConfig()
    cfg.broker_api_key = "key"
    cfg.broker_access_token = "tok"
    cfg.broker.backoff_base_seconds = 0.01
    client = httpx.Client(transport=httpx.MockTransport(handler))
    z = ZerodhaBrokerClient(cfg, http_client=client)

    assert z.get_lot_size("NIFTY_FUT_CURRENT") == 75
    assert z.get_ltp("NIFTY 50") == pytest.approx(24321.5)

    with pytest.raises(TokenExpiredError):
        z.get_historical_candles(
            "NIFTY 50",
            "5m",
            datetime(2026, 1, 5, 9, 15, tzinfo=IST),
            datetime(2026, 1, 5, 10, 0, tzinfo=IST),
        )

    # Binary KiteTicker packet parse (1 packet, 28 bytes: token=256265, ltp=2432150 -> 24321.50, vol=5500)
    pkt = struct.pack(">II", 256265, 2432150) + b"\x00" * 8 + struct.pack(">I", 5500) + b"\x00" * 8
    frame = struct.pack(">HH", 1, len(pkt)) + pkt
    ticks = ZerodhaBrokerClient.parse_kite_binary_packet(frame, {256265: "NIFTY 50"})
    assert len(ticks) == 1
    assert ticks[0].symbol == "NIFTY 50"
    assert ticks[0].ltp == pytest.approx(24321.50)
    assert ticks[0].volume == 5500


def test_groww_adapter_quote_historical_instruments_and_errors():
    calls = {"quote": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if "instrument.csv" in str(request.url):
            csv_body = (
                "exchange,exchange_token,trading_symbol,groww_symbol,name,instrument_type,segment,underlying_symbol,expiry_date,lot_size\n"
                "NSE,26000,NIFTY,NSE-NIFTY,NIFTY 50,IDX,CASH,NIFTY,,1\n"
                "NSE,55100,NIFTY26DECFUT,NSE-NIFTY-31Dec26-FUT,NIFTY,FUT,FNO,NIFTY,2099-12-31,75\n"
            )
            return httpx.Response(200, text=csv_body)

        assert request.headers.get("Authorization") == "Bearer groww_tok"
        assert request.headers.get("X-API-VERSION") == "1.0"
        assert request.headers.get("Accept") == "application/json"

        if request.url.path == "/v1/live-data/quote":
            calls["quote"] += 1
            if calls["quote"] == 1:
                return httpx.Response(429, json={"status": "FAILURE", "error": "rate limit"})
            assert request.url.params["exchange"] == "NSE"
            assert request.url.params["segment"] == "CASH"
            assert request.url.params["trading_symbol"] == "NIFTY"
            return httpx.Response(
                200,
                json={"status": "SUCCESS", "payload": {"last_price": 24510.25, "volume": 0}},
            )

        if request.url.path == "/v1/historical/candle/range":
            if request.url.params["segment"] == "FNO":
                return httpx.Response(401, json={"status": "FAILURE", "error": "token expired"})
            assert request.url.params["trading_symbol"] == "NIFTY"
            assert request.url.params["interval_in_minutes"] == "5"
            return httpx.Response(
                200,
                json={
                    "status": "SUCCESS",
                    "payload": {
                        "candles": [
                            [1767584700, 24500.0, 24515.0, 24495.0, 24510.0, 0],
                            [1767585000, 24510.0, 24525.0, 24505.0, 24520.0, 0],
                        ]
                    },
                },
            )
        return httpx.Response(404, text="not found")

    cfg = AppConfig()
    cfg.broker.name = "groww"
    cfg.broker_access_token = "groww_tok"
    cfg.broker.backoff_base_seconds = 0.01
    client = httpx.Client(transport=httpx.MockTransport(handler))
    g = GrowwBrokerClient(cfg, http_client=client)

    assert g.get_lot_size("NIFTY_FUT_CURRENT") == 75
    assert g.get_ltp("NIFTY 50") == pytest.approx(24510.25)

    df = g.get_historical_candles(
        "NIFTY 50",
        "5m",
        datetime(2026, 1, 5, 9, 15, tzinfo=IST),
        datetime(2026, 1, 5, 10, 0, tzinfo=IST),
    )
    assert len(df) == 2
    assert float(df["close"].iloc[-1]) == pytest.approx(24520.0)

    with pytest.raises(TokenExpiredError):
        g.get_historical_candles(
            "NIFTY_FUT_CURRENT",
            "5m",
            datetime(2026, 1, 5, 9, 15, tzinfo=IST),
            datetime(2026, 1, 5, 10, 0, tzinfo=IST),
        )


def test_groww_api_key_secret_token_exchange():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/token/api/access":
            assert request.headers.get("Authorization") == "Bearer test_api_key"
            body = request.read().decode("utf-8")
            assert '"key_type":"approval"' in body or '"key_type": "approval"' in body
            return httpx.Response(200, json={"token": "exchanged_bearer_tok", "active": True})
        if request.url.path == "/v1/live-data/quote":
            assert request.headers.get("Authorization") == "Bearer exchanged_bearer_tok"
            return httpx.Response(200, json={"status": "SUCCESS", "payload": {"last_price": 24600.0}})
        return httpx.Response(404)

    cfg = AppConfig()
    cfg.broker.name = "groww"
    cfg.broker_api_key = "test_api_key"
    cfg.broker_api_secret = "test_secret"
    cfg.broker_access_token = ""
    g = GrowwBrokerClient(cfg, http_client=httpx.Client(transport=httpx.MockTransport(handler)))

    assert g.authenticate() == "exchanged_bearer_tok"
    assert g.get_ltp("NIFTY 50") == pytest.approx(24600.0)


def test_yahoo_public_feed_parser():
    sample_json = {
        "chart": {
            "result": [
                {
                    "meta": {
                        "symbol": "^NSEI",
                        "regularMarketPrice": 25880.85,
                        "chartPreviousClose": 25750.0,
                        "regularMarketTime": 1767585000,
                    },
                    "timestamp": [1767584700, 1767585000],
                    "indicators": {
                        "quote": [
                            {
                                "open": [25850.0, 25865.0],
                                "high": [25870.0, 25885.0],
                                "low": [25845.0, 25860.0],
                                "close": [25865.0, 25880.85],
                                "volume": [0, 0],
                            }
                        ]
                    },
                }
            ]
        }
    }
    client = httpx.Client(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json=sample_json))
    )
    df, quote = fetch_yahoo_nifty_5m(days=5, http_client=client)
    assert len(df) == 2
    assert quote is not None
    assert quote.ltp == pytest.approx(25880.85)
    assert quote.change == pytest.approx(130.85)
    assert quote.source == "YAHOO_NSEI"


def test_backtest_runner_end_to_end():
    # Generate 4 days of synthetic 5m bars
    days = ["2026-01-05", "2026-01-06", "2026-01-07", "2026-01-08"]
    all_idx = []
    for d in days:
        all_idx.extend(pd.date_range(f"{d} 09:15", f"{d} 15:25", freq="5min", tz=IST))
    idx = pd.DatetimeIndex(all_idx)
    n = len(idx)
    closes = 24000.0 + np.cumsum(np.sin(np.linspace(0, 12 * np.pi, n)) * 5.0 + 1.2)
    df_5m = pd.DataFrame(
        {
            "open": closes - 2.0,
            "high": closes + 6.0,
            "low": closes - 6.0,
            "close": closes,
            "volume": 10000,
        },
        index=idx,
    )
    cfg = AppConfig()
    runner = BacktestRunner(cfg)
    report = runner.run(df_5m, futures_5m=df_5m, warmup_bars=75)
    txt = format_report(report)
    assert "NIFTY 50 BACKTEST REPORT" in txt
    assert report.initial_capital == cfg.backtest.initial_capital


def test_mongo_nifty50_collections_and_uri_sanitization(tmp_path, monkeypatch):
    monkeypatch.setenv("MONGODB_URI", "MONGO_URI=mongodb+srv://user:pass@cluster.example/db")
    monkeypatch.setenv("MONGODB_DB_NAME", "complete_trade_auto")
    monkeypatch.setenv("MONGODB_NIFTY_SIGNALS_COLLECTION", "nifty50_signals")
    monkeypatch.setenv("MONGODB_NIFTY_TRADES_COLLECTION", "nifty50_trades")
    monkeypatch.setenv("MONGODB_NIFTY_EQUITY_COLLECTION", "nifty50_equity_logs")
    monkeypatch.setenv("MONGODB_NIFTY_SUBSCRIBERS_COLLECTION", "nifty50_telegram_subscribers")

    cfg = load_config()
    assert cfg.storage.mongodb_uri == "mongodb+srv://user:pass@cluster.example/db"
    assert cfg.storage.nifty_signals_collection == "nifty50_signals"
    assert cfg.storage.nifty_trades_collection == "nifty50_trades"
    assert cfg.storage.nifty_equity_collection == "nifty50_equity_logs"
    assert cfg.storage.nifty_subscribers_collection == "nifty50_telegram_subscribers"

    # Mock client recording writes only to nifty50_* collections
    class _FakeCol:
        def __init__(self, name: str):
            self.name = name
            self.docs: list[dict] = []
            self.indexes: list = []

        def create_index(self, *args, **kwargs):
            self.indexes.append((args, kwargs))

        def update_one(self, filt, update, upsert=False):
            doc = dict(update.get("$set", {}))
            self.docs.append(doc)

        def insert_one(self, doc):
            self.docs.append(dict(doc))

        def find(self, query):
            class _Cursor:
                def __init__(self, docs):
                    self._docs = list(docs)

                def sort(self, *args):
                    return self

                def limit(self, n):
                    return self._docs[:n]

            return _Cursor(self.docs)

    class _FakeDB:
        def __init__(self):
            self.cols: dict[str, _FakeCol] = {}

        def list_collection_names(self):
            return list(self.cols.keys())

        def create_collection(self, name):
            self.cols.setdefault(name, _FakeCol(name))

        def __getitem__(self, name):
            return self.cols.setdefault(name, _FakeCol(name))

    class _FakeClient:
        def __init__(self):
            self.dbs: dict[str, _FakeDB] = {}

        def __getitem__(self, name):
            return self.dbs.setdefault(name, _FakeDB())

    fake_client = _FakeClient()
    store = MongoSignalStore(
        uri=cfg.storage.mongodb_uri,
        db_name=cfg.storage.mongodb_db_name,
        signals_collection=cfg.storage.nifty_signals_collection,
        trades_collection=cfg.storage.nifty_trades_collection,
        equity_collection=cfg.storage.nifty_equity_collection,
        subscribers_collection=cfg.storage.nifty_subscribers_collection,
        client=fake_client,
    )
    assert store.ensure_collections() is True
    store.upsert_subscriber("1087412874")

    db = SignalDatabase(tmp_path / "mongo_mirror.sqlite", mongo_store=store)
    sig = Signal(
        signal_id="sig-mongo-1",
        strategy="orb",
        direction="BUY",
        timeframe="5m",
        created_at=pd.Timestamp("2026-01-05 09:35:00", tz=IST),
        entry=24100.0,
        sl=24050.0,
        effective_sl=24050.0,
        tp1=24150.0,
        tp2=24200.0,
        rr_tp2=2.0,
        score=80,
        risk_pct=0.01,
        lots=1,
        lot_size=65,
        reason="ORB test breakout",
    )
    db.insert_signal(sig)

    sig.status = SignalStatus.TP2_HIT
    sig.closed_at = pd.Timestamp("2026-01-05 10:15:00", tz=IST)
    sig.close_price = 24200.0
    sig.realized_r = 2.0
    sig.pnl_inr = 6500.0
    db.update_signal(sig)

    cols = fake_client["complete_trade_auto"].cols
    assert set(cols.keys()) == {
        "nifty50_signals",
        "nifty50_trades",
        "nifty50_equity_logs",
        "nifty50_telegram_subscribers",
    }
    assert cols["nifty50_signals"].docs[-1]["signal_id"] == "sig-mongo-1"
    assert cols["nifty50_trades"].docs[-1]["pnl_inr"] == 6500.0
    assert cols["nifty50_equity_logs"].docs[-1]["realized_r"] == 2.0
    assert cols["nifty50_telegram_subscribers"].docs[-1]["chat_id"] == "1087412874"


def test_render_port_and_frontend_cors_headers(tmp_path, monkeypatch):
    monkeypatch.setenv("PORT", "10000")
    cfg = load_config()
    assert cfg.api.port == 10000

    cfg.storage.sqlite_path = str(tmp_path / "cors.sqlite")
    cfg.storage.mongodb_uri = ""
    db = SignalDatabase(cfg.storage.sqlite_path)
    app = create_app(db=db, config=cfg)
    client = TestClient(app)

    for origin in (
        "https://vinith-nifty50.netlify.app",
        "https://deploy-preview-1--vinith-nifty50.netlify.app",
    ):
        resp = client.get("/health", headers={"Origin": origin})
        assert resp.status_code == 200
        assert resp.headers.get("access-control-allow-origin") == origin


def test_telegram_open_subscriptions_and_broadcast(tmp_path):
    cfg = AppConfig()
    cfg.telegram.enabled = True
    cfg.telegram.bot_token = "bot_tok"
    cfg.telegram.chat_id = "1001"
    cfg.telegram.rate_limit_seconds = 0.5
    cfg.storage.sqlite_path = str(tmp_path / "subs.sqlite")

    db = SignalDatabase(cfg.storage.sqlite_path)
    db.upsert_subscriber("1001", label="primary", active=True)

    sent_payloads: list[dict] = []
    blocked_ids = {"3003"}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/getUpdates"):
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "result": [
                        {
                            "update_id": 10,
                            "message": {
                                "chat": {"id": 2002, "username": "alice", "first_name": "Alice"},
                                "text": "/start",
                            },
                        },
                        {
                            "update_id": 11,
                            "message": {
                                "chat": {"id": 3003, "username": "bob", "first_name": "Bob"},
                                "text": "/subscribe",
                            },
                        },
                    ],
                },
            )
        body = request.read().decode("utf-8")
        import json

        data = json.loads(body)
        sent_payloads.append(data)
        if str(data["chat_id"]) in blocked_ids:
            return httpx.Response(
                403,
                json={"ok": False, "description": "Forbidden: bot was blocked by the user"},
            )
        return httpx.Response(200, json={"ok": True})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    notifier = TelegramNotifier(cfg.telegram, http_client=client, db=db)

    recipients = asyncio.run(notifier.sync_subscribers())
    assert set(recipients) == {"1001", "2002", "3003"}

    # Broadcast message: 1001 & 2002 succeed, 3003 returns 403 -> auto-deactivated
    sent_payloads.clear()
    ok = asyncio.run(notifier.send_text("NIFTY Signal Alert"))
    assert ok is True
    assert {str(p["chat_id"]) for p in sent_payloads} == {"1001", "2002", "3003"}
    assert set(db.get_active_subscribers()) == {"1001", "2002"}

    # Multi-ID configured chat_id (DM + group) splits cleanly into separate recipients
    cfg.telegram.chat_id = "1001,-1005950935057"
    recipients_with_group = notifier.get_recipients()
    assert recipients_with_group == ["1001", "2002", "-1005950935057"]

    # User 2002 sends /stop -> unsubscribed cleanly
    asyncio.run(
        notifier.handle_update(
            {"message": {"chat": {"id": 2002, "username": "alice"}, "text": "/stop"}}
        )
    )
    assert db.get_active_subscribers() == ["1001"]
