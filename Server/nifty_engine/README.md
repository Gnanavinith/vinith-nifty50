# NIFTY 50 Signal Engine (Phase 1: Signal-Only)

> **DISCLAIMER**: Educational and research software only — **not** investment advice. Past performance does not guarantee future results. Phase 1 is strictly signal-only (`EXECUTION_ENABLED=false`) and never places, modifies, or cancels live orders.

---

## 1. Architecture Overview

`nifty_engine/` evaluates closed NIFTY 50 Index (`NSE:NIFTY 50`) and current-month NIFTY Futures (`NFO:NIFTY_FUT_CURRENT` for volume & VWAP) candles in `Asia/Kolkata` (`09:15–15:30` IST), runs six configurable strategies, scores confluence (`0–100`), sizes positions in lots, logs signals/outcomes to SQLite, and alerts via Telegram.

```text
Client/                    # React + Vite NIFTY 50 dashboard UI (npm run dev / npm run build)
Server/
  nifty_engine/
    brokers/       # Read-only BrokerClient ABC + Groww & Zerodha + Angel/Upstox/Dhan/Fyers stubs
    data/          # NSE-aligned 5m->15m/1H/1D resampling, closed-candle filter, SQLite cache
    indicators/    # Vectorised EMA, ATR, RSI, daily-reset VWAP, Supertrend(10,3), Zigzag
    strategies/    # Harmonic+SMC, ORB, VWAP+EMA, Supertrend+RSI, PDH/PDL, BTST
    engine/        # 1H bias + confluence scorer, risk/lot sizer, lifecycle tracker, scheduler
    notify/        # Rate-limited (1 msg/s) fault-tolerant Telegram Bot API client
    storage/       # SQLite ledger for signals, outcomes, and metadata
    backtest/      # Historical 5m replay engine + brokerage/STT/slippage report
    api/           # FastAPI Client/dist server, CORS, GET/HEAD /health, GET /status, /api/*
    tests/         # Unit & integration tests (indicators, all 6 harmonic ratios, strategies, engine)
```

---

## 2. Setup & Run Steps

### Prerequisites
- Python **3.11+**
- A read-only broker market-data API account (**Groww Trading API v1** and **Zerodha Kite Connect** implemented; Angel One, Upstox, Dhan, Fyers provided as stubs).
- A Telegram Bot token and target chat/channel ID.

### Install Dependencies
All dependencies are in `Server/requirements.txt`:
```bash
cd Server
py -m pip install -r requirements.txt
# (Or create an optional venv if you prefer isolated packages)
```

### Configure Secrets (`.env`)
Copy `Server/.env.example` to `Server/.env` (or `Server/nifty_engine/.env`) and fill in your credentials (never commit `.env`):
```bash
cp .env.example .env
```
Required `.env` keys:
- `EXECUTION_ENABLED=false` (enforced; setting `true` raises a startup error in Phase 1)
- `ENGINE_MODE=paper` (`live`, `paper`, or `backtest`)
- `BROKER_NAME=groww` (`groww` or `zerodha`)
- `BROKER_ACCESS_TOKEN=...` (Bearer token for Groww, or Kite daily access token)
- `BROKER_API_KEY=...` / `BROKER_API_SECRET=...` (required for Zerodha; optional for Groww)
- `TELEGRAM_BOT_TOKEN=...`
- `TELEGRAM_CHAT_ID=...`

### Run Modes
Run from `Server/`:

1. **Paper-trading mode** (live broker data, hypothetical signal tracking only):
   ```bash
   cd Server
   python -m nifty_engine.main --mode paper
   ```
2. **Live signal mode** (WebSocket/polling + 5m close evaluation + Telegram + FastAPI health server):
   ```bash
   cd Server
   python -m nifty_engine.main --mode live
   ```
3. **Backtest mode** (replays historical 5m index + optional futures CSV):
   ```bash
   cd Server
   python -m nifty_engine.main --mode backtest --csv path/to/nifty_5m.csv --futures-csv path/to/nifty_fut_5m.csv
   ```
