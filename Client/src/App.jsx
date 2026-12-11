import { useCallback, useEffect, useMemo, useState } from "react";
import { fetchCandles, fetchOverview, runBacktest, testTelegram } from "./api/client.js";
import BacktestPanel from "./components/BacktestPanel.jsx";
import HeroStatusCard from "./components/HeroStatusCard.jsx";
import Navbar from "./components/Navbar.jsx";
import PerformanceCharts from "./components/PerformanceCharts.jsx";
import SignalLedger from "./components/SignalLedger.jsx";
import StatsPanel from "./components/StatsPanel.jsx";
import StrategyMatrix from "./components/StrategyMatrix.jsx";
import NiftyChart from "./components/NiftyChart.jsx";
import Badge from "./components/ui/Badge.jsx";
import StatCard, { MiniSparkline } from "./components/ui/StatCard.jsx";
import {
  computeStrategyBuckets,
  fmtINR,
  fmtPoints,
  fmtTimeIST,
  isNseMarketOpen,
} from "./utils/formatters.js";

const TABS = [
  { id: "overview", label: "Overview", short: "Overview" },
  { id: "signals", label: "Signals", short: "Signals" },
  { id: "stats", label: "Stats", short: "Stats" },
  { id: "backtest", label: "Backtest", short: "Backtest" },
];

