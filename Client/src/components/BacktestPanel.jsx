import Badge from "./ui/Badge.jsx";
import Card from "./ui/Card.jsx";
import EmptyState from "./ui/EmptyState.jsx";
import { fmtINR } from "../utils/formatters.js";

export default function BacktestPanel({
  report,
  running,
  useDemoBt,
  onToggleDemoBt,
  onRunBacktest,
}) {
  const pf = report?.profit_factor == null ? "∞" : Number(report.profit_factor).toFixed(2);
  const stratRows = Object.values(report?.per_strategy || {});

  return (
    <Card className="space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h2 className="text-[1rem] font-semibold text-[var(--text)]">Backtest Runner</h2>
          <p className="text-[0.75rem] text-[var(--text-muted)]">
            Replays 5m candles through all 6 strategies, confluence scorer, brokerage, STT, GST &amp; slippage
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <label className="inline-flex items-center gap-2 min-h-[44px] rounded-[8px] border border-[var(--border)] bg-[var(--surface-2)] px-3 text-[0.8125rem] text-[var(--text-muted)] cursor-pointer">
            <input
              type="checkbox"
              checked={useDemoBt}
              onChange={(e) => onToggleDemoBt(e.target.checked)}
            />
            <span>Force Demo Data</span>
          </label>
          <button
            type="button"
            disabled={running}
            onClick={onRunBacktest}
            className="min-h-[44px] rounded-[10px] bg-[var(--primary)] text-[var(--primary-fg)] px-4 text-[0.875rem] font-medium hover:opacity-90 disabled:opacity-50 cursor-pointer"
          >
            {running ? "Running Backtest…" : "Run Backtest"}
          </button>
        </div>
      </div>

      {!report ? (
        <EmptyState
          title={running ? "Replaying historical candles…" : "Ready to backtest"}
          description='Click "Run Backtest" to evaluate cached 5m NIFTY 50 history (or check Force Demo Data for a 12-day synthetic benchmark).'
        />
      ) : (
        <div className="space-y-4">
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5">
            <div className="rounded-[8px] border border-[var(--border)] bg-[var(--surface-2)] p-3">
              <div className="text-[0.75rem] text-[var(--text-muted)]">Dataset</div>
              <div className="font-mono font-semibold text-[0.9375rem] mt-0.5">
                {report.is_demo ? "Demo 12d" : "Live / Cache 5m"}
              </div>
            </div>
            <div className="rounded-[8px] border border-[var(--border)] bg-[var(--surface-2)] p-3">
              <div className="text-[0.75rem] text-[var(--text-muted)]">Net PnL</div>
              <div
                className={`font-mono font-semibold text-[0.9375rem] mt-0.5 tabular-nums ${
                  report.total_net_pnl_inr >= 0
                    ? "text-[var(--long-text)]"
                    : "text-[var(--short-text)]"
                }`}
              >
                {fmtINR(report.total_net_pnl_inr)}
              </div>
            </div>
            <div className="rounded-[8px] border border-[var(--border)] bg-[var(--surface-2)] p-3">
              <div className="text-[0.75rem] text-[var(--text-muted)]">Win Rate</div>
              <div className="font-mono font-semibold text-[0.9375rem] mt-0.5 tabular-nums">
                {report.win_rate_pct}% ({report.closed_trades})
              </div>
            </div>
            <div className="rounded-[8px] border border-[var(--border)] bg-[var(--surface-2)] p-3">
              <div className="text-[0.75rem] text-[var(--text-muted)]">Avg R / PF</div>
              <div className="font-mono font-semibold text-[0.9375rem] mt-0.5 tabular-nums">
                {report.avg_r >= 0 ? "+" : ""}
                {report.avg_r}R · PF {pf}
              </div>
            </div>
            <div className="rounded-[8px] border border-[var(--border)] bg-[var(--surface-2)] p-3">
              <div className="text-[0.75rem] text-[var(--text-muted)]">Max Drawdown</div>
              <div className="font-mono font-semibold text-[0.9375rem] mt-0.5 tabular-nums">
                {fmtINR(report.max_drawdown_inr, 0)} ({report.max_drawdown_pct}%)
              </div>
            </div>
            <div className="rounded-[8px] border border-[var(--border)] bg-[var(--surface-2)] p-3">
              <div className="text-[0.75rem] text-[var(--text-muted)]">Friction Costs</div>
              <div className="font-mono font-semibold text-[0.9375rem] mt-0.5 tabular-nums">
                {fmtINR(report.total_costs_inr)}
              </div>
            </div>
          </div>

          {!stratRows.length ? (
            <EmptyState
              title="No closed signals in this replay window"
              description="Try toggling Force Demo Data or populating more 5m history in the cache."
            />
          ) : (
            <>
              <div className="hidden md:block overflow-x-auto rounded-[10px] border border-[var(--border)]">
                <table className="w-full border-collapse text-left">
                  <thead>
                    <tr className="border-b border-[var(--border)] bg-[var(--surface-2)] text-[0.75rem] uppercase tracking-wider text-[var(--text-muted)]">
                      <th className="p-3">Strategy</th>
                      <th className="p-3 text-right">Closed</th>
                      <th className="p-3 text-right">Expired</th>
                      <th className="p-3 text-right">Wins</th>
                      <th className="p-3 text-right">Losses</th>
                      <th className="p-3 text-right">Win %</th>
                      <th className="p-3 text-right">Avg R</th>
                      <th className="p-3 text-right">PF</th>
                      <th className="p-3 text-right">Net PnL (₹)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--border)] font-mono text-[0.8125rem] tabular-nums">
                    {stratRows.map((s) => (
                      <tr key={s.strategy} className="hover:bg-[var(--surface-2)]/50">
                        <td className="p-3 font-sans font-semibold text-[var(--text)]">{s.strategy}</td>
                        <td className="p-3 text-right">{s.closed_trades}</td>
                        <td className="p-3 text-right text-[var(--text-muted)]">{s.expired_signals}</td>
                        <td className="p-3 text-right text-[var(--long-text)]">{s.wins}</td>
                        <td className="p-3 text-right text-[var(--short-text)]">{s.losses}</td>
                        <td className="p-3 text-right">{s.win_rate_pct}%</td>
                        <td className="p-3 text-right">
                          {s.avg_r >= 0 ? "+" : ""}
                          {s.avg_r}
                        </td>
                        <td className="p-3 text-right">
                          {s.profit_factor == null ? "∞" : Number(s.profit_factor).toFixed(2)}
                        </td>
                        <td
                          className={`p-3 text-right font-semibold ${
                            s.net_pnl_inr >= 0 ? "text-[var(--long-text)]" : "text-[var(--short-text)]"
                          }`}
                        >
                          {fmtINR(s.net_pnl_inr)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="md:hidden space-y-2.5">
                {stratRows.map((s) => (
                  <div
                    key={s.strategy}
                    className="rounded-[10px] border border-[var(--border)] bg-[var(--surface-2)]/50 p-3 space-y-1.5"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-[0.875rem]">{s.strategy}</span>
                      <Badge tone={s.net_pnl_inr >= 0 ? "long" : "short"}>{fmtINR(s.net_pnl_inr)}</Badge>
                    </div>
                    <div className="font-mono text-[0.75rem] text-[var(--text-muted)] flex flex-wrap gap-3">
                      <span>Closed: {s.closed_trades}</span>
                      <span>Win%: {s.win_rate_pct}%</span>
                      <span>AvgR: {s.avg_r >= 0 ? "+" : ""}{s.avg_r}</span>
                      <span>PF: {s.profit_factor == null ? "∞" : Number(s.profit_factor).toFixed(2)}</span>
                    </div>
                  </div>
                ))}
              </div>
            </>
          )}
        </div>
      )}
    </Card>
  );
}
