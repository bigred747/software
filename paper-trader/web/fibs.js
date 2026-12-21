/* Fibs Lab — Tools page only (never paints on the main Chart). */
(function (root) {
  "use strict";

  const TOS_FIB_RETRACE = [
    { id: "r0", pct: 0, label: "0%", color: "#f5f7fa", weight: 2.5, kind: "ret" },
    { id: "r236", pct: 23.6, label: "23.6%", color: "#2dd4bf", weight: 2, kind: "ret" },
    { id: "r382", pct: 38.2, label: "38.2%", color: "#84cc16", weight: 2, kind: "ret" },
    { id: "r50", pct: 50, label: "50%", color: "#f43f5e", weight: 2, kind: "ret" },
    { id: "r618", pct: 61.8, label: "61.8%", color: "#fbbf24", weight: 3, kind: "ret" },
    { id: "r786", pct: 78.6, label: "78.6%", color: "#c084fc", weight: 2, kind: "ret" },
    { id: "r100", pct: 100, label: "100%", color: "#94a3b8", weight: 2.5, kind: "ret" },
  ];

  const TOS_FIB_EXT = [
    { id: "e127p", mult: 1.272, side: "+", label: "127.2+", color: "#38bdf8", weight: 2, kind: "ext" },
    { id: "e162p", mult: 1.618, side: "+", label: "161.8+", color: "#60a5fa", weight: 2, kind: "ext" },
    { id: "e200p", mult: 2.0, side: "+", label: "200+", color: "#818cf8", weight: 2, kind: "ext" },
    { id: "e262p", mult: 2.618, side: "+", label: "261.8+", color: "#a78bfa", weight: 2, kind: "ext" },
    { id: "e127m", mult: 1.272, side: "-", label: "127.2−", color: "#fb7185", weight: 2, kind: "ext" },
    { id: "e162m", mult: 1.618, side: "-", label: "161.8−", color: "#f472b6", weight: 2, kind: "ext" },
    { id: "e200m", mult: 2.0, side: "-", label: "200−", color: "#e879f9", weight: 2, kind: "ext" },
    { id: "e262m", mult: 2.618, side: "-", label: "261.8−", color: "#d946ef", weight: 2, kind: "ext" },
  ];

  const FIB_PREF_KEY = "paperTraderFibPrefsLab71";
  // Same 10 desk timeframes as PaperFrames — Auto pivot runs on every one.
  const FIB_FRAMES = ["1m", "5m", "15m", "30m", "39m", "78m", "1h", "195m", "4h", "1D", "1W", "1M", "1Q"];
  const fibBarCache = Object.create(null); // keyed by SYMBOL|frame — never mix markets
  const fibState = {
    frame: "1D",
    on: {},
    mode: "auto", // auto | manual — Auto is the default on every timeframe
    manual: null, // { high, low, from, to, upswing }
    pick: null, // first click while setting manual anchors
    last: null, // { bars, swing, symbol, frame }
    map: null, // last paint hit-test map
    bound: false,
    forecast: null, // last TF price forecast { frame, levels, call, entry }
    scan: null,
    zoom: 3, // 120 bars, the Fib chart's prior window. Same stops as the desk chart.
  };

  function lockedGraphZoom() {
    if (root.deskGraphZoom && typeof root.deskGraphZoom.get === "function") {
      const stop = root.deskGraphZoom.get();
      if (Number.isFinite(Number(stop))) fibState.zoom = Math.round(Number(stop));
    }
    return fibState.zoom;
  }

  function fibZoomView(bars) {
    const frames = root.PaperFrames;
    const stop = lockedGraphZoom();
    if (frames && typeof frames.zoomBars === "function") return frames.zoomBars(bars, stop);
    const count = bars ? bars.length : 0;
    const size = Math.min(count, 120);
    const start = Math.max(0, count - size);
    return { bars: (bars || []).slice(start), start, size, stop: 3, atMin: size <= 30 || start === 0, atMax: size >= count };
  }

  function paintFibZoom(count) {
    const view = fibZoomView(new Array(Math.max(0, count || 0)));
    const inn = $("fibs-zoom-in");
    const out = $("fibs-zoom-out");
    const label = $("fibs-zoom-label");
    if (inn) inn.disabled = !!view.atMin;
    if (out) out.disabled = !!view.atMax;
    if (label) label.textContent = view.size ? view.size + " bars" : "";
  }

  function stepFibZoom(direction) {
    const last = fibState.last;
    const count = last && last.bars ? last.bars.length : 0;
    const frames = root.PaperFrames;
    if (frames && typeof frames.zoomStep === "function") {
      fibState.zoom = frames.zoomStep(lockedGraphZoom(), direction, count);
    } else {
      const stops = [30, 50, 80, 120, 180, 260, 400, 700];
      const next = Math.max(0, Math.min(stops.length - 1, Number(fibState.zoom) + direction));
      fibState.zoom = next;
    }
    if (root.deskGraphZoom && typeof root.deskGraphZoom.set === "function") root.deskGraphZoom.set(fibState.zoom);
    if (last && last.bars && last.swing) {
      paintFibChart($("fibs-chart"), last.bars, last.swing, last.symbol, last.frame);
    }
    paintFibZoom(count);
  }

  function big4CandleTone(mode, up) {
    if (mode === "fire-bull") return { tone: "#00e676", rim: "#00c853" };
    if (mode === "bull") return { tone: "#3ddc97", rim: "#1fae78" };
    if (mode === "fire-bear") return { tone: "#ff1744", rim: "#d50000" };
    if (mode === "bear") return { tone: "#c7505a", rim: "#9e3b45" };
    if (mode === "chop" || mode === "mixed") return { tone: "#9aa6b2", rim: "#6b7785" };
    return up ? { tone: "#3ddc97", rim: "#1fae78" } : { tone: "#ff4d4d", rim: "#d63b4a" };
  }

  function fibCacheKey(symbol, frameId) {
    return String(symbol || "").trim().toUpperCase() + "|" + String(frameId || "1D");
  }

  function rememberFibBars(symbol, frameId, bars) {
    if (!bars || !bars.length) return;
    fibBarCache[fibCacheKey(symbol, frameId)] = { at: Date.now(), bars };
  }

  function cachedFibBars(symbol, frameId) {
    const hit = fibBarCache[fibCacheKey(symbol, frameId)];
    if (!hit || !hit.bars || !hit.bars.length) return null;
    // Fresh enough for intraday (45s) / swing (3m) — TF changes must re-price.
    const maxAge = /m$|h$/.test(String(frameId || "")) ? 45000 : 180000;
    if (Date.now() - (hit.at || 0) > maxAge) return null;
    return hit.bars;
  }

  function $(id) {
    return root.document.getElementById(id);
  }

  function defaultFibToggles() {
    const on = {};
    TOS_FIB_RETRACE.forEach((row) => {
      on[row.id] = true;
    });
    TOS_FIB_EXT.forEach((row) => {
      on[row.id] = row.mult === 1.272;
    });
    return on;
  }

  function readFibPrefs() {
    const on = defaultFibToggles();
    try {
      const saved = JSON.parse(localStorage.getItem(FIB_PREF_KEY) || "{}");
      if (saved && typeof saved === "object") {
        if (saved.frame) fibState.frame = String(saved.frame);
        if (saved.mode === "auto" || saved.mode === "manual") fibState.mode = saved.mode;
        if (saved.on && typeof saved.on === "object") {
          Object.keys(on).forEach((id) => {
            if (typeof saved.on[id] === "boolean") on[id] = saved.on[id];
          });
        }
      }
    } catch (error) {
      /* defaults */
    }
    fibState.on = on;
    return fibState;
  }

  function saveFibPrefs() {
    try {
      localStorage.setItem(
        FIB_PREF_KEY,
        JSON.stringify({ frame: fibState.frame, on: fibState.on, mode: fibState.mode })
      );
    } catch (error) {
      /* ignore */
    }
  }

  /** Fractal pivots: high/low greater/less than `left` bars on each side. */
  function fibPivots(bars, left) {
    const width = Math.max(2, left || 3);
    const highs = [];
    const lows = [];
    const list = bars || [];
    for (let i = width; i < list.length - width; i += 1) {
      const high = Number(list[i].high);
      const low = Number(list[i].low);
      if (!(high > 0) || !(low > 0)) continue;
      let isHigh = true;
      let isLow = true;
      for (let j = i - width; j <= i + width; j += 1) {
        if (j === i) continue;
        if (Number(list[j].high) >= high) isHigh = false;
        if (Number(list[j].low) <= low) isLow = false;
      }
      if (isHigh) highs.push({ index: i, price: high });
      if (isLow) lows.push({ index: i, price: low });
    }
    return { highs, lows };
  }

  function fibPivotWidth(frameId) {
    const id = String(frameId || fibState.frame || "1D");
    if (id === "1m" || id === "5m") return 5;
    if (id === "15m" || id === "30m") return 4;
    if (id === "1M" || id === "1Q") return 2;
    return 3;
  }

  function fibMinBars(frameId) {
    const id = String(frameId || fibState.frame || "1D");
    if (id === "1M" || id === "1Q") return 16;
    if (id === "1W") return 20;
    if (id === "1m" || id === "5m") return 40;
    return 24;
  }

  /**
   * Thinkorswim-style swing: most recent significant pivot high + pivot low.
   * Prefers the latest completed swing (low→high or high→low) with enough range.
   * Auto pivot works on every Fib timeframe (1m → 1Q).
   */
  function fibSwingRead(bars, frameId) {
    const list = (bars || []).slice();
    const need = fibMinBars(frameId);
    if (list.length < need) return null;
    // Same closed-pivot swing the Chart uses. Bars here are already settled.
    if (root.PaperFrames && typeof root.PaperFrames.fibSwingFromClosed === "function") {
      const swing = root.PaperFrames.fibSwingFromClosed(list, frameId);
      if (swing) return swing;
    }
    const take = frameId === "1M" || frameId === "1Q" ? 80 : frameId === "1m" || frameId === "5m" ? 240 : 160;
    const window = list.slice(-take);
    const base = list.length - window.length;
    const piv = fibPivots(window, fibPivotWidth(frameId));
    let hi = null;
    let lo = null;
    if (piv.highs.length && piv.lows.length) {
      // Take the latest high and the latest low that form a clean swing.
      const lastHigh = piv.highs[piv.highs.length - 1];
      const lastLow = piv.lows[piv.lows.length - 1];
      // Pair each with the best opposite pivot before/after for a real move.
      if (lastLow.index < lastHigh.index) {
        // upswing candidate: low then high
        let bestLow = lastLow;
        for (let i = piv.lows.length - 1; i >= 0; i -= 1) {
          if (piv.lows[i].index < lastHigh.index && piv.lows[i].price <= bestLow.price) bestLow = piv.lows[i];
        }
        hi = lastHigh;
        lo = bestLow;
      } else {
        // downswing candidate: high then low
        let bestHigh = lastHigh;
        for (let i = piv.highs.length - 1; i >= 0; i -= 1) {
          if (piv.highs[i].index < lastLow.index && piv.highs[i].price >= bestHigh.price) bestHigh = piv.highs[i];
        }
        hi = bestHigh;
        lo = lastLow;
      }
    }
    // Fallback: window extreme high/low (old behavior) if pivots are thin.
    if (!hi || !lo) {
      let max = -Infinity;
      let min = Infinity;
      let hiAt = 0;
      let loAt = 0;
      window.forEach((bar, index) => {
        const high = Number(bar.high);
        const low = Number(bar.low);
        if (!(high > 0) || !(low > 0)) return;
        if (high >= max) {
          max = high;
          hiAt = index;
        }
        if (low <= min) {
          min = low;
          loAt = index;
        }
      });
      if (!(max > min)) return null;
      hi = { index: hiAt, price: max };
      lo = { index: loAt, price: min };
    }
    if (!(hi.price > lo.price)) return null;
    const upswing = lo.index <= hi.index;
    return {
      upswing,
      low: lo.price,
      high: hi.price,
      from: base + Math.min(lo.index, hi.index),
      to: base + Math.max(lo.index, hi.index),
      lowAt: base + lo.index,
      highAt: base + hi.index,
      close: Number(list[list.length - 1].close) || hi.price,
      span: hi.price - lo.price,
      method: piv.highs.length && piv.lows.length ? "pivot" : "range",
    };
  }

  function swingFromAnchors(a, b) {
    if (!a || !b) return null;
    const high = Math.max(a.price, b.price);
    const low = Math.min(a.price, b.price);
    if (!(high > low)) return null;
    const highAt = a.price >= b.price ? a.index : b.index;
    const lowAt = a.price >= b.price ? b.index : a.index;
    return {
      upswing: lowAt <= highAt,
      low,
      high,
      from: Math.min(a.index, b.index),
      to: Math.max(a.index, b.index),
      lowAt,
      highAt,
      close: b.price,
      span: high - low,
      method: "manual",
    };
  }

  function fibPriceAt(swing, pct) {
    const ratio = pct / 100;
    // 0% is the end of the impulse: the high on an upswing, the low on a downswing.
    if (swing && swing.upswing === false) return swing.low + swing.span * ratio;
    return swing.high - swing.span * ratio;
  }

  function fibExtPrice(swing, row) {
    if (row.side === "+") return swing.low + swing.span * row.mult;
    return swing.high - swing.span * row.mult;
  }

  function fibRole(row, upswing) {
    if (row.kind === "ext") {
      return row.side === "+"
        ? { role: "Extension up", use: "Upside target", klass: "buy" }
        : { role: "Extension down", use: "Downside target", klass: "sell" };
    }
    const pct = row.pct;
    if (pct === 0) return { role: upswing ? "Swing high" : "Swing low", use: upswing ? "Sell / take-profit zone" : "Buy / cover zone", klass: upswing ? "sell" : "buy" };
    if (pct === 100) return { role: upswing ? "Swing low" : "Swing high", use: "Fail / invalidate", klass: "sell" };
    if (pct === 23.6) return { role: "Shallow", use: upswing ? "Light buy" : "Early sell", klass: upswing ? "buy" : "sell" };
    if (pct === 38.2 || pct === 50) return { role: "Standard", use: upswing ? "Buy zone" : "Sell zone", klass: upswing ? "buy" : "sell" };
    if (pct === 61.8) return { role: "Golden", use: upswing ? "Best buy" : "Best sell", klass: "key" };
    if (pct === 78.6) return { role: "Deep", use: upswing ? "Last buy / risk" : "Last sell / risk", klass: upswing ? "buy" : "sell" };
    return { role: "Level", use: "Watch", klass: "" };
  }

  function fibAtr(bars, swing) {
    let atr = swing && swing.span ? swing.span / 14 : 0;
    const list = bars || [];
    if (list.length > 20) {
      let sum = 0;
      let n = 0;
      for (let i = list.length - 14; i < list.length; i += 1) {
        if (i < 1) continue;
        const tr = Math.max(
          Number(list[i].high) - Number(list[i].low),
          Math.abs(Number(list[i].high) - Number(list[i - 1].close)),
          Math.abs(Number(list[i].low) - Number(list[i - 1].close))
        );
        if (tr > 0) {
          sum += tr;
          n += 1;
        }
      }
      if (n) atr = sum / n;
    }
    return atr > 0 ? atr : swing && swing.span ? swing.span / 14 : 0;
  }

  /** How close last close is to a level (tight ATR band for precise entries). */
  function fibConfluence(swing, bars, rows) {
    if (!swing || !bars || !bars.length || !rows || !rows.length) return null;
    const close = Number(bars[bars.length - 1].close);
    if (!(close > 0)) return null;
    const atr = fibAtr(bars, swing);
    // Tight band: precise entries only — ~0.18 ATR or 0.25% of swing.
    const band = Math.max(atr * 0.18, swing.span * 0.0025);
    const hits = [];
    rows.forEach((row) => {
      const price = row.kind === "ext" ? fibExtPrice(swing, row) : fibPriceAt(swing, row.pct);
      if (!Number.isFinite(price)) return;
      const dist = Math.abs(close - price);
      if (dist <= band) {
        hits.push({
          label: row.label,
          price,
          dist,
          pct: row.pct,
          kind: row.kind,
          side: close >= price ? "above" : "below",
          color: row.color,
        });
      }
    });
    hits.sort((a, b) => a.dist - b.dist);
    return { close, atr, band, hits };
  }

  const ENTRY_LEVEL_SCORE = {
    61.8: 42,
    50: 28,
    38.2: 22,
    78.6: 16,
    23.6: 8,
  };

  const FRAME_WEIGHT = {
    "1m": 0.72,
    "5m": 0.8,
    "15m": 0.88,
    "30m": 0.92,
    "39m": 0.94,
    "78m": 0.98,
    "1h": 1,
    "195m": 1.04,
    "4h": 1.06,
    "1D": 1.12,
    "1W": 1.18,
    "1M": 1.1,
    "1Q": 1.05,
  };

  /**
   * Precise Fib entry on one timeframe. BUY/SELL only when price is tight to a
   * key retracement with swing direction agreement — otherwise WAIT.
   */
  function fibPreciseEntry(swing, bars, frameId) {
    const frame = frameId || fibState.frame || "1D";
    if (!swing || !bars || !bars.length) {
      return { call: "WAIT", score: 0, frame, why: "No swing", entry: null, level: null };
    }
    const rows = TOS_FIB_RETRACE.filter((row) => row.pct !== 0 && row.pct !== 100);
    const conf = fibConfluence(swing, bars, rows);
    const close = Number(bars[bars.length - 1].close);
    const prev = bars.length > 1 ? Number(bars[bars.length - 2].close) : close;
    if (!conf || !conf.hits.length) {
      return {
        call: "WAIT",
        score: 0,
        frame,
        why: "Price not tight to a Fib level",
        entry: close,
        level: null,
        atr: conf && conf.atr,
      };
    }
    const hit = conf.hits[0];
    const levelPts = ENTRY_LEVEL_SCORE[hit.pct] || 6;
    const bounce =
      swing.upswing && hit.side === "above" && close >= prev
        ? 18
        : !swing.upswing && hit.side === "below" && close <= prev
          ? 18
          : 0;
    const touch =
      swing.upswing && close <= hit.price + conf.band && close >= hit.price - conf.band * 0.35
        ? 12
        : !swing.upswing && close >= hit.price - conf.band && close <= hit.price + conf.band * 0.35
          ? 12
          : hit.dist <= conf.band * 0.45
            ? 8
            : 0;
    const golden = hit.pct === 61.8 ? 10 : hit.pct === 50 ? 4 : 0;
    let raw = levelPts + bounce + touch + golden;
    raw = Math.round(raw * (FRAME_WEIGHT[frame] || 1));
    let call = "WAIT";
    let why = "Near " + hit.label + " · need bounce align";
    if (swing.upswing && (bounce || touch) && levelPts >= 16) {
      call = "BUY";
      why = "Precise BUY · " + frame + " · " + hit.label + " bounce on upswing";
    } else if (!swing.upswing && (bounce || touch) && levelPts >= 16) {
      call = "SELL";
      why = "Precise SELL · " + frame + " · " + hit.label + " reject on downswing";
    }
    if (call === "WAIT") raw = Math.min(raw, 34);
    return {
      call,
      score: Math.max(0, Math.min(100, raw)),
      frame,
      why,
      entry: hit.price,
      level: hit.label,
      close,
      atr: conf.atr,
      band: conf.band,
      dist: hit.dist,
      upswing: !!swing.upswing,
    };
  }

  function fibProcessHealth(best) {
    const framesBox = $("fibs-frames");
    const frameCount = framesBox ? framesBox.querySelectorAll("button[data-fib-frame]").length : 0;
    const framesOk = frameCount >= FIB_FRAMES.length;
    const apiOk = typeof root.fetchFrameBars === "function" || typeof root.barsForLearn === "function";
    const autoOk = fibState.mode !== "manual";
    const chartOk = !!(fibState.last && fibState.last.bars && fibState.last.swing);
    const scanOk = !!(fibState.scan && Array.isArray(fibState.scan.rows) && fibState.scan.rows.length);
    const signalOk = !!(best && (best.call === "BUY" || best.call === "SELL" || best.call === "WAIT"));
    const hooksOk = !!(
      $("fibs-run") &&
      $("fibs-scan") &&
      $("fibs-signal") &&
      $("fibs-mode-auto") &&
      $("fibs-entry-body")
    );
    const boosterOk = !!(root.state && root.state.booster && (root.state.booster.applied || root.state.booster.mode));
    return [
      { name: "Process", ok: true, detail: "Fibs Lab running" },
      { name: "Auto Fib", ok: autoOk, detail: autoOk ? "on every TF" : "manual anchors" },
      { name: "Timeframes", ok: framesOk, detail: framesOk ? frameCount + "/" + FIB_FRAMES.length + " green" : frameCount + "/" + FIB_FRAMES.length },
      { name: "Frame feed", ok: apiOk, detail: apiOk ? "fetchFrameBars hooked" : "feed missing" },
      { name: "Hooks", ok: hooksOk, detail: hooksOk ? "controls · scan · signal" : "controls missing" },
      { name: "Booster", ok: boosterOk || !root.state, detail: boosterOk ? "paced" : "desk booster idle" },
      { name: "Chart", ok: chartOk, detail: chartOk ? "swing painted" : "press Draw Fibs" },
      { name: "All-TF scan", ok: scanOk || chartOk, detail: scanOk ? fibState.scan.rows.length + " frames ranked" : "will scan on draw" },
      {
        name: "Best entry",
        ok: signalOk,
        detail:
          best && (best.call === "BUY" || best.call === "SELL")
            ? best.call + " · " + (best.frame || "") + (best.level ? " · " + best.level : "")
            : "WAIT until precise touch",
      },
    ];
  }

  function paintFibProcessStrip(best) {
    const list = $("fibs-process-strip");
    if (!list) return;
    const items = fibProcessHealth(best || (fibState.scan && fibState.scan.best) || null);
    const allGreen = items.every((item) => item.ok);
    list.replaceChildren();
    const head = root.document.createElement("li");
    head.className = allGreen ? "fibs-process-head ok" : "fibs-process-head";
    const headDot = root.document.createElement("span");
    headDot.className = allGreen ? "dot on" : "dot";
    const headText = root.document.createElement("span");
    headText.textContent = allGreen
      ? "ALL PROCESSES GREEN · " + items.length + " checks"
      : "PROCESSES · " + items.filter((item) => item.ok).length + "/" + items.length + " green";
    head.append(headDot, headText);
    list.appendChild(head);
    items.forEach((item) => {
      const li = root.document.createElement("li");
      if (item.ok) li.classList.add("ok");
      const dot = root.document.createElement("span");
      dot.className = item.ok ? "dot on" : "dot";
      const text = root.document.createElement("span");
      text.textContent = item.name + " · " + item.detail;
      li.append(dot, text);
      list.appendChild(li);
    });
  }

  function paintFibSignal(best) {
    const el = $("fibs-signal");
    if (!el) return;
    const call = best && best.call ? best.call : "WAIT";
    el.dataset.call = call;
    el.className = "fibs-signal " + String(call).toLowerCase();
    const fibSym = String(($("fibs-symbol") && $("fibs-symbol").value) || "").toUpperCase();
    const fibLamp = call === "BUY" ? "GREEN" : "RED";
    if (!best || !best.call) {
      el.textContent = (fibSym ? fibSym + " · " : "") + "RED · WAIT · scanning…";
      paintFibProcessStrip(best);
      return;
    }
    const px = best.entry != null && Number.isFinite(Number(best.entry)) ? Number(best.entry).toFixed(2) : "—";
    el.textContent =
      (fibSym ? fibSym + " · " + fibLamp + " · " : "") +
      call +
      (call === "BUY" || call === "SELL" ? " · best entry" : "") +
      " · " +
      (best.frame || "") +
      (best.level ? " · " + best.level : "") +
      " @ " +
      px +
      " · score " +
      (best.score || 0);
    paintFibProcessStrip(best);
    if (typeof paintToolsTickerBoxes === "function") paintToolsTickerBoxes();
  }

  function paintFibEntryBoard(rows) {
    const body = $("fibs-entry-body");
    if (!body) return;
    body.replaceChildren();
    (rows || []).forEach((row) => {
      const tr = root.document.createElement("tr");
      if (row.best) tr.className = "best";
      const call = row.call || "WAIT";
      const cells = [
        row.frame || "—",
        call,
        row.level || "—",
        row.entry != null ? Number(row.entry).toFixed(2) : "—",
        String(row.score || 0),
        row.why || "",
      ];
      cells.forEach((text, index) => {
        const td = root.document.createElement("td");
        td.textContent = text;
        if (index === 1) td.className = String(call).toLowerCase();
        tr.appendChild(td);
      });
      body.appendChild(tr);
    });
  }

  /**
   * Scan every Fib timeframe, rank precise entries, and return the single best
   * BUY or SELL (WAIT if none are precise enough).
   */
  async function scanBestFibEntry(symbol, opts) {
    const quiet = !!(opts && opts.quiet);
    const note = $("fibs-note");
    const banner = $("fibs-banner");
    const rows = [];
    if (!quiet && note) note.textContent = "Scanning all timeframes for the precise Fib entry…";
    if (!quiet && banner) banner.textContent = "Scanning 1m→1Q for best BUY / SELL…";
    for (let i = 0; i < FIB_FRAMES.length; i += 1) {
      const frame = FIB_FRAMES[i];
      try {
        const bars = await barsForFibs(symbol, frame);
        const need = fibMinBars(frame);
        if (!bars || bars.length < need) {
          rows.push({ frame, call: "WAIT", score: 0, why: "Not enough " + frame + " bars", level: null, entry: null });
          continue;
        }
        const crypto = /-USD$|-USDT$|-USDC$/i.test(symbol);
        const settled =
          root.PaperFrames && PaperFrames.closedBars ? PaperFrames.closedBars(bars, crypto) : bars.slice(0, -1);
        const use = settled && settled.length >= need ? settled : [];
        if (!use.length) {
          rows.push({ frame, call: "WAIT", score: 0, why: "Need confirmed closed " + frame + " bars", level: null, entry: null });
          continue;
        }
        const swing = fibState.mode === "manual" && fibState.manual ? activeSwing(use, frame) : fibSwingRead(use, frame);
        if (!swing) {
          rows.push({ frame, call: "WAIT", score: 0, why: "No clean " + frame + " swing", level: null, entry: null });
          continue;
        }
        const entry = fibPreciseEntry(swing, use, frame);
        rows.push(Object.assign({ swing }, entry));
      } catch (error) {
        rows.push({
          frame,
          call: "WAIT",
          score: 0,
          why: (error && error.message) || "Frame read failed",
          level: null,
          entry: null,
        });
      }
    }
    rows.sort(
      (a, b) =>
        (b.call === "BUY" || b.call === "SELL" ? 1 : 0) - (a.call === "BUY" || a.call === "SELL" ? 1 : 0) ||
        (b.score || 0) - (a.score || 0)
    );
    const actionable = rows.filter((row) => row.call === "BUY" || row.call === "SELL");
    const best =
      actionable[0] ||
      rows[0] || {
        call: "WAIT",
        score: 0,
        frame: fibState.frame,
        why: "No precise Fib entry yet",
        entry: null,
        level: null,
      };
    rows.forEach((row) => {
      row.best = row === best;
    });
    fibState.scan = { symbol, at: Date.now(), rows, best };
    if (root.state) root.state.fibBest = best;
    paintFibEntryBoard(rows);
    paintFibSignal(best);
    return { best, rows };
  }

  function visibleFibRows() {
    readFibPrefs();
    return TOS_FIB_RETRACE.concat(TOS_FIB_EXT).filter((row) => fibState.on[row.id]);
  }

  function setToggleGroup(kind, value) {
    readFibPrefs();
    const list = kind === "ret" ? TOS_FIB_RETRACE : TOS_FIB_EXT;
    list.forEach((row) => {
      fibState.on[row.id] = !!value;
    });
    saveFibPrefs();
    paintFibToggles();
    runFibsPage({ quiet: true });
  }

  function paintFibToggles() {
    readFibPrefs();
    const fill = (box, list) => {
      if (!box) return;
      box.replaceChildren();
      list.forEach((row) => {
        const label = document.createElement("label");
        const input = document.createElement("input");
        input.type = "checkbox";
        input.checked = !!fibState.on[row.id];
        const mark = document.createElement("span");
        mark.className = "fibs-dot";
        mark.style.background = row.color;
        label.append(input, mark, document.createTextNode(" " + row.label));
        input.addEventListener("change", () => {
          fibState.on[row.id] = !!input.checked;
          saveFibPrefs();
          runFibsPage({ quiet: true });
        });
        box.appendChild(label);
      });
    };
    fill($("fibs-ret-toggles"), TOS_FIB_RETRACE);
    fill($("fibs-ext-toggles"), TOS_FIB_EXT);
    const frames = $("fibs-frames");
    if (frames) {
      frames.querySelectorAll("button[data-fib-frame]").forEach((btn) => {
        btn.classList.toggle("on", btn.dataset.fibFrame === fibState.frame);
      });
    }
    const autoBtn = $("fibs-mode-auto");
    const manBtn = $("fibs-mode-manual");
    if (autoBtn) autoBtn.classList.toggle("on", fibState.mode === "auto");
    if (manBtn) manBtn.classList.toggle("on", fibState.mode === "manual");
  }

  function paintFibChart(canvas, bars, swing, symbol, frameId) {
    if (!canvas || !bars || !bars.length || !swing) return;
    const rows = visibleFibRows();
    const box = canvas.parentElement;
    const cssW = Math.max(320, (box && box.clientWidth) || canvas.clientWidth || 640);
    const cssH = 400;
    canvas.style.width = cssW + "px";
    canvas.style.height = cssH + "px";
    const ratio = Math.max(1, root.devicePixelRatio || 1);
    canvas.width = Math.floor(cssW * ratio);
    canvas.height = Math.floor(cssH * ratio);
    const ctx = canvas.getContext("2d");
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    const width = cssW;
    const height = cssH;
    ctx.clearRect(0, 0, width, height);
    const zoomed = fibZoomView(bars);
    const view = zoomed.bars;
    const dropped = zoomed.start;
    fibState.zoom = zoomed.stop;
    paintFibZoom(bars.length);
    const crypto = /-USD$|-USDT$|-USDC$/i.test(String(symbol || ""));
    const big4 =
      root.PaperFrames && typeof root.PaperFrames.big4Candles === "function"
        ? root.PaperFrames.big4Candles(bars, { crypto })
        : null;
    const modes = big4 && Array.isArray(big4.modes) ? big4.modes.slice(dropped, dropped + view.length) : null;
    let low = Math.min(...view.map((b) => Number(b.low)).filter((n) => Number.isFinite(n)));
    let high = Math.max(...view.map((b) => Number(b.high)).filter((n) => Number.isFinite(n)));
    if (!(high > low)) {
      low = swing.low;
      high = swing.high;
    }
    rows.forEach((row) => {
      const price = row.kind === "ext" ? fibExtPrice(swing, row) : fibPriceAt(swing, row.pct);
      if (!Number.isFinite(price)) return;
      if (price < low) low = price;
      if (price > high) high = price;
    });
    const span = high - low || 1;
    low -= span * 0.08;
    high += span * 0.08;
    const padLeft = 54;
    const padRight = 96;
    const padTop = 30;
    const padBottom = 18;
    const y = (price) => padTop + ((high - price) / (high - low)) * (height - padTop - padBottom);
    const slot = (width - padLeft - padRight) / Math.max(1, view.length);
    const xAt = (index) => padLeft + index * slot + slot / 2;
    ctx.fillStyle = "#070b10";
    ctx.fillRect(0, 0, width, height);

    const retOn = rows.filter((r) => r.kind === "ret");
    for (let i = 0; i < retOn.length - 1; i += 1) {
      const a = fibPriceAt(swing, retOn[i].pct);
      const b = fibPriceAt(swing, retOn[i + 1].pct);
      const top = Math.min(y(a), y(b));
      const bot = Math.max(y(a), y(b));
      ctx.fillStyle = retOn[i].color + "22";
      ctx.fillRect(padLeft, top, width - padLeft - padRight, Math.max(2, bot - top));
    }

    ctx.strokeStyle = "#243040";
    ctx.fillStyle = "#8a97a6";
    ctx.lineWidth = 1;
    ctx.font = "11px Segoe UI, sans-serif";
    for (let g = 0; g < 5; g += 1) {
      const price = low + ((high - low) * g) / 4;
      const line = y(price);
      ctx.beginPath();
      ctx.moveTo(padLeft, line);
      ctx.lineTo(width - padRight, line);
      ctx.stroke();
      ctx.fillText(price.toFixed(price >= 100 ? 2 : 3), 4, line + 3);
    }

    view.forEach((bar, index) => {
      const x = xAt(index);
      const up = Number(bar.close) >= Number(bar.open);
      const paint = big4CandleTone(modes ? modes[index] : "", up);
      const bodyW = Math.max(2.4, slot * 0.56);
      ctx.strokeStyle = paint.tone;
      ctx.lineWidth = Math.max(1.2, Math.min(2.4, slot * 0.18));
      ctx.beginPath();
      ctx.moveTo(x, y(Number(bar.high)));
      ctx.lineTo(x, y(Number(bar.low)));
      ctx.stroke();
      const top = y(Math.max(Number(bar.open), Number(bar.close)));
      const bot = y(Math.min(Number(bar.open), Number(bar.close)));
      const bodyH = Math.max(1, bot - top);
      ctx.fillStyle = paint.tone;
      ctx.fillRect(x - bodyW / 2, top, bodyW, bodyH);
      ctx.strokeStyle = paint.rim;
      ctx.lineWidth = 1;
      ctx.strokeRect(x - bodyW / 2 + 0.5, top + 0.5, Math.max(1, bodyW - 1), Math.max(1, bodyH - 1));
    });

    // Mark swing anchors only when that candle is inside the zoom window.
    const mark = (index, price, color, tag) => {
      const vi = index - dropped;
      if (vi < 0 || vi >= view.length) return;
      const x = xAt(vi);
      const yy = y(price);
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.arc(x, yy, 4.5, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = "#e8eef5";
      ctx.font = "700 11px Segoe UI, sans-serif";
      ctx.fillText(tag, x + 6, yy - 6);
    };
    mark(swing.highAt != null ? swing.highAt : swing.to, swing.high, "#f5f7fa", "H");
    mark(swing.lowAt != null ? swing.lowAt : swing.from, swing.low, "#94a3b8", "L");

    const a = swing.from - dropped;
    const b = swing.to - dropped;
    if (a >= 0 && a < view.length && b >= 0 && b < view.length) {
      ctx.strokeStyle = "rgba(232,238,245,0.55)";
      ctx.lineWidth = 1.5;
      ctx.setLineDash([5, 4]);
      ctx.beginPath();
      ctx.moveTo(xAt(a), y(swing.upswing ? swing.low : swing.high));
      ctx.lineTo(xAt(b), y(swing.upswing ? swing.high : swing.low));
      ctx.stroke();
      ctx.setLineDash([]);
    }

    const conf = fibConfluence(swing, bars, rows);
    rows.forEach((row) => {
      const price = row.kind === "ext" ? fibExtPrice(swing, row) : fibPriceAt(swing, row.pct);
      if (!Number.isFinite(price)) return;
      const yy = y(price);
      const near = conf && conf.hits.some((hit) => hit.label === row.label);
      ctx.strokeStyle = row.color;
      ctx.lineWidth = near ? (row.weight || 2) + 1.2 : row.weight || 2;
      ctx.setLineDash(row.kind === "ext" ? [6, 4] : []);
      ctx.beginPath();
      ctx.moveTo(padLeft, yy);
      ctx.lineTo(width - padRight, yy);
      ctx.stroke();
      ctx.setLineDash([]);
      const tag = row.label + "  " + price.toFixed(price >= 100 ? 2 : 3) + (near ? " ★" : "");
      ctx.font = "700 12px Segoe UI, sans-serif";
      const tw = ctx.measureText(tag).width + 10;
      ctx.fillStyle = "rgba(5,8,12,0.9)";
      ctx.fillRect(width - padRight + 2, yy - 9, tw, 16);
      ctx.fillStyle = row.color;
      ctx.fillText(tag, width - padRight + 6, yy + 3);
    });

    ctx.fillStyle = "#e8eef5";
    ctx.font = "700 15px Segoe UI, sans-serif";
    const method = swing.method === "manual" ? "manual anchors" : swing.method === "pivot" ? "pivot swing" : "range swing";
    ctx.fillText((symbol || "AMD") + " · " + (frameId || "1D") + " · " + method + " · Big 4 candles", padLeft, 18);

    if (fibState.mode === "manual" && fibState.pick) {
      ctx.fillStyle = "#fbbf24";
      ctx.font = "12px Segoe UI, sans-serif";
      ctx.fillText("Click a second candle to finish the Fib swing…", padLeft, height - 6);
    }

    fibState.map = { bars: view, dropped, padLeft, padRight, slot, width, height, y, low, high };
  }

  function renderFibLevels(swing, bars) {
    const body = $("fibs-levels");
    if (!body) return;
    if (!swing) {
      body.innerHTML = "";
      return;
    }
    const rows = visibleFibRows();
    const conf = fibConfluence(swing, bars, rows);
    body.innerHTML = rows
      .map((row) => {
        const price = row.kind === "ext" ? fibExtPrice(swing, row) : fibPriceAt(swing, row.pct);
        const meta = fibRole(row, swing.upswing);
        const near = conf && conf.hits.some((hit) => hit.label === row.label);
        return (
          "<tr><td style=\"color:" +
          row.color +
          "\">" +
          row.label +
          (near ? " ★" : "") +
          "</td><td>" +
          (Number.isFinite(price) ? price.toFixed(price >= 100 ? 2 : 3) : "—") +
          "</td><td>" +
          meta.role +
          "</td><td class=\"" +
          meta.klass +
          "\">" +
          meta.use +
          (near ? " · near close" : "") +
          "</td></tr>"
        );
      })
      .join("");
  }

  async function barsForFibs(symbol, frameId, opts) {
    const frame = FIB_FRAMES.includes(frameId) ? frameId : fibState.frame || "1D";
    const sym = String(symbol || "").trim().toUpperCase();
    const force = !!(opts && opts.force);
    if (!force) {
      const own = cachedFibBars(sym, frame);
      if (own && own.length >= fibMinBars(frame)) return own;
      // Only reuse desk EF cache when it matches THIS symbol (never cross-market).
      const openSym =
        (root.state && root.state.paper && root.state.paper.symbol) ||
        (root.state && root.state.market && root.state.market.symbol) ||
        "";
      const efBars =
        root.state &&
        root.state.ef &&
        root.state.ef.bars &&
        Array.isArray(root.state.ef.bars[frame])
          ? root.state.ef.bars[frame]
          : null;
      if (
        efBars &&
        efBars.length >= fibMinBars(frame) &&
        String(openSym).trim().toUpperCase() === sym
      ) {
        rememberFibBars(sym, frame, efBars);
        return efBars;
      }
    }

    if (typeof root.fetchFrameBars === "function") {
      try {
        const bars = await root.fetchFrameBars(sym, frame);
        if (bars && bars.length) {
          rememberFibBars(sym, frame, bars);
          return bars;
        }
      } catch (error) {
        /* fall through */
      }
    }

    if (root.state && root.state.offline && root.PaperLive && typeof root.PaperLive.frame === "function") {
      try {
        const entry =
          (root.state.catalog || []).find((item) => item.symbol === sym) || null;
        const bars = await root.PaperLive.frame(sym, entry ? entry.category : "", frame);
        if (bars && bars.length) {
          rememberFibBars(sym, frame, bars);
          return bars;
        }
      } catch (error) {
        /* fall through */
      }
    }

    if (typeof root.barsForLearn === "function") {
      try {
        const daily = (await root.barsForLearn(sym)) || [];
        if (!daily.length) return [];
        if (frame === "1D") {
          rememberFibBars(sym, frame, daily);
          return daily;
        }
        if (root.PaperFrames && typeof PaperFrames.barsFor === "function" && typeof PaperFrames.frameById === "function") {
          const built = PaperFrames.barsFor(daily, PaperFrames.frameById(frame));
          if (built && built.length) {
            rememberFibBars(sym, frame, built);
            return built;
          }
        }
      } catch (error) {
        return [];
      }
    }
    return [];
  }

  /** Price forecast strip for the active timeframe — updates every TF change. */
  function paintFibForecast(swing, bars, frameId, localEntry) {
    const strip = $("fibs-forecast");
    if (!strip) return;
    if (!swing) {
      strip.textContent = "Change timeframe to refresh Fib prices for this market.";
      fibState.forecast = null;
      return;
    }
    const close = Number(bars && bars.length ? bars[bars.length - 1].close : swing.close) || swing.high;
    const p382 = fibPriceAt(swing, 38.2);
    const p50 = fibPriceAt(swing, 50);
    const p618 = fibPriceAt(swing, 61.8);
    const e127 = fibExtPrice(swing, TOS_FIB_EXT[0]);
    const e162 = fibExtPrice(swing, TOS_FIB_EXT[1]);
    const call = (localEntry && localEntry.call) || "WAIT";
    const entry = localEntry && localEntry.entry != null ? Number(localEntry.entry) : null;
    const fmt = (px) => (Number.isFinite(px) ? px.toFixed(px >= 100 ? 2 : 3) : "—");
    fibState.forecast = {
      frame: frameId,
      close,
      p382,
      p50,
      p618,
      e127,
      e162,
      call,
      entry,
      upswing: !!swing.upswing,
    };
    strip.innerHTML =
      "<strong>" +
      String(frameId || "1D") +
      " forecast</strong> · last " +
      fmt(close) +
      " · 38.2 " +
      fmt(p382) +
      " · 50 " +
      fmt(p50) +
      " · 61.8 " +
      fmt(p618) +
      " · 127.2+ " +
      fmt(e127) +
      " · 161.8+ " +
      fmt(e162) +
      (entry != null ? " · " + call + " @ " + fmt(entry) : " · " + call) +
      " · paper only";
    strip.dataset.call = call;
    strip.className =
      "fibs-forecast" + (call === "BUY" ? " buy" : call === "SELL" ? " sell" : " wait");
  }

  function ensureFibFrameButtons() {
    const box = $("fibs-frames");
    if (!box) return;
    const have = Array.from(box.querySelectorAll("button[data-fib-frame]")).map((btn) => btn.dataset.fibFrame);
    const missing = FIB_FRAMES.some((id) => !have.includes(id)) || have.length !== FIB_FRAMES.length;
    if (!missing) return;
    box.replaceChildren();
    FIB_FRAMES.forEach((id) => {
      const btn = root.document.createElement("button");
      btn.type = "button";
      btn.dataset.fibFrame = id;
      btn.textContent = id;
      if (id === (fibState.frame || "1D")) btn.classList.add("on");
      box.appendChild(btn);
    });
    // Parent click delegation survives rebuild — do not rebind whole UI.
  }

  function activeSwing(bars, frameId) {
    if (fibState.mode === "manual" && fibState.manual) {
      const swing = Object.assign({}, fibState.manual);
      swing.close = Number(bars[bars.length - 1].close) || swing.high;
      return swing;
    }
    return fibSwingRead(bars, frameId || fibState.frame);
  }

  async function runFibsPage(opts) {
    const quiet = !!(opts && opts.quiet);
    const keepAuto = !(opts && opts.forceManual);
    readFibPrefs();
    if (keepAuto && fibState.mode !== "manual") fibState.mode = "auto";
    ensureFibFrameButtons();
    paintFibToggles();
    const input = $("fibs-symbol");
    const note = $("fibs-note");
    const banner = $("fibs-banner");
    const sticky =
      (root.deskEngine && typeof root.deskEngine.getActiveSymbol === "function" && root.deskEngine.getActiveSymbol()) ||
      (root.__DESK_ENGINE__ && typeof root.__DESK_ENGINE__.getActiveSymbol === "function" && root.__DESK_ENGINE__.getActiveSymbol()) ||
      "";
    let symbol = String(sticky || (input && input.value) || "").trim().toUpperCase();
    if (!symbol) {
      symbol =
        (root.state && root.state.paper && root.state.paper.symbol) ||
        (root.state && root.state.market && root.state.market.symbol) ||
        "AMD";
      symbol = String(symbol).trim().toUpperCase() || "AMD";
    }
    // Sticky ticker always wins the Fibs Lab box — never leave a prior BTC value in the field.
    if (input) input.value = symbol;
    const frame = FIB_FRAMES.includes(fibState.frame) ? fibState.frame : "1D";
    fibState.frame = frame;
    if (!quiet) {
      if (note) note.textContent = "Reading " + symbol + " · " + frame + "…";
      if (banner) banner.textContent = "Loading " + symbol + " · " + frame + "…";
    }
    // Always force a fresh read when the user changes TF so prices re-forecast.
    const bars = await barsForFibs(symbol, frame, { force: !!(opts && opts.forceBars) });
    const need = fibMinBars(frame);
    if (!bars || bars.length < need) {
      if (note) note.textContent = "Could not load enough " + frame + " bars for " + symbol + ".";
      if (banner) banner.textContent = "Need more history for Fibs on " + frame + ".";
      renderFibLevels(null);
      paintFibForecast(null);
      return;
    }
    const crypto = /-USD$|-USDT$|-USDC$/i.test(symbol);
    const settled =
      root.PaperFrames && PaperFrames.closedBars ? PaperFrames.closedBars(bars, crypto) : bars.slice(0, -1);
    // Closed bars only. A short settled series fails closed — never fall back to the forming bar.
    const use = settled && settled.length >= need ? settled : [];
    if (!use.length) {
      if (note) note.textContent = "Need confirmed closed " + frame + " bars for " + symbol + ".";
      if (banner) banner.textContent = "Closed bars only · forming bar ignored.";
      renderFibLevels(null);
      paintFibForecast(null);
      return;
    }
    const swing = activeSwing(use, frame);
    if (!swing) {
      if (note) note.textContent = "No clear swing for Fibs yet. Try Manual and click two candles.";
      if (banner) banner.textContent = "Waiting for a clean swing.";
      renderFibLevels(null);
      paintFibForecast(null);
      return;
    }
    fibState.last = { bars: use, swing, symbol, frame };
    const localEntry = fibPreciseEntry(swing, use, frame);
    // TF switch always paints THIS frame's signal + forecast prices first.
    paintFibSignal(localEntry);
    paintFibForecast(swing, use, frame, localEntry);
    const paint = () => {
      paintFibChart($("fibs-chart"), use, swing, symbol, frame);
      renderFibLevels(swing, use);
    };
    requestAnimationFrame(() => requestAnimationFrame(paint));

    const p618 = fibPriceAt(swing, 61.8);
    const e127p = fibExtPrice(swing, TOS_FIB_EXT[0]);
    const e127m = fibExtPrice(swing, TOS_FIB_EXT[4]);
    const conf = fibConfluence(swing, use, visibleFibRows());
    const near =
      conf && conf.hits.length
        ? " · Near " + conf.hits.slice(0, 2).map((h) => h.label).join(" · ")
        : "";
    if (banner) {
      banner.textContent =
        symbol +
        " · " +
        frame +
        (swing.upswing ? " upswing" : " downswing") +
        " · " +
        (swing.method || "swing") +
        " · last " +
        Number(use[use.length - 1].close).toFixed(2) +
        " · 61.8 " +
        p618.toFixed(2) +
        " · 127.2+ " +
        e127p.toFixed(2) +
        " · 127.2− " +
        e127m.toFixed(2) +
        near +
        " · " +
        localEntry.call +
        (localEntry.entry != null ? " @ " + Number(localEntry.entry).toFixed(2) : "");
    }
    if (root.state) {
      root.state.fibFrame = { symbol, frame, call: localEntry.call, entry: localEntry.entry, score: localEntry.score };
    }
    // Full multi-TF scan only when asked (Scan button / Draw Fibs). TF clicks stay fast.
    if (!(opts && opts.skipScan)) {
      const scanned = await scanBestFibEntry(symbol, { quiet: true });
      const best = scanned && scanned.best;
      // Keep chart/forecast on the selected TF; only promote best into signal strip when actionable.
      paintFibForecast(swing, use, frame, localEntry);
      if (best && (best.call === "BUY" || best.call === "SELL")) {
        paintFibSignal(best);
        if (note) {
          note.textContent =
            frame +
            " prices refreshed · best entry across 1m→1Q: " +
            best.call +
            " on " +
            best.frame +
            (best.entry != null ? " @ " + Number(best.entry).toFixed(2) : "") +
            ". " +
            (best.why || "") +
            " Chart shows " +
            frame +
            ".";
        }
        if (root.state) {
          root.state.fibBest = best;
          if (typeof root.renderLocalSignals === "function") root.renderLocalSignals();
          else if (typeof root.loadSignals === "function" && !(root.state && root.state.offline)) {
            root.loadSignals().catch(() => {});
          }
        }
        return { local: localEntry, best, rows: scanned.rows };
      }
      if (best) paintFibSignal(localEntry.call !== "WAIT" ? localEntry : best);
    }
    if (note) {
      note.textContent =
        fibState.mode === "manual"
          ? "Manual Fibs · click two candles (high then low or low then high). Toggle levels above. Paper only."
          : frame +
            " Fib prices refreshed for " +
            symbol +
            ". Press Scan all TF for the best precise BUY / SELL across 1m→1Q. Paper only.";
    }
    return { local: localEntry, best: (fibState.scan && fibState.scan.best) || localEntry };
  }

  function openFibsLab(opts) {
    bindFibsUi();
    readFibPrefs();
    if (!(opts && opts.keepManual) && fibState.mode !== "manual") {
      fibState.mode = "auto";
      saveFibPrefs();
    }
    const input = $("fibs-symbol");
    const open =
      (root.state && root.state.paper && root.state.paper.symbol) ||
      (root.state && root.state.market && root.state.market.symbol) ||
      "";
    if (input && open && (!(input.value || "").trim() || opts && opts.useOpen)) {
      input.value = String(open).toUpperCase();
    }
    ensureFibFrameButtons();
    paintFibToggles();
    return runFibsPage(opts);
  }

  function pickBarFromEvent(event) {
    const map = fibState.map;
    const canvas = $("fibs-chart");
    if (!map || !canvas || !map.bars || !map.bars.length) return null;
    const rect = canvas.getBoundingClientRect();
    const x = ((event.clientX - rect.left) / Math.max(1, rect.width)) * map.width;
    const index = Math.max(0, Math.min(map.bars.length - 1, Math.floor((x - map.padLeft) / map.slot)));
    const bar = map.bars[index];
    if (!bar) return null;
    const absIndex = map.dropped + index;
    const mid = (Number(bar.high) + Number(bar.low)) / 2;
    // Prefer extreme nearer the click Y for anchor price.
    const yRatio = (event.clientY - rect.top) / Math.max(1, rect.height);
    const priceGuess = map.high - yRatio * (map.high - map.low);
    const price =
      Math.abs(priceGuess - Number(bar.high)) <= Math.abs(priceGuess - Number(bar.low))
        ? Number(bar.high)
        : Number(bar.low);
    return { index: absIndex, price: Number.isFinite(price) ? price : mid, bar };
  }

  function onFibChartClick(event) {
    if (fibState.mode !== "manual") return;
    const pick = pickBarFromEvent(event);
    if (!pick) return;
    if (!fibState.pick) {
      fibState.pick = pick;
      const note = $("fibs-note");
      if (note) note.textContent = "First anchor set at " + pick.price.toFixed(2) + ". Click the second candle…";
      runFibsPage({ quiet: true });
      return;
    }
    const swing = swingFromAnchors(fibState.pick, pick);
    fibState.pick = null;
    if (!swing) {
      const note = $("fibs-note");
      if (note) note.textContent = "Need two different prices for a Fib swing. Try again.";
      return;
    }
    fibState.manual = swing;
    saveFibPrefs();
    runFibsPage();
  }

  function useOpenMarket() {
    const symbol =
      (root.state && root.state.paper && root.state.paper.symbol) ||
      (root.state && root.state.market && root.state.market.symbol) ||
      "";
    const input = $("fibs-symbol");
    if (input && symbol) {
      input.value = String(symbol).toUpperCase();
      runFibsPage();
    }
  }

  function bindFibsUi() {
    ensureFibFrameButtons();
    if (fibState.bound) {
      paintFibToggles();
      return;
    }
    fibState.bound = true;
    if ($("fibs-run")) $("fibs-run").addEventListener("click", () => runFibsPage());
    if ($("fibs-scan")) {
      $("fibs-scan").addEventListener("click", async () => {
        const input = $("fibs-symbol");
        const symbol = ((input && input.value) || "AMD").trim().toUpperCase() || "AMD";
        if (input) input.value = symbol;
        await runFibsPage({ skipScan: false });
      });
    }
    if ($("fibs-symbol")) {
      $("fibs-symbol").addEventListener("keydown", (event) => {
        if (event.key === "Enter") runFibsPage();
      });
    }
    if ($("fibs-use-market")) $("fibs-use-market").addEventListener("click", useOpenMarket);
    if ($("fibs-ret-all")) $("fibs-ret-all").addEventListener("click", () => setToggleGroup("ret", true));
    if ($("fibs-ret-none")) $("fibs-ret-none").addEventListener("click", () => setToggleGroup("ret", false));
    if ($("fibs-ext-all")) $("fibs-ext-all").addEventListener("click", () => setToggleGroup("ext", true));
    if ($("fibs-ext-none")) $("fibs-ext-none").addEventListener("click", () => setToggleGroup("ext", false));
    if ($("fibs-mode-auto")) {
      $("fibs-mode-auto").addEventListener("click", () => {
        fibState.mode = "auto";
        fibState.manual = null;
        fibState.pick = null;
        saveFibPrefs();
        paintFibToggles();
        runFibsPage();
      });
    }
    if ($("fibs-mode-manual")) {
      $("fibs-mode-manual").addEventListener("click", () => {
        fibState.mode = "manual";
        fibState.pick = null;
        saveFibPrefs();
        paintFibToggles();
        const note = $("fibs-note");
        if (note) note.textContent = "Manual mode · click two candles to set the Fib swing.";
        runFibsPage({ quiet: true, forceManual: true });
      });
    }
    const canvas = $("fibs-chart");
    if (canvas && !canvas.dataset.fibClickBound) {
      canvas.dataset.fibClickBound = "1";
      canvas.style.cursor = "crosshair";
      canvas.addEventListener("click", onFibChartClick);
      canvas.addEventListener(
        "wheel",
        (event) => {
          event.preventDefault();
          stepFibZoom(event.deltaY > 0 ? 1 : -1);
        },
        { passive: false }
      );
    }
    if ($("fibs-zoom-in") && !$("fibs-zoom-in").dataset.bound) {
      $("fibs-zoom-in").dataset.bound = "1";
      $("fibs-zoom-in").addEventListener("click", () => stepFibZoom(-1));
    }
    if ($("fibs-zoom-out") && !$("fibs-zoom-out").dataset.bound) {
      $("fibs-zoom-out").dataset.bound = "1";
      $("fibs-zoom-out").addEventListener("click", () => stepFibZoom(1));
    }
    const frames = $("fibs-frames");
    if (frames && !frames.dataset.fibFrameBound) {
      frames.dataset.fibFrameBound = "1";
      frames.addEventListener("click", (event) => {
        const btn = event.target && event.target.closest ? event.target.closest("button[data-fib-frame]") : null;
        if (!btn || !frames.contains(btn)) return;
        const next = btn.dataset.fibFrame || "1D";
        if (!FIB_FRAMES.includes(next)) return;
        fibState.frame = next;
        // Keep Auto on when changing timeframe so every TF gets auto pivot Fibs.
        if (fibState.mode !== "manual") fibState.mode = "auto";
        fibState.manual = null;
        fibState.pick = null;
        saveFibPrefs();
        paintFibToggles();
        // Skip full multi-TF scan on every click — re-price THIS frame immediately.
        runFibsPage({ skipScan: true, forceBars: true, quiet: false });
      });
    }
    paintFibToggles();
  }

  // Exported for unit tests / app.js hooks
  root.PaperFibs = {
    runFibsPage,
    openFibsLab,
    bindFibsUi,
    readFibPrefs,
    fibSwingRead,
    closedFibRead: function (bars, frameId, crypto) {
      if (root.PaperFrames && typeof root.PaperFrames.closedFibRead === "function") {
        return root.PaperFrames.closedFibRead(bars, frameId, crypto);
      }
      return null;
    },
    fibPriceAt,
    fibExtPrice,
    fibConfluence,
    fibPreciseEntry,
    scanBestFibEntry,
    paintFibSignal,
    paintFibForecast,
    fibPivots,
    swingFromAnchors,
    ensureFibFrameButtons,
    barsForFibs,
    FIB_FRAMES,
    fibMinBars,
    fibPivotWidth,
    TOS_FIB_RETRACE,
    TOS_FIB_EXT,
    get state() {
      return fibState;
    },
  };
  function safeBindFibsUi() {
    try {
      if (!root.document.getElementById("fibs-chart")) return;
      bindFibsUi();
    } catch (error) {
      /* Desk must keep running even if Fibs bind fails. */
    }
  }
  if (root.document.readyState === "loading") {
    root.document.addEventListener("DOMContentLoaded", safeBindFibsUi);
  } else {
    safeBindFibsUi();
  }
})(typeof window !== "undefined" ? window : globalThis);
