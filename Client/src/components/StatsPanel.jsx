import Badge from "./ui/Badge.jsx";
import Card from "./ui/Card.jsx";
import EmptyState from "./ui/EmptyState.jsx";
import PerformanceCharts from "./PerformanceCharts.jsx";
import { fmtPct } from "../utils/formatters.js";

export default function StatsPanel({ signals = [], buckets = [] }) {
  return (
    <div className="space-y-4">
      <PerformanceCharts signals={signals} />

      <Card className="space-y-4">
        <div>
          <h2 className="text-[1rem] font-semibold text-[var(--text)]">
            Per-Strategy Bayesian Stats
          </h2>
          <p className="text-[0.75rem] text-[var(--text-muted)]">
            Beta-Binomial posterior win probability, 95% credible interval, and expected R per strategy
          </p>
        </div>

        {!buckets.length ? (
          <EmptyState
            title="No strategy statistics yet"
            description="Statistics populate automatically as closed trades settle in the SQLite signal ledger."
          />
        ) : (
          <>
            {/* Desktop table (md+) */}
            <div className="hidden md:block overflow-x-auto rounded-[10px] border border-[var(--border)]">
              <table className="w-full border-collapse text-left">
                <thead>
                  <tr className="border-b border-[var(--border)] bg-[var(--surface-2)] text-[0.75rem] uppercase tracking-wider text-[var(--text-muted)]">
                    <th className="p-3">Strategy</th>
                    <th className="p-3 text-right">Closed</th>
                    <th className="p-3 text-right">Expired</th>
                    <th className="p-3 text-right">Raw Win%</th>
                    <th className="p-3">Posterior P(win) &amp; 95% CI</th>
                    <th className="p-3 text-right">Avg W / L</th>
                    <th className="p-3 text-right">EV (R)</th>
                    <th className="p-3">Calibration</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border)] font-mono text-[0.8125rem] tabular-nums">
                  {buckets.map((b) => {
                    const meanPct = b.pMean * 100;
                    const loPct = b.ciLo * 100;
                    const hiPct = b.ciHi * 100;
                    return (
                      <tr key={b.strategy} className="hover:bg-[var(--surface-2)]/50">
                        <td className="p-3 font-sans font-semibold text-[var(--text)]">{b.strategy}</td>
                        <td className="p-3 text-right">{b.closed}</td>
                        <td className="p-3 text-right text-[var(--text-muted)]">{b.expired}</td>
                        <td className="p-3 text-right">{fmtPct(b.rawWinRate * 100)}</td>
                        <td className="p-3 min-w-[220px]">
                          <div className="flex items-center justify-between text-[0.75rem] mb-1">
                            <b>{fmtPct(meanPct)}</b>
                            <span className="text-[var(--text-muted)]">
                              [{loPct.toFixed(1)}%, {hiPct.toFixed(1)}%]
                            </span>
                          </div>
                          <div className="w-full h-1.5 rounded-full bg-[var(--border)] relative">
                            <div
                              className="absolute top-0 bottom-0 rounded-full bg-[var(--primary)]/35"
                              style={{ left: `${loPct}%`, width: `${Math.max(2, hiPct - loPct)}%` }}
                            />
                            <div
                              className="absolute -top-0.5 -bottom-0.5 w-1 rounded-full bg-[var(--primary)]"
                              style={{ left: `${meanPct}%` }}
                            />
                          </div>
                        </td>
                        <td className="p-3 text-right text-[var(--text-muted)]">
                          {b.avgWinR.toFixed(2)}R / {b.avgLossR.toFixed(2)}R
                        </td>
                        <td
                          className={`p-3 text-right font-semibold ${
                            b.evR >= 0 ? "text-[var(--long-text)]" : "text-[var(--short-text)]"
                          }`}
                        >
                          {b.evR >= 0 ? "+" : ""}
                          {b.evR.toFixed(3)}R
                        </td>
                        <td className="p-3">
                          <Badge tone={b.insufficient ? "warn" : "long"}>
                            {b.insufficient ? "insufficient data" : "OK"}
                          </Badge>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {/* Mobile cards (< md) */}
            <div className="md:hidden space-y-3">
              {buckets.map((b) => (
                <div
                  key={b.strategy}
                  className="rounded-[10px] border border-[var(--border)] bg-[var(--surface-2)]/50 p-3.5 space-y-2"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-[0.875rem] text-[var(--text)]">{b.strategy}</span>
                    <Badge tone={b.insufficient ? "warn" : "long"}>
                      {b.insufficient ? "insufficient data" : "OK"}
                    </Badge>
                  </div>
                  <div className="grid grid-cols-2 gap-2 font-mono text-[0.75rem] tabular-nums">
                    <div>Closed: <b>{b.closed}</b> (Exp {b.expired})</div>
                    <div>P(win): <b>{fmtPct(b.pMean * 100)}</b></div>
                    <div>CI: [{(b.ciLo * 100).toFixed(1)}%, {(b.ciHi * 100).toFixed(1)}%]</div>
                    <div>
                      EV:{" "}
                      <b className={b.evR >= 0 ? "text-[var(--long-text)]" : "text-[var(--short-text)]"}>
                        {b.evR >= 0 ? "+" : ""}
                        {b.evR.toFixed(3)}R
                      </b>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </>
        )}
      </Card>
    </div>
  );
}
