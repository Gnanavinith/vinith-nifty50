import Badge from "./ui/Badge.jsx";
import Card from "./ui/Card.jsx";
import Gauge from "./ui/Gauge.jsx";
import StatusPill from "./ui/StatusPill.jsx";
import { HeroSkeleton } from "./ui/Skeleton.jsx";
import {
  directionMeta,
  fmtDuration,
  fmtINR,
  fmtPct,
  fmtPoints,
  fmtR,
  fmtTimeIST,
} from "../utils/formatters.js";

function deriveHeroState(activeSignal, latestSignal, livePrice, bias, lotSize, loading) {
  if (activeSignal) {
    const isBuy = String(activeSignal.direction).toUpperCase() === "BUY";
    const entry = Number(activeSignal.entry || 0);
    const sl = Number(activeSignal.effective_sl ?? activeSignal.sl ?? 0);
    const tp1 = Number(activeSignal.tp1 || 0);
    const tp2 = Number(activeSignal.tp2 || tp1 || 0);
    const riskDist = Math.abs(entry - Number(activeSignal.sl || sl));
    const spot = Number(livePrice || entry);

    const distSlPct = spot > 0 && sl > 0 ? ((sl - spot) / spot) * 100 : null;
    const distTp1Pct = spot > 0 && tp1 > 0 ? ((tp1 - spot) / spot) * 100 : null;
    const distSlR =
      riskDist > 0 && spot > 0 ? (isBuy ? sl - spot : spot - sl) / riskDist : null;
    const distTp1R =
      riskDist > 0 && spot > 0 ? (isBuy ? tp1 - spot : spot - tp1) / riskDist : null;
    const unrealizedR =
      activeSignal.status === "ACTIVE" && riskDist > 0 && spot > 0
        ? (isBuy ? spot - entry : entry - spot) / riskDist
        : null;

    if (activeSignal.status === "PENDING") {
      const sideVerb = isBuy ? "BUY" : "SELL";
      return {
        signal: activeSignal,
        headline: "Entry pending",
        actionLine: `Watch ${sideVerb} setup at ${fmtPoints(entry)}, stop at ${fmtPoints(sl)}, TP1 at ${fmtPoints(tp1)}.`,
        distSlPct,
        distTp1Pct,
        distSlR,
        distTp1R,
        unrealizedR: 0,
        expiryLabel: "Until TP/SL or X invalidation",
      };
    }

    const actionLine =
      activeSignal.status === "TP1_HIT"
        ? `TP1 reached — book half and move stop to entry (${fmtPoints(entry)}) toward TP2 (${fmtPoints(tp2)}).`
        : `Signal active (${isBuy ? "LONG" : "SHORT"}) — monitor stop at ${fmtPoints(sl)} and TP1 at ${fmtPoints(tp1)}.`;

    return {
      signal: activeSignal,
      headline: isBuy ? "LONG signal active" : "SHORT signal active",
      actionLine,
      distSlPct,
      distTp1Pct,
      distSlR,
      distTp1R,
      unrealizedR,
      expiryLabel: "Active",
    };
  }

  if (latestSignal) {
    const rText = latestSignal.realized_r != null ? ` (${fmtR(latestSignal.realized_r)})` : "";
    return {
      signal: latestSignal,
      headline: "Last trade closed",
      actionLine: `Nothing to do — awaiting next closed-candle confluence setup (${latestSignal.status}${rText}).`,
      distSlPct: null,
      distTp1Pct: null,
      distSlR: null,
      distTp1R: null,
      unrealizedR: latestSignal.realized_r,
      expiryLabel: "Closed",
    };
  }

  return {
    signal: null,
    headline: "Waiting for setup",
    actionLine: loading
      ? "Syncing latest closed 5m / 15m / 1H NIFTY 50 candles."
      : `Nothing to do — monitoring 6 NIFTY 50 strategies on closed candles (1H bias: ${bias || "NEUTRAL"}, lot size: ${lotSize}).`,
    distSlPct: null,
    distTp1Pct: null,
    distSlR: null,
    distTp1R: null,
    unrealizedR: null,
    expiryLabel: "—",
  };
}

