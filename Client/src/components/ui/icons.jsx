export function LogoMark() {
  return (
    <svg viewBox="0 0 28 28" className="w-8 h-8 shrink-0" aria-hidden="true">
      <rect width="28" height="28" rx="7" fill="var(--text)" />
      <text
        x="14"
        y="17.5"
        textAnchor="middle"
        fill="var(--surface)"
        fontSize="9.5"
        fontWeight="700"
        fontFamily="var(--font-mono)"
      >
        N50
      </text>
    </svg>
  );
}

export function TabIcon({ id }) {
  const cls = "w-4 h-4";
  if (id === "overview") {
    return (
      <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.75" className={cls} aria-hidden="true">
        <rect x="3" y="3" width="6" height="6" rx="1.5" />
        <rect x="11" y="3" width="6" height="6" rx="1.5" />
        <rect x="3" y="11" width="6" height="6" rx="1.5" />
        <rect x="11" y="11" width="6" height="6" rx="1.5" />
      </svg>
    );
  }
  if (id === "signals") {
    return (
      <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.75" className={cls} aria-hidden="true">
        <path d="M4 6h12M4 10h12M4 14h8" strokeLinecap="round" />
      </svg>
    );
  }
  if (id === "stats") {
    return (
      <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.75" className={cls} aria-hidden="true">
        <path d="M4 15V9M9 15V5M14 15v-3" strokeLinecap="round" />
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.75" className={cls} aria-hidden="true">
      <path d="M3 14.5 7.5 10l3.5 3 6-7" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
