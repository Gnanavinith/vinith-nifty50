"""CLI entrypoint for NIFTY 50 Signal Engine (Phase 1: signal-only)."""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import sys
from pathlib import Path

import pandas as pd
import uvicorn

from nifty_engine.api.health import create_app
from nifty_engine.backtest.report import format_report
from nifty_engine.backtest.runner import BacktestRunner
from nifty_engine.brokers import create_broker
from nifty_engine.config import AppConfig, load_config
from nifty_engine.data.candles import CandleCache
from nifty_engine.data.resample import ensure_ist_index
from nifty_engine.engine.scheduler import SignalEngine
from nifty_engine.storage.db import SignalDatabase, create_signal_database


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )


def _load_csv_candles(path: str | Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    ts_col = "timestamp" if "timestamp" in df.columns else df.columns[0]
    df[ts_col] = pd.to_datetime(df[ts_col])
    df = df.set_index(ts_col)
    return ensure_ist_index(df)


async def _run_live_or_paper(config: AppConfig) -> None:
    broker = create_broker(config)
    db = create_signal_database(config)
    engine = SignalEngine(config=config, broker=broker, db=db)

    loop = asyncio.get_running_loop()
    for sig_name in ("SIGINT", "SIGTERM"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                loop.add_signal_handler(sig, engine.stop)
            except NotImplementedError:
                pass

    tasks = [asyncio.create_task(engine.run())]
    if config.api.enabled:
        app = create_app(engine=engine, db=db, config=config)
        uvi_cfg = uvicorn.Config(
            app,
            host=config.api.host,
            port=config.api.port,
            log_level=config.log_level.lower(),
        )
        server = uvicorn.Server(uvi_cfg)
        tasks.append(asyncio.create_task(server.serve()))

    try:
        await asyncio.gather(*tasks)
    except asyncio.CancelledError:
        engine.stop()


def _run_backtest(config: AppConfig, csv_path: str | None, futures_csv: str | None) -> int:
    if csv_path:
        idx_5m = _load_csv_candles(csv_path)
    else:
        cache = CandleCache(config.market.candle_cache_path)
        idx_5m = cache.load(config.broker.index_symbol, "5m")

    if idx_5m.empty:
        print("No 5m candles available for backtest. Pass --csv or populate cache.", file=sys.stderr)
        return 1

    if futures_csv:
        fut_5m = _load_csv_candles(futures_csv)
    else:
        cache = CandleCache(config.market.candle_cache_path)
        fut_5m = cache.load(config.broker.futures_symbol, "5m")

    runner = BacktestRunner(config)
    report = runner.run(idx_5m, futures_5m=fut_5m if not fut_5m.empty else None)
    print(format_report(report))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="NIFTY 50 Phase 1 Signal Engine")
    parser.add_argument("--config", default=None, help="Path to config.yaml")
    parser.add_argument("--env", default=None, help="Path to .env file")
    parser.add_argument("--mode", choices=["live", "paper", "backtest", "api"], default=None)
    parser.add_argument("--csv", default=None, help="5m index CSV path for backtest mode")
    parser.add_argument("--futures-csv", default=None, help="5m futures CSV path for backtest mode")
    args = parser.parse_args(argv)

    config = load_config(config_path=args.config, env_path=args.env)
    if args.mode:
        config = config.model_copy(update={"mode": args.mode if args.mode != "api" else "paper"})
    configure_logging(config.log_level)

    if args.mode == "api":
        db = create_signal_database(config)
        app = create_app(db=db, config=config)
        uvicorn.run(app, host=config.api.host, port=config.api.port)
        return 0

    if config.mode == "backtest":
        return _run_backtest(config, args.csv, args.futures_csv)

    try:
        asyncio.run(_run_live_or_paper(config))
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