export default function HeroStatusCard({
  loading,
  signals = [],
  livePrice,
  bias = "NEUTRAL",
  lotSize = 65,
  buckets = [],
}) {
  if (loading && !signals.length && !livePrice) {
    return <HeroSkeleton />;
  }

  const activeSignal = signals.find((s) => ["PENDING", "ACTIVE", "TP1_HIT"].includes(s.status)) || null;
  const latestSignal = signals[0] || null;
  const state = deriveHeroState(activeSignal, latestSignal, livePrice, bias, lotSize, loading);
  const sig = state.signal;
  const dir = sig ? directionMeta(sig.direction) : null;

  const activeBucket = sig
    ? buckets.find((b) => b.strategy === sig.strategy) || null
    : buckets[0] || null;

  const tiles = [
    {
      label: "Entry",
      val: sig ? fmtPoints(sig.entry) : "—",
      tone: "text-[var(--primary)]",
    },
    {
      label: "Stop Loss",
      val: sig ? fmtPoints(sig.effective_sl ?? sig.sl) : "—",
      tone: "text-[var(--short-text)]",
    },
    {
      label: "TP1",
      val: sig ? fmtPoints(sig.tp1) : "—",
      tone: "text-[var(--long-text)]",
    },
    {
      label: "TP2",
      val: sig ? fmtPoints(sig.tp2) : "—",
      tone: "text-[var(--long-text)]",
    },
    {
      label: "Dist to SL",
      val:
        state.distSlPct != null
          ? `${state.distSlPct >= 0 ? "+" : ""}${state.distSlPct.toFixed(2)}%`
          : "—",
      sub: state.distSlR != null ? fmtR(state.distSlR) : null,
      tone: "text-[var(--short-text)]",
    },
    {
      label: "Dist to TP1",
      val:
        state.distTp1Pct != null
          ? `${state.distTp1Pct >= 0 ? "+" : ""}${state.distTp1Pct.toFixed(2)}%`
          : "—",
      sub: state.distTp1R != null ? fmtR(state.distTp1R) : null,
      tone: "text-[var(--long-text)]",
    },
    {
      label: `Lots (${lotSize} × n)`,
      val: sig ? `${sig.lots} (${sig.lots * (sig.lot_size || lotSize)})` : `0 (${lotSize} unit)`,
      tone: "text-[var(--text)]",
    },
    {
      label: "Realized R / ₹",
      val:
        state.unrealizedR != null
          ? `${fmtR(state.unrealizedR)}${sig?.pnl_inr != null ? ` · ${fmtINR(sig.pnl_inr, 0)}` : ""}`
          : "—",
      tone:
        Number(state.unrealizedR || 0) > 0
          ? "text-[var(--long-text)]"
          : Number(state.unrealizedR || 0) < 0
            ? "text-[var(--short-text)]"
            : "text-[var(--text)]",
    },
    {
      label: "Time to expiry",
      val: state.expiryLabel,
      tone: "text-[var(--text-muted)]",
    },
  ];

  return (
    <Card className="space-y-4">
      <div className="space-y-3 border-b border-[var(--border)] pb-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1.5 min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[0.75rem] font-medium uppercase tracking-wider text-[var(--text-muted)]">
                CURRENT STATUS
              </span>
              <Badge tone="warn">MANUAL ONLY</Badge>
              {sig ? <StatusPill status={sig.status} /> : <Badge tone="muted">Waiting</Badge>}
            </div>

            <h1 className="text-[1.75rem] sm:text-[2.25rem] font-semibold leading-[1.15] text-[var(--text)]">
              {state.headline}
            </h1>

            <p className="text-[0.75rem] text-[var(--text-muted)] font-mono">
              {sig
                ? `${sig.strategy} · NSE · ${sig.timeframe} · ${fmtTimeIST(sig.created_at)}`
                : "6 strategies · NSE 09:15–15:30 IST · 5m / 15m"}
            </p>
          </div>

          {dir && (
            <Badge tone={dir.tone} className="text-[0.8125rem] px-3 py-1">
              {dir.label}
            </Badge>
          )}
        </div>

        <div className="rounded-[8px] border border-[var(--border)] bg-[var(--surface-2)] px-3.5 py-2.5 text-[0.875rem] text-[var(--text)]">
          <span className="font-medium text-[var(--text-muted)]">What to do now: </span>
          <span>{state.actionLine}</span>
        </div>
      </div>

      {/* Price Ladder Gauge */}
      <Gauge signal={sig} currentPrice={livePrice} />

      {/* Stat Tiles Row: 4 cols desktop -> 3 tablet -> 2 mobile */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-2.5">
        {tiles.map((t) => (
          <div
            key={t.label}
            className="rounded-[8px] border border-[var(--border)] bg-[var(--surface-2)]/70 px-3 py-2"
          >
            <div className="text-[0.75rem] text-[var(--text-muted)] truncate">{t.label}</div>
            <div className={`mt-0.5 font-mono text-[0.875rem] font-semibold tabular-nums truncate ${t.tone}`}>
              {t.val}
            </div>
            {t.sub && (
              <div className="font-mono text-[0.75rem] text-[var(--text-muted)] tabular-nums">
                {t.sub}
              </div>
            )}
          </div>
        ))}
      </div>

      {/* Bottom Bucket Stats Strip */}
      <div className="pt-2 border-t border-[var(--border)] flex flex-wrap items-center justify-between gap-2 text-[0.75rem]">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[var(--text-muted)]">
          <span className="font-medium text-[var(--text)]">
            Prior bucket ({activeBucket ? `${activeBucket.strategy} × NSE` : "Strategy × NSE"}):
          </span>
          {activeBucket ? (
            <>
              <span className="font-mono tabular-nums">
                P(win) <b className="text-[var(--text)]">{fmtPct(activeBucket.pMean * 100)}</b>
              </span>
              <span className="font-mono tabular-nums">
                CI [{(activeBucket.ciLo * 100).toFixed(1)}%, {(activeBucket.ciHi * 100).toFixed(1)}%]
              </span>
              <span className="font-mono tabular-nums">
                EV{" "}
                <b className={activeBucket.evR >= 0 ? "text-[var(--long-text)]" : "text-[var(--short-text)]"}>
                  {activeBucket.evR >= 0 ? "+" : ""}
                  {activeBucket.evR.toFixed(3)}R
                </b>
              </span>
              <span className="font-mono tabular-nums">n={activeBucket.closed}</span>
            </>
          ) : (
            <span>No closed trades recorded yet.</span>
          )}
        </div>
        <Badge tone={!activeBucket || activeBucket.insufficient ? "warn" : "long"}>
          {!activeBucket || activeBucket.insufficient ? "insufficient data" : "calibrated"}
        </Badge>
      </div>
    </Card>
  );
}
