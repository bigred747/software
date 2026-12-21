import type { Bar } from "./types";

export type DeskBar = {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
};

export type LayerId =
  | "edge"
  | "readyaim"
  | "big4"
  | "pivots"
  | "vwap"
  | "trend"
  | "stack"
  | "ema200"
  | "profile"
  | "averages"
  | "fastslow"
  | "lesson"
  | "key"
  | "carter"
  | "stops"
  | "cross918";

export const DESK_LAYERS: Array<[LayerId, string, boolean]> = [
  ["edge", "Edge stop + Fire arrows", true],
  ["readyaim", "Ready · Aim · Fire", true],
  ["big4", "Big 4 Indicator Candles · closed bars only · forming bar slate", true],
  ["pivots", "Support · Resistance boxes", true],
  ["vwap", "VWAP", true],
  ["trend", "Green trend EMA 50", false],
  ["stack", "SMA 5 · 9 · 14 · 50 · 100 · 200", true],
  ["ema200", "200 EMA (red)", true],
  ["profile", "Volume + POC (right)", true],
  ["averages", "High · Close · Low", false],
  ["fastslow", "Fast · Slow", false],
  ["lesson", "Lesson arrows (extra)", false],
  ["key", "Chart notes", false],
  ["carter", "Carter EMA 8 · 21 · 34 · 55 · 89 · 200", true],
  ["stops", "2 ATR stop lines", true],
  ["cross918", "9/18 EMA cross on 5m", true],
];

export type WavePrefs = {
  n: number;
  atrMult: number;
  avgLen: number;
  avgType: "sma" | "ema";
  paint: boolean;
};

export const DEFAULT_WAVE: WavePrefs = { n: 6, atrMult: 0.7, avgLen: 6, avgType: "sma", paint: false };

type Nums = Array<number | null>;

export type PaperFrames = {
  big4Candles: (bars: DeskBar[], options?: { crypto?: boolean }) => { modes: string[]; ready: boolean; detail?: string };
  paintCandles: (ctx: CanvasRenderingContext2D, bars: DeskBar[], xAt: (index: number) => number, y: (price: number) => number, slot: number, paint: unknown) => void;
  momentumBars: (bars: DeskBar[], options?: { crypto?: boolean }) => { tone: string[]; volumeDot: boolean[]; locked: boolean[]; bias: string[] };
  stackAverages: (bars: DeskBar[]) => Array<{ length: number; color: string; name: string; values: Nums }>;
  averages: (bars: DeskBar[], length?: number) => { high: Nums; close: Nums; low: Nums };
  compression: (bars: DeskBar[], length?: number) => { momentum: Nums; level: number[] };
  trendPivots: (bars: DeskBar[]) => Record<string, number> | null;
  paintPivots: (ctx: CanvasRenderingContext2D, pivots: Record<string, number>, xAt: (index: number) => number, y: (price: number) => number, lastIndex: number) => void;
  closedFibRead: (bars: DeskBar[], frame: string, crypto: boolean) => { ready: boolean; levels: Array<{ kind: string; price: number }> };
  paintClosedFibs: (ctx: CanvasRenderingContext2D, fib: unknown, y: (price: number) => number, left: number, right: number) => void;
  priceScale: (bars: DeskBar[], extras: number[]) => { low: number; high: number; ready: boolean };
  pro: (bars: DeskBar[], equity?: number) => {
    ema50: Nums;
    ema200: Nums;
    vwap: Nums;
    profile: { rows: Array<{ low: number; high: number; volume: number }>; poc: number | null; high: number | null; low: number | null };
  };
  edge: (bars: DeskBar[], options?: { live?: boolean; vixBars?: DeskBar[] }) => {
    ready: boolean;
    call: string;
    score: number | null;
    trail: Nums;
    stages: Array<string | null>;
    marks: Array<{ index: number; side: string; precise?: boolean }>;
  };
  liveBar: (bars: DeskBar[], crypto: boolean) => boolean;
  closedBars: (bars: DeskBar[], crypto: boolean) => DeskBar[];
  lesson: (bars: DeskBar[]) => { arrows: Array<{ index: number; side: string }>; mood?: { score: number | null; label: string } };
  mood: (bars: DeskBar[]) => { score: number | null; label: string };
  trueMomentum: (bars: DeskBar[], length: number, calc: number, smooth: number) => { main: number[]; signal: number[]; up: boolean[]; down: boolean[]; length: number; ob: number; os: number };
  cciPane: (bars: DeskBar[]) => { slow: Nums; mid: Nums; fast: Nums; up: boolean[]; down: boolean[]; high: number; low: number; levels: number[] };
  volumeWave: (bars: DeskBar[], prefs: WavePrefs) => { up: Nums; dn: Nums; avg: Nums; n: number; atrMult: number; hasVolume: boolean };
  momentumTone: (current: number | null, previous: number | null) => string | null;
  squeezeTone: (level: number) => string;
  squeezeName: (level: number) => string;
  candlePlace: (bar: DeskBar, highLine: number | null, lowLine: number | null) => string;
  deskClearRead: (bars: DeskBar[]) => { bias: string; pctB: number | null; stage: string; vwapD: number | null; vwapW: number | null; vwapM: number | null } | null;
  rangeSeat: (bars: DeskBar[]) => { label?: string; seat?: string } | null;
  seatTrailRead: (bars: DeskBar[], options?: { live?: boolean }) => { ready: boolean; armed: boolean; call: string };
  leanBookRead: (bars: DeskBar[], options?: { live?: boolean }) => { ready: boolean; armed: boolean; prime: boolean };
  cycleMapRead: (bars: DeskBar[]) => { ready: boolean; signal: string; signalLabel?: string; label?: string };
  drawEdgeCalls: (ctx: CanvasRenderingContext2D, marks: unknown, dropped: number, count: number, xAt: (index: number) => number, top: number, bottom: number, left: number, right: number) => void;
};

