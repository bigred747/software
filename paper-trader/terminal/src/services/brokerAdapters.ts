import type { BrokerName, BrokerSnapshot } from "../types";

const PAPER_KEY = "terminal.paper.balance";
const PAPER_START = "terminal.paper.startOfDay";

export function readPaperBalance(): number | null {
  const raw = localStorage.getItem(PAPER_KEY);
  if (raw == null || raw === "") return null;
  const value = Number(raw);
  return Number.isFinite(value) && value > 0 ? value : null;
}

export function savePaperBalance(value: number): void {
  localStorage.setItem(PAPER_KEY, String(value));
  if (!localStorage.getItem(PAPER_START)) localStorage.setItem(PAPER_START, String(value));
}

export function readStartOfDay(): number | null {
  const raw = localStorage.getItem(PAPER_START);
  const value = Number(raw);
  return Number.isFinite(value) && value > 0 ? value : readPaperBalance();
}

export function markStartOfDay(value: number): void {
  localStorage.setItem(PAPER_START, String(value));
}

export function ensurePaperBalance(): number {
  const current = readPaperBalance();
  if (current != null) return current;
  savePaperBalance(25000);
  markStartOfDay(25000);
  return 25000;
}

function paperSnapshot(): BrokerSnapshot {
  const equity = readPaperBalance();
  return {
    provider: "paper",
    connected: equity != null,
    equity,
    buyingPower: equity,
    cash: equity,
    daytradeCount: null,
    optionsLevel: null,
    error: equity == null ? "Paper balance unread. Enter the sandbox balance." : "",
    liveLocked: true,
    fallback: false,
  };
}

export async function syncBalance(provider: BrokerName): Promise<BrokerSnapshot> {
  if (provider === "paper") return paperSnapshot();
  try {
    const response = await fetch(`/api/broker?provider=${encodeURIComponent(provider)}`);
    const row = (await response.json()) as Omit<BrokerSnapshot, "fallback" | "provider"> & { provider: string };
    if (!row.connected || row.equity == null) {
      const paper = paperSnapshot();
      return {
        ...paper,
        provider,
        fallback: true,
        error: row.error || "Broker balance unread. Paper sandbox stays in use.",
      };
    }
    return {
      provider,
      connected: true,
      equity: row.equity,
      buyingPower: row.buyingPower,
      cash: row.cash,
      daytradeCount: row.daytradeCount,
      optionsLevel: row.optionsLevel,
      error: "",
      liveLocked: true,
      fallback: false,
    };
  } catch (error) {
    const paper = paperSnapshot();
    return {
      ...paper,
      provider,
      fallback: true,
      error: error instanceof Error ? error.message : "Broker sync unread. Paper sandbox stays in use.",
    };
  }
}
