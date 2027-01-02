/* Timeframe switching: shared bar cache, one request per window, latest click wins, prefetch. */
(function () {
  if (typeof state === "undefined" || typeof PaperFrames === "undefined" || typeof showChartFrame !== "function") return;

  const ALL = ["1m", "5m", "15m", "30m", "39m", "78m", "195m", "1h", "4h", "1D", "1W", "1M", "1Q"];
  const CARTER = ["39m", "78m", "195m"];
  const FUTURES = /^(ES|NQ|RTY|YM|MES|MNQ|M2K|MYM|CL|MCL|NG|GC|MGC|SI|HG|ZB|ZN|ZF|ZT|6E|6J|6B|6A|6C|ZC|ZS|ZW|LE|HE)$/;
  const CACHE_LIMIT = 80;
  const TIMEOUT_MS = 30000;
  const cache = new Map();
  const flights = new Map();
  const meta = new WeakMap();
  const edgeMemo = new WeakMap();
  const rowMemo = new WeakMap();
  const $id = (id) => document.getElementById(id);
  const up = (s) => String(s || "").trim().toUpperCase();
  const isCrypto = (s) => /-(USD|USDT|USDC)$/.test(up(s));
  const chartSymbol = () => up((state.paper && state.paper.symbol) || chartHeld());
  const edgeSymbol = () => (window.deskEngine && typeof deskEngine.getActiveSymbol === "function" ? deskEngine.getActiveSymbol() : "") || (state.paper && state.paper.symbol) || "";
  const freshFor = (frame) => (frame === "1m" || frame === "5m" ? 15000 : /[mh]$/.test(frame) ? 45000 : 120000);
  const say = (text) => { if ($id("status")) $id("status").textContent = text; };
  const later = (fn) => setTimeout(fn, 0);

  function remember(key, entry) {
    cache.delete(key);
    cache.set(key, entry);
    while (cache.size > CACHE_LIMIT) cache.delete(cache.keys().next().value);
  }

  function sameBars(a, b) {
    if (!a || !b || a.length !== b.length || !a.length) return false;
    const x = a[a.length - 1], y = b[b.length - 1];
    return a[0].date === b[0].date && x.date === y.date && x.close === y.close && x.high === y.high && x.low === y.low && x.volume === y.volume;
  }

  async function download(symbol, frame, signal) {
    if (state.offline) {
      const entry = (state.catalog || []).find((item) => item.symbol === symbol);
      const category = entry ? entry.category : FUTURES.test(symbol) ? "future" : "";
      return { bars: (await PaperLive.frame(symbol, category, frame)) || [] };
    }
    const response = await fetch("/api/bars?symbol=" + encodeURIComponent(symbol) + "&frame=" + encodeURIComponent(frame), { signal, cache: "no-store" });
    let payload = {};
    try { payload = await response.json(); } catch (error) { if (error.name === "AbortError") throw error; }
    if (!response.ok) throw new Error(payload.error || "The quote did not load (" + response.status + ")");
    return payload;
  }

  function load(symbol, frame) {
    const key = symbol + "|" + frame;
    const running = flights.get(key);
    if (running) return running.promise;
    const control = typeof AbortController !== "undefined" ? new AbortController() : null;
    const flight = { symbol, control, users: 0, timedOut: false };
    let timer = 0;
    const limit = new Promise((_, reject) => {
      timer = setTimeout(() => {
        flight.timedOut = true;
        if (control) control.abort();
        reject(new Error("The " + frame + " quote for " + symbol + " took too long"));
      }, TIMEOUT_MS);
    });
    flight.promise = Promise.race([download(symbol, frame, control ? control.signal : undefined), limit]).then((payload) => {
      let bars = payload.bars || [];
      if (!bars.length) throw new Error("No market quote for " + symbol + " " + frame);
      const old = cache.get(key);
      if (old && sameBars(old.bars, bars)) bars = old.bars;
      const entry = { at: Date.now(), bars, stale: !!payload.stale, source: payload.source || "", cachedAt: payload.cached_at || 0 };
      meta.set(bars, entry);
      remember(key, entry);
      return entry;
    }).finally(() => {
      clearTimeout(timer);
      if (flights.get(key) === flight) flights.delete(key);
    });
    flights.set(key, flight);
    return flight.promise;
  }

  function get(symbol, frame, maxAge) {
    symbol = up(symbol);
    const hit = cache.get(symbol + "|" + frame);
    const age = maxAge == null ? freshFor(frame) : maxAge;
    if (hit && Date.now() - hit.at < (hit.stale ? Math.min(age, 10000) : age)) return Promise.resolve(hit);
    return load(symbol, frame);
  }

  function abortOthers(symbol) {
    flights.forEach((flight, key) => {
      if (flight.symbol === symbol || !flight.background || flight.users > 0) return;
      flights.delete(key);
      if (flight.control) flight.control.abort();
    });
  }

  function background(symbol, frame, maxAge) {
    const promise = get(symbol, frame, maxAge);
    const flight = flights.get(up(symbol) + "|" + frame);
    if (flight) flight.background = true;
    return promise;
  }

  function foreground(symbol, frame, maxAge) {
    const promise = get(symbol, frame, maxAge);
    const flight = flights.get(up(symbol) + "|" + frame);
    if (flight) flight.users += 1;
    return promise;
  }

  // Scanners and tools only ever receive fresh bars.
  const originalGetJSON = getJSON;
  window.getJSON = async function (url, options) {
    const payload = await originalGetJSON(url, options);
    if (payload && payload.stale && String(url).indexOf("/api/bars") === 0) throw new Error(payload.stale_reason || "The quote is stale.");
    return payload;
  };

  window.fetchFrameBars = async function (symbol, frameId) {
    const want = up(symbol);
    const open = up((state.paper && state.paper.symbol) || (state.market && state.market.symbol));
    if (frameId === "1D" && want && want === open && state.market && up(state.market.symbol) === want) {
      const row = (state.frames || []).find((item) => item.id === "1D");
      if (row && row.bars && row.bars.length) return row.bars;
    }
    const entry = await foreground(want, frameId);
    if (entry.stale) throw new Error("The quote feed did not answer. " + want + " " + frameId + " is stale.");
    return entry.bars;
  };

  // ---- Frame buttons and preview ----
  let analysis = { key: "", rows: null };
  function analyze(bars) {
    const last = bars[bars.length - 1];
    const key = up(state.market && state.market.symbol) + "|" + bars.length + "|" + (last ? bars[0].date + last.date + last.close + last.high + last.low + last.volume : "");
    if (analysis.key !== key) analysis = { key, rows: PaperFrames.analyze(bars) };
    return analysis.rows;
  }

  function summarize(bars) {
    let out = rowMemo.get(bars);
    if (out) return out;
    const last = bars[bars.length - 1];
    const prev = bars[bars.length - 2] || last;
    const tail = bars.slice(-8);
    const avg = tail.reduce((sum, bar) => sum + bar.close, 0) / tail.length;
    const bias = last.close > avg * 1.001 ? "up" : last.close < avg * 0.999 ? "down" : "flat";
    out = { bias, last: last.close, change: prev.close ? ((last.close - prev.close) / prev.close) * 100 : 0, count: bars.length, asOf: last.date, bars };
    rowMemo.set(bars, out);
    return out;
  }

  function knownBars(symbol, frame) {
    const hit = cache.get(symbol + "|" + frame);
    if (hit) return hit.bars;
    const ef = state.ef;
    return ef && up(ef.symbol) === symbol && ef.bars && ef.bars[frame] && ef.bars[frame].length ? ef.bars[frame] : null;
  }

  function previewBars() {
    const id = state.frameId || "1D";
    const symbol = chartSymbol();
    if (id !== "1D") {
      const known = knownBars(symbol, id);
      if (known) return known;
    }
    const row = (state.frames || []).find((item) => item.id === id);
    return (row && row.bars) || [];
  }

  function frameButton(id, onClick) {
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.frame = id;
    button.addEventListener("click", () => onClick(id));
    button.addEventListener("pointerenter", () => {
      const symbol = chartSymbol();
      if (symbol && id !== "1D" && !state.offline) background(symbol, id).catch(() => {});
    });
    return button;
  }

  function mark(button, id, cls) {
    const on = id === (state.frameId || "1D");
    const name = cls + (on ? " on" : "") + (on && pending === id ? " loading" : "");
    if (button.className !== name) button.className = name;
    button.setAttribute("aria-pressed", on ? "true" : "false");
  }

  function markAll() {
    ["frame-bar", "carter-frame-bar", "frame-list"].forEach((host) => {
      const node = $id(host);
      if (!node) return;
      Array.from(node.children).forEach((button) => { if (button.dataset.frame) mark(button, button.dataset.frame, button.dataset.bias || ""); });
    });
  }

  const pct = (n) => (n >= 0 ? "+" : "") + n.toFixed(2) + "%";

  function paintPreview() {
    const canvas = $id("frame-preview");
    if (!canvas || !canvas.clientWidth) return;
    const id = state.frameId || "1D";
    const bars = previewBars();
    const symbol = (state.paper && state.paper.symbol) || "";
    if (!bars.length) {
      const ctx = canvas.getContext("2d");
      if (ctx) ctx.clearRect(0, 0, canvas.width, canvas.height);
      return;
    }
    PaperFrames.draw(canvas, bars, state.previewZoom, { crypto: chartCrypto(), symbol, frame: id, label: chartProductTitle(symbol) + " · " + PaperFrames.frameById(id).label });
    PaperFrames.attachPick(canvas, paintPreview, {});
  }

  function renderFramesNow() {
    const bar = $id("frame-bar");
    if (!state.market || !bar) return;
    const symbol = chartSymbol();
    const rows = analyze(seenBars()).map((row) => {
      const known = row.id !== "1D" ? knownBars(symbol, row.id) : null;
      return known ? Object.assign({}, row, summarize(known)) : row;
    });
    state.frames = rows;
    const note = PaperFrames.brief((state.paper && state.paper.symbol) || "Sample", rows);
    state.brief = note;
    const carter = $id("carter-frame-bar");
    const list = $id("frame-list");
    if (!bar.querySelector("[data-frame]")) {
      bar.replaceChildren(...rows.map((row) => {
        const b = frameButton(row.id, (id) => showChartFrame(id));
        b.textContent = row.short || row.label;
        b.title = row.label;
        return b;
      }));
    }
    if (carter && !carter.querySelector("[data-frame]")) {
      carter.replaceChildren(...PaperFrames.CARTER_FRAMES.map((frame) => {
        const b = frameButton(frame.id, (id) => showChartFrame(id));
        b.textContent = frame.short;
        b.title = frame.label;
        b.dataset.bias = "flat";
        return b;
      }));
    }
    if (list && !list.querySelector("[data-frame]")) {
      list.replaceChildren(...rows.map((row) => {
        const b = frameButton(row.id, (id) => openFrame(id));
        const name = document.createElement("span");
        name.textContent = row.label;
        b.append(name, document.createElement("span"));
        return b;
      }));
    }
    rows.forEach((row, i) => {
      bar.children[i].dataset.bias = row.bias;
      const item = list && list.children[i];
      if (item) {
        item.dataset.bias = row.bias;
        const text = row.count ? row.bias + " · " + pct(row.change) : "not read yet";
        if (item.children[1].textContent !== text) item.children[1].textContent = text;
      }
    });
    markAll();
    const frameSym = stickyDeskSymbol();
    if ($id("frame-lead")) $id("frame-lead").textContent = (frameSym ? frameSym + " · " : "") + note.lead;
    const brief = $id("brief");
    if (brief && !sameStamp(brief, note.lines.join("~"))) {
      brief.replaceChildren(...note.lines.map((line) => { const p = document.createElement("p"); p.textContent = line; return p; }));
    }
    const caption = $id("frame-preview-caption");
    if (caption) {
      const frame = PaperFrames.frameById(state.frameId || "1D");
      const bars = previewBars();
      const info = bars.length ? summarize(bars) : null;
      const m = meta.get(bars);
      caption.textContent = info
        ? frame.label + " preview · " + info.bias + " · " + pct(info.change) + " · " + info.count + " market bars" + (m && m.stale ? " · STALE" : "")
        : frame.label + (pending === frame.id ? " is loading…" : " opens market bars in its own window");
    }
    paintPreview();
    paintZoom(chartHistory().length);
  }
  window.renderFrames = renderFramesNow;

  const originalPaintZoom = paintZoom;
  window.paintZoom = function (count) {
    originalPaintZoom(count);
    const n = previewBars().length;
    const view = PaperFrames.zoomBars(new Array(n), state.previewZoom);
    if ($id("preview-zoom-in")) $id("preview-zoom-in").disabled = view.atMin;
    if ($id("preview-zoom-out")) $id("preview-zoom-out").disabled = view.atMax;
    if ($id("preview-zoom-label")) $id("preview-zoom-label").textContent = view.size ? view.size + " bars" : "";
  };
  const originalStepZoom = stepZoom;
  window.stepZoom = function (which, direction) {
    if (which !== "preview") return originalStepZoom(which, direction);
    state.previewZoom = PaperFrames.zoomStep(state.previewZoom, direction, previewBars().length);
    renderFramesNow();
  };

  // ---- Chart switching ----
  let seq = 0;
  let pending = "";
  let shown = { symbol: "", frame: "1D", bars: null };

  const originalShows = chartShowsFrameBars;
  window.chartShowsFrameBars = function () {
    return originalShows() && (!state.chartFrame || state.chartFrame === state.frameId);
  };

  function badge(entry) {
    const host = $id("frame-bar");
    if (!host) return;
    let node = $id("frame-feed-note");
    if (!node) {
      node = document.createElement("p");
      node.id = "frame-feed-note";
      node.setAttribute("role", "status");
      host.after(node);
    }
    let text = "";
    if (entry && entry.stale) {
      const when = entry.cachedAt ? " from " + new Date(entry.cachedAt * 1000).toLocaleTimeString() : "";
      text = "STALE · the quote feed did not answer. Showing the last real bars" + when + ". Buys wait for a fresh quote.";
    } else if (entry && entry.source === "hourly") {
      text = "Built from real hourly bars. The feed has no daily history for this market.";
    }
    node.textContent = text;
    node.hidden = !text;
    node.classList.toggle("stale", !!(entry && entry.stale));
  }

  const studyMemo = new WeakMap();
  const originalStudy = rerunStudy;
  window.rerunStudy = function () {
    if (!state.studyCode || !state.market || !chartShowsFrameBars()) return originalStudy();
    const bars = state.chartBars;
    const hit = studyMemo.get(bars);
    if (hit && hit.code === state.studyCode) { state.study = hit.study; return; }
    originalStudy();
    if (state.study) studyMemo.set(bars, { code: state.studyCode, study: state.study });
  };

  function apply(symbol, frame, bars, quiet) {
    const changed = shown.symbol !== symbol || shown.frame !== frame || shown.bars !== bars || state.chartBars !== bars;
    state.frameId = frame;
    state.chartFrame = frame;
    state.chartBars = bars;
    state.chartSymbol = symbol;
    shown = { symbol, frame, bars };
    const entry = bars ? meta.get(bars) : null;
    badge(entry);
    if ($id("chart-title")) $id("chart-title").textContent = chartProductTitle(symbol) + " · " + chartFrameTitle();
    if (bars && !quiet) say(symbol + " · " + PaperFrames.frameById(frame).label + " · " + bars.length + " bars." + (entry && entry.stale ? " STALE cached bars." : ""));
    if (!changed && quiet) return;
    rerunStudy();
    paintChartFrame();
    later(() => { renderFramesNow(); markEdgeRows(); });
  }

  window.showChartFrame = async function (frameId) {
    const symbol = chartSymbol();
    const wanted = frameId || "1D";
    const mine = ++seq;
    pending = "";
    state.frameId = wanted;
    if (!symbol || wanted === "1D") {
      if ($id("status") && /^Loading /.test($id("status").textContent)) say(symbol + " · Daily session.");
      apply(symbol, "1D", null);
      markAll();
      return;
    }
    const hit = cache.get(symbol + "|" + wanted);
    const current = () => mine === seq && chartSymbol() === symbol && state.frameId === wanted;
    if (hit) {
      apply(symbol, wanted, hit.bars);
      markAll();
      if (Date.now() - hit.at >= (hit.stale ? 10000 : freshFor(wanted))) {
        foreground(symbol, wanted).then((entry) => { if (current()) apply(symbol, wanted, entry.bars, true); }).catch(() => {});
      }
      return;
    }
    pending = wanted;
    markAll();
    say("Loading " + PaperFrames.frameById(wanted).label + "…");
    let entry;
    try {
      entry = await foreground(symbol, wanted);
    } catch (error) {
      if (!current()) return;
      pending = "";
      const keep = shown.symbol === symbol && shown.bars;
      apply(symbol, keep ? shown.frame : "1D", keep ? shown.bars : null, true);
      markAll();
      say(error.message || "The quote did not load");
      return;
    }
    if (!current()) return;
    pending = "";
    apply(symbol, wanted, entry.bars);
    markAll();
  };

  window.reloadChartFrame = function () {
    if (!state.frameId || state.frameId === "1D" || pending === state.frameId) return;
    if (chartShowsFrameBars()) {
      if ($id("chart-title")) $id("chart-title").textContent = chartProductTitle(chartSymbol()) + " · " + chartFrameTitle();
      return;
    }
    if (chartSymbol()) showChartFrame(state.frameId);
  };

  // Keep the open intraday chart current.
  setInterval(() => {
    const frame = state.frameId;
    if (document.hidden || state.offline || pending || !frame || frame === "1D" || !chartShowsFrameBars()) return;
    const symbol = chartSymbol();
    const hit = cache.get(symbol + "|" + frame);
    if (hit && Date.now() - hit.at < Math.max(30000, freshFor(frame))) return;
    const mine = seq;
    background(symbol, frame).then((entry) => {
      if (mine === seq && chartSymbol() === symbol && state.frameId === frame) apply(symbol, frame, entry.bars, true);
    }).catch(() => {});
  }, 15000);

  // ---- Pop-out windows ----
  const originalOpenWindow = openFrameWindow;
  window.openFrameWindow = function (frameId) {
    if (!state.paper || !state.paper.symbol) return null;
    return originalOpenWindow(frameId);
  };
  window.openFrame = async function (frameId) {
    if (!state.paper || !state.paper.symbol) { say("Open a market first."); return false; }
    state.previewZoom = PaperFrames.DEFAULT_ZOOM;
    const label = PaperFrames.frameById(frameId).label;
    // Open inside the click, before any await, or the browser blocks the window.
    const win = openFrameWindow(frameId);
    showChartFrame(frameId);
    if (!win) {
      showDock("frames");
      say("The window was blocked. " + label + " is in the Timeframes panel.");
      return false;
    }
    if (state.offline) paintPhoneFrame(win, frameId);
    win.focus();
    say(label + " opened in its own window.");
    return true;
  };

  // ---- Edge on every timeframe ----
  let toolsTimer = 0;

  function edgeRow(frame, bars, crypto) {
    const vix = state.vixBars || [];
    const live = PaperFrames.liveBar(bars, crypto);
    const key = live + "|" + crypto + "|" + vix.length + "|" + (vix.length ? vix[vix.length - 1].close : "");
    const memo = edgeMemo.get(bars);
    if (memo && memo.key === key) return memo.row;
    const read = PaperFrames.edge(bars, { live, vixBars: vix });
    const base = { id: frame.id, label: frame.label, short: frame.short, count: bars.length };
    const row = read && read.ready
      ? Object.assign(base, { ready: true, call: read.call, score: read.score, checks: read.checks, stop: read.stop, record: read.record, last: bars[bars.length - 1].close })
      : Object.assign(base, { ready: false, why: bars.length ? "Only " + bars.length + " bars. Edge needs 52." : "No bars" });
    edgeMemo.set(bars, { key, row });
    return row;
  }

  function refreshToolsSoon() {
    if (toolsTimer) return;
    toolsTimer = setTimeout(() => {
      toolsTimer = 0;
      try { refreshDeskToolsPanel(); } catch (error) { /* tools repaint on their own */ }
    }, 400);
  }

  async function prefetchCarter(symbol, token) {
    if (state.offline) return;
    for (const id of CARTER) {
      if (state.ef.token !== token) return;
      try { await background(symbol, id, 120000); } catch (error) { /* the click retries */ }
    }
  }

  function loadEdge(force) {
    const ef = state.ef;
    const symbol = edgeSymbol();
    if (!symbol || !state.market) return Promise.resolve();
    if (ef.busy && ef.loadSymbol === symbol) return Promise.resolve();
    const complete = PaperFrames.FRAMES.every((f) => ef.rows[f.id]);
    const failed = PaperFrames.FRAMES.some((f) => ef.rows[f.id] && ef.rows[f.id].failed);
    if (!force && !ef.busy && ef.symbol === symbol && complete && Date.now() - ef.at < (failed ? 30000 : 300000)) return Promise.resolve();
    const same = ef.symbol === symbol;
    const token = ef.token + 1;
    abortOthers(up(symbol));
    Object.assign(ef, { busy: true, symbol, loadSymbol: symbol, rows: same ? ef.rows : {}, bars: same ? ef.bars : {}, token });
    if ($id("edge-frames-note")) $id("edge-frames-note").textContent = "Reading Edge on every timeframe…";
    renderEdgeFrames();
    const crypto = isCrypto(symbol);
    const frames = PaperFrames.FRAMES.slice();
    const maxAge = force ? 20000 : 120000;
    const alive = () => ef.token === token;
    const lane = state.offline && window.PaperLive && typeof PaperLive.holdFrameLane === "function";
    if (lane) PaperLive.holdFrameLane(true);

    const read = async (frame, age) => {
      try {
        const entry = await background(symbol, frame.id, age);
        if (!alive()) return;
        if (entry.stale) throw new Error("Stale bars. Edge waits for a fresh quote.");
        await new Promise(later); // Let clicks through between reads.
        if (!alive()) return;
        ef.rows[frame.id] = edgeRow(frame, entry.bars, crypto);
        ef.bars[frame.id] = entry.bars;
      } catch (error) {
        if (!alive()) return;
        delete ef.bars[frame.id];
        ef.rows[frame.id] = { id: frame.id, label: frame.label, short: frame.short, ready: false, failed: true, why: error.message || "No bars" };
      }
      renderEdgeFrames();
      refreshToolsSoon();
    };
    const run = async (list, age) => {
      let next = 0;
      const worker = async () => { while (next < list.length && alive()) await read(list[next++], age); };
      await Promise.all(Array.from({ length: Math.min(4, list.length) }, worker));
    };
    const promise = (async () => {
      try {
        await run(frames, maxAge);
        const retry = frames.filter((f) => alive() && ef.rows[f.id] && ef.rows[f.id].failed);
        if (retry.length && retry.length < frames.length) await run(retry, 0);
      } finally {
        if (lane) PaperLive.holdFrameLane(false);
        if (alive()) {
          frames.forEach((f) => { if (!ef.rows[f.id]) ef.rows[f.id] = { id: f.id, label: f.label, short: f.short, ready: false, failed: true, why: "No bars" }; });
          ef.busy = false;
          ef.at = Date.now();
          [renderEdgeFrames, renderFramesNow, () => paintToolsTickerBoxes(), () => refreshDeskToolsPanel()].forEach((fn) => {
            try { fn(); } catch (error) { console.warn(error); }
          });
          prefetchCarter(symbol, token);
        }
      }
    })();
    return promise;
  }
  window.loadEdgeFrames = loadEdge;

  function markEdgeRows() {
    const body = $id("edge-frames-body");
    if (!body) return;
    Array.from(body.children).forEach((tr, i) => {
      const frame = PaperFrames.FRAMES[i];
      if (frame) tr.classList.toggle("picked", frame.id === (state.frameId || "1D"));
    });
  }

  const originalRenderEdge = renderEdgeFrames;
  window.renderEdgeFrames = function () {
    const chips = $id("edge-frames");
    const body = $id("edge-frames-body");
    if (!chips || !body) return;
    const ef = state.ef;
    const stamp = ef.symbol + ef.busy + ef.at + PaperFrames.FRAMES.map((f) => {
      const r = ef.rows[f.id];
      return r ? [r.call, r.score, r.stop, r.why, r.record && r.record.total].join(",") : "…";
    }).join("|");
    if (sameStamp(chips, stamp) && chips.children.length) { markEdgeRows(); return; }
    originalRenderEdge();
    if (!ef.busy) {
      Array.from(chips.children).forEach((chip, i) => {
        const f = PaperFrames.FRAMES[i];
        if (f && !ef.rows[f.id]) chip.title = f.label + ": waiting to read. Click to open.";
      });
    }
  };

  // Route chip and row clicks through the chart loader so the chart and the selection agree.
  function pick(event) {
    if (event.type === "keydown" && event.key !== "Enter" && event.key !== " ") return;
    const host = event.currentTarget;
    const item = event.target.closest(host.id === "edge-frames" ? "button" : "tr");
    if (!item) return;
    const frame = PaperFrames.FRAMES[Array.from(host.children).indexOf(item)];
    if (!frame) return;
    event.stopPropagation();
    event.preventDefault();
    showChartFrame(frame.id);
    markEdgeRows();
    if (host.id === "edge-frames") showDock("frames");
    requestAnimationFrame(paintPreview);
  }
  ["edge-frames", "edge-frames-body"].forEach((id) => {
    const host = $id(id);
    if (!host) return;
    host.addEventListener("click", pick, true);
    if (id === "edge-frames-body") host.addEventListener("keydown", pick, true);
  });

  // Recover when a ticker switch cancelled a load or the tab was hidden.
  function watchdog() {
    const ef = state.ef;
    const symbol = edgeSymbol();
    if (document.hidden || !ef || !symbol || !state.market || state.switching) return;
    if (!ef.busy) loadEdge(false).catch(() => {});
    if (state.frameId && state.frameId !== "1D" && !pending && !chartShowsFrameBars() && !watchdog.tried[symbol + state.frameId]) {
      watchdog.tried[symbol + state.frameId] = true;
      reloadChartFrame();
    }
  }
  watchdog.tried = {};
  setInterval(watchdog, 3000);
  document.addEventListener("visibilitychange", watchdog);

  // ---- Session price ----
  let sessionSeq = 0;
  let sessionShown = 0;
  window.refreshSessionPrice = async function () {
    const symbol = sessionSymbol();
    if (!symbol || state.offline) return;
    const mine = ++sessionSeq;
    let row;
    try {
      row = await originalGetJSON("/api/session-price?symbol=" + encodeURIComponent(symbol));
    } catch (error) {
      row = { ok: false, symbol, mode: "after_hours", label: FUTURES.test(up(symbol)) ? "FUTURES" : "SESSION", detail: "Session price is unread. No price was invented." };
    }
    if (mine < sessionShown || up(sessionSymbol()) !== up(symbol)) return;
    sessionShown = mine;
    state.sessionPrice = row;
    applySessionPrice();
  };

  window.PaperFrameFeed = { frames: ALL, get, peek: (s, f) => cache.get(up(s) + "|" + f) || null };
  if (state.market) renderFramesNow();
})();
