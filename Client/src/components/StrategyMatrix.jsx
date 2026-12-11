import { useState } from "react";
import Badge from "./ui/Badge.jsx";
import Card from "./ui/Card.jsx";
import { dedupeStrategies } from "../utils/formatters.js";

export default function StrategyMatrix({ strategies = [], overview }) {
  const [open, setOpen] = useState(false);
  const uniqueStrategies = dedupeStrategies(strategies);

  const guardrails = [
    {
      label: "Phase 1 Safety",
      val: "Signal-only · execution_enabled=false · zero order methods",
    },
    {
      label: "Candle Discipline",
      val: "Closed NSE bars only (09:15–15:30 IST, no repaint)",
    },
    {
      label: "Daily Risk Cap",
      val: `Max ${overview?.daily_risk?.max_signals_per_day ?? 2} signals · halt on ${overview?.daily_risk?.max_stop_outs_per_day ?? 2} stop-outs or -2% loss`,
    },
    {
      label: "Confluence Filter",
      val: "Min score 60/100 · Min R:R 1:1.5 · 1H bias alignment",
    },
    {
      label: "Telegram Throttle",
      val: "Max 1 msg/sec · timeout & error isolated",
    },
  ];

  return (
    <Card padding="p-4">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="w-full min-h-[44px] flex items-center justify-between gap-3 text-left cursor-pointer"
      >
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-[1rem] font-semibold text-[var(--text)]">
              Strategy Matrix ({uniqueStrategies.length})
            </h2>
            <Badge tone="neutral">Min Score 60 · R:R 1.5</Badge>
          </div>
          <p className="text-[0.75rem] text-[var(--text-muted)] mt-0.5">
            6 NIFTY 50 setups, closed-candle rules, and Phase 1 risk guardrails
          </p>
        </div>

        <span className="font-mono text-[0.75rem] text-[var(--text-muted)] border border-[var(--border)] rounded-[8px] px-3 py-1.5 bg-[var(--surface-2)] shrink-0">
          {open ? "Hide" : "Expand"}
        </span>
      </button>

      {open && (
        <div className="mt-4 pt-4 border-t border-[var(--border)] space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
            {uniqueStrategies.map((s) => (
              <div
                key={s.id}
                className="rounded-[8px] border border-[var(--border)] bg-[var(--surface-2)]/60 p-3 flex items-start justify-between gap-3"
              >
                <div className="min-w-0">
                  <div className="text-[0.875rem] font-semibold text-[var(--text)] truncate">
                    {s.name}
                  </div>
                  <div className="text-[0.75rem] text-[var(--text-muted)] mt-0.5">
                    {s.summary}
                  </div>
                </div>
                <div className="flex items-center gap-1.5 shrink-0">
                  <Badge tone="neutral">{s.timeframe}</Badge>
                  <Badge tone={s.enabled ? "long" : "muted"}>
                    {s.enabled ? "ON" : "OFF"}
                  </Badge>
                </div>
              </div>
            ))}
          </div>

          <div className="rounded-[8px] border border-[var(--border)] bg-[var(--surface-2)]/40 p-3 space-y-2">
            <div className="text-[0.75rem] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
              Phase 1 Guardrails
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              {guardrails.map((g) => (
                <div
                  key={g.label}
                  className="flex items-center justify-between gap-2 rounded-[6px] bg-[var(--surface)] border border-[var(--border)] px-3 py-2 text-[0.75rem]"
                >
                  <span className="text-[var(--text-muted)] shrink-0">{g.label}</span>
                  <span className="font-mono text-[var(--text)] text-right">{g.val}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </Card>
  );
}
