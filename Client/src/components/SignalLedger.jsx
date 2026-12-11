import { useEffect, useState } from "react";
import Badge from "./ui/Badge.jsx";
import Card from "./ui/Card.jsx";
import EmptyState from "./ui/EmptyState.jsx";
import StatusPill from "./ui/StatusPill.jsx";
import { directionMeta, downloadCSV, fmtINR, fmtPoints, fmtR, fmtTimeIST } from "../utils/formatters.js";

function SignalDetailDrawer({ signal, onClose }) {
  useEffect(() => {
    if (!signal) return undefined;
    const onKey = (e) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [signal, onClose]);

  if (!signal) return null;
  const dir = directionMeta(signal.direction);

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/40" onClick={onClose} role="presentation">
      <aside
        role="dialog"
        aria-modal="true"
        aria-label="Signal details"
        className="w-full max-w-md bg-[var(--surface)] border-l border-[var(--border)] h-full overflow-y-auto p-5 space-y-4 shadow-[var(--shadow-md)]"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3 border-b border-[var(--border)] pb-3">
          <div>
            <div className="text-[0.75rem] text-[var(--text-muted)] font-mono">{signal.signal_id}</div>
            <h3 className="text-[1.25rem] font-semibold text-[var(--text)] mt-0.5">{signal.strategy}</h3>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="min-w-[44px] min-h-[44px] rounded-[8px] border border-[var(--border)] bg-[var(--surface-2)] text-[var(--text)] text-[0.75rem] font-medium cursor-pointer px-3"
          >
            Close
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={dir.tone}>{dir.label}</Badge>
          <StatusPill status={signal.status} />
          <Badge tone="neutral">{signal.timeframe}</Badge>
          <Badge tone="primary">Score {signal.score}</Badge>
        </div>

        <div className="grid grid-cols-2 gap-2.5 font-mono text-[0.875rem] tabular-nums">
          <div className="rounded-[8px] border border-[var(--border)] bg-[var(--surface-2)] p-3">
            <div className="text-[0.75rem] text-[var(--text-muted)]">Entry</div>
            <div className="font-semibold mt-0.5">{fmtPoints(signal.entry)}</div>
          </div>
          <div className="rounded-[8px] border border-[var(--border)] bg-[var(--surface-2)] p-3">
            <div className="text-[0.75rem] text-[var(--text-muted)]">Stop Loss</div>
            <div className="font-semibold text-[var(--short-text)] mt-0.5">
              {fmtPoints(signal.effective_sl ?? signal.sl)}
            </div>
          </div>
          <div className="rounded-[8px] border border-[var(--border)] bg-[var(--surface-2)] p-3">
            <div className="text-[0.75rem] text-[var(--text-muted)]">TP1</div>
            <div className="font-semibold text-[var(--long-text)] mt-0.5">{fmtPoints(signal.tp1)}</div>
          </div>
          <div className="rounded-[8px] border border-[var(--border)] bg-[var(--surface-2)] p-3">
            <div className="text-[0.75rem] text-[var(--text-muted)]">TP2 (1:{Number(signal.rr_tp2).toFixed(2)})</div>
            <div className="font-semibold text-[var(--long-text)] mt-0.5">{fmtPoints(signal.tp2)}</div>
          </div>
        </div>

        <div className="rounded-[8px] border border-[var(--border)] bg-[var(--surface-2)] p-3 space-y-2 text-[0.875rem]">
          <div className="flex justify-between">
            <span className="text-[var(--text-muted)]">Position Size</span>
            <span className="font-mono font-medium">
              {signal.lots} lot(s) ({signal.lots * (signal.lot_size || 65)} qty)
            </span>
          </div>
          <div className="flex justify-between">
            <span className="text-[var(--text-muted)]">Realized Outcome</span>
            <span className="font-mono font-semibold">
              {signal.realized_r != null
                ? `${fmtR(signal.realized_r)} (${fmtINR(signal.pnl_inr || 0)})`
                : "Open / Pending"}
            </span>
          </div>
          <div className="flex justify-between">
            <span className="text-[var(--text-muted)]">Created (IST)</span>
            <span className="font-mono">{fmtTimeIST(signal.created_at)}</span>
          </div>
        </div>

        {signal.reason && (
          <div className="rounded-[8px] border border-[var(--border)] bg-[var(--surface-2)]/60 p-3 text-[0.8125rem] text-[var(--text-muted)]">
            <div className="text-[0.75rem] font-semibold text-[var(--text)] mb-1">Setup Notes</div>
            {signal.reason}
          </div>
        )}
      </aside>
    </div>
  );
}

