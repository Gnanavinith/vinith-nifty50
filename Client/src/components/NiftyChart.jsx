import { memo, useEffect, useMemo, useRef, useState } from "react";
import {
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  HistogramSeries,
  LineSeries,
  LineStyle,
  TickMarkType,
  createChart,
  createSeriesMarkers,
} from "lightweight-charts";
import Badge from "./ui/Badge.jsx";
import Card from "./ui/Card.jsx";
import EmptyState from "./ui/EmptyState.jsx";
import { Skeleton } from "./ui/Skeleton.jsx";
import { fmtPoints } from "../utils/formatters.js";

const TIMEFRAMES = [
  { id: "5m", label: "5m" },
  { id: "15m", label: "15m" },
  { id: "1h", label: "1H" },
  { id: "1d", label: "1D" },
];

const OVERLAYS = [
  { key: "ema9", label: "EMA 9", color: "#2457F5", style: LineStyle.Solid },
  { key: "ema21", label: "EMA 21", color: "#D97706", style: LineStyle.Solid },
  { key: "ema50", label: "EMA 50", color: "#7C3AED", style: LineStyle.Solid },
  { key: "supertrend", label: "Supertrend (10,3)", color: "#0F9D6B", style: LineStyle.Dashed },
  { key: "vwap", label: "VWAP", color: "#DB2777", style: LineStyle.Solid },
];

const STRATEGY_SHORT = {
  harmonic_smc: "HARM",
  orb: "ORB",
  vwap_ema: "VWAP",
  supertrend_rsi: "ST",
  pdh_pdl: "PDH/L",
  btst: "BTST",
};

function getCssVar(name, fallback) {
  if (typeof window === "undefined") return fallback;
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v || fallback;
}

function toUnixSec(val) {
  if (typeof val === "number") return Number.isFinite(val) ? Math.floor(val) : NaN;
  const ms = new Date(val).getTime();
  return Number.isFinite(ms) ? Math.floor(ms / 1000) : NaN;
}

function fmtIstTick(unixSec, tickMarkType) {
  const d = new Date(Number(unixSec) * 1000);
  if (Number.isNaN(d.getTime())) return "";
  if (tickMarkType === TickMarkType.Year) {
    return d.toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata", year: "2-digit" });
  }
  if (tickMarkType === TickMarkType.Month) {
    return d.toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata", month: "short" });
  }
  if (tickMarkType === TickMarkType.DayOfMonth) {
    return d.toLocaleDateString("en-IN", {
      timeZone: "Asia/Kolkata",
      day: "2-digit",
      month: "short",
    });
  }
  return d.toLocaleTimeString("en-IN", {
    timeZone: "Asia/Kolkata",
    hour12: false,
    hour: "2-digit",
    minute: "2-digit",
  });
}

function fmtIstTooltip(unixSec) {
  const d = new Date(Number(unixSec) * 1000);
  if (Number.isNaN(d.getTime())) return "";
  return (
    d.toLocaleString("en-IN", {
      timeZone: "Asia/Kolkata",
      hour12: false,
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    }) + " IST"
  );
}

function sourceBadgeText(dataSource, isDemo) {
  if (isDemo) return "Source: Synthetic Demo";
  const src = String(dataSource || "").toUpperCase();
  if (src === "GROWW") return "Source: Groww";
  if (src === "YAHOO_NSEI") return "Source: NSE ^NSEI (delayed)";
  return `Source: ${src || "NSE Cache"}`;
}

