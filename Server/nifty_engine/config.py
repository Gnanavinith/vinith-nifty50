"""Configuration models and loader for NIFTY 50 Signal Engine."""

from __future__ import annotations

import os
from datetime import time
from pathlib import Path
from typing import Literal

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator, model_validator


def _parse_hhmm(value: str) -> time:
    parts = value.strip().split(":")
    if len(parts) != 2:
        raise ValueError(f"Invalid HH:MM time format: {value!r}")
    return time(hour=int(parts[0]), minute=int(parts[1]))


class BlackoutWindow(BaseModel):
    """Scheduled news/event blackout window in Asia/Kolkata."""

    date: str | None = Field(
        default=None,
        description="Optional YYYY-MM-DD date; if None, applies daily.",
    )
    start: str = Field(..., description="Start time HH:MM IST")
    end: str = Field(..., description="End time HH:MM IST")
    reason: str = Field(default="Scheduled event")

    @field_validator("start", "end")
    @classmethod
    def _validate_time_str(cls, v: str) -> str:
        _parse_hhmm(v)
        return v


class BrokerConfig(BaseModel):
    """Broker adapter settings (READ-ONLY data scope only in Phase 1)."""

    name: Literal["groww", "zerodha", "angel", "upstox", "dhan", "fyers"] = "groww"
    index_symbol: str = "NIFTY 50"
    index_exchange: str = "NSE"
    futures_symbol: str = "NIFTY_FUT_CURRENT"
    futures_exchange: str = "NFO"
    max_retries: int = Field(default=3, ge=0, le=10)
    backoff_base_seconds: float = Field(default=1.0, gt=0.0)
    ws_reconnect_max_delay: float = Field(default=30.0, gt=0.0)
    request_timeout_seconds: float = Field(default=10.0, gt=0.0)


class MarketConfig(BaseModel):
    """Market session, timezone, and holiday calendar."""

    timezone: str = "Asia/Kolkata"
    session_start: str = "09:15"
    session_end: str = "15:30"
    holidays: list[str] = Field(
        default_factory=list,
        description="List of YYYY-MM-DD NSE market holidays.",
    )
    blackout_windows: list[BlackoutWindow] = Field(default_factory=list)
    candle_cache_path: str = "data_store/candles.sqlite"
    warmup_days: int = Field(default=20, ge=5, le=120)
    public_fallback: bool = Field(
        default=True,
        description="Fallback to read-only Yahoo ^NSEI 5m index feed when broker data API fails.",
    )


class HarmonicConfig(BaseModel):
    enabled: bool = True
    timeframe: Literal["15m"] = "15m"
    pivot_length: int = Field(default=5, ge=2, le=20)
    ratio_tolerance: float = Field(default=0.05, gt=0.0, le=0.2)
    abcd_cd_ab_tolerance: float = Field(default=0.10, gt=0.0, le=0.25)
    rsi_period: int = Field(default=14, ge=5, le=50)
    rsi_bullish_max: float = Field(default=40.0, ge=10.0, le=60.0)
    rsi_bearish_min: float = Field(default=60.0, ge=40.0, le=90.0)
    sweep_lookback: int = Field(default=30, ge=5, le=100)
    atr_period: int = Field(default=14, ge=5, le=50)
    sl_atr_multiplier: float = Field(default=0.5, gt=0.0, le=3.0)
    allow_counter_trend: bool = False


class ORBConfig(BaseModel):
    enabled: bool = True
    timeframe: Literal["5m"] = "5m"
    range_start: str = "09:15"
    range_end: str = "09:30"
    sl_mode: Literal["opposite", "midpoint"] = "opposite"
    rr_target: float = Field(default=2.0, gt=0.5, le=10.0)
    max_range_pct: float = Field(default=0.005, gt=0.0, le=0.05)  # 0.5%
    max_gap_pct: float = Field(default=0.007, gt=0.0, le=0.05)    # 0.7%
    max_trades_per_day: int = Field(default=1, ge=1, le=5)