declare global {
  interface Window {
    PaperFrames?: PaperFrames;
  }
}

export function deskBars(bars: Bar[]): DeskBar[] {
  return bars.map((bar) => ({
    date: bar.time,
    open: bar.open,
    high: bar.high,
    low: bar.low,
    close: bar.close,
    volume: bar.volume,
  }));
}

export function isCrypto(symbol: string): boolean {
  return symbol === "BTC" || symbol === "ETH" || symbol === "SOL";
}

export function loadDeskFrames(): Promise<PaperFrames> {
  if (window.PaperFrames) return Promise.resolve(window.PaperFrames);
  return new Promise((resolve, reject) => {
    const existing = document.querySelector("script[data-desk-frames]");
    const done = () => {
      if (window.PaperFrames) resolve(window.PaperFrames);
      else reject(new Error("Desk chart math did not load"));
    };
    if (existing) {
      existing.addEventListener("load", done);
      existing.addEventListener("error", () => reject(new Error("Desk chart math did not load")));
      return;
    }
    const script = document.createElement("script");
    script.src = "/frames.js";
    script.dataset.deskFrames = "1";
    script.onload = done;
    script.onerror = () => reject(new Error("Desk chart math did not load"));
    document.head.appendChild(script);
  });
}

export function sma(values: number[], window: number): Nums {
  const out: Nums = new Array(values.length).fill(null);
  let total = 0;
  values.forEach((value, index) => {
    total += value;
    if (index >= window) total -= values[index - window];
    if (index >= window - 1) out[index] = total / window;
  });
  return out;
}

export function readLayers(): Record<LayerId, boolean> {
  const chosen = {} as Record<LayerId, boolean>;
  DESK_LAYERS.forEach(([id, , on]) => {
    chosen[id] = on;
  });
  try {
    const saved = JSON.parse(localStorage.getItem("optionsDeskLayers") || "{}") as Record<string, boolean>;
    DESK_LAYERS.forEach(([id]) => {
      if (typeof saved[id] === "boolean") chosen[id] = saved[id];
    });
  } catch {
    /* Defaults stay. */
  }
  return chosen;
}

export function readWave(): WavePrefs {
  const chosen = { ...DEFAULT_WAVE };
  try {
    const saved = JSON.parse(localStorage.getItem("optionsDeskWave") || "{}") as Partial<WavePrefs>;
    if (saved.n && saved.n >= 2 && saved.n <= 80) chosen.n = Math.round(saved.n);
    if (saved.atrMult && saved.atrMult > 0 && saved.atrMult <= 5) chosen.atrMult = saved.atrMult;
    if (saved.avgLen && saved.avgLen >= 1 && saved.avgLen <= 80) chosen.avgLen = Math.round(saved.avgLen);
    if (saved.avgType === "ema" || saved.avgType === "sma") chosen.avgType = saved.avgType;
    if (typeof saved.paint === "boolean") chosen.paint = saved.paint;
  } catch {
    /* Defaults stay. */
  }
  return chosen;
}