function NiftyChart({
  candles = [],
  signals = [],
  timeframe = "5m",
  isDemo = false,
  dataSource = "YAHOO_NSEI",
  marketOpen = false,
  loading = false,
  error = "",
  activeSignal = null,
  themeMode = "light",
  onTimeframeChange,
  onToggleDemo,
  onRetry,
}) {
  const containerRef = useRef(null);
  const chartRef = useRef(null);
  const seriesRef = useRef({});
  const markersPluginRef = useRef(null);
  const priceLinesRef = useRef([]);
  const syncMetaRef = useRef(null);

  const [fullscreen, setFullscreen] = useState(false);
  const [hoverBar, setHoverBar] = useState(null);
  const [visible, setVisible] = useState({
    ema9: true,
    ema21: true,
    ema50: true,
    supertrend: true,
    vwap: true,
  });

  // Strictly deduplicate & ascending sort by UTC unix seconds
  const normalized = useMemo(() => {
    const byTime = new Map();
    for (const c of candles) {
      const sec = toUnixSec(c.timestamp ?? c.time);
      if (!Number.isFinite(sec) || sec <= 0) continue;
      byTime.set(sec, { ...c, timeSec: sec });
    }
    return Array.from(byTime.values()).sort((a, b) => a.timeSec - b.timeSec);
  }, [candles]);

  const byTimeLookup = useMemo(() => {
    const m = new Map();
    for (const c of normalized) m.set(c.timeSec, c);
    return m;
  }, [normalized]);

  // Create chart instance + explicit ResizeObserver when chart mounts
  useEffect(() => {
    const el = containerRef.current;
    if (!el || !normalized.length) return undefined;

    const surface = getCssVar("--surface", "#FFFFFF");
    const border = getCssVar("--border", "#E3E6EB");
    const textColor = getCssVar("--text-muted", "#5B6472");
    const bull = getCssVar("--long", "#0F9D6B");
    const bear = getCssVar("--short", "#D93B4A");

    const rect = el.getBoundingClientRect();
    const chart = createChart(el, {
      width: Math.max(280, Math.floor(rect.width)),
      height: Math.max(300, Math.floor(rect.height)),
      layout: {
        background: { type: ColorType.Solid, color: surface },
        textColor,
        fontFamily: "var(--font-mono)",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: border, style: LineStyle.Dotted },
        horzLines: { color: border, style: LineStyle.Dotted },
      },
      crosshair: {
        mode: CrosshairMode.Normal,
      },
      handleScroll: {
        mouseWheel: true,
        pressedMouseMove: true,
        horzTouchDrag: true,
        vertTouchDrag: false,
      },
      handleScale: {
        axisPressedMouseMove: true,
        mouseWheel: true,
        pinch: true,
      },
      rightPriceScale: {
        borderColor: border,
        scaleMargins: { top: 0.08, bottom: 0.2 },
      },
      timeScale: {
        borderColor: border,
        timeVisible: true,
        secondsVisible: false,
        rightOffset: 3,
        tickMarkFormatter: (time, tickMarkType) => fmtIstTick(time, tickMarkType),
      },
      localization: {
        timeFormatter: (time) => fmtIstTooltip(time),
      },
    });

    const candleSeries = chart.addSeries(CandlestickSeries, {
      upColor: bull,
      downColor: bear,
      borderVisible: false,
      wickUpColor: bull,
      wickDownColor: bear,
    });

    // Volume histogram at bottom of main pane
    const volumeSeries = chart.addSeries(HistogramSeries, {
      priceFormat: { type: "volume" },
      priceScaleId: "volume",
      lastValueVisible: false,
      priceLineVisible: false,
    });
    chart.priceScale("volume").applyOptions({
      scaleMargins: { top: 0.82, bottom: 0 },
    });

    const overlaySeries = {};
    for (const ov of OVERLAYS) {
      overlaySeries[ov.key] = chart.addSeries(LineSeries, {
        color: ov.color,
        lineWidth: 1.5,
        lineStyle: ov.style,
        priceLineVisible: false,
        lastValueVisible: false,
        visible: visible[ov.key],
      });
    }

    // Separate RSI(14) pane below price pane with 70 / 30 levels
    const rsiPane = chart.addPane();
    rsiPane.setHeight(window.innerWidth < 640 ? 74 : 96);
    const rsiSeries = rsiPane.addSeries(LineSeries, {
      color: "#7C3AED",
      lineWidth: 1.75,
      priceLineVisible: false,
      lastValueVisible: true,
    });
    rsiSeries.createPriceLine({
      price: 70,
      color: bear,
      lineWidth: 1,
      lineStyle: LineStyle.Dashed,
      axisLabelVisible: true,
      title: "",
    });
    rsiSeries.createPriceLine({
      price: 30,
      color: bull,
      lineWidth: 1,
      lineStyle: LineStyle.Dashed,
      axisLabelVisible: true,
      title: "",
    });

    const markersPlugin = createSeriesMarkers(candleSeries, []);

    chart.subscribeCrosshairMove((param) => {
      if (!param || !param.time) {
        setHoverBar(null);
        return;
      }
      setHoverBar(byTimeLookup.get(Number(param.time)) || null);
    });

    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const w = Math.floor(entry.contentRect.width);
        const h = Math.floor(entry.contentRect.height);
        if (w > 0 && h > 0) {
          chart.applyOptions({ width: w, height: h });
        }
      }
    });
    ro.observe(el);

    chartRef.current = chart;
    seriesRef.current = { candleSeries, volumeSeries, overlaySeries, rsiSeries };
    markersPluginRef.current = markersPlugin;
    syncMetaRef.current = null;

    return () => {
      ro.disconnect();
      chart.remove();
      chartRef.current = null;
      seriesRef.current = {};
      markersPluginRef.current = null;
      priceLinesRef.current = [];
      syncMetaRef.current = null;
    };
    // Rebuild cleanly only on theme or empty<->ready transitions
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [themeMode, normalized.length > 0]);

  // Apply candle/indicator/volume data using series.update() for incremental live bars
  useEffect(() => {
    const { candleSeries, volumeSeries, overlaySeries, rsiSeries } = seriesRef.current;
    if (!candleSeries || !normalized.length) return;

    const bullVol = "rgba(15, 157, 107, 0.32)";
    const bearVol = "rgba(217, 59, 74, 0.32)";

    const prev = syncMetaRef.current;
    const firstSec = normalized[0].timeSec;
    const lastSec = normalized[normalized.length - 1].timeSec;
    const canIncrementalUpdate =
      prev &&
      prev.timeframe === timeframe &&
      prev.isDemo === isDemo &&
      prev.firstSec === firstSec &&
      normalized.length >= prev.count &&
      normalized.length - prev.count <= 2 &&
      lastSec >= prev.lastSec;

    if (canIncrementalUpdate) {
      // Update modified last candle + any newly closed candles via series.update()
      const startIdx = Math.max(0, prev.count - 1);
      for (let i = startIdx; i < normalized.length; i += 1) {
        const c = normalized[i];
        candleSeries.update({
          time: c.timeSec,
          open: c.open,
          high: c.high,
          low: c.low,
          close: c.close,
        });
        if (volumeSeries) {
          volumeSeries.update({
            time: c.timeSec,
            value: Number(c.volume || 0),
            color: c.close >= c.open ? bullVol : bearVol,
          });
        }
        for (const ov of OVERLAYS) {
          if (c[ov.key] != null) {
            overlaySeries?.[ov.key]?.update({ time: c.timeSec, value: c[ov.key] });
          }
        }
        if (rsiSeries && c.rsi != null) {
          rsiSeries.update({ time: c.timeSec, value: c.rsi });
        }
      }
    } else {
      candleSeries.setData(
        normalized.map((c) => ({
          time: c.timeSec,
          open: c.open,
          high: c.high,
          low: c.low,
          close: c.close,
        }))
      );

      if (volumeSeries) {
        volumeSeries.setData(
          normalized.map((c) => ({
            time: c.timeSec,
            value: Number(c.volume || 0),
            color: c.close >= c.open ? bullVol : bearVol,
          }))
        );
      }

      for (const ov of OVERLAYS) {
        const s = overlaySeries?.[ov.key];
        if (!s) continue;
        s.applyOptions({ visible: visible[ov.key] });
        s.setData(
          normalized
            .filter((c) => c[ov.key] != null)
            .map((c) => ({ time: c.timeSec, value: c[ov.key] }))
        );
      }

      if (rsiSeries) {
        rsiSeries.setData(
          normalized
            .filter((c) => c.rsi != null)
            .map((c) => ({ time: c.timeSec, value: c.rsi }))
        );
      }

      chartRef.current?.timeScale().fitContent();
    }

    syncMetaRef.current = {
      timeframe,
      isDemo,
      firstSec,
      lastSec,
      count: normalized.length,
    };
  }, [normalized, timeframe, isDemo, visible]);

  // Toggle overlay series visibility without reloading data
  useEffect(() => {
    const { overlaySeries } = seriesRef.current;
    if (!overlaySeries) return;
    for (const ov of OVERLAYS) {
      overlaySeries[ov.key]?.applyOptions({ visible: visible[ov.key] });
    }
  }, [visible]);

  // Update signal markers (arrows on historical/active signal candles)
  useEffect(() => {
    const plugin = markersPluginRef.current;
    if (!plugin || !normalized.length) return;

    const minTime = normalized[0].timeSec;
    const maxTime = normalized[normalized.length - 1].timeSec;
    const bull = getCssVar("--long", "#0F9D6B");
    const bear = getCssVar("--short", "#D93B4A");

    const markers = [];
    for (const sig of signals) {
      const sigSec = toUnixSec(sig.created_at || sig.candle_ts);
      if (!Number.isFinite(sigSec) || sigSec < minTime - 86400 || sigSec > maxTime + 3600) continue;

      // Snap signal timestamp to the matching or latest candle at or before sigSec
      let match = normalized[0];
      for (const bar of normalized) {
        if (bar.timeSec <= sigSec) match = bar;
        else break;
      }
      if (!match) continue;

      const isLong = ["BUY", "LONG"].includes(String(sig.direction || "").toUpperCase());
      const tag = STRATEGY_SHORT[sig.strategy] || String(sig.strategy || "").slice(0, 4).toUpperCase();
      markers.push({
        time: match.timeSec,
        position: isLong ? "belowBar" : "aboveBar",
        color: isLong ? bull : bear,
        shape: isLong ? "arrowUp" : "arrowDown",
        text: tag,
      });
    }

    markers.sort((a, b) => a.time - b.time);
    plugin.setMarkers(markers);
  }, [signals, normalized]);

  // Draw active signal horizontal price lines (Entry / SL / TP1 / TP2)
  useEffect(() => {
    const { candleSeries } = seriesRef.current;
    if (!candleSeries) return;
    for (const line of priceLinesRef.current) {
      try {
        candleSeries.removePriceLine(line);
      } catch {
        /* noop */
      }
    }
    priceLinesRef.current = [];
    if (!activeSignal) return;

    const specs = [
      { price: Number(activeSignal.entry), color: "#2457F5", title: "ENTRY" },
      { price: Number(activeSignal.effective_sl ?? activeSignal.sl), color: "#D93B4A", title: "SL" },
      { price: Number(activeSignal.tp1), color: "#0F9D6B", title: "TP1" },
      { price: Number(activeSignal.tp2), color: "#0F9D6B", title: "TP2" },
    ].filter((s) => Number.isFinite(s.price) && s.price > 0);

    for (const sp of specs) {
      priceLinesRef.current.push(
        candleSeries.createPriceLine({
          price: sp.price,
          color: sp.color,
          lineWidth: 1.5,
          lineStyle: LineStyle.Dashed,
          axisLabelVisible: true,
          title: sp.title,
        })
      );
    }
  }, [activeSignal, normalized.length]);

  const activeBar = hoverBar || (normalized.length ? normalized[normalized.length - 1] : null);
  const chartHeight = fullscreen
    ? "h-[76dvh]"
    : "h-[320px] sm:h-[420px] lg:h-[460px]";

  const srcText = sourceBadgeText(dataSource, isDemo);

  return (
    <Card
      className={`flex flex-col space-y-3 ${
        fullscreen ? "fixed inset-3 z-50 overflow-y-auto shadow-[var(--shadow-md)]" : ""
      }`}
    >
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-[var(--border)]">
        <div className="space-y-1 min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-[1.125rem] font-semibold text-[var(--text)]">
              Live Market Structure Chart
            </h2>
            <Badge tone={isDemo ? "warn" : dataSource === "GROWW" ? "long" : "neutral"}>
              {srcText}
            </Badge>
            {!isDemo && (
              <Badge tone={marketOpen ? "long" : "muted"}>
                {marketOpen ? "Live · Scanning" : "Market closed"}
              </Badge>
            )}
          </div>
          <p className="text-[0.75rem] text-[var(--text-muted)]">
            Engine candles in IST (09:15–15:30) with EMA 9/21/50, Supertrend, VWAP, Volume &amp; RSI(14)
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center overflow-x-auto max-w-full rounded-[8px] border border-[var(--border)] bg-[var(--surface-2)] p-0.5">
            {TIMEFRAMES.map((tf) => (
              <button
                key={tf.id}
                type="button"
                onClick={() => onTimeframeChange(tf.id)}
                className={`min-h-[40px] min-w-[44px] px-2.5 text-[0.75rem] font-mono font-medium rounded-[6px] cursor-pointer transition-colors ${
                  timeframe === tf.id
                    ? "bg-[var(--primary)] text-[var(--primary-fg)]"
                    : "text-[var(--text-muted)] hover:text-[var(--text)]"
                }`}
              >
                {tf.label}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={() => setFullscreen((f) => !f)}
            aria-label={fullscreen ? "Exit chart fullscreen" : "Open chart fullscreen"}
            className="min-h-[44px] px-3 rounded-[8px] border border-[var(--border)] bg-[var(--surface-2)] text-[var(--text)] text-[0.75rem] font-medium hover:bg-[var(--border)]/50 cursor-pointer"
          >
            {fullscreen ? "Exit Full" : "Fullscreen"}
          </button>

          <label className="inline-flex items-center gap-1.5 min-h-[44px] rounded-[8px] border border-[var(--border)] bg-[var(--surface-2)] px-2.5 text-[0.75rem] text-[var(--text-muted)] cursor-pointer">
            <input
              type="checkbox"
              checked={isDemo}
              onChange={(e) => onToggleDemo(e.target.checked)}
            />
            <span>Demo</span>
          </label>
        </div>
      </div>

      {/* Indicator Legend Toggle Chips */}
      <div className="flex flex-wrap items-center gap-2">
        {OVERLAYS.map((ov) => {
          const on = visible[ov.key];
          return (
            <button
              key={ov.key}
              type="button"
              onClick={() => setVisible((prev) => ({ ...prev, [ov.key]: !prev[ov.key] }))}
              aria-pressed={on}
              className={`inline-flex items-center gap-1.5 min-h-[34px] rounded-full border px-2.5 text-[0.75rem] font-medium cursor-pointer transition-opacity ${
                on
                  ? "border-[var(--border)] bg-[var(--surface-2)] text-[var(--text)]"
                  : "border-[var(--border)] bg-[var(--surface)] text-[var(--text-muted)] opacity-55"
              }`}
            >
              <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ background: ov.color }} />
              <span>{ov.label}</span>
            </button>
          );
        })}
      </div>

      {/* Crosshair / Latest Bar Readout */}
      <div className="rounded-[8px] border border-[var(--border)] bg-[var(--surface-2)]/70 px-3 py-2 font-mono text-[0.75rem] text-[var(--text-muted)] flex flex-wrap gap-x-3 gap-y-1 tabular-nums">
        {activeBar ? (
          <>
            <span className="font-semibold text-[var(--text)]">{activeBar.label}</span>
            <span>O: <b className="text-[var(--text)]">{fmtPoints(activeBar.open)}</b></span>
            <span>H: <b className="text-[var(--text)]">{fmtPoints(activeBar.high)}</b></span>
            <span>L: <b className="text-[var(--text)]">{fmtPoints(activeBar.low)}</b></span>
            <span>C: <b className="text-[var(--text)]">{fmtPoints(activeBar.close)}</b></span>
            <span>EMA9: {fmtPoints(activeBar.ema9)}</span>
            <span>EMA21: {fmtPoints(activeBar.ema21)}</span>
            <span>ST: {fmtPoints(activeBar.supertrend)}</span>
            <span>RSI(14): <b className="text-[var(--text)]">{activeBar.rsi}</b></span>
            {activeBar.vwap != null && <span>VWAP: {fmtPoints(activeBar.vwap)}</span>}
          </>
        ) : loading ? (
          <span>Loading NIFTY 50 candles…</span>
        ) : (
          <span>No candle data — feed unavailable</span>
        )}
      </div>

      {activeSignal && (
        <div className="rounded-[8px] border border-[var(--border)] bg-[var(--surface-2)] px-3 py-2 flex flex-wrap items-center gap-x-5 gap-y-1.5 font-mono text-[0.75rem] tabular-nums">
          <span className="font-semibold text-[var(--text)]">Signal Overlay Levels:</span>
          <span className="text-[var(--primary)]">Entry {fmtPoints(activeSignal.entry)}</span>
          <span className="text-[var(--short-text)]">
            SL {fmtPoints(activeSignal.effective_sl ?? activeSignal.sl)}
          </span>
          <span className="text-[var(--long-text)]">TP1 {fmtPoints(activeSignal.tp1)}</span>
          <span className="text-[var(--long-text)]">TP2 {fmtPoints(activeSignal.tp2)}</span>
        </div>
      )}

      {loading && !normalized.length ? (
        <div className={`w-full ${chartHeight} rounded-[8px] border border-[var(--border)] bg-[var(--surface)] p-4 flex flex-col justify-between`}>
          <Skeleton className="h-5 w-40" />
          <Skeleton className="h-[68%] w-full" />
          <Skeleton className="h-16 w-full" />
        </div>
      ) : !normalized.length ? (
        <EmptyState
          title="No candle data — feed unavailable"
          description={
            error ||
            "Could not load NIFTY 50 candles from live feed or local cache. Retry or preview synthetic demo candles."
          }
          action={
            <div className="flex flex-wrap items-center justify-center gap-2">
              {onRetry && (
                <button
                  type="button"
                  onClick={onRetry}
                  className="min-h-[44px] rounded-[10px] border border-[var(--border)] bg-[var(--surface-2)] text-[var(--text)] px-4 text-[0.875rem] font-medium cursor-pointer"
                >
                  Retry feed
                </button>
              )}
              <button
                type="button"
                onClick={() => onToggleDemo(true)}
                className="min-h-[44px] rounded-[10px] bg-[var(--primary)] text-[var(--primary-fg)] px-4 text-[0.875rem] font-medium cursor-pointer"
              >
                Load Demo NIFTY 50 Candles
              </button>
            </div>
          }
        />
      ) : (
        <div
          ref={containerRef}
          className={`relative w-full ${chartHeight} rounded-[8px] overflow-hidden border border-[var(--border)] bg-[var(--surface)]`}
        />
      )}
    </Card>
  );
}

export default memo(NiftyChart);
