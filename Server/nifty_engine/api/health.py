"""FastAPI health, status, dashboard API, and Client React static server."""

from __future__ import annotations

import asyncio
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
import numpy as np
import pandas as pd
from fastapi import FastAPI, Query, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from nifty_engine import __version__
from nifty_engine.backtest.runner import BacktestRunner
from nifty_engine.brokers import create_broker
from nifty_engine.brokers.base import IST
from nifty_engine.config import AppConfig, TelegramConfig, load_config
from nifty_engine.data.candles import CandleCache, MarketDataManager
from nifty_engine.data.public_feed import LiveQuote, fetch_yahoo_nifty_5m
from nifty_engine.data.resample import resample_candles
from nifty_engine.engine.scorer import compute_1h_bias
from nifty_engine.indicators import ema, rsi, supertrend, vwap
from nifty_engine.notify.telegram import TelegramNotifier
from nifty_engine.storage.db import SignalDatabase, create_signal_database

if TYPE_CHECKING:
    from nifty_engine.engine.scheduler import SignalEngine

CLIENT_DIST = Path(__file__).resolve().parents[3] / "Client" / "dist"


class BacktestRequest(BaseModel):
    use_demo: bool = False
    days: int = 10


def _generate_demo_5m_candles(days: int = 10) -> pd.DataFrame:
    """Deterministic synthetic NIFTY 50 5m candles for offline UI/backtest preview."""
    rng = np.random.default_rng(42)
    b_days = pd.bdate_range(end=pd.Timestamp.now(tz=IST).normalize(), periods=max(3, days))
    idx_parts: list[pd.DatetimeIndex] = []
    for d in b_days:
        day_str = d.strftime("%Y-%m-%d")
        idx_parts.append(pd.date_range(f"{day_str} 09:15", f"{day_str} 15:25", freq="5min", tz=IST))
    idx = idx_parts[0]
    for part in idx_parts[1:]:
        idx = idx.append(part)

    n = len(idx)
    trend = np.linspace(0.0, 420.0, n)
    wave = np.sin(np.linspace(0, days * 2.5 * np.pi, n)) * 55.0
    noise = np.cumsum(rng.normal(0.0, 4.5, size=n))
    closes = 24150.0 + trend + wave + noise
    opens = np.concatenate([[closes[0] - 3.0], closes[:-1]])
    spread = np.abs(rng.normal(8.0, 3.5, size=n))
    highs = np.maximum(opens, closes) + spread
    lows = np.minimum(opens, closes) - spread
    vols = rng.integers(12000, 65000, size=n)

    return pd.DataFrame(
        {"open": opens, "high": highs, "low": lows, "close": closes, "volume": vols},
        index=idx,
    )


def _serialize_signal(s: Any) -> dict[str, Any]:
    return {
        "signal_id": s.signal_id,
        "strategy": s.strategy,
        "direction": s.direction,
        "timeframe": s.timeframe,
        "entry": s.entry,
        "sl": s.sl,
        "effective_sl": s.effective_sl,
        "tp1": s.tp1,
        "tp2": s.tp2,
        "rr_tp2": s.rr_tp2,
        "score": s.score,
        "risk_pct": s.risk_pct,
        "lots": s.lots,
        "lot_size": s.lot_size,
        "status": s.status.value,
        "realized_r": s.realized_r,
        "pnl_inr": s.pnl_inr,
        "reason": s.reason,
        "metadata": s.metadata,
        "created_at": s.created_at.isoformat(),
        "closed_at": s.closed_at.isoformat() if s.closed_at else None,
    }


def _serialize_quote(q: LiveQuote | None) -> dict[str, Any] | None:
    if q is None:
        return None
    return {
        "symbol": q.symbol,
        "ltp": q.ltp,
        "prev_close": q.prev_close,
        "change": q.change,
        "change_pct": q.change_pct,
        "source": q.source,
        "timestamp": q.timestamp.isoformat(),
    }