class VwapEmaConfig(BaseModel):
    enabled: bool = True
    timeframe: Literal["5m", "15m"] = "5m"
    ema_fast: int = Field(default=9, ge=2, le=50)
    ema_slow: int = Field(default=21, ge=5, le=100)
    rr_target: float = Field(default=2.0, gt=0.5, le=10.0)
    tp_mode: Literal["rr", "swing"] = "rr"
    pullback_tolerance_pct: float = Field(default=0.001, ge=0.0, le=0.01)
    chop_lookback: int = Field(default=20, ge=5, le=100)
    chop_max_crosses: int = Field(default=3, ge=1, le=20)


class SupertrendRsiConfig(BaseModel):
    enabled: bool = True
    timeframe: Literal["15m"] = "15m"
    atr_period: int = Field(default=10, ge=3, le=50)
    multiplier: float = Field(default=3.0, gt=0.5, le=10.0)
    rsi_period: int = Field(default=14, ge=5, le=50)
    rsi_bullish_min: float = Field(default=50.0, ge=30.0, le=70.0)
    rsi_bearish_max: float = Field(default=50.0, ge=30.0, le=70.0)
    rr_tp1: float = Field(default=1.5, gt=0.5, le=5.0)
    rr_tp2: float = Field(default=2.0, gt=1.0, le=10.0)


class PdhPdlConfig(BaseModel):
    enabled: bool = True
    timeframe: Literal["15m"] = "15m"
    retest_tolerance_pct: float = Field(default=0.0015, gt=0.0, le=0.01)
    max_retest_bars: int = Field(default=8, ge=1, le=30)
    sl_buffer_pct: float = Field(default=0.0005, ge=0.0, le=0.01)
    rr_target: float = Field(default=2.0, gt=0.5, le=10.0)


class BtstConfig(BaseModel):
    enabled: bool = True
    eval_start: str = "15:15"
    eval_end: str = "15:25"
    bullish_close_pos_min: float = Field(default=0.8, ge=0.5, le=1.0)
    bearish_close_pos_max: float = Field(default=0.2, ge=0.0, le=0.5)
    daily_ema_period: int = Field(default=20, ge=5, le=100)
    rr_tp1: float = Field(default=1.5, gt=0.5, le=5.0)
    rr_tp2: float = Field(default=2.0, gt=1.0, le=10.0)


class StrategiesConfig(BaseModel):
    harmonic: HarmonicConfig = Field(default_factory=HarmonicConfig)
    orb: ORBConfig = Field(default_factory=ORBConfig)
    vwap_ema: VwapEmaConfig = Field(default_factory=VwapEmaConfig)
    supertrend_rsi: SupertrendRsiConfig = Field(default_factory=SupertrendRsiConfig)
    pdh_pdl: PdhPdlConfig = Field(default_factory=PdhPdlConfig)
    btst: BtstConfig = Field(default_factory=BtstConfig)


class ScoringConfig(BaseModel):
    bias_ema_period: int = Field(default=50, ge=10, le=200)
    bias_pivot_length: int = Field(default=3, ge=2, le=15)
    base_points: int = 40
    trend_points: int = 20
    second_strategy_points: int = 20
    second_strategy_bar_window: int = Field(default=5, ge=1, le=20)
    key_level_points: int = 20
    key_level_tolerance_pct: float = Field(default=0.002, gt=0.0, le=0.02)
    min_score: int = Field(default=60, ge=0, le=100)
    high_conviction_score: int = Field(default=80, ge=60, le=100)
    min_rr_tp2: float = Field(default=1.5, ge=1.0, le=10.0)


