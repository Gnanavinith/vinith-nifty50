const TONE_MAP = {
  neutral: "bg-[var(--surface-2)] text-[var(--text)] border-[var(--border)]",
  muted: "bg-[var(--surface-2)] text-[var(--text-muted)] border-[var(--border)]",
  info: "bg-[var(--info-bg)] text-[var(--info)] border-[var(--info)]/30",
  primary: "bg-[var(--primary)]/12 text-[var(--primary)] border-[var(--primary)]/35",
  long: "bg-[var(--long-bg)] text-[var(--long-text)] border-[var(--long)]/35",
  short: "bg-[var(--short-bg)] text-[var(--short-text)] border-[var(--short)]/35",
  warn: "bg-[var(--warn-bg)] text-[var(--warn-text)] border-[var(--warn)]/35",
};

export default function Badge({ children, tone = "neutral", className = "" }) {
  const cls = TONE_MAP[tone] || TONE_MAP.neutral;
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-[var(--radius-pill)] border px-2.5 py-0.5 text-[0.75rem] font-medium leading-tight whitespace-nowrap ${cls} ${className}`}
    >
      {children}
    </span>
  );
}
