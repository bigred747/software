import { useEffect, useRef, useState } from "react";
import type { Bar } from "./types";
import type { CarterRead } from "./services/indicators";

type Props = {
  bars: Bar[];
  carter: CarterRead | null;
  visible: number;
  offset: number;
  frame: string;
};

const EMA_COLORS: Array<[keyof Pick<CarterRead, "ema8" | "ema21" | "ema34" | "ema55" | "ema89" | "ema200">, string]> = [
  ["ema8", "#f4f7fb"],
  ["ema21", "#6ea8ff"],
  ["ema34", "#3ddc97"],
  ["ema55", "#e2b15a"],
  ["ema89", "#c084fc"],
  ["ema200", "#ff6b7a"],
];

export function Chart({ bars, carter, visible, offset, frame }: Props) {
  const ref = useRef<HTMLCanvasElement | null>(null);

  const [widthTick, setWidthTick] = useState(0);

  useEffect(() => {
    const onResize = () => setWidthTick((value) => value + 1);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const parent = canvas.parentElement;
    const width = parent?.clientWidth || 800;
    const height = width < 520 ? 320 : 420;
    const scale = window.devicePixelRatio || 1;
    canvas.width = width * scale;
    canvas.height = height * scale;
    canvas.style.width = `${width}px`;
    canvas.style.height = `${height}px`;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.scale(scale, scale);
    ctx.fillStyle = "#0b1016";
    ctx.fillRect(0, 0, width, height);
    if (!bars.length || !carter) {
      ctx.fillStyle = "#93a0ae";
      ctx.fillText("Chart unread", 16, 28);
      return;
    }
    const end = Math.max(0, bars.length - offset);
    const start = Math.max(0, end - visible);
    const slice = bars.slice(start, end);
    if (!slice.length) return;
    const priceTop = 16;
    const priceHeight = height < 400 ? 200 : 280;
    const momTop = priceTop + priceHeight + 24;
    const momHeight = Math.max(48, height - momTop - 12);
    let min = Math.min(...slice.map((bar) => bar.low));
    let max = Math.max(...slice.map((bar) => bar.high));
    for (const [key] of EMA_COLORS) {
      for (let i = start; i < end; i += 1) {
        const value = carter[key][i];
        if (value != null) {
          min = Math.min(min, value);
          max = Math.max(max, value);
        }
      }
    }
    if (carter.stopLong != null) min = Math.min(min, carter.stopLong);
    if (carter.stopShort != null) max = Math.max(max, carter.stopShort);
    const pad = (max - min) * 0.06 || 1;
    min -= pad;
    max += pad;
    const xOf = (index: number) => 48 + (index + 0.5) * ((width - 64) / slice.length);
    const yOf = (price: number) => priceTop + ((max - price) / (max - min)) * priceHeight;
    const candleW = Math.max(2, ((width - 64) / slice.length) * 0.6);

    ctx.strokeStyle = "#243140";
    ctx.beginPath();
    ctx.moveTo(40, priceTop);
    ctx.lineTo(40, priceTop + priceHeight);
    ctx.stroke();
    ctx.fillStyle = "#93a0ae";
    ctx.font = "11px sans-serif";
    ctx.fillText(max.toFixed(2), 4, priceTop + 10);
    ctx.fillText(min.toFixed(2), 4, priceTop + priceHeight);

    slice.forEach((bar, index) => {
      const x = xOf(index);
      const up = bar.close >= bar.open;
      ctx.strokeStyle = up ? "#3ddc97" : "#ff6b7a";
      ctx.fillStyle = up ? "#3ddc97" : "#ff6b7a";
      ctx.beginPath();
      ctx.moveTo(x, yOf(bar.high));
      ctx.lineTo(x, yOf(bar.low));
      ctx.stroke();
      const top = yOf(Math.max(bar.open, bar.close));
      const bottom = yOf(Math.min(bar.open, bar.close));
      ctx.fillRect(x - candleW / 2, top, candleW, Math.max(1, bottom - top));
      const point = carter.squeeze[start + index];
      if (point?.on || point?.fired) {
        ctx.fillStyle = point.on ? "#ff6b7a" : "#3ddc97";
        ctx.beginPath();
        ctx.arc(x, priceTop + priceHeight - 8, 3, 0, Math.PI * 2);
        ctx.fill();
      }
    });

    for (const [key, color] of EMA_COLORS) {
      ctx.strokeStyle = color;
      ctx.beginPath();
      let started = false;
      slice.forEach((_, index) => {
        const value = carter[key][start + index];
        if (value == null) return;
        const x = xOf(index);
        const y = yOf(value);
        if (!started) {
          ctx.moveTo(x, y);
          started = true;
        } else ctx.lineTo(x, y);
      });
      ctx.stroke();
    }

    if (frame === "5m") {
      for (const [key, color] of [["ema9", "#f8fafc"], ["ema18", "#fb7185"]] as const) {
        ctx.strokeStyle = color;
        ctx.setLineDash([3, 3]);
        ctx.beginPath();
        let started = false;
        slice.forEach((_, index) => {
          const value = carter[key][start + index];
          if (value == null) return;
          const x = xOf(index);
          const y = yOf(value);
          if (!started) {
            ctx.moveTo(x, y);
            started = true;
          } else ctx.lineTo(x, y);
        });
        ctx.stroke();
        ctx.setLineDash([]);
      }
    }

    const drawStop = (price: number | null, color: string) => {
      if (price == null) return;
      ctx.strokeStyle = color;
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(40, yOf(price));
      ctx.lineTo(width - 8, yOf(price));
      ctx.stroke();
      ctx.setLineDash([]);
    };
    drawStop(carter.stopLong, "#e2b15a");
    drawStop(carter.stopShort, "#6ea8ff");

    const moms = slice.map((_, index) => carter.squeeze[start + index]?.momentum ?? 0);
    const momMax = Math.max(0.01, ...moms.map((value) => Math.abs(value)));
    const zero = momTop + momHeight / 2;
    slice.forEach((_, index) => {
      const point = carter.squeeze[start + index];
      const momentum = point?.momentum ?? 0;
      const color = point?.color === "cyan" ? "#22d3ee" : point?.color === "blue" ? "#1d4ed8" : point?.color === "red" ? "#ef4444" : point?.color === "yellow" ? "#eab308" : "#64748b";
      const h = (Math.abs(momentum) / momMax) * (momHeight / 2 - 4);
      ctx.fillStyle = color;
      const x = xOf(index);
      ctx.fillRect(x - candleW / 2, momentum >= 0 ? zero - h : zero, candleW, h);
    });
  }, [bars, carter, visible, offset, widthTick, frame]);

  return <canvas ref={ref} className="block w-full" />;
}