4. **Standalone React Frontend (`Client/`) + Backend API (`Server/`)**:
   ```bash
   # Build React frontend (serves at http://localhost:8080/ via FastAPI)
   cd Client && npm install && npm run build

   # Or run React in hot-reload dev mode (http://localhost:5173, proxied to :8080)
   cd Client && npm run dev

   # Start Backend API server
   cd Server && python -m nifty_engine.main --mode api
   ```
   - React Dashboard UI: `http://localhost:8080/` (or `http://localhost:5173/` in dev)
   - `GET` / `HEAD http://localhost:8080/health`
   - `GET http://localhost:8080/status`

### Run Unit & Integration Tests
```bash
cd Server
pytest nifty_engine/tests -v
```

---

## 3. Broker Setup (Read-Only Data Scope)

### Groww Trading API v1 (Default / Implemented)
1. Enable Groww Trading API access in your Groww account and generate a daily `ACCESS_TOKEN` with **read-only market data** usage.
2. Put `BROKER_NAME=groww` and `BROKER_ACCESS_TOKEN=<your_token>` in `.env`.
3. The adapter (`brokers/groww.py`) sends:
   - `Accept: application/json`
   - `Authorization: Bearer {ACCESS_TOKEN}`
   - `X-API-VERSION: 1.0`
   to:
   - `GET https://api.groww.in/v1/live-data/quote?exchange=NSE&segment=CASH&trading_symbol=NIFTY` (and `segment=FNO` for current-month NIFTY futures)
   - `GET https://api.groww.in/v1/historical/candle/range` (chunked automatically for intraday lookbacks)
   - `GET https://growwapi-assets.groww.in/instruments/instrument.csv` (resolves current-month `NIFTY` futures and lot size)