class RiskConfig(BaseModel):
    capital: float = Field(default=500000.0, gt=0.0)
    high_score_risk_pct: float = Field(default=0.01, gt=0.0, le=0.05)   # 1.0%
    normal_score_risk_pct: float = Field(default=0.005, gt=0.0, le=0.05) # 0.5%
    default_lot_size: int = Field(default=75, ge=1)
    max_signals_per_day: int = Field(default=2, ge=1, le=10)
    max_stop_outs_per_day: int = Field(default=2, ge=1, le=10)
    max_daily_loss_pct: float = Field(default=0.02, gt=0.0, le=0.2)     # 2.0%


class BacktestConfig(BaseModel):
    brokerage_per_order: float = Field(default=20.0, ge=0.0)
    stt_sell_pct: float = Field(default=0.0002, ge=0.0)
    exchange_txn_pct: float = Field(default=0.00002, ge=0.0)
    gst_pct: float = Field(default=0.18, ge=0.0)
    slippage_points: float = Field(default=2.0, ge=0.0)
    initial_capital: float = Field(default=500000.0, gt=0.0)


class TelegramConfig(BaseModel):
    enabled: bool = True
    bot_token: str = ""
    chat_id: str = ""
    rate_limit_seconds: float = Field(default=1.0, ge=0.5)
    timeout_seconds: float = Field(default=10.0, gt=0.0)


class StorageConfig(BaseModel):
    sqlite_path: str = "data_store/signals.sqlite"
    mongodb_uri: str = ""
    mongodb_db_name: str = "complete_trade_auto"
    nifty_signals_collection: str = "nifty50_signals"
    nifty_trades_collection: str = "nifty50_trades"
    nifty_equity_collection: str = "nifty50_equity_logs"
    nifty_subscribers_collection: str = "nifty50_telegram_subscribers"


class ApiConfig(BaseModel):
    enabled: bool = True
    host: str = "0.0.0.0"
    port: int = Field(default=8080, ge=1, le=65535)


