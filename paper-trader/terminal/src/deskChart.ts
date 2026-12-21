import type { CarterRead } from "./services/indicators";
import type { DeskBar, LayerId, PaperFrames, WavePrefs } from "./deskFrames";
import { sma } from "./deskFrames";

export type ChartView = {
  bars: DeskBar[];
  carter: CarterRead | null;
  visible: number;
  offset: number;
  frame: string;
  symbol: string;
  crypto: boolean;
  layers: Record<LayerId, boolean>;
  wave: WavePrefs;
  vixBars: DeskBar[];
  fastLen: number;
  slowLen: number;
  ruler: number | null;
};

type Layout = {
  width: number;
  height: number;
  pad: number;
  plotRight: number;
  slot: number;
  start: number;
  slice: DeskBar[];
  history: DeskBar[];
  y: (price: number) => number;
  xAt: (index: number) => number;
  priceBottom: number;
};

function fit(canvas: HTMLCanvasElement, height: number): { ctx: CanvasRenderingContext2D; width: number; height: number } | null {
  const parent = canvas.parentElement;
  const width = parent?.clientWidth || canvas.clientWidth || 800;
  const scale = window.devicePixelRatio || 1;
  canvas.width = Math.floor(width * scale);
  canvas.height = Math.floor(height * scale);
  canvas.style.width = `${width}px`;
  canvas.style.height = `${height}px`;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  (canvas as HTMLCanvasElement & { paperWidth?: number; paperHeight?: number }).paperWidth = width;
  (canvas as HTMLCanvasElement & { paperWidth?: number; paperHeight?: number }).paperHeight = height;
  ctx.setTransform(scale, 0, 0, scale, 0, 0);
  ctx.fillStyle = "#0b1016";
  ctx.fillRect(0, 0, width, height);
  return { ctx, width, height };
}

function drawLine(ctx: CanvasRenderingContext2D, values: Array<number | null>, y: (price: number) => number, pad: number, slot: number, color: string, weight: number) {
  ctx.beginPath();
  let drawing = false;
  values.forEach((value, index) => {
    if (value == null || !Number.isFinite(value)) {
      drawing = false;
      return;
    }
    const x = pad + index * slot + slot / 2;
    if (!drawing) {
      ctx.moveTo(x, y(value));
      drawing = true;
    } else ctx.lineTo(x, y(value));
  });
  ctx.strokeStyle = color;
  ctx.lineWidth = weight;
  ctx.stroke();
  ctx.lineWidth = 1;
}

function drawArrow(ctx: CanvasRenderingContext2D, x: number, y: number, up: boolean, size = 10) {
  ctx.beginPath();
  if (up) {
    ctx.moveTo(x, y - size);
    ctx.lineTo(x - size * 0.82, y + size * 0.62);
    ctx.lineTo(x + size * 0.82, y + size * 0.62);
  } else {
    ctx.moveTo(x, y + size);
    ctx.lineTo(x - size * 0.82, y - size * 0.62);
    ctx.lineTo(x + size * 0.82, y - size * 0.62);
  }
  ctx.closePath();
  ctx.fill();
  ctx.lineWidth = Math.max(1.5, size / 7);
  ctx.strokeStyle = "#07090b";
  ctx.stroke();
  ctx.lineWidth = 1;
}

function formatPrice(value: number): string {
  if (!Number.isFinite(value)) return "—";
  if (Math.abs(value) >= 100) return value.toFixed(2);
  if (Math.abs(value) >= 1) return value.toFixed(3);
  return value.toFixed(4);
}

export function visibleSlice(bars: DeskBar[], visible: number, offset: number) {
  const end = Math.max(0, bars.length - offset);
  const start = Math.max(0, end - visible);
  return { start, end, slice: bars.slice(start, end) };
}