export default function SignalLedger({
  signals = [],
  strategyFilter,
  statusFilter,
  onStrategyChange,
  onStatusChange,
  onClear,
}) {
  const [selected, setSelected] = useState(null);

  const exportRows = () => {
    downloadCSV(
      "nifty50_signals.csv",
      signals.map((s) => ({
        signal_id: s.signal_id,
        created_at: s.created_at,
        strategy: s.strategy,
        direction: s.direction,
        timeframe: s.timeframe,
        entry: s.entry,
        sl: s.sl,
        tp1: s.tp1,
        tp2: s.tp2,
        rr_tp2: s.rr_tp2,
        score: s.score,
        lots: s.lots,
        status: s.status,
        realized_r: s.realized_r ?? "",
        pnl_inr: s.pnl_inr ?? "",
      }))
    );
  };

  return (
    <Card className="space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h2 className="text-[1rem] font-semibold text-[var(--text)]">Signal Ledger</h2>
          <p className="text-[0.75rem] text-[var(--text-muted)]">
            Phase 1 SQLite signal log · tap any signal to inspect levels &amp; notes
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Filter by strategy"
            value={strategyFilter}
            onChange={(e) => onStrategyChange(e.target.value)}
            className="min-h-[44px] rounded-[8px] border border-[var(--border)] bg-[var(--surface-2)] px-3 text-[0.8125rem] text-[var(--text)]"
          >
            <option value="">All Strategies</option>
            <option value="harmonic_smc">Harmonic + SMC</option>
            <option value="orb">ORB</option>
            <option value="vwap_ema">VWAP + EMA</option>
            <option value="supertrend_rsi">Supertrend + RSI</option>
            <option value="pdh_pdl">PDH / PDL</option>
            <option value="btst">BTST</option>
          </select>

          <select
            aria-label="Filter by status"
            value={statusFilter}
            onChange={(e) => onStatusChange(e.target.value)}
            className="min-h-[44px] rounded-[8px] border border-[var(--border)] bg-[var(--surface-2)] px-3 text-[0.8125rem] text-[var(--text)]"
          >
            <option value="">All Statuses</option>
            <option value="PENDING">Pending</option>
            <option value="ACTIVE">Active</option>
            <option value="TP1_HIT">TP1 Hit</option>
            <option value="TP2_HIT">TP2 Hit</option>
            <option value="SL_HIT">SL Hit</option>
            <option value="EXPIRED">Expired</option>
          </select>

          <button
            type="button"
            onClick={onClear}
            className="min-h-[44px] rounded-[8px] border border-[var(--border)] bg-[var(--surface)] px-3 text-[0.8125rem] font-medium text-[var(--text)] hover:bg-[var(--surface-2)] cursor-pointer"
          >
            Clear
          </button>

          <button
            type="button"
            disabled={!signals.length}
            onClick={exportRows}
            className="min-h-[44px] rounded-[8px] border border-[var(--border)] bg-[var(--surface)] px-3 text-[0.8125rem] font-medium text-[var(--text)] hover:bg-[var(--surface-2)] disabled:opacity-40 cursor-pointer"
          >
            Export CSV
          </button>
        </div>
      </div>

      {!signals.length ? (
        <EmptyState
          title="No signals logged matching filter"
          description="Signals appear automatically when closed 5m/15m candles satisfy strategy confluence (score >= 60, R:R >= 1.5)."
        />
      ) : (
        <>
          {/* Desktop Table (md+) */}
          <div className="hidden md:block overflow-x-auto rounded-[10px] border border-[var(--border)]">
            <table className="w-full border-collapse text-left">
              <thead>
                <tr className="border-b border-[var(--border)] bg-[var(--surface-2)] text-[0.75rem] uppercase tracking-wider text-[var(--text-muted)]">
                  <th className="p-3">Time (IST)</th>
                  <th className="p-3">Strategy</th>
                  <th className="p-3">Dir</th>
                  <th className="p-3">TF</th>
                  <th className="p-3 text-right">Entry</th>
                  <th className="p-3 text-right">SL</th>
                  <th className="p-3 text-right">TP1</th>
                  <th className="p-3 text-right">TP2</th>
                  <th className="p-3 text-right">R:R</th>
                  <th className="p-3 text-right">Score</th>
                  <th className="p-3 text-right">Lots</th>
                  <th className="p-3">Status</th>
                  <th className="p-3 text-right">Result (R / ₹)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border)] font-mono text-[0.8125rem] tabular-nums">
                {signals.map((s) => {
                  const dir = directionMeta(s.direction);
                  return (
                    <tr
                      key={s.signal_id}
                      onClick={() => setSelected(s)}
                      className="hover:bg-[var(--surface-2)]/60 cursor-pointer transition-colors"
                    >
                      <td className="p-3 whitespace-nowrap text-[var(--text-muted)]">{fmtTimeIST(s.created_at)}</td>
                      <td className="p-3 font-sans font-medium text-[var(--text)] whitespace-nowrap">{s.strategy}</td>
                      <td className="p-3 whitespace-nowrap"><Badge tone={dir.tone}>{dir.label}</Badge></td>
                      <td className="p-3 whitespace-nowrap text-[var(--text-muted)]">{s.timeframe}</td>
                      <td className="p-3 text-right">{fmtPoints(s.entry)}</td>
                      <td className="p-3 text-right text-[var(--short-text)]">{fmtPoints(s.effective_sl ?? s.sl)}</td>
                      <td className="p-3 text-right text-[var(--long-text)]">{fmtPoints(s.tp1)}</td>
                      <td className="p-3 text-right text-[var(--long-text)]">{fmtPoints(s.tp2)}</td>
                      <td className="p-3 text-right">1:{Number(s.rr_tp2).toFixed(2)}</td>
                      <td className="p-3 text-right">{s.score}</td>
                      <td className="p-3 text-right">{s.lots}</td>
                      <td className="p-3 whitespace-nowrap"><StatusPill status={s.status} /></td>
                      <td className="p-3 text-right whitespace-nowrap">
                        {s.realized_r != null
                          ? `${fmtR(s.realized_r)} (${fmtINR(s.pnl_inr || 0, 0)})`
                          : "—"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {/* Mobile Card List (< md) */}
          <div className="md:hidden space-y-3">
            {signals.map((s) => {
              const dir = directionMeta(s.direction);
              return (
                <button
                  key={s.signal_id}
                  type="button"
                  onClick={() => setSelected(s)}
                  className="w-full text-left rounded-[10px] border border-[var(--border)] bg-[var(--surface-2)]/40 p-3.5 space-y-3 cursor-pointer"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="text-[0.875rem] font-semibold text-[var(--text)]">{s.strategy}</div>
                      <div className="font-mono text-[0.75rem] text-[var(--text-muted)]">
                        {fmtTimeIST(s.created_at)} · {s.timeframe}
                      </div>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <Badge tone={dir.tone}>{dir.label}</Badge>
                      <StatusPill status={s.status} />
                    </div>
                  </div>

                  <div className="grid grid-cols-2 gap-2 font-mono text-[0.75rem] tabular-nums">
                    <div className="rounded-[6px] bg-[var(--surface)] border border-[var(--border)] px-2.5 py-1.5">
                      <span className="text-[var(--text-muted)]">Entry </span>
                      <b className="text-[var(--primary)]">{fmtPoints(s.entry)}</b>
                    </div>
                    <div className="rounded-[6px] bg-[var(--surface)] border border-[var(--border)] px-2.5 py-1.5">
                      <span className="text-[var(--text-muted)]">SL </span>
                      <b className="text-[var(--short-text)]">{fmtPoints(s.effective_sl ?? s.sl)}</b>
                    </div>
                    <div className="rounded-[6px] bg-[var(--surface)] border border-[var(--border)] px-2.5 py-1.5">
                      <span className="text-[var(--text-muted)]">TP1 </span>
                      <b className="text-[var(--long-text)]">{fmtPoints(s.tp1)}</b>
                    </div>
                    <div className="rounded-[6px] bg-[var(--surface)] border border-[var(--border)] px-2.5 py-1.5">
                      <span className="text-[var(--text-muted)]">TP2 </span>
                      <b className="text-[var(--long-text)]">{fmtPoints(s.tp2)}</b>
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-2 text-[0.75rem] font-mono text-[var(--text-muted)] pt-1 border-t border-[var(--border)]">
                    <span>R:R 1:{Number(s.rr_tp2).toFixed(2)} · Score {s.score} · {s.lots} lots</span>
                    <span className="font-semibold text-[var(--text)]">
                      {s.realized_r != null ? `${fmtR(s.realized_r)} (${fmtINR(s.pnl_inr || 0, 0)})` : "Open"}
                    </span>
                  </div>
                </button>
              );
            })}
          </div>
        </>
      )}

      <SignalDetailDrawer signal={selected} onClose={() => setSelected(null)} />
    </Card>
  );
}
