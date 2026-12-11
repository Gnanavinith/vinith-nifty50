import { useEffect, useRef, useState } from "react";
import { LogoMark, TabIcon } from "./ui/icons.jsx";
import { fmtPoints } from "../utils/formatters.js";

const DOT = { long: "var(--long)", warn: "var(--warn)", info: "var(--primary)", muted: "var(--text-muted)" };

function useDismiss(ref, open, onClose) {
  useEffect(() => {
    if (!open) return undefined;
    const onDown = (e) => {
      if (ref.current && !ref.current.contains(e.target)) onClose();
    };
    const onKey = (e) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("touchstart", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("touchstart", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [ref, open, onClose]);
}

function StatusChip({ tone, label, compact }) {
  const color = DOT[tone] || DOT.info;
  return (
    <span
      role="status"
      className="inline-flex items-center gap-2 rounded-full border border-[var(--border)] bg-[var(--surface)] px-2.5 h-8 text-[0.75rem] font-medium text-[var(--text-muted)]"
    >
      <span className="relative flex h-2 w-2">
        <span
          className="relative inline-flex h-2 w-2 rounded-full ring-2 ring-current/25"
          style={{ background: color, color }}
        />
      </span>
      {!compact && <span className="whitespace-nowrap">{label}</span>}
    </span>
  );
}

function SegmentedTabs({ tabs, activeTab, onTab, counts = {}, stacked = false }) {
  const n = tabs.length;
  const idx = Math.max(0, tabs.findIndex((t) => t.id === activeTab));
  return (
    <div
      className="relative grid p-1 rounded-[14px] bg-[var(--surface-2)] border border-[var(--border)]"
      style={{ gridTemplateColumns: `repeat(${n}, minmax(0, 1fr))` }}
    >
      <span
        aria-hidden="true"
        className="absolute top-1 bottom-1 left-1 rounded-[10px] bg-[var(--surface)] border border-[var(--border)] shadow-[var(--shadow-sm)] transition-transform duration-300 ease-out motion-reduce:transition-none"
        style={{ width: `calc((100% - 8px) / ${n})`, transform: `translateX(${idx * 100}%)` }}
      />
      {tabs.map((tab) => {
        const active = tab.id === activeTab;
        return (
          <button
            key={tab.id}
            type="button"
            onClick={() => onTab(tab.id)}
            aria-current={active ? "page" : undefined}
            className={`relative z-10 min-h-[44px] rounded-[10px] px-2.5 sm:px-3 inline-flex items-center justify-center cursor-pointer transition-colors ${
              stacked ? "flex-col gap-0.5 text-[0.75rem]" : "gap-1.5 text-[0.875rem]"
            } font-medium ${active ? "text-[var(--primary)]" : "text-[var(--text-muted)] hover:text-[var(--text)]"}`}
          >
            <TabIcon id={tab.id} />
            <span className="whitespace-nowrap">{stacked ? tab.short : tab.label}</span>
            {counts[tab.id] > 0 && !stacked && (
              <span className="font-mono tabular-nums text-[0.75rem] rounded-full px-1.5 bg-[var(--primary)]/12">
                {counts[tab.id]}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}

export default function Navbar({
  tabs,
  activeTab,
  onTab,
  counts,
  liveQuote,
  dataSource,
  marketOpen,
  secondsAgo,
  overview,
  onScan,
  scanning,
  onTestTelegram,
  testingTg,
  isDark,
  onToggleTheme,
}) {
  const [open, setOpen] = useState(false);
  const menuRef = useRef(null);
  const close = () => setOpen(false);
  useDismiss(menuRef, open, close);

  const ltp = liveQuote?.ltp;
  const chgPct = liveQuote?.change_pct;
  const isUp = (liveQuote?.change ?? 0) >= 0;
  const priceText = ltp != null ? fmtPoints(ltp) : "—";
  const pctText =
    chgPct != null ? `${isUp ? "+" : ""}${Number(chgPct).toFixed(2)}%` : "";

  const statusSub = marketOpen ? "Scanning · NSE 09:15–15:30" : "Market closed · NSE";
  const connTone = marketOpen ? "long" : "muted";
  const connLabel = marketOpen ? `Live · ${secondsAgo}s` : "Market closed";
  const feedLabel =
    dataSource === "YAHOO_NSEI" ? "YAHOO_NSEI fallback" : dataSource || "CACHE";

  const mode = (overview?.engine?.mode || "paper").toUpperCase();
  const broker = (overview?.broker || "groww").toUpperCase();
  const tgReady = Boolean(overview?.has_telegram);

  const menuItem =
    "w-full min-h-[44px] text-left rounded-[8px] px-3 text-[0.875rem] font-medium text-[var(--text)] hover:bg-[var(--surface-2)] disabled:opacity-50 cursor-pointer flex items-center justify-between";

  return (
    <>
      <header className="sticky top-0 z-30 border-b border-[var(--border)] bg-[var(--surface)]/95 backdrop-blur-sm">
        <div className="max-w-[1280px] mx-auto px-3 sm:px-4 h-16 flex items-center justify-between gap-2 sm:gap-3">
          {/* Left: Brand + Status */}
          <div className="flex items-center gap-2.5 min-w-0">
            <LogoMark />
            <div className="min-w-0 leading-tight">
              <div className="text-[0.875rem] sm:text-[0.9375rem] font-semibold truncate text-[var(--text)]">
                NIFTY 50 Signal Engine
              </div>
              <div className="flex items-center gap-1.5 text-[0.75rem] text-[var(--text-muted)]">
                <span className="md:hidden font-mono tabular-nums font-semibold text-[var(--text)]">
                  {priceText}
                </span>
                {pctText && (
                  <span
                    className={`md:hidden font-mono tabular-nums font-medium ${
                      isUp ? "text-[var(--long-text)]" : "text-[var(--short-text)]"
                    }`}
                  >
                    {pctText}
                  </span>
                )}
                <span className="hidden md:inline truncate">{statusSub}</span>
              </div>
            </div>
          </div>

          {/* Center: Segmented Tabs (md+) */}
          <nav aria-label="Dashboard sections" className="hidden md:block shrink-0">
            <SegmentedTabs tabs={tabs} activeTab={activeTab} onTab={onTab} counts={counts} />
          </nav>

          {/* Right: Price Pill + Live Status + Feed + Scan + Overflow */}
          <div className="flex items-center justify-end gap-1.5 sm:gap-2 shrink-0" ref={menuRef}>
            <span className="hidden md:inline-flex items-center gap-1.5 h-8 rounded-full px-3 bg-[var(--surface-2)] border border-[var(--border)] font-mono tabular-nums text-[0.8125rem] font-semibold text-[var(--text)]">
              <span>{priceText}</span>
              {pctText && (
                <span className={isUp ? "text-[var(--long-text)]" : "text-[var(--short-text)]"}>
                  {pctText}
                </span>
              )}
            </span>

            <span className="hidden lg:inline-flex">
              <StatusChip tone={connTone} label={connLabel} />
            </span>
            <span className="lg:hidden">
              <StatusChip tone={connTone} label={connLabel} compact />
            </span>

            <span className="hidden xl:inline-flex items-center h-8 rounded-full px-2.5 bg-[var(--warn-bg)] border border-[var(--warn)]/30 text-[var(--warn-text)] text-[0.75rem] font-medium whitespace-nowrap">
              {feedLabel}
            </span>

            <button
              type="button"
              onClick={onScan}
              disabled={scanning}
              className="inline-flex min-h-[44px] items-center gap-1.5 rounded-[10px] bg-[var(--primary)] text-[var(--primary-fg)] px-3 sm:px-4 text-[0.8125rem] sm:text-[0.875rem] font-medium hover:opacity-90 disabled:opacity-50 cursor-pointer whitespace-nowrap"
            >
              <span className="md:hidden">{scanning ? "…" : "Scan"}</span>
              <span className="hidden md:inline">{scanning ? "Scanning…" : "Scan now"}</span>
            </button>

            <div className="relative">
              <button
                type="button"
                onClick={() => setOpen((v) => !v)}
                aria-label="Open menu"
                aria-haspopup="menu"
                aria-expanded={open}
                className="min-w-[44px] min-h-[44px] rounded-[10px] border border-[var(--border)] bg-[var(--surface)] hover:bg-[var(--surface-2)] grid place-items-center cursor-pointer text-[var(--text)]"
              >
                <svg viewBox="0 0 20 20" className="w-5 h-5" fill="currentColor" aria-hidden="true">
                  <circle cx="4" cy="10" r="1.6" />
                  <circle cx="10" cy="10" r="1.6" />
                  <circle cx="16" cy="10" r="1.6" />
                </svg>
              </button>

              {open && (
                <div
                  role="menu"
                  className="absolute right-0 top-12 w-68 rounded-[14px] border border-[var(--border)] bg-[var(--surface)] shadow-[var(--shadow-md)] p-2 z-50 space-y-1"
                >
                  <button
                    role="menuitem"
                    type="button"
                    disabled={testingTg}
                    onClick={() => {
                      close();
                      onTestTelegram();
                    }}
                    className={menuItem}
                  >
                    <span>{testingTg ? "Sending Telegram…" : "Test Telegram"}</span>
                    <span className={`text-[0.75rem] font-mono ${tgReady ? "text-[var(--long-text)]" : "text-[var(--text-muted)]"}`}>
                      {tgReady ? "READY" : "UNSET"}
                    </span>
                  </button>

                  <button
                    role="menuitem"
                    type="button"
                    disabled={scanning}
                    onClick={() => {
                      close();
                      onScan();
                    }}
                    className={menuItem}
                  >
                    <span>Refresh data</span>
                    <span className="text-[0.75rem] text-[var(--text-muted)]">{connLabel}</span>
                  </button>

                  <button
                    role="menuitem"
                    type="button"
                    onClick={() => {
                      close();
                      onToggleTheme();
                    }}
                    className={menuItem}
                  >
                    <span>Theme</span>
                    <span className="text-[0.75rem] text-[var(--text-muted)]">
                      {isDark ? "Dark → Light" : "Light → Dark"}
                    </span>
                  </button>

                  <div className="mt-1.5 border-t border-[var(--border)] pt-2 px-2 space-y-1.5 text-[0.75rem]">
                    <div className="flex justify-between text-[var(--text-muted)]">
                      <span>Feed</span>
                      <span className="font-mono text-[var(--text)]">{feedLabel}</span>
                    </div>
                    <div className="flex justify-between text-[var(--text-muted)]">
                      <span>Mode / Broker</span>
                      <span className="font-mono text-[var(--text)]">{mode} · {broker}</span>
                    </div>
                    <div className="pt-1 font-medium tracking-wide text-[var(--warn-text)]">
                      PHASE 1 · MANUAL ONLY · EXECUTION LOCKED
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      </header>

      {/* Floating bottom navigation bar below md (<768px) */}
      <nav
        aria-label="Mobile navigation"
        className="md:hidden fixed bottom-3 left-3 right-3 z-30 shadow-[var(--shadow-md)] rounded-[14px]"
      >
        <SegmentedTabs tabs={tabs} activeTab={activeTab} onTab={onTab} counts={counts} stacked />
      </nav>
    </>
  );
}
