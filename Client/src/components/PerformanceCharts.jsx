import { useMemo } from "react";
import Card from "./ui/Card.jsx";
import EmptyState from "./ui/EmptyState.jsx";

export default function PerformanceCharts({ signals = [] }) {
  const closedTrades = useMemo(
    () =>
      [...signals]
        .filter((s) => ["TP1_HIT", "TP2_HIT", "SL_HIT"].includes(s.status) && s.realized_r != null)
        .sort((a, b) => new Date(a.created_at) - new Date(b.created_at)),
    [signals]
  );

  const equityCurve = useMemo(
    () =>
      closedTrades.reduce((acc, t, idx) => {
        const prev = idx > 0 ? acc[idx - 1].cumR : 0;
        const rVal = Number(t.realized_r || 0);
        acc.push({ trade: idx + 1, cumR: +(prev + rVal).toFixed(3), r: rVal });
        return acc;
      }, []),
    [closedTrades]
  );

  const histogram = useMemo(() => {
    const bins = [
      { bucket: "<=-1R", count: 0, positive: false },
      { bucket: "-1..0R", count: 0, positive: false },
      { bucket: "0..1R", count: 0, positive: true },
      { bucket: "1..2R", count: 0, positive: true },
      { bucket: ">=2R", count: 0, positive: true },
    ];
    for (const t of closedTrades) {
      const r = Number(t.realized_r || 0);
      if (r <= -1.0) bins[0].count += 1;
      else if (r <= 0) bins[1].count += 1;
      else if (r < 1.0) bins[2].count += 1;
      else if (r < 2.0) bins[3].count += 1;
      else bins[4].count += 1;
    }
    return bins;
  }, [closedTrades]);

  if (closedTrades.length < 5) {
    return (
      <Card>
        <h2 className="text-[1rem] font-semibold text-[var(--text)] mb-3">
          Cumulative Net Equity (R) &amp; Payoff Histogram (R)
        </h2>
        <EmptyState
          title="Insufficient closed trades for R distribution charts"
          description={`Needs at least 5 closed signals to plot cumulative R equity and payoff distribution (currently ${closedTrades.length}).`}
        />
      </Card>
    );
  }

  const vals = equityCurve.map((p) => p.cumR);
  const minR = Math.min(0, ...vals);
  const maxR = Math.max(0.5, ...vals);
  const spanR = Math.max(1e-6, maxR - minR);
  const W = 440;
  const H = 180;
  const padL = 38;
  const padR = 12;
  const padT = 14;
  const padB = 24;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;
  const xPos = (i) =>
    padL + (equityCurve.length <= 1 ? plotW / 2 : (i / (equityCurve.length - 1)) * plotW);
  const yPos = (v) => padT + (1 - (v - minR) / spanR) * plotH;
  const zeroY = yPos(0);
  const linePts = equityCurve.map((p, i) => `${xPos(i).toFixed(1)},${yPos(p.cumR).toFixed(1)}`).join(" ");
  const areaPts = `${xPos(0).toFixed(1)},${zeroY.toFixed(1)} ${linePts} ${xPos(
    equityCurve.length - 1
  ).toFixed(1)},${zeroY.toFixed(1)}`;
  const maxCount = Math.max(1, ...histogram.map((b) => b.count));

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
      <Card className="lg:col-span-7 flex flex-col space-y-3">
        <div>
          <h2 className="text-[1rem] font-semibold text-[var(--text)]">Cumulative Net Equity (R)</h2>
          <p className="text-[0.75rem] text-[var(--text-muted)]">
            Sequential R-multiple equity across {closedTrades.length} closed signals
          </p>
        </div>
        <div className="w-full h-[210px]">
          <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-full" role="img" aria-label="Cumulative net R equity chart">
            <line x1={padL} y1={zeroY} x2={W - padR} y2={zeroY} stroke="var(--border)" strokeDasharray="3 3" />
            <text x={padL - 6} y={padT + 4} textAnchor="end" fontSize="10" fill="var(--text-muted)" fontFamily="var(--font-mono)">
              {maxR.toFixed(1)}R
            </text>
            <text x={padL - 6} y={padT + plotH} textAnchor="end" fontSize="10" fill="var(--text-muted)" fontFamily="var(--font-mono)">
              {minR.toFixed(1)}R
            </text>
            <polygon points={areaPts} fill="var(--primary)" fillOpacity="0.14" />
            <polyline fill="none" stroke="var(--primary)" strokeWidth="2" strokeLinejoin="round" points={linePts} />
            <text x={padL} y={H - 6} fontSize="10" fill="var(--text-muted)" fontFamily="var(--font-mono)">
              #1
            </text>
            <text x={W - padR} y={H - 6} textAnchor="end" fontSize="10" fill="var(--text-muted)" fontFamily="var(--font-mono)">
              #{closedTrades.length}
            </text>
          </svg>
        </div>
      </Card>

      <Card className="lg:col-span-5 flex flex-col space-y-3">
        <div>
          <h2 className="text-[1rem] font-semibold text-[var(--text)]">Payoff Histogram (R)</h2>
          <p className="text-[0.75rem] text-[var(--text-muted)]">
            Outcome distribution by realized R bucket
          </p>
        </div>
        <div className="grid grid-cols-5 gap-2 items-end h-[210px] pt-4 pb-1">
          {histogram.map((b) => {
            const pct = Math.round((b.count / maxCount) * 100);
            return (
              <div key={b.bucket} className="h-full flex flex-col items-center justify-end gap-1.5">
                <span className="font-mono text-[0.75rem] font-semibold tabular-nums text-[var(--text)]">
                  {b.count}
                </span>
                <div className="w-full flex-1 flex items-end">
                  <div
                    className={`w-full rounded-t-[6px] ${
                      b.positive ? "bg-[var(--long)]" : "bg-[var(--short)]"
                    }`}
                    style={{ height: `${Math.max(b.count > 0 ? 12 : 4, pct)}%`, opacity: b.count > 0 ? 1 : 0.2 }}
                    title={`${b.bucket}: ${b.count} trades`}
                  />
                </div>
                <span className="font-mono text-[0.75rem] text-[var(--text-muted)] whitespace-nowrap">
                  {b.bucket}
                </span>
              </div>
            );
          })}
        </div>
      </Card>
    </div>
  );
}