### Zerodha Kite Connect (Implemented)
1. Create an app at [developers.kite.trade](https://developers.kite.trade/).
2. Enable **Market Data / Historical Data** permissions only. Do **not** grant order execution permissions or store trading PINs in Phase 1.
3. Each trading morning before `09:15 IST`, complete the Kite login flow to obtain a fresh `request_token`, exchange it for `access_token`, and set `BROKER_ACCESS_TOKEN` in `.env`.
4. The adapter automatically:
   - Maps `NIFTY 50` (NSE index token `256265`) for price structure and resolves the current-month `NFO` `NIFTY` futures contract for VWAP/volume.
   - Fetches the live lot size from `/instruments` and logs a `WARNING` if the exchange updates contract lot size.
   - Retries `HTTP 429`/transient errors with exponential backoff and raises `TokenExpiredError` on `HTTP 403`.
   - Reconnects `KiteTicker` WebSocket with exponential backoff.

### Switching Brokers (Stubs)
Adapters for **Angel One SmartAPI** (`brokers/angel.py`), **Upstox** (`brokers/upstox.py`), **Dhan** (`brokers/dhan.py`), and **Fyers** (`brokers/fyers.py`) inherit from `BrokerClient` with identical read-only method signatures (`get_historical_candles`, `get_ltp`, `stream_ticks`, `get_lot_size`). Implement the four methods and set `BROKER_NAME` accordingly.

---

## 4. Telegram Bot Setup
1. Message `@BotFather` on Telegram -> `/newbot` -> copy the Bot Token into `TELEGRAM_BOT_TOKEN`.
2. Add the bot to your signal group/channel (or start a DM with it), send a test message, and fetch your `chat_id` via:
   `https://api.telegram.org/bot<TOKEN>/getUpdates`
3. Set `TELEGRAM_CHAT_ID` in `.env`.
4. The notifier enforces a strict `<= 1 msg/sec` rate limit, applies HTTP timeouts, and isolates exceptions so a Telegram outage never crashes the engine.

---

## 5. Default Settings & Parameters to Backtest First

### Key Default Settings (`config.yaml`)
- **Session / Timeframe**: `Asia/Kolkata`, `09:15–15:30`, closed-candle evaluation only.
- **Harmonic + SMC (15m)**: `pivot_length=5` (confirmed after 5 bars = 75 min delay), `ratio_tolerance=0.05`, `abcd_cd_ab_tolerance=0.10`, `sweep_lookback=30`, `RSI(14)` `<=40` bullish / `>=60` bearish, `SL = D -/+ 0.5*ATR(14)`, `allow_counter_trend=false`.
- **ORB (5m)**: `09:15–09:30` range, `sl_mode=opposite`, `rr_target=2.0`, `max_range_pct=0.005` (0.5%), `max_gap_pct=0.007` (0.7%), 1 trade/day.
- **VWAP + EMA Pullback (5m)**: `EMA9`/`EMA21`, futures VWAP, `chop_lookback=20`, `chop_max_crosses=3`.
- **Supertrend + RSI (15m/1H)**: `ATR(10)`, `multiplier=3.0`, `RSI(14) > 50` / `< 50`, 1H Supertrend agreement required.
- **PDH/PDL Breakout + Retest (15m)**: `retest_tolerance_pct=0.0015`, `max_retest_bars=8`.
- **BTST**: evaluated `15:15–15:25`, `close_pos >= 0.8` / `<= 0.2`, daily `EMA(20)` + PDH/PDL break.
- **Global Risk & Scoring**: `min_score=60`, `high_conviction_score=80` (`1.0%` risk vs `0.5%`), `min_rr_tp2=1.5`, `max_signals_per_day=2`, `max_stop_outs_per_day=2`, `max_daily_loss_pct=0.02` (2%).
- **Backtest Friction**: `brokerage_per_order=20` INR, `stt_sell_pct=0.0002`, `exchange_txn_pct=0.00002`, `gst_pct=0.18`, `slippage_points=2.0`.

### What to Backtest & Sensitivity-Check First
1. **ORB `max_range_pct` (`0.004–0.007`) & `sl_mode` (`opposite` vs `midpoint`)**: Indian index opening ranges expand on high-VIX days; compare midpoint SL win-rate vs opposite-side SL.
2. **Harmonic `pivot_length` (`3`, `5`, `7`) & `allow_counter_trend` (`false` vs `true`)**: `pivot_length=5` has a 5-bar (75m) confirmation lag on 15m; test whether `pivot_length=3` improves entry timing without flooding false patterns.
3. **VWAP+EMA `timeframe` (`5m` vs `15m`) & `chop_max_crosses` (`2`, `3`, `4`)**: Expiry Thursdays often chop around VWAP; validate chop filter threshold on expiry vs non-expiry days.
4. **Scoring threshold (`min_score`: `60` vs `80`)**: Check whether filtering out `60–79` setups improves profit factor enough to justify lower trade frequency.
5. **Slippage sensitivity (`1.0`, `2.0`, `4.0` index points)**: Verify strategies remain positive after realistic NIFTY futures/options slippage.

---

## 6. Phase 2 Design Note (Order Execution — NOT Implemented in Phase 1)

When promoting the engine to **Phase 2** automated execution, add a dedicated `execution/` subsystem without altering strategy logic:

1. **Explicit Order State Machine (`OrderManager`)**:
   - Track states: `INTENT_CREATED -> SUBMITTED -> OPEN -> PARTIALLY_FILLED -> FILLED -> EXIT_PENDING -> CLOSED` (plus `REJECTED` / `CANCELLED`).
   - Persist every state transition to SQLite before and after broker HTTP calls so restarts reconcile open broker orders via `get_orders()` / `get_positions()`.
2. **Broker Execution Adapter Split**:
   - Keep `BrokerClient` (read-only) separate from an `ExecutionBrokerClient` subclass/protocol that requires an explicit `EXECUTION_ENABLED=true` environment gate AND a signed daily confirmation token.
   - Always query live positions before submitting an order (idempotent `client_order_id` tagged by `signal_id`) to prevent duplicate entries on network retries.
3. **Retries & Partial Fills**:
   - Use bounded retries with idempotency checks on HTTP timeouts (never blindly resend a `POST /orders` without querying order book first).
   - Attach bracket/OCO or server-side SL-M/SL-L orders immediately upon entry fill; scale TP1 (50% exit) and trail SL to cost atomically.
4. **Kill Switch & Hard Risk Limits**:
   - **Software + API Kill Switch**: `/kill` endpoint + Telegram `/halt` command that sets a persistent `KILL_SWITCH=ACTIVE` flag, cancels all pending entry orders, and flattens open intraday positions if configured.
   - **Hard Pre-Trade Checks**: max open lots per symbol, max daily realized + MTM unrealized loss (e.g. `2%` hard circuit breaker), max order-per-minute throttle, fat-finger price collar (`entry` within `1%` of live LTP), and mandatory auto-square-off (`15:20 IST`) for intraday MIS positions.