export function drawPrice(canvas: HTMLCanvasElement, frames: PaperFrames, view: ChartView): Layout | null {
  const fitted = fit(canvas, 420);
  if (!fitted) return null;
  const { ctx, width, height } = fitted;
  const history = view.bars;
  if (!history.length) {
    ctx.fillStyle = "#93a0ae";
    ctx.fillText("Chart unread", 16, 28);
    return null;
  }
  const { start, slice } = visibleSlice(history, view.visible, view.offset);
  if (!slice.length) return null;
  const priceBottom = height - 10;
  const studyLines = frames.averages(history, 34);
  const stack = frames.stackAverages(history);
  const pivots = frames.trendPivots(history);
  const fib = frames.closedFibRead(history, view.frame, view.crypto);
  const extras: number[] = [];
  const pushSeries = (series: Array<number | null> | undefined) => {
    (series || []).slice(start, start + slice.length).forEach((value) => {
      if (value != null && Number.isFinite(value)) extras.push(value);
    });
  };
  if (view.layers.averages) {
    pushSeries(studyLines.high);
    pushSeries(studyLines.close);
    pushSeries(studyLines.low);
  }
  if (view.layers.stack) stack.forEach((row) => pushSeries(row.values));
  if (pivots && view.layers.pivots) {
    ["resistance", "support", "confirmHigh", "confirmLow", "riskOffHigh", "riskOffLow"].forEach((key) => {
      const price = Number(pivots[key]);
      if (Number.isFinite(price)) extras.push(price);
    });
  }
  if (fib?.ready) {
    fib.levels.forEach((level) => {
      if (level.kind === "retrace" && Number.isFinite(level.price)) extras.push(level.price);
    });
  }
  const scaled = frames.priceScale(slice, extras);
  if (!scaled?.ready) return null;
  let low = scaled.low;
  let high = scaled.high;
  const span = high - low || 1;
  low -= span * 0.08;
  high += span * 0.08;
  ctx.font = "12px Segoe UI, sans-serif";
  const pad = Math.max(52, Math.ceil(ctx.measureText(formatPrice(Math.max(Math.abs(low), Math.abs(high)))).width) + 12);
  const rightGap = Math.max(72, Math.ceil(ctx.measureText(formatPrice(slice[slice.length - 1].close)).width) + 18);
  const plotRight = width - rightGap;
  const slot = (plotRight - pad) / slice.length;
  const y = (price: number) => 16 + ((high - price) / (high - low)) * (priceBottom - 28);
  const xAt = (index: number) => pad + index * slot + slot / 2;
  ctx.strokeStyle = "#2d3640";
  ctx.fillStyle = "#9aa6b2";
  for (let grid = 0; grid < 4; grid += 1) {
    const price = low + ((high - low) * grid) / 3;
    const line = y(price);
    ctx.beginPath();
    ctx.moveTo(pad, line);
    ctx.lineTo(plotRight, line);
    ctx.stroke();
    ctx.fillText(formatPrice(price), 4, line - 2);
  }

  const big4 = frames.big4Candles(history, { crypto: view.crypto });
  const waveStudy = frames.momentumBars(history, { crypto: view.crypto });
  if (view.layers.big4 && big4?.modes) {
    frames.paintCandles(ctx, slice, xAt, y, slot, big4.modes.slice(start, start + slice.length));
  } else if (view.wave.paint) {
    frames.paintCandles(ctx, slice, xAt, y, slot, {
      tone: waveStudy.tone.slice(start, start + slice.length),
      locked: waveStudy.locked.slice(start, start + slice.length),
      volumeDot: waveStudy.volumeDot.slice(start, start + slice.length),
      bias: waveStudy.bias.slice(start, start + slice.length),
    });
  } else {
    frames.paintCandles(ctx, slice, xAt, y, slot, null);
  }
  waveStudy.volumeDot.slice(start, start + slice.length).forEach((dot, index) => {
    if (!dot) return;
    const radius = Math.max(1.75, Math.min(3.5, slot * 0.22));
    ctx.beginPath();
    ctx.fillStyle = "#7dd3fc";
    ctx.arc(xAt(index), y(slice[index].low) + radius + 3, radius, 0, Math.PI * 2);
    ctx.fill();
  });

  if (frames.paintClosedFibs) frames.paintClosedFibs(ctx, fib, y, pad, plotRight);

  const desk = frames.pro(history, 0);
  ctx.save();
  ctx.beginPath();
  ctx.rect(pad, 8, plotRight - pad, priceBottom - 8);
  ctx.clip();
  if (view.layers.profile && desk.profile?.poc != null) {
    const most = Math.max(...desk.profile.rows.map((row) => row.volume), 1e-9);
    const room = (plotRight - pad) * 0.22;
    desk.profile.rows.forEach((row) => {
      const top = y(row.high);
      const bottom = y(row.low);
      const inside = desk.profile.low != null && desk.profile.high != null && row.low >= desk.profile.low - 1e-12 && row.high <= desk.profile.high + 1e-12;
      const barW = (row.volume / most) * room;
      ctx.fillStyle = inside ? "rgba(127, 150, 175, 0.30)" : "rgba(127, 150, 175, 0.14)";
      ctx.fillRect(plotRight - barW, top + 0.5, barW, Math.max(1, bottom - top - 1));
    });
  }
  if (view.layers.vwap) {
    ctx.setLineDash([6, 4]);
    drawLine(ctx, desk.vwap.slice(start, start + slice.length), y, pad, slot, "#3fd0e0", 1.75);
    ctx.setLineDash([]);
  }
  if (view.layers.trend) drawLine(ctx, desk.ema50.slice(start, start + slice.length), y, pad, slot, "#3ddc97", 1.85);
  if (view.layers.ema200) drawLine(ctx, desk.ema200.slice(start, start + slice.length), y, pad, slot, "#ff4d4d", 2.1);
  if (view.layers.profile && desk.profile?.poc != null) {
    const level = y(desk.profile.poc);
    ctx.setLineDash([8, 4]);
    ctx.strokeStyle = "#ffd166";
    ctx.lineWidth = 1.25;
    ctx.beginPath();
    ctx.moveTo(pad, level);
    ctx.lineTo(plotRight, level);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.font = "11px Segoe UI, sans-serif";
    ctx.fillStyle = "#ffd166";
    ctx.fillText("POC", Math.max(pad + 4, plotRight - ctx.measureText("POC").width - 6), Math.max(18, level - 3));
  }
  ctx.restore();

  const closes = history.map((bar) => bar.close);
  if (view.layers.fastslow) {
    drawLine(ctx, sma(closes, view.fastLen).slice(start, start + slice.length), y, pad, slot, "#7eb6ff", 1);
    drawLine(ctx, sma(closes, view.slowLen).slice(start, start + slice.length), y, pad, slot, "#e2b15a", 1);
  }
  if (view.layers.stack) {
    stack.forEach((row) => drawLine(ctx, row.values.slice(start, start + slice.length), y, pad, slot, row.color, row.length >= 100 ? 1.75 : 1.25));
  }
  if (view.layers.averages) {
    drawLine(ctx, studyLines.high.slice(start, start + slice.length), y, pad, slot, "#3ddc97", 2);
    drawLine(ctx, studyLines.close.slice(start, start + slice.length), y, pad, slot, "#5b9dff", 2);
    drawLine(ctx, studyLines.low.slice(start, start + slice.length), y, pad, slot, "#ff6b7a", 2);
  }
  if (pivots && view.layers.pivots) {
    frames.paintPivots(ctx, {
      ...pivots,
      fromHigh: Math.max(0, Number(pivots.fromHigh) - start),
      fromLow: Math.max(0, Number(pivots.fromLow) - start),
    }, xAt, y, slice.length - 1);
  }

  const live = frames.liveBar(history, view.crypto);
  const edge = frames.edge(history, { live, vixBars: view.vixBars });
  if (view.layers.edge && edge?.ready) {
    const trail = edge.trail.slice(start, start + slice.length);
    ctx.save();
    ctx.strokeStyle = "#e2b15a";
    ctx.lineWidth = 1.25;
    let drawing = false;
    trail.forEach((value, index) => {
      const x = pad + index * slot + slot / 2;
      if (value == null) {
        if (drawing) ctx.stroke();
        drawing = false;
        return;
      }
      if (!drawing) {
        ctx.beginPath();
        ctx.moveTo(x - slot / 2, y(value));
        drawing = true;
      } else ctx.lineTo(x - slot / 2, y(value));
      ctx.lineTo(x + slot / 2, y(value));
    });
    if (drawing) ctx.stroke();
    ctx.restore();
    paintFire(ctx, edge.marks, start, slice, y, pad, slot, priceBottom);
  }
  if (view.layers.readyaim && edge?.ready) paintReadyAim(ctx, edge.stages, start, slice, y, pad, slot, priceBottom);

  if (view.carter && view.layers.carter) {
    const colors: Array<[keyof Pick<CarterRead, "ema8" | "ema21" | "ema34" | "ema55" | "ema89" | "ema200">, string]> = [
      ["ema8", "#f4f7fb"],
      ["ema21", "#6ea8ff"],
      ["ema34", "#3ddc97"],
      ["ema55", "#e2b15a"],
      ["ema89", "#c084fc"],
      ["ema200", "#ff6b7a"],
    ];
    colors.forEach(([key, color]) => {
      drawLine(ctx, view.carter![key].slice(start, start + slice.length), y, pad, slot, color, 1.2);
    });
    slice.forEach((_, index) => {
      const point = view.carter!.squeeze[start + index];
      if (!point?.on && !point?.fired) return;
      ctx.fillStyle = point.on ? "#ff6b7a" : "#3ddc97";
      ctx.beginPath();
      ctx.arc(xAt(index), priceBottom - 10, 3, 0, Math.PI * 2);
      ctx.fill();
    });
  }
  if (view.carter && view.layers.cross918 && view.frame === "5m") {
    ctx.setLineDash([3, 3]);
    drawLine(ctx, view.carter.ema9.slice(start, start + slice.length), y, pad, slot, "#f8fafc", 1.2);
    drawLine(ctx, view.carter.ema18.slice(start, start + slice.length), y, pad, slot, "#fb7185", 1.2);
    ctx.setLineDash([]);
  }
  if (view.carter && view.layers.stops) {
    const stop = (price: number | null, color: string) => {
      if (price == null) return;
      ctx.strokeStyle = color;
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(pad, y(price));
      ctx.lineTo(plotRight, y(price));
      ctx.stroke();
      ctx.setLineDash([]);
    };
    stop(view.carter.stopLong, "#e2b15a");
    stop(view.carter.stopShort, "#6ea8ff");
  }

  if (view.layers.lesson) {
    const lesson = frames.lesson(frames.closedBars(history, view.crypto));
    (lesson.arrows || []).forEach((mark) => {
      const index = mark.index - start;
      if (index < 0 || index >= slice.length) return;
      const bar = slice[index];
      const up = mark.side === "buy";
      ctx.fillStyle = up ? "rgba(61,220,151,0.55)" : "rgba(255,107,122,0.55)";
      drawArrow(ctx, xAt(index), up ? y(bar.low) + 36 : y(bar.high) - 36, up, 8);
    });
  }

  const last = slice.length - 1;
  const lastBar = slice[last];
  if (view.layers.key && width >= 640) {
    const compressed = frames.compression(history, 20);
    const mode = view.layers.big4 && big4?.modes ? big4.modes[start + last] : null;
    const candleLabel = mode === "bull" || mode === "fire-bull"
      ? "big4indicator green"
      : mode === "bear" || mode === "fire-bear"
        ? "big4indicator red"
        : mode === "chop" || mode === "mixed"
          ? "big4indicator gray (mixed)"
          : lastBar.close >= lastBar.open ? "Candle green (up)" : "Candle red (down)";
    const candleColor = mode === "bull" || mode === "fire-bull" ? "#3ddc97" : mode === "bear" || mode === "fire-bear" ? "#ff4d4d" : mode === "chop" || mode === "mixed" ? "#9aa6b2" : lastBar.close >= lastBar.open ? "#3ddc97" : "#ff4d4d";
    const momentum = compressed.momentum[start + last];
    const prior = start + last > 0 ? compressed.momentum[start + last - 1] : null;
    const rising = momentum != null && (prior == null ? momentum >= 0 : momentum > prior);
    const fittedLesson = frames.lesson(frames.closedBars(history, view.crypto));
    const mood = fittedLesson.mood || frames.mood(history);
    const key = [
      [candleLabel, candleColor],
      ["Squeeze " + frames.squeezeName(compressed.level[start + last] || 0), frames.squeezeTone(compressed.level[start + last] || 0)],
      ["Momentum " + (momentum == null ? "—" : rising ? "rising" : "falling"), frames.momentumTone(momentum, prior) || "#9aa6b2"],
      [frames.candlePlace(lastBar, studyLines.high[start + last], studyLines.low[start + last]), "#d7e2ea"],
      [mood?.score != null ? mood.label + " " + mood.score : "Mood", mood?.label === "Fear" ? "#ff6b7a" : mood?.label === "Greed" ? "#3ddc97" : "#d7e2ea"],
    ] as Array<[string, string]>;
    const keyWidth = Math.max(...key.map((row) => ctx.measureText(row[0]).width)) + 16;
    ctx.fillStyle = "rgba(7, 9, 11, 0.92)";
    ctx.fillRect(pad + 6, 4, keyWidth, key.length * 15 + 8);
    key.forEach((row, index) => {
      ctx.fillStyle = row[1];
      ctx.fillText(row[0], pad + 14, 18 + index * 15);
    });
  }

  const lastTone = lastBar.close >= lastBar.open ? "#3ddc97" : "#ff4d4d";
  ctx.fillStyle = "#f4f7fb";
  ctx.font = "800 14px Segoe UI, sans-serif";
  ctx.fillText(view.symbol, pad + 8, 22);
  ctx.font = "12px Segoe UI, sans-serif";
  ctx.fillStyle = lastTone;
  ctx.fillText(formatPrice(lastBar.close), Math.min(plotRight + 8, width - 48), Math.max(14, Math.min(priceBottom - 8, y(lastBar.close))));

  if (view.ruler != null && view.ruler >= start && view.ruler < start + slice.length) {
    const index = view.ruler - start;
    const bar = slice[index];
    ctx.save();
    ctx.setLineDash([3, 3]);
    ctx.strokeStyle = "rgba(231, 237, 243, 0.62)";
    ctx.beginPath();
    ctx.moveTo(xAt(index), 8);
    ctx.lineTo(xAt(index), height - 6);
    ctx.stroke();
    ctx.strokeStyle = bar.close >= bar.open ? "#3ddc97" : "#ff6b7a";
    ctx.beginPath();
    ctx.moveTo(pad, y(bar.close));
    ctx.lineTo(plotRight, y(bar.close));
    ctx.stroke();
    ctx.restore();
  }

  return { width, height, pad, plotRight, slot, start, slice, history, y, xAt, priceBottom };
}