class AppConfig(BaseModel):
    """Top-level application configuration."""

    mode: Literal["live", "paper", "backtest"] = "paper"
    execution_enabled: bool = Field(
        default=False,
        description="Phase 1 MUST keep execution_enabled=False.",
    )
    log_level: str = "INFO"
    broker: BrokerConfig = Field(default_factory=BrokerConfig)
    market: MarketConfig = Field(default_factory=MarketConfig)
    strategies: StrategiesConfig = Field(default_factory=StrategiesConfig)
    scoring: ScoringConfig = Field(default_factory=ScoringConfig)
    risk: RiskConfig = Field(default_factory=RiskConfig)
    backtest: BacktestConfig = Field(default_factory=BacktestConfig)
    telegram: TelegramConfig = Field(default_factory=TelegramConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    api: ApiConfig = Field(default_factory=ApiConfig)

    # Runtime credentials populated from environment (.env)
    broker_api_key: str = ""
    broker_api_secret: str = ""
    broker_access_token: str = ""

    @model_validator(mode="after")
    def _enforce_phase1_signal_only(self) -> "AppConfig":
        if self.execution_enabled:
            raise ValueError(
                "PHASE 1 SAFETY VIOLATION: execution_enabled must be False. "
                "Order execution is disabled in Phase 1."
            )
        return self


def load_config(
    config_path: str | Path | None = None,
    env_path: str | Path | None = None,
) -> AppConfig:
    """Load YAML configuration and overlay secrets from .env / environment."""
    if env_path:
        load_dotenv(dotenv_path=env_path, override=False)
    else:
        pkg_env = Path(__file__).parent / ".env"
        srv_env = Path(__file__).resolve().parent.parent / ".env"
        if pkg_env.exists():
            load_dotenv(dotenv_path=pkg_env, override=False)
        elif srv_env.exists():
            load_dotenv(dotenv_path=srv_env, override=False)
        else:
            load_dotenv(override=False)

    raw_data: dict = {}
    if config_path is None:
        config_path = Path(__file__).parent / "config.yaml"
    else:
        config_path = Path(config_path)

    if config_path.exists():
        with config_path.open("r", encoding="utf-8") as fh:
            loaded = yaml.safe_load(fh)
            if isinstance(loaded, dict):
                raw_data = loaded

    # Enforce env override check for EXECUTION_ENABLED
    env_exec = os.getenv("EXECUTION_ENABLED", "false").strip().lower()
    if env_exec in {"1", "true", "yes", "on"}:
        raise ValueError(
            "PHASE 1 SAFETY VIOLATION: EXECUTION_ENABLED=true is forbidden in Phase 1."
        )
    raw_data["execution_enabled"] = False

    if os.getenv("LOG_LEVEL"):
        raw_data["log_level"] = os.getenv("LOG_LEVEL")
    if os.getenv("ENGINE_MODE"):
        raw_data["mode"] = os.getenv("ENGINE_MODE")

    telegram_data = dict(raw_data.get("telegram") or {})
    if os.getenv("TELEGRAM_BOT_TOKEN"):
        telegram_data["bot_token"] = os.getenv("TELEGRAM_BOT_TOKEN", "")
    if os.getenv("TELEGRAM_CHAT_ID"):
        telegram_data["chat_id"] = os.getenv("TELEGRAM_CHAT_ID", "")
    raw_data["telegram"] = telegram_data

    broker_data = dict(raw_data.get("broker") or {})
    if os.getenv("BROKER_NAME"):
        broker_data["name"] = os.getenv("BROKER_NAME")
    raw_data["broker"] = broker_data

    raw_data["broker_api_key"] = os.getenv("BROKER_API_KEY", "")
    raw_data["broker_api_secret"] = os.getenv("BROKER_API_SECRET", "")
    raw_data["broker_access_token"] = os.getenv("BROKER_ACCESS_TOKEN", "")

    storage_data = dict(raw_data.get("storage") or {})
    raw_mongo_uri = (os.getenv("MONGODB_URI") or os.getenv("MONGO_URI") or "").strip()
    if raw_mongo_uri.startswith("MONGO_URI="):
        raw_mongo_uri = raw_mongo_uri[len("MONGO_URI="):].strip()
    if raw_mongo_uri:
        storage_data["mongodb_uri"] = raw_mongo_uri
    if os.getenv("MONGODB_DB_NAME"):
        storage_data["mongodb_db_name"] = os.getenv("MONGODB_DB_NAME", "complete_trade_auto").strip()
    if os.getenv("MONGODB_NIFTY_SIGNALS_COLLECTION"):
        storage_data["nifty_signals_collection"] = os.getenv(
            "MONGODB_NIFTY_SIGNALS_COLLECTION", "nifty50_signals"
        ).strip()
    if os.getenv("MONGODB_NIFTY_TRADES_COLLECTION"):
        storage_data["nifty_trades_collection"] = os.getenv(
            "MONGODB_NIFTY_TRADES_COLLECTION", "nifty50_trades"
        ).strip()
    if os.getenv("MONGODB_NIFTY_EQUITY_COLLECTION"):
        storage_data["nifty_equity_collection"] = os.getenv(
            "MONGODB_NIFTY_EQUITY_COLLECTION", "nifty50_equity_logs"
        ).strip()
    if os.getenv("MONGODB_NIFTY_SUBSCRIBERS_COLLECTION"):
        storage_data["nifty_subscribers_collection"] = os.getenv(
            "MONGODB_NIFTY_SUBSCRIBERS_COLLECTION", "nifty50_telegram_subscribers"
        ).strip()
    raw_data["storage"] = storage_data

    api_data = dict(raw_data.get("api") or {})
    if os.getenv("PORT"):
        api_data["port"] = int(os.getenv("PORT", "8080"))
    if os.getenv("API_HOST"):
        api_data["host"] = os.getenv("API_HOST", "0.0.0.0").strip()
    raw_data["api"] = api_data

    return AppConfig.model_validate(raw_data)
