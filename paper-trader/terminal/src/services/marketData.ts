import type { ChainPayload, ChartPayload } from "../types";

export async function fetchChart(symbol: string, frame: string): Promise<ChartPayload> {
  const response = await fetch(`/api/chart?symbol=${encodeURIComponent(symbol)}&frame=${encodeURIComponent(frame)}`);
  const payload = (await response.json()) as ChartPayload & { detail?: string };
  if (!response.ok || !payload.bars?.length) {
    throw new Error(payload.detail || `Chart unread for ${symbol} ${frame}`);
  }
  return payload;
}

export async function fetchChain(symbol: string): Promise<ChainPayload> {
  const response = await fetch(`/api/options?symbol=${encodeURIComponent(symbol)}`);
  const payload = (await response.json()) as ChainPayload;
  if (!response.ok) {
    return {
      ok: false,
      symbol,
      spot: null,
      source: "unread",
      contracts: [],
      detail: payload.detail || "Option chain unread",
    };
  }
  return payload;
}
