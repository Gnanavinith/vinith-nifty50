const API_BASE = (import.meta.env.VITE_API_BASE || "").replace(/\/$/, "");

async function parseJson(res, label) {
  if (!res.ok) {
    throw new Error(`${label} HTTP ${res.status}`);
  }
  const ctype = res.headers.get("content-type") || "";
  if (!ctype.includes("application/json")) {
    throw new Error(
      `${label} returned non-JSON (${ctype || "unknown"}). Set VITE_API_BASE to your Render backend URL.`
    );
  }
  return res.json();
}

export async function fetchOverview({ strategy = "", status = "" } = {}) {
  const params = new URLSearchParams();
  if (strategy) params.set("strategy", strategy);
  if (status) params.set("status", status);
  const res = await fetch(`${API_BASE}/api/overview?${params.toString()}`);
  return parseJson(res, "Overview");
}

export async function fetchCandles({ timeframe = "5m", limit = 110, demo = false } = {}) {
  const params = new URLSearchParams({
    tf: timeframe,
    limit: String(limit),
    demo: String(demo),
  });
  const res = await fetch(`${API_BASE}/api/nifty/candles?${params.toString()}`);
  return parseJson(res, "Candles");
}

export async function runBacktest({ useDemo = true, days = 12 } = {}) {
  const res = await fetch(`${API_BASE}/api/backtest`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ use_demo: useDemo, days }),
  });
  return parseJson(res, "Backtest");
}

export async function testTelegram() {
  const res = await fetch(`${API_BASE}/api/telegram/test`, {
    method: "POST",
  });
  return parseJson(res, "Telegram test");
}

export function formatINR(val) {
  const num = Number(val || 0);
  return "₹" + num.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}
