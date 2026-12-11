# Production Deployment Guide (Vercel Frontend + Render Backend)

Phase 1 stays strictly signal-only (`EXECUTION_ENABLED=false`). Keep secrets in Render/Vercel environment variables — never commit `.env`.

---

## 1. Deploy Backend (`Server/`) to Render

1. Create a **New Web Service** on [Render](https://render.com) connected to your GitHub repository (or use **New Blueprint** to pick up [render.yaml](render.yaml) automatically).
2. If configuring manually:
   - **Root Directory**: `Server`
   - **Runtime**: `Python 3`
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `python -m nifty_engine.main --mode paper`
   - **Health Check Path**: `/health`
3. Add **Environment Variables** in Render Dashboard:
   - `EXECUTION_ENABLED` = `false`
   - `ENGINE_MODE` = `paper`
   - `BROKER_NAME` = `groww`
   - `BROKER_API_KEY` = *(from your local `Server/nifty_engine/.env`)*
   - `BROKER_API_SECRET` = *(from your local `Server/nifty_engine/.env`)*
   - `BROKER_ACCESS_TOKEN` = *(optional if key/secret token exchange is enabled)*
   - `TELEGRAM_BOT_TOKEN` = *(from your local `.env`)*
   - `TELEGRAM_CHAT_ID` = *(comma-separated chat/group IDs from `.env`, e.g. `123456789,-1001234567890`)*
   - `MONGODB_URI` = *(your `mongodb+srv://...` connection string — without any `MONGO_URI=` prefix)*
   - `MONGODB_DB_NAME` = `nifty50`
   - `MONGODB_NIFTY_SIGNALS_COLLECTION` = `nifty50_signals`
   - `MONGODB_NIFTY_TRADES_COLLECTION` = `nifty50_trades`
   - `MONGODB_NIFTY_EQUITY_COLLECTION` = `nifty50_equity_logs`
   - `MONGODB_NIFTY_SUBSCRIBERS_COLLECTION` = `nifty50_telegram_subscribers`
   - `CORS_ORIGIN_REGEX` = `^https://.*\.vercel\.app$`
   - Optional (if using a custom Vercel domain): `CORS_ORIGINS` = `https://yourdomain.com`
4. Wait until `/health` returns `200 OK` and copy your Render URL (e.g. `https://nifty50-signal-engine.onrender.com`).

> **Note for Render Free Tier**: Free web services spin down after 15 minutes of inactivity. Point an external uptime monitor (e.g., UptimeRobot or cron-job.org sending `GET` or `HEAD` to `/health` every 5–10 minutes during `09:15–15:30 IST`) so live market scanning stays awake during NSE hours. MongoDB Atlas preserves signals/trades across restarts.

---

## 2. Deploy Frontend (`Client/`) to Vercel

1. Import the same repository in [Vercel](https://vercel.com).
2. Configure **Project Settings**:
   - **Root Directory**: `Client`
   - **Framework Preset**: `Vite`
   - **Build Command**: `npm run build`
   - **Output Directory**: `dist`
3. Add **Environment Variable** in Vercel:
   - `VITE_API_BASE` = `https://<your-render-service>.onrender.com` *(no trailing slash)*
4. Deploy. `Client/vercel.json` handles SPA rewrites and immutable caching for `/assets/*`.
5. Open your `https://<your-app>.vercel.app` URL and test:
   - Live candles & chart rendering
   - **Scan now** & **Test Telegram** (inside the `⋯` menu)