export default function App() {
  const [activeTab, setActiveTab] = useState("overview");
  const [theme, setTheme] = useState(() => {
    try {
      return localStorage.getItem("nifty_ui_theme") || "light";
    } catch {
      return "light";
    }
  });

  const [overview, setOverview] = useState(null);
  const [candlesData, setCandlesData] = useState({
    candles: [],
    bias: "NEUTRAL",
    is_demo: false,
    data_source: "CACHE",
    live_quote: null,
    broker_warning: null,
  });
  const [timeframe, setTimeframe] = useState("5m");
  const [useDemoChart, setUseDemoChart] = useState(false);
  const [strategyFilter, setStrategyFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [useDemoBt, setUseDemoBt] = useState(false);
  const [btReport, setBtReport] = useState(null);
  const [btRunning, setBtRunning] = useState(false);
  const [tgTesting, setTgTesting] = useState(false);
  const [tgStatus, setTgStatus] = useState(null);
  const [bannerDismissed, setBannerDismissed] = useState(false);
  const [loading, setLoading] = useState(true);
  const [scanning, setScanning] = useState(false);
  const [error, setError] = useState("");
  const [lastUpdatedMs, setLastUpdatedMs] = useState(() => Date.now());
  const [secondsAgo, setSecondsAgo] = useState(0);

  useEffect(() => {
    const root = document.documentElement;
    if (theme === "dark") root.setAttribute("data-theme", "dark");
    else root.setAttribute("data-theme", "light");
    try {
      localStorage.setItem("nifty_ui_theme", theme);
    } catch {
      /* noop */
    }
  }, [theme]);

  const loadAll = useCallback(
    async (manual = false) => {
      if (manual) setScanning(true);
      try {
        const [ov, cd] = await Promise.all([
          fetchOverview({ strategy: strategyFilter, status: statusFilter }),
          fetchCandles({ timeframe, limit: 110, demo: useDemoChart }),
        ]);
        setOverview(ov);
        setCandlesData(cd);
        setError("");
        setLastUpdatedMs(Date.now());
        setSecondsAgo(0);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load engine data");
      } finally {
        setLoading(false);
        setScanning(false);
      }
    },
    [strategyFilter, statusFilter, timeframe, useDemoChart]
  );

  const [marketOpen, setMarketOpen] = useState(() => isNseMarketOpen());

  useEffect(() => {
    loadAll(false);
    // Poll every 8s ONLY during NSE market hours (09:15–15:30 IST, Mon–Fri)
    const pollId = setInterval(() => {
      const open = isNseMarketOpen();
      setMarketOpen(open);
      if (open) {
        loadAll(false);
      }
    }, 8000);
    return () => clearInterval(pollId);
  }, [loadAll]);

  useEffect(() => {
    const id = setInterval(() => {
      setSecondsAgo(Math.max(0, Math.floor((Date.now() - lastUpdatedMs) / 1000)));
    }, 1000);
    return () => clearInterval(id);
  }, [lastUpdatedMs]);

  const handleRunBacktest = async () => {
    setBtRunning(true);
    try {
      const rep = await runBacktest({ useDemo: useDemoBt, days: 12 });
      setBtReport(rep);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Backtest failed");
    } finally {
      setBtRunning(false);
    }
  };

  const handleTestTelegram = async () => {
    setTgTesting(true);
    try {
      const res = await testTelegram();
      setTgStatus(res);
      if (res.ok) loadAll(false);
    } catch (err) {
      setTgStatus({
        ok: false,
        message: err instanceof Error ? err.message : "Telegram test failed",
      });
    } finally {
      setTgTesting(false);
    }
  };

  const signals = overview?.signals || [];
  const buckets = useMemo(() => computeStrategyBuckets(signals), [signals]);
  const candles = candlesData.candles || [];
  const sparkValues = useMemo(() => candles.slice(-30).map((c) => c.close), [candles]);

  const liveQuote = candlesData.live_quote || overview?.live_quote || null;
  const livePrice = liveQuote?.ltp ?? (candles.length ? candles[candles.length - 1].close : null);
  const activeSource = candlesData.data_source || overview?.data_source || "CACHE";
  const brokerWarning = candlesData.broker_warning || overview?.broker_warning;
  const bias = candlesData.bias || overview?.engine?.last_bias || "NEUTRAL";

  const biasTone = bias === "BULLISH" ? "long" : bias === "BEARISH" ? "short" : "muted";
  const dr = overview?.daily_risk || {
    signals_emitted: 0,
    max_signals_per_day: 2,
    stop_outs: 0,
    max_stop_outs_per_day: 2,
    realized_pnl_inr: 0,
  };

  const priceSub =
    liveQuote?.change != null
      ? `${liveQuote.change >= 0 ? "+" : ""}${liveQuote.change.toFixed(2)} (${
          liveQuote.change_pct >= 0 ? "+" : ""
        }${liveQuote.change_pct?.toFixed(2)}%) today`
      : "NIFTY 50 Spot Structure";

  const lastBarText = overview?.engine?.last_candle_ts
    ? `Last bar: ${fmtTimeIST(overview.engine.last_candle_ts)}`
    : candles.length
      ? `Latest bar: ${candles[candles.length - 1].label}`
      : "Waiting for candle close";

  return (
    <div className="min-h-screen flex flex-col bg-[var(--bg)] text-[var(--text)]">
      <Navbar
        tabs={TABS}
        activeTab={activeTab}
        onTab={setActiveTab}
        counts={{ signals: signals.length }}
        liveQuote={liveQuote}
        dataSource={activeSource}
        marketOpen={marketOpen}
        secondsAgo={secondsAgo}
        overview={overview}
        onScan={() => loadAll(true)}
        scanning={scanning}
        onTestTelegram={handleTestTelegram}
        testingTg={tgTesting}
        isDark={theme === "dark"}
        onToggleTheme={() => setTheme((t) => (t === "dark" ? "light" : "dark"))}
      />

      <main className="flex-1 w-full max-w-[1280px] mx-auto px-3 sm:px-4 pt-4 pb-24 md:pb-8 space-y-4">
        {error && (
          <div className="rounded-[12px] border border-[var(--short)]/35 bg-[var(--short-bg)] px-4 py-3 text-[0.875rem] text-[var(--short-text)] flex items-center justify-between gap-3">
            <span>API connection issue: {error}</span>
            <button
              type="button"
              onClick={() => setError("")}
              className="text-[0.75rem] font-semibold underline cursor-pointer shrink-0"
            >
              Dismiss
            </button>
          </div>
        )}

        {tgStatus && (
          <div
            className={`rounded-[12px] border px-4 py-3 text-[0.875rem] flex items-center justify-between gap-3 ${
              tgStatus.ok
                ? "border-[var(--long)]/35 bg-[var(--long-bg)] text-[var(--long-text)]"
                : "border-[var(--warn)]/35 bg-[var(--warn-bg)] text-[var(--warn-text)]"
            }`}
          >
            <span>{tgStatus.message}</span>
            <button
              type="button"
              onClick={() => setTgStatus(null)}
              className="text-[0.75rem] font-semibold underline cursor-pointer shrink-0 min-h-[36px] px-2"
            >
              Dismiss
            </button>
          </div>
        )}

        {/* Compact dismissible feed warning card */}
        {!bannerDismissed && brokerWarning && activeSource === "YAHOO_NSEI" && (
          <div className="rounded-[12px] border border-[var(--warn)]/35 bg-[var(--warn-bg)] px-4 py-2.5 flex items-start sm:items-center justify-between gap-3">
            <div className="min-w-0">
              <div className="text-[0.8125rem] font-medium text-[var(--warn-text)]">
                Using ^NSEI fallback feed — Groww Market Data not enabled (403).
              </div>
              <div className="text-[0.75rem] text-[var(--warn-text)]/80">
                NIFTY 50 spot candles are live via Yahoo ^NSEI; futures VWAP requires Groww Market Data permissions.
              </div>
            </div>
            <button
              type="button"
              onClick={() => setBannerDismissed(true)}
              className="text-[0.75rem] font-semibold text-[var(--warn-text)] hover:underline cursor-pointer shrink-0 min-h-[36px] px-2"
            >
              Dismiss
            </button>
          </div>
        )}

        {activeTab === "overview" && (
          <div className="space-y-4">
            {/* a) Hero Current Status Card */}
            <HeroStatusCard
              loading={loading}
              signals={signals}
              livePrice={livePrice}
              bias={bias}
              lotSize={overview?.lot_size ?? 65}
              buckets={buckets}
            />

            {/* b) 4 KPI Cards */}
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
              <StatCard
                loading={loading && !candles.length}
                label="NIFTY Price"
                value={livePrice != null ? fmtPoints(livePrice) : "—"}
                badge={<Badge tone={biasTone}>1H {bias}</Badge>}
                sparkline={<MiniSparkline values={sparkValues} />}
                sub={priceSub}
              />

              <StatCard
                loading={loading && !overview}
                label="Daily Risk Gate"
                value={`${dr.signals_emitted} / ${dr.max_signals_per_day} signals`}
                badge={
                  <Badge tone={dr.stop_outs >= dr.max_stop_outs_per_day ? "short" : "neutral"}>
                    {dr.stop_outs}/{dr.max_stop_outs_per_day} SL
                  </Badge>
                }
                sub={`Simulated PnL: ${fmtINR(dr.realized_pnl_inr)}`}
              />

              <StatCard
                loading={loading && !overview}
                label="Position Sizing"
                value={`Lot ${overview?.lot_size ?? 65}`}
                badge={<Badge tone="info">0.5% / 1.0%</Badge>}
                sub={`Capital ${fmtINR(overview?.capital ?? 500000, 0)}`}
              />

              <StatCard
                loading={loading && !overview}
                label="Signal Ledger"
                value={`${overview?.engine?.open_signals ?? 0} open · ${signals.length}`}
                badge={<Badge tone="neutral">SQLite</Badge>}
                sub={lastBarText}
              />
            </div>

            {/* c) Strategy Matrix (6) collapsible card */}
            <StrategyMatrix strategies={overview?.strategies || []} overview={overview} />

            {/* d) Cumulative Net Equity (R) + Payoff Histogram (R) */}
            <PerformanceCharts signals={signals} />

            {/* e) Self-Rendered Live NIFTY 50 Chart */}
            <NiftyChart
              candles={candles}
              signals={signals}
              timeframe={timeframe}
              isDemo={Boolean(candlesData.is_demo || useDemoChart)}
              dataSource={activeSource}
              marketOpen={marketOpen}
              loading={loading}
              error={error}
              activeSignal={
                signals.find((s) => ["PENDING", "ACTIVE", "TP1_HIT"].includes(s.status)) || null
              }
              themeMode={theme}
              onTimeframeChange={setTimeframe}
              onToggleDemo={setUseDemoChart}
              onRetry={() => loadAll(true)}
            />
          </div>
        )}

        {activeTab === "signals" && (
          <SignalLedger
            signals={signals}
            strategyFilter={strategyFilter}
            statusFilter={statusFilter}
            onStrategyChange={setStrategyFilter}
            onStatusChange={setStatusFilter}
            onClear={() => {
              setStrategyFilter("");
              setStatusFilter("");
            }}
          />
        )}

        {activeTab === "stats" && <StatsPanel signals={signals} buckets={buckets} />}

        {activeTab === "backtest" && (
          <BacktestPanel
            report={btReport}
            running={btRunning}
            useDemoBt={useDemoBt}
            onToggleDemoBt={setUseDemoBt}
            onRunBacktest={handleRunBacktest}
          />
        )}
      </main>

      <footer className="w-full max-w-[1280px] mx-auto px-3 sm:px-4 pt-3 pb-24 md:pb-6 border-t border-[var(--border)] flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 text-[0.75rem] text-[var(--text-muted)]">
        <span>
          Educational &amp; quantitative research tool only — not investment advice. Past performance
          does not guarantee future results.
        </span>
        <span className="font-mono tabular-nums whitespace-nowrap">
          Last updated {fmtTimeIST(lastUpdatedMs)} IST
        </span>
      </footer>
    </div>
  );
}
