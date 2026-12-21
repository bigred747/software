import { useEffect, useMemo, useRef, useState } from "react";
import type { Bar } from "./types";
import type { CarterRead } from "./services/indicators";
import { chartFlags, deskBoxes, drawCci, drawPrice, drawSqueeze, drawTmo, drawVolumeWave, visibleSlice } from "./deskChart";
import { DESK_LAYERS, deskBars, isCrypto, loadDeskFrames, readLayers, readWave, type LayerId, type PaperFrames, type WavePrefs } from "./deskFrames";
import { fetchChart } from "./services/marketData";

type Props = {
  bars: Bar[];
  carter: CarterRead | null;
  visible: number;
  offset: number;
  frame: string;
  symbol: string;
};

export function Chart({ bars, carter, visible, offset, frame, symbol }: Props) {
  const priceRef = useRef<HTMLCanvasElement | null>(null);
  const tmoRef = useRef<HTMLCanvasElement | null>(null);
  const sqzRef = useRef<HTMLCanvasElement | null>(null);
  const cciRef = useRef<HTMLCanvasElement | null>(null);
  const volRef = useRef<HTMLCanvasElement | null>(null);
  const [frames, setFrames] = useState<PaperFrames | null>(null);
  const [frameError, setFrameError] = useState("");
  const [layers, setLayers] = useState<Record<LayerId, boolean>>(() => readLayers());
  const [layersOpen, setLayersOpen] = useState(false);
  const [wave, setWave] = useState<WavePrefs>(() => readWave());
  const [widthTick, setWidthTick] = useState(0);
  const [ruler, setRuler] = useState<number | null>(null);
  const [read, setRead] = useState("Click a candle.");
  const [openPanes, setOpenPanes] = useState({ tmo: true, sqz: true, cci: true, vol: true });
  const [vixBars, setVixBars] = useState<Bar[]>([]);

  useEffect(() => {
    loadDeskFrames().then(setFrames).catch((error: unknown) => setFrameError(error instanceof Error ? error.message : "Desk chart math did not load"));
  }, []);

  useEffect(() => {
    let cancelled = false;
    fetchChart("^VIX", "1D")
      .then((payload) => {
        if (!cancelled) setVixBars(payload.bars);
      })
      .catch(() => {
        if (!cancelled) setVixBars([]);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    const onResize = () => setWidthTick((value) => value + 1);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  const history = useMemo(() => deskBars(bars), [bars]);
  const view = useMemo(() => ({
    bars: history,
    carter,
    visible,
    offset,
    frame,
    symbol,
    crypto: isCrypto(symbol),
    layers,
    wave,
    vixBars: deskBars(vixBars),
    fastLen: 10,
    slowLen: 30,
    ruler,
  }), [history, carter, visible, offset, frame, symbol, layers, wave, vixBars, ruler]);

  useEffect(() => {
    if (!frames || !priceRef.current) return;
    drawPrice(priceRef.current, frames, view);
    if (openPanes.tmo && tmoRef.current) drawTmo(tmoRef.current, frames, view);
    if (openPanes.sqz && sqzRef.current) drawSqueeze(sqzRef.current, frames, view);
    if (openPanes.cci && cciRef.current) drawCci(cciRef.current, frames, view);
    if (openPanes.vol && volRef.current) drawVolumeWave(volRef.current, frames, view);
  }, [frames, view, openPanes, widthTick]);

  const flags = frames ? chartFlags(frames, view) : [];
  const boxes = frames ? deskBoxes(frames, view) : [];

  const toggle = (id: LayerId) => {
    setLayers((current) => {
      const next = { ...current, [id]: !current[id] };
      try {
        localStorage.setItem("optionsDeskLayers", JSON.stringify(next));
      } catch {
        /* The choice still holds for this page. */
      }
      return next;
    });
  };

  const saveWave = (next: WavePrefs) => {
    setWave(next);
    try {
      localStorage.setItem("optionsDeskWave", JSON.stringify(next));
    } catch {
      /* The choice still holds for this page. */
    }
  };

  return (
    <div className="space-y-2">
      {frameError ? <p className="text-sm text-[#ff6b7a]">{frameError}</p> : null}
      <div className="flex flex-wrap gap-1">
        {boxes.map((box) => (
          <span key={box.k} className="rounded border border-[#2c3a4a] px-2 py-1 text-[11px] text-[#c5d0db]">{box.k} · {box.v}</span>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <button className="rounded bg-[#182230] px-2 py-1 text-xs" onClick={() => setLayersOpen((value) => !value)}>Layers</button>
        <p className="text-xs text-[#93a0ae]">{read}</p>
      </div>
      {layersOpen ? (
        <div className="flex flex-wrap gap-1">
          {DESK_LAYERS.map(([id, name]) => (
            <button key={id} className={`rounded px-2 py-1 text-[11px] ${layers[id] ? "bg-[#1c3a2c] text-[#d7f5e4]" : "bg-[#161e28] text-[#93a0ae]"}`} onClick={() => toggle(id)}>
              {name}
            </button>
          ))}
        </div>
      ) : null}
      <div className="flex flex-wrap gap-1">
        {flags.map((flag) => (
          <span key={flag.text} className="rounded bg-[#161e28] px-2 py-1 text-[11px]">{flag.text}</span>
        ))}
      </div>
      <canvas
        ref={priceRef}
        className="block w-full"
        aria-label="Price chart"
        onClick={(event) => {
          const canvas = priceRef.current;
          if (!canvas || !history.length) return;
          const rect = canvas.getBoundingClientRect();
          const { start, slice } = visibleSlice(history, visible, offset);
          const pad = 52;
          const plotRight = rect.width - 72;
          const slot = (plotRight - pad) / slice.length;
          const index = Math.max(0, Math.min(slice.length - 1, Math.floor((event.clientX - rect.left - pad) / slot)));
          const bar = slice[index];
          setRuler(start + index);
          setRead(`${bar.date.slice(0, 16).replace("T", " ")} · O ${bar.open.toFixed(2)} H ${bar.high.toFixed(2)} L ${bar.low.toFixed(2)} C ${bar.close.toFixed(2)}`);
        }}
      />
      {([
        ["tmo", "TMO 14/5/3", tmoRef],
        ["sqz", "Squeeze momentum", sqzRef],
        ["cci", "CCI 50 · 14 · 5", cciRef],
        ["vol", "Volume Wave · Desk Waves", volRef],
      ] as const).map(([id, label, ref]) => (
        <section key={id} className="rounded border border-[#243140]">
          <button className="flex w-full items-center gap-2 px-2 py-1 text-left text-xs" onClick={() => setOpenPanes((current) => ({ ...current, [id]: !current[id] }))}>
            <span>{openPanes[id] ? "▾" : "▸"}</span>
            <span>{label}</span>
          </button>
          {id === "vol" && openPanes.vol ? (
            <div className="flex flex-wrap gap-2 px-2 pb-1 text-[11px] text-[#c5d0db]">
              <label>n <input className="w-12 bg-[#0d1218]" type="number" min={2} max={80} value={wave.n} onChange={(event) => saveWave({ ...wave, n: Number(event.target.value) || 6 })} /></label>
              <label>ATRmult <input className="w-14 bg-[#0d1218]" type="number" min={0.1} max={5} step={0.1} value={wave.atrMult} onChange={(event) => saveWave({ ...wave, atrMult: Number(event.target.value) || 0.7 })} /></label>
              <label>Avg <input className="w-12 bg-[#0d1218]" type="number" min={1} max={80} value={wave.avgLen} onChange={(event) => saveWave({ ...wave, avgLen: Number(event.target.value) || 6 })} /></label>
              <label>AvgType
                <select className="bg-[#0d1218]" value={wave.avgType} onChange={(event) => saveWave({ ...wave, avgType: event.target.value === "ema" ? "ema" : "sma" })}>
                  <option value="sma">SMA</option>
                  <option value="ema">EMA</option>
                </select>
              </label>
              <label><input type="checkbox" checked={wave.paint} onChange={(event) => saveWave({ ...wave, paint: event.target.checked })} /> Paint candles</label>
            </div>
          ) : null}
          {openPanes[id] ? <canvas ref={ref} className="block w-full" aria-label={label} /> : null}
        </section>
      ))}
    </div>
  );
}
