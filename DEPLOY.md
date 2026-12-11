# Production Deployment Guide (Netlify Frontend + Render Backend)

Phase 1 stays strictly signal-only (`EXECUTION_ENABLED=false`). Keep secrets in Render/Netlify environment variables — never commit `.env`.

---

## 1. Deploy Backend (`Server/`) to Render

1. Create a **New Web Service** on [Render](https://render.com) connected to `Gnanavinith/vinith-nifty50` (or use **New Blueprint** to pick up [render.yaml](render.yaml) automatically).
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
   - `BROKER_API_KEY` = *(from `Server/nifty_engine/.env`)*
   - `BROKER_API_SECRET` = *(from `Server/nifty_engine/.env`)*
   - `BROKER_ACCESS_TOKEN` = *(optional if key/secret token exchange is enabled)*
   - `TELEGRAM_BOT_TOKEN` = *(from `Server/nifty_engine/.env`)*
   - `TELEGRAM_CHAT_ID` = `1087412874,-1005950935057` *(DM + group; open subscriptions also auto-save to MongoDB)*
   - `MONGODB_URI` = *(your `mongodb+srv://...` connection string — without any `MONGO_URI=` prefix)*
   - `MONGODB_DB_NAME` = `nifty50`
   - `MONGODB_NIFTY_SIGNALS_COLLECTION` = `nifty50_signals`
   - `MONGODB_NIFTY_TRADES_COLLECTION` = `nifty50_trades`
   - `MONGODB_NIFTY_EQUITY_COLLECTION` = `nifty50_equity_logs`
   - `MONGODB_NIFTY_SUBSCRIBERS_COLLECTION` = `nifty50_telegram_subscribers`
   - `CORS_ORIGIN_REGEX` = `^https://.*\.(netlify\.app|vercel\.app)$`
   - Optional (for a custom domain): `CORS_ORIGINS` = `https://yourdomain.com`
4. Verify `/health` returns `200 OK` and copy your Render URL (e.g. `https://nifty50-signal-engine.onrender.com`).

> **Note for Render Free Tier**: Free web services spin down after 15 minutes of inactivity. Point UptimeRobot or cron-job.org (`GET` or `HEAD /health` every 5–10 minutes during `09:15–15:30 IST`) to keep scanning awake during NSE hours.

---

## 2. Deploy Frontend (`Client/`) to Netlify

1. Log in to [Netlify](https://app.netlify.com) -> **Add new site** -> **Import an existing project** -> choose `Gnanavinith/vinith-nifty50`.
2. [netlify.toml](netlify.toml) sets the build automatically:
   - **Base directory**: `Client`
   - **Build command**: `npm run build`
   - **Publish directory**: `Client/dist` *(displayed relative to base as `dist`)*
3. Add **Environment Variable** in **Site configuration -> Environment variables**:
   - `VITE_API_BASE` = `https://<your-render-service>.onrender.com` *(no trailing slash)*
4. Click **Deploy site** (or **Trigger deploy -> Clear cache and deploy site** after adding `VITE_API_BASE`).
5. Open your `https://<site-name>.netlify.app` URL and test **Scan now** + **Test Telegram**.