def create_app(
    engine: SignalEngine | None = None,
    db: SignalDatabase | None = None,
    config: AppConfig | None = None,
) -> FastAPI:
    """Create FastAPI application exposing UI, /health, /status, and live dashboard APIs."""
    app = FastAPI(title="NIFTY 50 Signal Engine", version=__version__)
    cfg = config or (engine.config if engine is not None else load_config())

    cors_origins_raw = os.getenv(
        "CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174",
    )
    cors_origins = [o.strip() for o in cors_origins_raw.split(",") if o.strip()]
    cors_origin_regex = os.getenv(
        "CORS_ORIGIN_REGEX", r"^https://.*\.(netlify\.app|vercel\.app)$"
    ).strip() or None
    allow_all = cors_origins == ["*"]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_origin_regex=None if allow_all else cors_origin_regex,
        allow_credentials=not allow_all,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    if (CLIENT_DIST / "assets").exists():
        app.mount("/assets", StaticFiles(directory=str(CLIENT_DIST / "assets")), name="assets")

    live_state: dict[str, Any] = {
        "last_sync_mono": 0.0,
        "quote": None,
        "source": "CACHE",
        "broker_warning": None,
    }

    def _get_cache() -> CandleCache:
        if engine is not None:
            return engine.data_manager.cache
        return CandleCache(cfg.market.candle_cache_path)

    def _sync_live_sync_blocking() -> tuple[pd.DataFrame, pd.DataFrame]:
        now_mono = time.monotonic()
        cache = _get_cache()
        idx_5m = cache.load(cfg.broker.index_symbol, "5m")
        fut_5m = cache.load(cfg.broker.futures_symbol, "5m")

        # Refresh at most once every 8 seconds unless cache is completely empty
        if not idx_5m.empty and (now_mono - live_state["last_sync_mono"]) < 8.0:
            return idx_5m, fut_5m

        dm = (
            engine.data_manager
            if engine is not None
            else MarketDataManager(create_broker(cfg), cfg, cache=cache)
        )
        now_ist = datetime.now(IST)

        # If cache is empty or stale > 4 minutes, sync historical 5m bars
        need_hist = idx_5m.empty or (
            (now_ist - idx_5m.index[-1].to_pydatetime()).total_seconds() > 240
        )
        if need_hist:
            idx_5m = dm.sync_5m_candles(cfg.broker.index_symbol, now=now_ist)
            live_state["source"] = dm.last_source
            live_state["broker_warning"] = dm.last_broker_warning
            if dm.last_live_quote is not None:
                live_state["quote"] = dm.last_live_quote

        # Fetch fresh live quote from broker or fallback
        got_broker_ltp = False
        try:
            ltp = dm.broker.get_ltp(cfg.broker.index_symbol)
            prev_days = (
                resample_candles(idx_5m, "1d", cfg.market.session_start, cfg.market.session_end)
                if not idx_5m.empty
                else pd.DataFrame()
            )
            prev_c = None
            if not prev_days.empty:
                earlier = prev_days[prev_days.index.date < now_ist.date()]
                if not earlier.empty:
                    prev_c = float(earlier["close"].iloc[-1])
            chg = round(ltp - prev_c, 2) if prev_c else None
            chg_pct = round((chg / prev_c) * 100.0, 2) if (chg is not None and prev_c) else None
            live_state["quote"] = LiveQuote(
                symbol=cfg.broker.index_symbol,
                ltp=round(float(ltp), 2),
                prev_close=round(prev_c, 2) if prev_c else None,
                change=chg,
                change_pct=chg_pct,
                source=cfg.broker.name.upper(),
                timestamp=now_ist,
            )
            live_state["source"] = cfg.broker.name.upper()
            live_state["broker_warning"] = None
            got_broker_ltp = True
        except Exception as exc:
            live_state["broker_warning"] = str(exc)

        if not got_broker_ltp and cfg.market.public_fallback:
            try:
                fb_df, fb_quote = fetch_yahoo_nifty_5m(
                    days=5 if not idx_5m.empty else cfg.market.warmup_days,
                    timeout=cfg.broker.request_timeout_seconds,
                )
                if fb_quote is not None:
                    live_state["quote"] = fb_quote
                if not fb_df.empty:
                    # Merge into cache for live UI rendering (closed bars persisted by sync_5m_candles)
                    if idx_5m.empty:
                        idx_5m = fb_df
                    else:
                        idx_5m = pd.concat([idx_5m, fb_df])
                        idx_5m = idx_5m[~idx_5m.index.duplicated(keep="last")].sort_index()
                    live_state["source"] = "YAHOO_NSEI"
            except Exception:
                pass

        live_state["last_sync_mono"] = now_mono
        return idx_5m, fut_5m

    @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
    async def root_ui() -> Response:
        client_index = CLIENT_DIST / "index.html"
        if client_index.exists():
            return FileResponse(client_index)
        from fastapi.responses import JSONResponse

        return JSONResponse(
            {
                "service": "NIFTY 50 Signal Engine API",
                "version": __version__,
                "phase": 1,
                "execution_enabled": False,
                "health": "/health",
                "status": "/status",
            }
        )

    @app.api_route("/health", methods=["GET", "HEAD"])
    async def health(response: Response) -> dict[str, Any]:
        response.headers["X-Engine-Phase"] = "1"
        return {
            "status": "ok",
            "phase": 1,
            "execution_enabled": False,
            "timestamp": datetime.now(IST).isoformat(),
        }

    @app.get("/status")
    async def status() -> dict[str, Any]:
        active_db = db or (engine.db if engine is not None else None)
        recent = active_db.list_signals(limit=10) if active_db is not None else []
        engine_info = (
            dict(engine.status_info)
            if engine is not None
            else {"mode": cfg.mode, "execution_enabled": False}
        )
        return {
            "status": "ok",
            "version": __version__,
            "phase": 1,
            "execution_enabled": False,
            "engine": engine_info,
            "recent_signals": [_serialize_signal(s) for s in recent],
        }

    @app.get("/api/overview")
    async def api_overview(
        strategy: str | None = None,
        signal_status: str | None = Query(default=None, alias="status"),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> dict[str, Any]:
        active_db = db or (engine.db if engine is not None else create_signal_database(cfg))
        all_signals = active_db.list_signals(limit=limit)
        if strategy:
            all_signals = [s for s in all_signals if s.strategy == strategy]
        if signal_status:
            all_signals = [s for s in all_signals if s.status.value == signal_status]

        today = datetime.now(IST).date()
        if engine is not None:
            r_state = engine.risk.get_state(today)
            lot_size = engine.risk.current_lot_size
            engine_info = dict(engine.status_info)
            if engine.data_manager.last_live_quote is not None:
                live_state["quote"] = engine.data_manager.last_live_quote
            if engine.data_manager.last_source != "CACHE":
                live_state["source"] = engine.data_manager.last_source
            if engine.data_manager.last_broker_warning:
                live_state["broker_warning"] = engine.data_manager.last_broker_warning
            daily_info = {
                "signals_emitted": r_state.signals_emitted,
                "max_signals_per_day": cfg.risk.max_signals_per_day,
                "stop_outs": r_state.stop_outs,
                "max_stop_outs_per_day": cfg.risk.max_stop_outs_per_day,
                "realized_pnl_inr": round(r_state.realized_pnl_inr, 2),
                "max_daily_loss_inr": round(cfg.risk.capital * cfg.risk.max_daily_loss_pct, 2),
            }
        else:
            saved_lot = active_db.get_meta("last_lot_size")
            lot_size = int(saved_lot) if saved_lot else cfg.risk.default_lot_size
            today_sigs = active_db.list_signals(limit=100, trading_date=today)
            stop_outs = sum(
                1 for s in today_sigs if s.status.value == "SL_HIT" and (s.realized_r or 0.0) < 0
            )
            pnl_today = sum(float(s.pnl_inr or 0.0) for s in today_sigs if s.closed_at is not None)
            engine_info = {
                "mode": cfg.mode,
                "execution_enabled": False,
                "last_candle_ts": None,
                "last_bias": "NEUTRAL",
                "signals_today": len(today_sigs),
                "open_signals": len(active_db.get_open_signals()),
                "last_error": None,
            }
            daily_info = {
                "signals_emitted": len(today_sigs),
                "max_signals_per_day": cfg.risk.max_signals_per_day,
                "stop_outs": stop_outs,
                "max_stop_outs_per_day": cfg.risk.max_stop_outs_per_day,
                "realized_pnl_inr": round(pnl_today, 2),
                "max_daily_loss_inr": round(cfg.risk.capital * cfg.risk.max_daily_loss_pct, 2),
            }

        strategies_meta = [
            {
                "id": "harmonic_smc",
                "name": "Harmonic + SMC Reversal",
                "timeframe": cfg.strategies.harmonic.timeframe,
                "enabled": cfg.strategies.harmonic.enabled,
                "summary": f"Pivot={cfg.strategies.harmonic.pivot_length}, Tol=±{cfg.strategies.harmonic.ratio_tolerance}, CounterTrend={cfg.strategies.harmonic.allow_counter_trend}",
            },
            {
                "id": "orb",
                "name": "Opening Range Breakout",
                "timeframe": cfg.strategies.orb.timeframe,
                "enabled": cfg.strategies.orb.enabled,
                "summary": f"{cfg.strategies.orb.range_start}-{cfg.strategies.orb.range_end}, SL={cfg.strategies.orb.sl_mode}, R:R=1:{cfg.strategies.orb.rr_target}",
            },
            {
                "id": "vwap_ema",
                "name": "VWAP + EMA Pullback",
                "timeframe": cfg.strategies.vwap_ema.timeframe,
                "enabled": cfg.strategies.vwap_ema.enabled,
                "summary": f"EMA{cfg.strategies.vwap_ema.ema_fast}/{cfg.strategies.vwap_ema.ema_slow}, Chop<{cfg.strategies.vwap_ema.chop_max_crosses}/{cfg.strategies.vwap_ema.chop_lookback}",
            },
            {
                "id": "supertrend_rsi",
                "name": "Supertrend(10,3) + RSI",
                "timeframe": cfg.strategies.supertrend_rsi.timeframe,
                "enabled": cfg.strategies.supertrend_rsi.enabled,
                "summary": f"ST({cfg.strategies.supertrend_rsi.atr_period},{cfg.strategies.supertrend_rsi.multiplier}) + 1H aligned",
            },
            {
                "id": "pdh_pdl",
                "name": "PDH/PDL Breakout + Retest",
                "timeframe": cfg.strategies.pdh_pdl.timeframe,
                "enabled": cfg.strategies.pdh_pdl.enabled,
                "summary": f"Retest <= {cfg.strategies.pdh_pdl.max_retest_bars} bars, R:R=1:{cfg.strategies.pdh_pdl.rr_target}",
            },
            {
                "id": "btst",
                "name": "BTST / STBT Continuation",
                "timeframe": "5m",
                "enabled": cfg.strategies.btst.enabled,
                "summary": f"Eval {cfg.strategies.btst.eval_start}-{cfg.strategies.btst.eval_end} IST, Daily EMA{cfg.strategies.btst.daily_ema_period}",
            },
        ]

        return {
            "version": __version__,
            "phase": 1,
            "execution_enabled": False,
            "broker": cfg.broker.name,
            "index_symbol": cfg.broker.index_symbol,
            "futures_symbol": cfg.broker.futures_symbol,
            "capital": cfg.risk.capital,
            "lot_size": lot_size,
            "has_broker_token": bool(
                cfg.broker_access_token or (cfg.broker_api_key and cfg.broker_api_secret)
            ),
            "has_telegram": bool(
                cfg.telegram.enabled
                and cfg.telegram.bot_token
                and (cfg.telegram.chat_id or active_db.get_active_subscribers())
            ),
            "telegram_subscribers": len(active_db.get_active_subscribers()),
            "storage": {
                "sqlite_path": cfg.storage.sqlite_path,
                "mongodb_enabled": bool(cfg.storage.mongodb_uri),
                "mongodb_connected": bool(
                    active_db.mongo_store is not None and active_db.mongo_store.connected
                ),
                "mongodb_db": cfg.storage.mongodb_db_name,
                "collections": {
                    "signals": cfg.storage.nifty_signals_collection,
                    "trades": cfg.storage.nifty_trades_collection,
                    "equity_logs": cfg.storage.nifty_equity_collection,
                    "subscribers": cfg.storage.nifty_subscribers_collection,
                },
            },
            "data_source": live_state["source"],
            "broker_warning": live_state["broker_warning"],
            "live_quote": _serialize_quote(live_state["quote"]),
            "engine": engine_info,
            "daily_risk": daily_info,
            "strategies": strategies_meta,
            "signals": [_serialize_signal(s) for s in all_signals],
        }

    async def _build_candles_payload(
        timeframe: str,
        limit: int,
        demo: bool,
        unix_time: bool = False,
    ) -> dict[str, Any]:
        is_demo = False
        if demo:
            idx_5m = _generate_demo_5m_candles(days=6)
            fut_5m = idx_5m.copy()
            is_demo = True
            source = "DEMO"
            quote_out = None
            broker_warning = None
        else:
            idx_5m, fut_5m = await asyncio.to_thread(_sync_live_sync_blocking)
            source = live_state["source"]
            quote_out = _serialize_quote(live_state["quote"])
            broker_warning = live_state["broker_warning"]

        if idx_5m.empty:
            return {
                "is_demo": False,
                "data_source": source,
                "broker_warning": broker_warning,
                "live_quote": quote_out,
                "timeframe": timeframe,
                "candles": [],
                "bias": "NEUTRAL",
                "message": "No cached or live candles available.",
            }

        s_start = cfg.market.session_start
        s_end = cfg.market.session_end
        df_tf = resample_candles(idx_5m, timeframe, session_start=s_start, session_end=s_end)
        df_1h = resample_candles(idx_5m, "1h", session_start=s_start, session_end=s_end)
        bias = compute_1h_bias(
            df_1h,
            ema_period=cfg.scoring.bias_ema_period,
            pivot_length=cfg.scoring.bias_pivot_length,
        )

        if df_tf.empty:
            return {
                "is_demo": is_demo,
                "data_source": source,
                "broker_warning": broker_warning,
                "live_quote": quote_out,
                "timeframe": timeframe,
                "candles": [],
                "bias": bias,
            }

        ema9 = ema(df_tf["close"], 9)
        ema21 = ema(df_tf["close"], 21)
        ema50 = ema(df_tf["close"], 50)
        st = supertrend(df_tf, 10, 3.0)
        rsi14 = rsi(df_tf["close"], 14)

        vwap_vals = pd.Series(np.nan, index=df_tf.index)
        if not fut_5m.empty and fut_5m["volume"].sum() > 0:
            fut_tf = resample_candles(fut_5m, timeframe, session_start=s_start, session_end=s_end)
            if not fut_tf.empty:
                vwap_vals = vwap(fut_tf.reindex(df_tf.index).ffill())

        tail_idx = df_tf.index[-limit:]
        candles_out = []
        for ts in tail_idx:
            row = df_tf.loc[ts]
            vw_val = vwap_vals.loc[ts]
            ts_unix = int(ts.timestamp())
            candles_out.append(
                {
                    "time": ts_unix if unix_time else ts.isoformat(),
                    "timestamp": ts_unix,
                    "label": ts.strftime("%d %b %H:%M"),
                    "open": round(float(row["open"]), 2),
                    "high": round(float(row["high"]), 2),
                    "low": round(float(row["low"]), 2),
                    "close": round(float(row["close"]), 2),
                    "volume": int(row["volume"]),
                    "ema9": round(float(ema9.loc[ts]), 2),
                    "ema21": round(float(ema21.loc[ts]), 2),
                    "ema50": round(float(ema50.loc[ts]), 2),
                    "supertrend": round(float(st.loc[ts, "supertrend"]), 2),
                    "st_dir": int(st.loc[ts, "direction"]),
                    "rsi": round(float(rsi14.loc[ts]), 2),
                    "vwap": round(float(vw_val), 2) if not pd.isna(vw_val) else None,
                }
            )

        return {
            "is_demo": is_demo,
            "data_source": source,
            "broker_warning": broker_warning,
            "live_quote": quote_out,
            "timeframe": timeframe,
            "bias": bias,
            "candles": candles_out,
        }

    @app.get("/api/candles")
    async def api_candles(
        timeframe: str = Query(default="5m", pattern="^(5m|15m|1h|1d)$"),
        limit: int = Query(default=120, ge=20, le=500),
        demo: bool = False,
    ) -> dict[str, Any]:
        return await _build_candles_payload(timeframe=timeframe, limit=limit, demo=demo, unix_time=False)

    @app.get("/api/nifty/candles")
    async def api_nifty_candles(
        tf: str = Query(default="5m", pattern="^(5m|15m|1h|1d)$"),
        limit: int = Query(default=120, ge=20, le=500),
        demo: bool = False,
    ) -> dict[str, Any]:
        return await _build_candles_payload(timeframe=tf, limit=limit, demo=demo, unix_time=True)

    @app.post("/api/backtest")
    async def api_backtest(req: BacktestRequest) -> dict[str, Any]:
        cache = _get_cache()
        idx_5m = cache.load(cfg.broker.index_symbol, "5m")
        fut_5m = cache.load(cfg.broker.futures_symbol, "5m")
        is_demo = False

        if idx_5m.empty and not req.use_demo:
            idx_5m, fut_5m = await asyncio.to_thread(_sync_live_sync_blocking)

        if idx_5m.empty or req.use_demo:
            idx_5m = _generate_demo_5m_candles(days=max(5, min(req.days, 30)))
            fut_5m = idx_5m.copy()
            is_demo = True

        runner = BacktestRunner(cfg)
        report = runner.run(idx_5m, futures_5m=fut_5m if not fut_5m.empty else None)

        return {
            "is_demo": is_demo,
            "initial_capital": report.initial_capital,
            "ending_capital": report.ending_capital,
            "total_signals": report.total_signals,
            "closed_trades": report.closed_trades,
            "expired_signals": report.expired_signals,
            "win_rate_pct": report.win_rate_pct,
            "avg_r": report.avg_r,
            "profit_factor": None if report.profit_factor == float("inf") else report.profit_factor,
            "max_drawdown_inr": report.max_drawdown_inr,
            "max_drawdown_pct": report.max_drawdown_pct,
            "total_gross_pnl_inr": report.total_gross_pnl_inr,
            "total_costs_inr": report.total_costs_inr,
            "total_net_pnl_inr": report.total_net_pnl_inr,
            "per_strategy": {
                k: {
                    "strategy": v.strategy,
                    "closed_trades": v.closed_trades,
                    "expired_signals": v.expired_signals,
                    "wins": v.wins,
                    "losses": v.losses,
                    "win_rate_pct": v.win_rate_pct,
                    "avg_r": v.avg_r,
                    "profit_factor": None if v.profit_factor == float("inf") else v.profit_factor,
                    "net_pnl_inr": v.net_pnl_inr,
                }
                for k, v in report.per_strategy.items()
            },
            "trades": [
                {
                    "signal_id": t.signal_id,
                    "strategy": t.strategy,
                    "direction": t.direction,
                    "timeframe": t.timeframe,
                    "created_at": t.created_at,
                    "entry": t.entry,
                    "sl": t.sl,
                    "tp1": t.tp1,
                    "tp2": t.tp2,
                    "score": t.score,
                    "lots": t.lots,
                    "status": t.status,
                    "realized_r": t.realized_r,
                    "net_pnl_inr": t.net_pnl_inr,
                }
                for t in report.trades[-50:]
            ],
        }

    def _persist_env_chat_id(chat_id: str) -> None:
        env_file = Path(__file__).resolve().parent.parent / ".env"
        if not env_file.exists():
            return
        text = env_file.read_text(encoding="utf-8")
        if re.search(r"^TELEGRAM_CHAT_ID=.*$", text, flags=re.MULTILINE):
            updated = re.sub(
                r"^TELEGRAM_CHAT_ID=.*$",
                f"TELEGRAM_CHAT_ID='{chat_id}'",
                text,
                flags=re.MULTILINE,
            )
        else:
            updated = text.rstrip() + f"\nTELEGRAM_CHAT_ID='{chat_id}'\n"
        env_file.write_text(updated, encoding="utf-8")

    @app.post("/api/telegram/webhook")
    async def api_telegram_webhook(update: dict[str, Any]) -> dict[str, Any]:
        active_db = db or (engine.db if engine is not None else create_signal_database(cfg))
        notifier = (
            engine.notifier
            if engine is not None
            else TelegramNotifier(cfg.telegram, mode=cfg.mode, db=active_db)
        )
        cid = await notifier.handle_update(update)
        return {"ok": True, "chat_id": cid, "subscribers": len(notifier.get_recipients())}

    @app.post("/api/telegram/test")
    async def api_telegram_test() -> dict[str, Any]:
        bot_token = cfg.telegram.bot_token or os.getenv("TELEGRAM_BOT_TOKEN", "")
        chat_id = cfg.telegram.chat_id or os.getenv("TELEGRAM_CHAT_ID", "")

        if not bot_token:
            return {
                "ok": False,
                "needs_start": False,
                "message": "TELEGRAM_BOT_TOKEN is not set in Server/nifty_engine/.env.",
            }

        active_db = db or (engine.db if engine is not None else create_signal_database(cfg))
        notifier = (
            engine.notifier
            if engine is not None
            else TelegramNotifier(
                TelegramConfig(
                    enabled=True,
                    bot_token=bot_token,
                    chat_id=chat_id,
                    rate_limit_seconds=cfg.telegram.rate_limit_seconds,
                    timeout_seconds=cfg.telegram.timeout_seconds,
                ),
                mode=cfg.mode,
                db=active_db,
            )
        )
        notifier.cfg.enabled = True
        notifier.cfg.bot_token = bot_token

        recipients = await notifier.sync_subscribers()
        if not recipients:
            return {
                "ok": False,
                "needs_start": True,
                "message": (
                    "No subscribers found yet. Open https://t.me/VinithNifty50Bot in Telegram, "
                    "tap Start (or send /start), then click Test Telegram again."
                ),
            }

        if not cfg.telegram.chat_id and recipients:
            chat_id = recipients[0]
            cfg.telegram.chat_id = chat_id
            os.environ["TELEGRAM_CHAT_ID"] = chat_id
            _persist_env_chat_id(chat_id)

        quote = live_state.get("quote")
        ltp_line = f"Live LTP: {quote.ltp:.2f} | " if quote is not None else ""
        now_str = datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST")
        test_msg = (
            "[TEST ALERT - PHASE 1 SIGNAL ONLY]\n"
            "NIFTY 50 Signal Engine -> Telegram Connected!\n"
            f"{ltp_line}Mode: {cfg.mode.upper()} | Broker: {cfg.broker.name.upper()}\n"
            f"Subscribers: {len(recipients)} | Time: {now_str}"
        )

        sent = await notifier.send_text(test_msg)
        if not sent:
            return {
                "ok": False,
                "needs_start": False,
                "chat_id": chat_id,
                "subscribers": len(recipients),
                "message": "Telegram sendMessage failed. Check bot token, subscribers, and network.",
            }
        return {
            "ok": True,
            "chat_id": chat_id,
            "subscribers": len(recipients),
            "message": f"Test alert sent to {len(recipients)} Telegram subscriber(s)!",
        }

    return app
