export const fmtPoints = (v, decimals = 2) => {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
  return Number(v).toLocaleString("en-IN", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
};

export const fmtINR = (v, decimals = 2) => {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
  const num = Number(v);
  const absStr = Math.abs(num).toLocaleString("en-IN", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
  return `${num < 0 ? "-" : ""}₹${absStr}`;
};

export const fmtR = (v) => {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
  const n = Number(v);
  return `${n >= 0 ? "+" : ""}${n.toFixed(2)}R`;
};

export const fmtPct = (v, digits = 1) => {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
  return `${Number(v).toFixed(digits)}%`;
};

export const fmtDuration = (secs) => {
  const s = Math.max(0, Math.round(Number(secs || 0)));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ${s % 60}s`;
  const h = Math.floor(m / 60);
  return `${h}h ${m % 60}m`;
};

export const fmtTimeIST = (isoOrTs, withDate = true) => {
  if (!isoOrTs) return "—";
  try {
    const d = typeof isoOrTs === "number" ? new Date(isoOrTs * 1000) : new Date(isoOrTs);
    if (Number.isNaN(d.getTime())) return "—";
    return d.toLocaleString("en-IN", {
      timeZone: "Asia/Kolkata",
      hour12: false,
      ...(withDate ? { day: "2-digit", month: "short" } : {}),
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return "—";
  }
};

export function statusMeta(st) {
  switch (st) {
    case "PENDING":
    case "PENDING_ENTRY":
      return { tone: "info", label: "Pending", glyph: "◷" };
    case "ACTIVE":
      return { tone: "primary", label: "Active", glyph: "●" };
    case "TP1_HIT":
      return { tone: "long", label: "TP1 Hit", glyph: "✓" };
    case "TP2_HIT":
      return { tone: "long", label: "TP2 Hit", glyph: "✓" };
    case "SL_HIT":
      return { tone: "short", label: "SL Hit", glyph: "✕" };
    case "EXPIRED":
      return { tone: "muted", label: "Expired", glyph: "—" };
    case "INVALIDATED":
      return { tone: "muted", label: "Invalidated", glyph: "—" };
    default:
      return { tone: "muted", label: st || "Scanning", glyph: "•" };
  }
}

export function directionMeta(dir) {
  const up = String(dir || "").toUpperCase();
  if (up === "BUY" || up === "LONG") {
    return { label: "▲ LONG", raw: "LONG", tone: "long", textClass: "text-[var(--long-text)]" };
  }
  if (up === "SELL" || up === "SHORT") {
    return { label: "▼ SHORT", raw: "SHORT", tone: "short", textClass: "text-[var(--short-text)]" };
  }
  return { label: up || "—", raw: up, tone: "muted", textClass: "text-[var(--text-muted)]" };
}

export function downloadCSV(filename, rows) {
  if (!rows || !rows.length) return;
  const cols = Object.keys(rows[0]);
  const esc = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
  const csv = [
    cols.join(","),
    ...rows.map((r) => cols.map((c) => esc(r[c])).join(",")),
  ].join("\n");
  const url = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

/** Deduplicate strategies by id so duplicate renders can never occur. */
export function dedupeStrategies(strategies = []) {
  const map = new Map();
  for (const s of strategies) {
    if (!s || !s.id) continue;
    if (!map.has(s.id)) map.set(s.id, s);
  }
  return Array.from(map.values());
}

/** Check if NSE regular market is currently open (Mon–Fri, 09:15–15:30 IST). */
export function isNseMarketOpen(dateObj = new Date()) {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Kolkata",
    weekday: "short",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).formatToParts(dateObj);
  const map = Object.fromEntries(parts.map((p) => [p.type, p.value]));
  if (map.weekday === "Sat" || map.weekday === "Sun") return false;
  const mins = Number(map.hour) * 60 + Number(map.minute);
  return mins >= 9 * 60 + 15 && mins <= 15 * 60 + 30;
}

/** Compute per-strategy live ledger Bayesian beta-binomial stats (Jeffreys prior Beta(0.5, 0.5)). */
export function computeStrategyBuckets(signals = []) {
  const groups = new Map();
  for (const s of signals) {
    const key = s.strategy || "unknown";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(s);
  }

  const out = [];
  for (const [strategy, list] of groups.entries()) {
    const closed = list.filter((s) => ["TP1_HIT", "TP2_HIT", "SL_HIT"].includes(s.status) && s.realized_r != null);
    const expired = list.filter((s) => s.status === "EXPIRED").length;
    const wins = closed.filter((s) => Number(s.realized_r) > 0);
    const losses = closed.filter((s) => Number(s.realized_r) <= 0);
    const n = closed.length;
    const k = wins.length;

    const alpha = 0.5 + k;
    const beta = 0.5 + (n - k);
    const pMean = alpha / (alpha + beta);
    const std = Math.sqrt((alpha * beta) / (Math.pow(alpha + beta, 2) * (alpha + beta + 1)));
    const ciLo = Math.max(0, pMean - 1.96 * std);
    const ciHi = Math.min(1, pMean + 1.96 * std);

    const avgWinR = wins.length
      ? wins.reduce((a, b) => a + Number(b.realized_r || 0), 0) / wins.length
      : 1.5;
    const avgLossR = losses.length
      ? Math.abs(losses.reduce((a, b) => a + Number(b.realized_r || 0), 0) / losses.length)
      : 1.0;

    const evR = pMean * avgWinR - (1 - pMean) * avgLossR;
    const evLowR = ciLo * avgWinR - (1 - ciLo) * avgLossR;

    out.push({
      strategy,
      total: list.length,
      closed: n,
      expired,
      wins: k,
      losses: losses.length,
      rawWinRate: n ? k / n : 0,
      pMean,
      ciLo,
      ciHi,
      avgWinR,
      avgLossR,
      evR,
      evLowR,
      insufficient: n < 10,
    });
  }
  return out.sort((a, b) => b.closed - a.closed || a.strategy.localeCompare(b.strategy));
}
