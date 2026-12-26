import type { Bar } from "../types";

export function ema(values: number[], length: number): Array<number | null> {
  const out: Array<number | null> = Array(values.length).fill(null);
  if (values.length < length) return out;
  const k = 2 / (length + 1);
  let prev = values.slice(0, length).reduce((sum, value) => sum + value, 0) / length;
  out[length - 1] = prev;
  for (let i = length; i < values.length; i += 1) {
    prev = values[i] * k + prev * (1 - k);
    out[i] = prev;
  }
  return out;
}

export function sma(values: number[], length: number): Array<number | null> {
  const out: Array<number | null> = Array(values.length).fill(null);
  let sum = 0;
  for (let i = 0; i < values.length; i += 1) {
    sum += values[i];
    if (i >= length) sum -= values[i - length];
    if (i >= length - 1) out[i] = sum / length;
  }
  return out;
}

export function atr(bars: Bar[], length: number): Array<number | null> {
  const out: Array<number | null> = Array(bars.length).fill(null);
  if (bars.length < length + 1) return out;
  const ranges: number[] = [];
  for (let i = 0; i < bars.length; i += 1) {
    const prev = i === 0 ? bars[i].close : bars[i - 1].close;
    ranges.push(Math.max(bars[i].high - bars[i].low, Math.abs(bars[i].high - prev), Math.abs(bars[i].low - prev)));
  }
  let value = ranges.slice(1, length + 1).reduce((sum, item) => sum + item, 0) / length;
  out[length] = value;
  for (let i = length + 1; i < bars.length; i += 1) {
    value = (value * (length - 1) + ranges[i]) / length;
    out[i] = value;
  }
  return out;
}

function stdev(values: number[], length: number, index: number): number | null {
  if (index < length - 1) return null;
  const slice = values.slice(index - length + 1, index + 1);
  const mean = slice.reduce((sum, value) => sum + value, 0) / length;
  const variance = slice.reduce((sum, value) => sum + (value - mean) ** 2, 0) / length;
  return Math.sqrt(variance);
}

function linreg(values: number[]): number {
  const n = values.length;
  let sumX = 0;
  let sumY = 0;
  let sumXY = 0;
  let sumXX = 0;
  for (let i = 0; i < n; i += 1) {
    sumX += i;
    sumY += values[i];
    sumXY += i * values[i];
    sumXX += i * i;
  }
  const denom = n * sumXX - sumX * sumX;
  if (!denom) return values[n - 1] ?? 0;
  const slope = (n * sumXY - sumX * sumY) / denom;
  const intercept = (sumY - slope * sumX) / n;
  return intercept + slope * (n - 1);
}

export type SqueezePoint = {
  on: boolean;
  fired: boolean;
  momentum: number | null;
  color: "cyan" | "blue" | "red" | "yellow" | "flat";
};

export type CarterRead = {
  ema8: Array<number | null>;
  ema9: Array<number | null>;
  ema18: Array<number | null>;
  ema21: Array<number | null>;
  cross918: "BULL" | "BEAR" | "FLAT" | "UNREAD";
  ema34: Array<number | null>;
  ema55: Array<number | null>;
  ema89: Array<number | null>;
  ema200: Array<number | null>;
  stack: "GREEN" | "RED" | "MIXED" | "UNREAD";
  squeeze: SqueezePoint[];
  atr14: Array<number | null>;
  stopLong: number | null;
  stopShort: number | null;
  lastMomentum: number | null;
  squeezeOn: boolean;
  squeezeFired: boolean;
  momentumRising: boolean;
};

export function readCarter(bars: Bar[]): CarterRead {
  const closes = bars.map((bar) => bar.close);
  const ema8 = ema(closes, 8);
  const ema9 = ema(closes, 9);
  const ema18 = ema(closes, 18);
  const ema21 = ema(closes, 21);
  const ema34 = ema(closes, 34);
  const ema55 = ema(closes, 55);
  const ema89 = ema(closes, 89);
  const ema200 = ema(closes, 200);
  const last = bars.length - 1;
  const stackValues = [ema8[last], ema21[last], ema34[last], ema55[last], ema89[last]];
  let stack: CarterRead["stack"] = "UNREAD";
  if (stackValues.every((value) => value != null)) {
    const [a, b, c, d, e] = stackValues as number[];
    if (a > b && b > c && c > d && d > e) stack = "GREEN";
    else if (a < b && b < c && c < d && d < e) stack = "RED";
    else stack = "MIXED";
  }
  const mid = sma(closes, 20);
  const atr20 = atr(bars, 20);
  const deltas: number[] = [];
  const squeeze: SqueezePoint[] = [];
  for (let i = 0; i < bars.length; i += 1) {
    const basis = mid[i];
    const deviation = stdev(closes, 20, i);
    const range = atr20[i];
    let on = false;
    if (basis != null && deviation != null && range != null) {
      const bbUpper = basis + 2 * deviation;
      const bbLower = basis - 2 * deviation;
      const kcUpper = basis + 1.5 * range;
      const kcLower = basis - 1.5 * range;
      on = bbUpper < kcUpper && bbLower > kcLower;
    }
    let momentum: number | null = null;
    if (i >= 19) {
      const window = bars.slice(i - 19, i + 1);
      const highest = Math.max(...window.map((bar) => bar.high));
      const lowest = Math.min(...window.map((bar) => bar.low));
      const average = mid[i];
      if (average != null) {
        deltas.push(bars[i].close - ((highest + lowest) / 2 + average) / 2);
        if (deltas.length >= 20) momentum = linreg(deltas.slice(-20));
      }
    }
    const prev = squeeze[i - 1];
    const fired = Boolean(prev?.on && !on);
    let color: SqueezePoint["color"] = "flat";
    if (momentum != null && prev?.momentum != null) {
      if (momentum > 0 && momentum > prev.momentum) color = "cyan";
      else if (momentum > 0) color = "blue";
      else if (momentum < 0 && momentum < prev.momentum) color = "red";
      else if (momentum < 0) color = "yellow";
    }
    squeeze.push({ on, fired, momentum, color });
  }
  const atr14 = atr(bars, 14);
  const lastAtr = atr14[last];
  const lastClose = bars[last]?.close;
  const lastSqueeze = squeeze[last];
  const prevMomentum = squeeze[last - 1]?.momentum;
  const fast = ema9[last];
  const slow = ema18[last];
  const cross918 = fast == null || slow == null ? "UNREAD" : fast > slow ? "BULL" : fast < slow ? "BEAR" : "FLAT";
  return {
    ema8,
    ema9,
    ema18,
    ema21,
    cross918,
    ema34,
    ema55,
    ema89,
    ema200,
    stack,
    squeeze,
    atr14,
    stopLong: lastAtr != null && lastClose != null ? lastClose - 2 * lastAtr : null,
    stopShort: lastAtr != null && lastClose != null ? lastClose + 2 * lastAtr : null,
    lastMomentum: lastSqueeze?.momentum ?? null,
    squeezeOn: Boolean(lastSqueeze?.on),
    squeezeFired: Boolean(lastSqueeze?.fired),
    momentumRising:
      lastSqueeze?.momentum != null && prevMomentum != null ? lastSqueeze.momentum > prevMomentum : false,
  };
}
