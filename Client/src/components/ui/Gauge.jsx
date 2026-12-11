import { fmtPoints } from "../../utils/formatters.js";

export default function Gauge({ signal, currentPrice }) {
  if (!signal) {
    return (
      <div className="rounded-[8px] border border-[var(--border)] bg-[var(--surface-2)] p-3 space-y-2.5 min-h-[108px] flex flex-col justify-between">
        <div className="flex flex-wrap items-center justify-between gap-2 text-[0.75rem]">
          <span className="font-medium text-[var(--text-muted)]">SIGNAL PRICE LADDER</span>
          <span className="font-mono text-[var(--text-muted)] tabular-nums">
            {currentPrice > 0 ? `LIVE ${fmtPoints(currentPrice)}` : "LIVE —"}
          </span>
        </div>
        <div className="h-8 flex items-center">
          <div className="w-full h-1.5 rounded-full bg-[var(--border)]" />
        </div>
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 font-mono text-[0.75rem] text-[var(--text-muted)]">
          <div className="rounded-[6px] bg-[var(--surface)] px-2.5 py-1 border border-[var(--border)]">SL —</div>
          <div className="rounded-[6px] bg-[var(--surface)] px-2.5 py-1 border border-[var(--border)]">ENTRY —</div>
          <div className="rounded-[6px] bg-[var(--surface)] px-2.5 py-1 border border-[var(--border)]">TP1 —</div>
          <div className="rounded-[6px] bg-[var(--surface)] px-2.5 py-1 border border-[var(--border)]">TP2 —</div>
        </div>
      </div>
    );
  }

  const sl = Number(signal.sl || 0);
  const entry = Number(signal.entry || 0);
  const tp1 = Number(signal.tp1 || 0);
  const tp2 = Number(signal.tp2 || tp1 || 0);
  const spot = Number(currentPrice || 0);

  const pts = [sl, entry, tp1, tp2, spot].filter((v) => Number.isFinite(v) && v > 0);
  if (pts.length < 2) return null;

  const minP = Math.min(...pts);
  const maxP = Math.max(...pts);
  const span = Math.max(1, maxP - minP);
  const pct = (v) => Math.max(2, Math.min(98, ((v - minP) / span) * 100));

  const nodes = [
    { key: "SL", value: sl, dot: "bg-[var(--short)]", txt: "text-[var(--short-text)]" },
    { key: "ENTRY", value: entry, dot: "bg-[var(--primary)]", txt: "text-[var(--primary)]" },
    { key: "TP1", value: tp1, dot: "bg-[var(--long)]", txt: "text-[var(--long-text)]" },
    { key: "TP2", value: tp2, dot: "bg-[var(--long)]", txt: "text-[var(--long-text)]" },
  ].filter((n) => n.value > 0);

  return (
    <div className="rounded-[8px] border border-[var(--border)] bg-[var(--surface-2)] p-3 space-y-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2 text-[0.75rem]">
        <span className="font-medium text-[var(--text-muted)]">SIGNAL PRICE LADDER</span>
        {spot > 0 && (
          <span className="font-mono font-medium text-[var(--text)] tabular-nums">
            LIVE {fmtPoints(spot)}
          </span>
        )}
      </div>

      <div
        className="relative h-8 flex items-center"
        role="img"
        aria-label="Signal SL, Entry, TP1, TP2, and Live Price gauge"
      >
        <div className="w-full h-1.5 rounded-full bg-[var(--border)] relative">
          {nodes.map((n) => (
            <div
              key={n.key}
              className="absolute top-1/2 -translate-y-1/2 -translate-x-1/2"
              style={{ left: `${pct(n.value)}%` }}
              title={`${n.key}: ${fmtPoints(n.value)}`}
            >
              <span className={`block w-3 h-3 rounded-full border-2 border-[var(--surface)] ${n.dot}`} />
            </div>
          ))}
          {spot > 0 && (
            <div
              className="absolute -top-2 -bottom-2 -translate-x-1/2 w-0.5 bg-[var(--text)]"
              style={{ left: `${pct(spot)}%` }}
              title={`Live price: ${fmtPoints(spot)}`}
            />
          )}
        </div>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 font-mono text-[0.75rem] tabular-nums">
        {nodes.map((n) => (
          <div
            key={n.key}
            className="flex items-center justify-between sm:justify-start gap-1.5 rounded-[6px] bg-[var(--surface)] px-2.5 py-1 border border-[var(--border)]"
          >
            <span className="text-[var(--text-muted)]">{n.key}:</span>
            <span className={`font-semibold ${n.txt}`}>{fmtPoints(n.value)}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