function paintReadyAim(ctx: CanvasRenderingContext2D, stages: Array<string | null>, dropped: number, bars: DeskBar[], y: (price: number) => number, pad: number, slot: number, priceBottom: number) {
  ctx.save();
  ctx.font = "bold 9px Segoe UI, sans-serif";
  ctx.textAlign = "center";
  (stages || []).forEach((stage, absolute) => {
    if (!stage || stage === "fire") return;
    const index = absolute - dropped;
    if (index < 0 || index >= bars.length) return;
    const ready = stage === "ready";
    const at = Math.min(priceBottom - 10, y(bars[index].low) + 18);
    ctx.fillStyle = ready ? "#e2b15a" : "#ff9f43";
    ctx.beginPath();
    ctx.arc(pad + index * slot + slot / 2, at, Math.max(3.5, Math.min(5.5, slot * 0.35)), 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#07090b";
    ctx.fillText(ready ? "R" : "A", pad + index * slot + slot / 2, at + 3);
  });
  ctx.restore();
}

function paintFire(ctx: CanvasRenderingContext2D, marks: Array<{ index: number; side: string; precise?: boolean }>, dropped: number, bars: DeskBar[], y: (price: number) => number, pad: number, slot: number, priceBottom: number) {
  ctx.save();
  ctx.font = "bold 11px Segoe UI, sans-serif";
  ctx.textAlign = "center";
  (marks || []).forEach((mark) => {
    const index = mark.index - dropped;
    if (index < 0 || index >= bars.length) return;
    const buy = mark.side === "buy";
    const x = pad + index * slot + slot / 2;
    const tip = Math.max(14, Math.min(22, slot * 1.8));
    const at = buy ? Math.min(priceBottom - tip - 8, y(bars[index].low) + tip + 10) : Math.max(28, y(bars[index].high) - tip - 10);
    ctx.fillStyle = buy ? "#3ddc97" : "#ff4d4d";
    drawArrow(ctx, x, at, buy, tip);
    const label = buy ? "BUY" : "SELL";
    const width = ctx.measureText(label).width + 10;
    const tagY = buy ? at + tip + 12 : at - tip - 12;
    ctx.fillStyle = buy ? "#3ddc97" : "#ff4d4d";
    ctx.fillRect(x - width / 2, tagY - 8, width, 16);
    ctx.fillStyle = "#07090b";
    ctx.fillText(label, x, tagY + 4);
    const fire = buy && mark.precise ? "FIRE · big4" : "FIRE";
    const fireW = ctx.measureText(fire).width + 8;
    const fireY = buy ? tagY + 14 : tagY - 14;
    ctx.fillStyle = buy ? "rgba(61,220,151,0.92)" : "rgba(255,77,77,0.92)";
    ctx.fillRect(x - fireW / 2, fireY - 7, fireW, 14);
    ctx.fillStyle = "#07090b";
    ctx.fillText(fire, x, fireY + 3);
  });
  ctx.restore();
}

function studyFrame(canvas: HTMLCanvasElement, height: number, count: number) {
  const fitted = fit(canvas, height);
  if (!fitted || count < 1) return null;
  const pad = 52;
  const plotRight = fitted.width - 72;
  const slot = (plotRight - pad) / count;
  return { ...fitted, pad, plotRight, slot };
}

export function drawTmo(canvas: HTMLCanvasElement, frames: PaperFrames, view: ChartView) {
  const { start, slice } = visibleSlice(view.bars, view.visible, view.offset);
  const frame = studyFrame(canvas, 150, slice.length);
  if (!frame) return;
  const { ctx, height, pad, plotRight, slot } = frame;
  const study = frames.trueMomentum(view.bars, 14, 5, 3);
  const main = study.main.slice(start, start + slice.length);
  const signal = study.signal.slice(start, start + slice.length);
  const up = study.up.slice(start, start + slice.length);
  const down = study.down.slice(start, start + slice.length);
  const y = (value: number) => 22 + ((study.length - value) / (study.length * 2)) * (height - 30);
  ctx.fillStyle = "rgba(255, 77, 77, 0.12)";
  ctx.fillRect(pad, y(study.length), plotRight - pad, Math.max(1, y(study.ob) - y(study.length)));
  ctx.fillStyle = "rgba(61, 220, 151, 0.12)";
  ctx.fillRect(pad, y(study.os), plotRight - pad, Math.max(1, y(-study.length) - y(study.os)));
  ctx.font = "11px Segoe UI, sans-serif";
  ctx.setLineDash([3, 3]);
  ctx.strokeStyle = "#5a6570";
  [study.ob, 0, study.os].forEach((level) => {
    ctx.beginPath();
    ctx.moveTo(pad, y(level));
    ctx.lineTo(plotRight, y(level));
    ctx.stroke();
    ctx.fillStyle = "#8b98a5";
    ctx.fillText(String(level), 4, y(level) + 4);
  });
  ctx.setLineDash([]);
  for (let index = 1; index < main.length; index += 1) {
    if (main[index] == null || signal[index] == null || main[index - 1] == null || signal[index - 1] == null) continue;
    ctx.beginPath();
    ctx.moveTo(pad + (index - 1) * slot + slot / 2, y(main[index - 1]));
    ctx.lineTo(pad + index * slot + slot / 2, y(main[index]));
    ctx.lineTo(pad + index * slot + slot / 2, y(signal[index]));
    ctx.lineTo(pad + (index - 1) * slot + slot / 2, y(signal[index - 1]));
    ctx.closePath();
    ctx.fillStyle = main[index] >= signal[index] ? "rgba(61, 220, 151, 0.38)" : "rgba(255, 77, 77, 0.38)";
    ctx.fill();
  }
  const stroke = (values: number[], weight: number) => {
    ctx.lineWidth = weight;
    for (let index = 1; index < values.length; index += 1) {
      if (values[index] == null || values[index - 1] == null || main[index] == null || signal[index] == null) continue;
      ctx.strokeStyle = main[index] >= signal[index] ? "#3ddc97" : "#ff4d4d";
      ctx.beginPath();
      ctx.moveTo(pad + (index - 1) * slot + slot / 2, y(values[index - 1]));
      ctx.lineTo(pad + index * slot + slot / 2, y(values[index]));
      ctx.stroke();
    }
    ctx.lineWidth = 1;
  };
  stroke(main, 2.35);
  stroke(signal, 1.6);
  up.forEach((mark, index) => {
    if (!mark || main[index] == null) return;
    ctx.fillStyle = "#3ddc97";
    drawArrow(ctx, pad + index * slot + slot / 2, Math.min(height - 8, y(main[index]) + 12), true);
  });
  down.forEach((mark, index) => {
    if (!mark || main[index] == null) return;
    ctx.fillStyle = "#ff4d4d";
    drawArrow(ctx, pad + index * slot + slot / 2, Math.max(28, y(main[index]) - 12), false);
  });
  const last = main.length - 1;
  const bull = main[last] != null && signal[last] != null && main[last] >= signal[last];
  const banner = `${view.symbol}  ·  TMO 14/5/3  |  Main ${main[last] == null ? "—" : main[last].toFixed(2)}  |  Signal ${signal[last] == null ? "—" : signal[last].toFixed(2)}${main[last] != null && signal[last] != null ? (bull ? "  |  GREEN" : "  |  RED") : ""}`;
  ctx.fillStyle = bull ? "#0b2a1c" : "#2a0b10";
  ctx.fillRect(pad, 2, Math.min(plotRight - pad, ctx.measureText(banner).width + 16), 16);
  ctx.fillStyle = bull ? "#3ddc97" : "#ff4d4d";
  ctx.fillText(banner, pad + 6, 14);
  const edge = frames.edge(view.bars, { live: frames.liveBar(view.bars, view.crypto), vixBars: view.vixBars });
  if (edge?.ready) frames.drawEdgeCalls(ctx, edge.marks, start, slice.length, (index) => pad + index * slot + slot / 2, 20, height - 4, pad, plotRight);
}

export function drawSqueeze(canvas: HTMLCanvasElement, frames: PaperFrames, view: ChartView) {
  const { start, slice } = visibleSlice(view.bars, view.visible, view.offset);
  const frame = studyFrame(canvas, 130, slice.length);
  if (!frame) return;
  const { ctx, height, pad, plotRight, slot } = frame;
  const compressed = frames.compression(view.bars, 20);
  const momentum = compressed.momentum.slice(start, start + slice.length);
  const squeeze = compressed.level.slice(start, start + slice.length);
  const zero = (20 + height - 8) / 2;
  const scale = Math.max(...momentum.map((value) => Math.abs(value || 0)), 1e-9);
  ctx.strokeStyle = "#2d3640";
  ctx.beginPath();
  ctx.moveTo(pad, zero);
  ctx.lineTo(plotRight, zero);
  ctx.stroke();
  momentum.forEach((value, index) => {
    if (value == null) return;
    const previous = index === 0 ? compressed.momentum[start - 1] : momentum[index - 1];
    const room = Math.max(4, (height - 8 - 20) / 2 - 4);
    const barHeight = (Math.abs(value) / scale) * room;
    ctx.fillStyle = frames.momentumTone(value, previous == null ? null : previous) || "#9aa6b2";
    ctx.fillRect(pad + index * slot + slot / 2 - Math.max(1, slot * 0.28), value >= 0 ? zero - barHeight : zero, Math.max(2, slot * 0.56), Math.max(1, barHeight));
    ctx.fillStyle = frames.squeezeTone(squeeze[index] || 0);
    ctx.beginPath();
    ctx.arc(pad + index * slot + slot / 2, zero, Math.max(2, Math.min(3.5, slot * 0.18)), 0, Math.PI * 2);
    ctx.fill();
  });
  const last = momentum.length - 1;
  ctx.font = "11px Segoe UI, sans-serif";
  ctx.fillStyle = "#d7e2ea";
  ctx.fillText("Squeeze momentum  |  " + (momentum[last] == null ? "—" : Number(momentum[last]).toFixed(3)) + "  |  " + frames.squeezeName(squeeze[last] || 0), pad, 12);
}

export function drawCci(canvas: HTMLCanvasElement, frames: PaperFrames, view: ChartView) {
  const { start, slice } = visibleSlice(view.bars, view.visible, view.offset);
  const frame = studyFrame(canvas, 150, slice.length);
  if (!frame) return;
  const { ctx, height, pad, plotRight, slot } = frame;
  const pane = frames.cciPane(view.bars);
  const slow = pane.slow.slice(start, start + slice.length);
  const mid = pane.mid.slice(start, start + slice.length);
  const fast = pane.fast.slice(start, start + slice.length);
  const y = (value: number) => 22 + ((pane.high - value) / (pane.high - pane.low || 1)) * (height - 30);
  ctx.font = "11px Segoe UI, sans-serif";
  ctx.setLineDash([3, 3]);
  pane.levels.forEach((level) => {
    ctx.strokeStyle = level === 0 ? "#5a6570" : "#3a4655";
    ctx.beginPath();
    ctx.moveTo(pad, y(level));
    ctx.lineTo(plotRight, y(level));
    ctx.stroke();
    ctx.fillStyle = "#8b98a5";
    ctx.fillText(String(level), 4, y(level) + 4);
  });
  ctx.setLineDash([]);
  drawLine(ctx, slow, y, pad, slot, "#f4f7fb", 1.6);
  drawLine(ctx, mid, y, pad, slot, "#facc15", 1.25);
  drawLine(ctx, fast, y, pad, slot, "#22d3ee", 1.15);
  pane.up.slice(start, start + slice.length).forEach((mark, index) => {
    if (!mark || slow[index] == null) return;
    ctx.fillStyle = "#3ddc97";
    drawArrow(ctx, pad + index * slot + slot / 2, Math.min(height - 8, y(slow[index]!) + 12), true);
  });
  pane.down.slice(start, start + slice.length).forEach((mark, index) => {
    if (!mark || slow[index] == null) return;
    ctx.fillStyle = "#ff4d4d";
    drawArrow(ctx, pad + index * slot + slot / 2, Math.max(28, y(slow[index]!) - 12), false);
  });
  const last = slow.length - 1;
  const banner = "CCI 50 / 14 / 5  |  " + [slow[last], mid[last], fast[last]].map((value) => (value == null ? "—" : value.toFixed(1))).join("  ");
  ctx.fillStyle = "#1b2430";
  ctx.fillRect(pad, 2, Math.min(plotRight - pad, ctx.measureText(banner).width + 16), 16);
  ctx.fillStyle = "#d7e2ea";
  ctx.fillText(banner, pad + 6, 14);
}

export function drawVolumeWave(canvas: HTMLCanvasElement, frames: PaperFrames, view: ChartView) {
  const { start, slice } = visibleSlice(view.bars, view.visible, view.offset);
  const frame = studyFrame(canvas, 150, slice.length);
  if (!frame) return;
  const { ctx, height, pad, plotRight, slot } = frame;
  const study = frames.volumeWave(view.bars, view.wave);
  const up = study.up.slice(start, start + slice.length);
  const dn = study.dn.slice(start, start + slice.length);
  const avg = study.avg.slice(start, start + slice.length);
  const zero = (22 + height - 10) / 2;
  const scale = Math.max(...up.map((value) => Math.abs(value || 0)), ...dn.map((value) => Math.abs(value || 0)), ...avg.map((value) => Math.abs(value || 0)), 1e-9);
  ctx.strokeStyle = "#2d3640";
  ctx.beginPath();
  ctx.moveTo(pad, zero);
  ctx.lineTo(plotRight, zero);
  ctx.stroke();
  const room = Math.max(4, (height - 10 - 22) / 2 - 4);
  up.forEach((value, index) => {
    if (value == null || value === 0) return;
    const barHeight = (Math.abs(value) / scale) * room;
    ctx.fillStyle = "#3ddc97";
    ctx.fillRect(pad + index * slot + slot / 2 - Math.max(1, slot * 0.28), zero - barHeight, Math.max(2, slot * 0.56), Math.max(1, barHeight));
  });
  dn.forEach((value, index) => {
    if (value == null || value === 0) return;
    const barHeight = (Math.abs(value) / scale) * room;
    ctx.fillStyle = "#ff4d4d";
    ctx.fillRect(pad + index * slot + slot / 2 - Math.max(1, slot * 0.28), zero, Math.max(2, slot * 0.56), Math.max(1, barHeight));
  });
  drawLine(ctx, avg, (value) => zero - (value / scale) * room, pad, slot, "#22d3ee", 1.35);
  const last = up.length - 1;
  const side = up[last] != null && (up[last] || 0) > 0 ? "UP" : dn[last] != null && (dn[last] || 0) < 0 ? "DN" : "—";
  const banner = study.hasVolume ? `Volume Wave  |  Hull ATR ${study.n} × ${study.atrMult}  |  ${side}` : "Volume Wave  |  No volume from this feed";
  ctx.font = "11px Segoe UI, sans-serif";
  ctx.fillStyle = "#1b2430";
  ctx.fillRect(pad, 2, Math.min(plotRight - pad, ctx.measureText(banner).width + 16), 16);
  ctx.fillStyle = "#d7e2ea";
  ctx.fillText(banner, pad + 6, 14);
}

export function chartFlags(frames: PaperFrames, view: ChartView): Array<{ text: string; kind: string }> {
  const history = view.bars;
  if (!history.length) return [];
  const last = history[history.length - 1];
  const stack = frames.stackAverages(history);
  const sma50 = stack.find((row) => row.length === 50)?.values.at(-1);
  const sma200 = stack.find((row) => row.length === 200)?.values.at(-1);
  const bull = sma50 != null && sma200 != null && last.close >= sma50 && sma50 >= sma200;
  const bear = sma50 != null && sma200 != null && last.close <= sma50 && sma50 <= sma200;
  const look = Math.min(20, history.length - 1);
  let hi = -Infinity;
  let lo = Infinity;
  for (let index = history.length - 1 - look; index < history.length - 1; index += 1) {
    if (index < 0) continue;
    hi = Math.max(hi, history[index].high);
    lo = Math.min(lo, history[index].low);
  }
  const compressed = frames.compression(history, 20);
  let dots = 0;
  for (let index = compressed.level.length - 1; index >= 0 && compressed.level[index] > 0; index -= 1) dots += 1;
  const squeezeLevel = compressed.level[compressed.level.length - 1] || 0;
  const momentum = compressed.momentum[compressed.momentum.length - 1];
  const prior = compressed.momentum[compressed.momentum.length - 2] ?? null;
  const edge = frames.edge(history, { live: frames.liveBar(history, view.crypto), vixBars: view.vixBars });
  const desk = frames.pro(history, 0);
  const chips: Array<{ text: string; kind: string }> = [{ text: bull ? "Trend bullish" : bear ? "Trend bearish" : "Trend mixed", kind: bull ? "bull" : bear ? "bear" : "" }];
  if (Number.isFinite(lo) && last.close < lo) chips.push({ text: "Breakdown", kind: "break" });
  else if (Number.isFinite(hi) && last.close > hi) chips.push({ text: "Breakout", kind: "bull" });
  if (dots >= 5 || squeezeLevel > 0) chips.push({ text: dots >= 5 ? "Squeeze alert · " + dots + " dots" : "Squeeze " + frames.squeezeName(squeezeLevel), kind: "alert" });
  if (edge?.ready) chips.push({ text: "Edge " + edge.call + " " + edge.score + "/5", kind: edge.call === "BUY" || edge.call === "HOLD" ? "score" : edge.call === "SELL" ? "break" : "" });
  if (momentum != null) {
    const rising = prior == null ? momentum >= 0 : momentum > prior;
    chips.push({ text: (rising ? "Mom up " : "Mom down ") + Number(momentum).toFixed(1), kind: rising && momentum >= 0 ? "score" : momentum < 0 && !rising ? "break" : "" });
  }
  const vwap = desk.vwap?.[desk.vwap.length - 1];
  if (vwap != null) chips.push({ text: "VWAP " + formatPrice(vwap), kind: "vwap" });
  return chips;
}

function laneAlignLabel(view: ChartView): string {
  try {
    const parent = window.parent as Window & { readLaneAlign?: (symbol: string, bars: DeskBar[]) => { lane?: string } };
    const read = parent !== window && typeof parent.readLaneAlign === "function" ? parent.readLaneAlign(view.symbol, view.bars) : null;
    if (!read || !read.lane || read.lane === "unread") return view.symbol === "SPY" || view.symbol === "QQQ" || view.crypto ? "Skip" : "Unread";
    return read.lane === "open" ? "Open" : read.lane === "soft" ? "Soft" : read.lane === "closed" ? "Closed" : read.lane === "skip" ? "Skip" : "Unread";
  } catch {
    return "Unread";
  }
}

export function deskBoxes(frames: PaperFrames, view: ChartView): Array<{ k: string; v: string }> {
  const history = view.bars;
  const read = frames.deskClearRead(history);
  const live = frames.liveBar(history, view.crypto);
  const seat = frames.rangeSeat(history);
  const trail = frames.seatTrailRead(history, { live });
  const lean = frames.leanBookRead(history, { live });
  const cycle = frames.cycleMapRead(history);
  const vix = view.vixBars.length ? view.vixBars[view.vixBars.length - 1].close : null;
  return [
    { k: "TICK", v: "No feed" },
    { k: "ADD", v: "No feed" },
    { k: "TRIN", v: "No feed" },
    { k: "VOLD", v: "No feed" },
    { k: "VIX", v: vix == null ? "No feed" : formatPrice(vix) },
    { k: "VWAP D", v: read?.vwapD == null ? "—" : formatPrice(read.vwapD) },
    { k: "VWAP W", v: read?.vwapW == null ? "—" : formatPrice(read.vwapW) },
    { k: "VWAP M", v: read?.vwapM == null ? "—" : formatPrice(read.vwapM) },
    { k: "big4indicator", v: read?.bias || "Waiting" },
    { k: "Bol %B 20", v: read?.pctB == null ? "—" : read.pctB.toFixed(1) },
    { k: "Stage", v: read?.stage || "Waiting" },
    { k: "Lane Align", v: laneAlignLabel(view) },
    { k: "Range Seat", v: seat?.label ? seat.label.replace("Seat ", "") : seat?.seat || "—" },
    { k: "Seat Trail", v: !trail?.ready ? "—" : trail.armed ? "Armed" : trail.call || "Wait" },
    { k: "Lean Book", v: !lean?.ready ? "—" : lean.prime ? "Prime" : lean.armed ? "Armed" : "Wait" },
    { k: "Cycle", v: cycle?.ready ? (cycle.signal !== "none" ? cycle.signalLabel || cycle.label || "Cycle" : cycle.label || "Cycle") : "—" },
  ];
}
