/* Chart layers, settings, alerts, and timeframe labels for order blocks and Rung Desk. */
(function () {
  "use strict";
  const F = window.PaperFlow;
  if (!F || typeof state === "undefined" || typeof drawPro !== "function" || typeof LAYERS === "undefined") return;

  const PREF_KEY = "paperTraderFlowPrefs";
  const SEEN_KEY = "paperTraderFlowSeen";
  const OB = "flowob";
  const RUNG = "flowrung";

  function load(key) {
    try { return JSON.parse(localStorage.getItem(key) || "{}") || {}; } catch (error) { return {}; }
  }
  function save(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch (error) { /* holds for this page */ }
  }
  const stored = load(PREF_KEY);
  let prefs = {
    ob: F.obSettings(stored.ob),
    trail: F.trailSettings(stored.trail),
    alert: stored.alert !== false,
    send: stored.send === true,
  };
  let seen = load(SEEN_KEY);
  let cache = { key: "" };
  let boardCache = { key: "" };
  const own = { symbol: "", bars: {}, busy: false, at: 0 };

  const price = (v) => (typeof formatPrice === "function" ? formatPrice(v) : Number(v).toFixed(2));
  const symbolNow = () => String((state.paper && state.paper.symbol) || (state.market && state.market.symbol) || "").toUpperCase();
  const frameNow = () => (chartShowsFrameBars() ? state.frameId : "1D");
  const replaying = () => !!(state.market && state.paper && state.paper.cursor < (state.market.bars || []).length);

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  /* ---------- layers ---------- */
  [[OB, "Order blocks", "flow-ob", true], [RUNG, "Rung Desk trail + zones", "flow-rung", true]].forEach((row) => {
    if (!LAYERS.some((item) => item[0] === row[0])) LAYERS.push(row);
  });
  const chosen = readLayers();
  state.layers[OB] = chosen[OB];
  state.layers[RUNG] = chosen[RUNG];
  const layerPanel = document.getElementById("layers");
  if (layerPanel) layerPanel.replaceChildren();
  paintLayers();

  /* ---------- panel ---------- */
  const panel = el("div", "flow-panel");
  panel.id = "flow-panel";
  const alertBox = el("div", "flow-alert");
  alertBox.setAttribute("role", "alert");
  alertBox.hidden = true;
  const alertText = el("span");
  const dismiss = el("button", "quiet", "Dismiss");
  dismiss.type = "button";
  dismiss.addEventListener("click", () => { alertBox.hidden = true; });
  alertBox.append(alertText, dismiss);
  const rungBox = el("div", "flow-rung-box");
  const head = el("div", "flow-head");
  const chips = el("div", "flow-chips");
  chips.setAttribute("aria-label", "Rung Desk zones on ten timeframes");
  const call = el("div", "flow-note");
  rungBox.append(head, chips, call);
  const obNote = el("div", "flow-note");
  const settings = el("details", "flow-settings");
  settings.appendChild(el("summary", "", "Order block and Rung Desk settings"));
  const form = el("div");
  settings.appendChild(form);
  panel.append(alertBox, rungBox, obNote, settings);
  const stage = document.querySelector(".candle-stage");
  if (stage) stage.parentNode.insertBefore(panel, stage);

  function group(title) {
    const row = el("div", "flow-row");
    row.appendChild(el("strong", "", title));
    form.appendChild(row);
    return row;
  }
  function field(row, label, input, apply) {
    const wrap = el("label", "", label + " ");
    wrap.appendChild(input);
    input.addEventListener("change", () => {
      apply(input.type === "checkbox" ? input.checked : input.value);
      commit();
    });
    row.appendChild(wrap);
  }
  function number(row, label, target, key, min, max, step) {
    const input = el("input");
    Object.assign(input, { type: "number", min, max, step, value: target[key] });
    input.dataset.flow = key;
    field(row, label, input, (v) => { target[key] = v; });
  }
  function check(row, label, target, key) {
    const input = el("input");
    input.type = "checkbox";
    input.checked = !!target[key];
    input.dataset.flow = key;
    field(row, label, input, (v) => { target[key] = v; });
  }
  function select(row, label, target, key, options) {
    const input = el("select");
    input.dataset.flow = key;
    options.forEach((o) => input.appendChild(new Option(o, o)));
    input.value = target[key];
    field(row, label, input, (v) => { target[key] = v; });
  }
  function buildForm() {
    form.replaceChildren();
    const ob = group("Order blocks");
    number(ob, "Periods", prefs.ob, "periods", 1, 50, 1);
    number(ob, "Threshold %", prefs.ob, "threshold", 0, 100, 0.1);
    check(ob, "Use wicks", prefs.ob, "useWicks");
    check(ob, "Cloud", prefs.ob, "showCloud");
    check(ob, "Bull channel", prefs.ob, "showBullChannel");
    check(ob, "Bear channel", prefs.ob, "showBearChannel");
    check(ob, "Alert on new block", prefs, "alert");
    if (!state.offline && location.protocol !== "file:") check(ob, "Also send to Alerts", prefs, "send");
    const tr = group("Rung Desk");
    number(tr, "ATR period", prefs.trail, "atrPeriod", 2, 200, 1);
    number(tr, "ATR factor", prefs.trail, "atrFactor", 0.5, 20, 0.1);
    select(tr, "Trail", prefs.trail, "trailType", ["modified", "unmodified"]);
    select(tr, "First trade", prefs.trail, "firstTrade", ["long", "short"]);
    number(tr, "Zone 2 %", prefs.trail, "fib1", 1, 99, 0.1);
    number(tr, "Zone 3 %", prefs.trail, "fib2", 1, 99, 0.1);
    number(tr, "Zone 4 %", prefs.trail, "fib3", 1, 99, 0.1);
    const reset = el("button", "quiet", "Reset");
    reset.type = "button";
    reset.addEventListener("click", () => {
      prefs = { ob: F.obSettings(), trail: F.trailSettings(), alert: true, send: false };
      commit();
    });
    tr.appendChild(reset);
  }
  function commit() {
    prefs.ob = F.obSettings(prefs.ob);
    prefs.trail = F.trailSettings(prefs.trail);
    save(PREF_KEY, prefs);
    buildForm();
    drawCandles();
  }
  buildForm();

  /* ---------- data ---------- */
  function read(history) {
    const frame = frameNow();
    const crypto = chartCrypto();
    const forming = F.isForming(history, frame, crypto);
    const last = history[history.length - 1] || {};
    const key = [symbolNow(), frame, history.length, last.date, last.close, history[0] && history[0].date, forming, JSON.stringify(prefs)].join("|");
    if (cache.key !== key) {
      cache = {
        key, frame, forming,
        ob: F.orderBlocks(history, Object.assign({}, prefs.ob, { forming })),
        trail: F.atrTrail(history, Object.assign({}, prefs.trail, { forming })),
      };
      checkAlert(history, cache.ob, frame);
    }
    return cache;
  }

  function checkAlert(history, ob, frame) {
    if (!ob.count || replaying()) return;
    const symbol = symbolNow();
    const s = ob.settings;
    const key = [symbol, frame, s.periods, s.threshold].join("|");
    const newest = String(history[ob.count - 1].date);
    const before = seen[key];
    if (before === newest) return;
    const fresh = F.newBlocks(ob, before, history);
    delete seen[key];
    seen[key] = newest;
    const keys = Object.keys(seen);
    keys.slice(0, Math.max(0, keys.length - 200)).forEach((k) => delete seen[k]);
    save(SEEN_KEY, seen);
    if (!fresh.length || !prefs.alert || !state.layers[OB]) return;
    const block = fresh[fresh.length - 1];
    const word = block.side === "bull" ? "Bullish" : "Bearish";
    alertText.textContent = word + " order block confirmed · " + symbol + " " + frame + " · " + block.confirmDate +
      " · range " + price(block.low) + " – " + price(block.high) + (fresh.length > 1 ? " · +" + (fresh.length - 1) + " earlier since last check" : "");
    alertBox.dataset.side = block.side;
    alertBox.hidden = false;
    if (prefs.send && !state.offline && typeof post === "function") {
      post("/api/flow/alert", { symbol, frame, side: block.side, confirmed: String(block.confirmDate), high: block.high, low: block.low }).catch(() => {});
    }
  }

  function frameBars() {
    const symbol = symbolNow();
    const ef = state.ef || {};
    const shared = String(ef.symbol || "").toUpperCase() === symbol;
    const out = {};
    F.FRAMES.forEach((id) => {
      const bars = (shared && ef.bars && ef.bars[id]) || (own.symbol === symbol && own.bars[id]) || [];
      out[id] = bars;
    });
    if (!out["1D"].length && state.market) out["1D"] = state.market.bars || [];
    return { bars: out, shared, busy: (shared && ef.busy) || (own.symbol === symbol && own.busy), settled: shared && !ef.busy && ef.at > 0 };
  }

  // Fallback only when the desk's shared ten-window load left gaps or never ran.
  async function fillGaps() {
    const symbol = symbolNow();
    if (!symbol || typeof window.fetchFrameBars !== "function") return;
    if (own.symbol === symbol && (own.busy || Date.now() - own.at < 300000)) return;
    Object.assign(own, { symbol, bars: {}, busy: true, at: Date.now() });
    const have = frameBars().bars;
    for (const id of F.FRAMES) {
      if (own.symbol !== symbol || symbolNow() !== symbol) break;
      if (have[id].length) continue;
      try {
        const bars = await window.fetchFrameBars(symbol, id);
        if (own.symbol === symbol && bars && bars.length) own.bars[id] = bars;
      } catch (error) { /* leave the label empty */ }
    }
    if (own.symbol === symbol) own.busy = false;
  }

  let waitedFor = { symbol: "", at: 0 };
  let ten = { symbol: "", key: "", board: null };
  function tenFrames() {
    const symbol = symbolNow();
    if (!symbol || !state.market || replaying()) return null;
    const got = frameBars();
    if (waitedFor.symbol !== symbol) waitedFor = { symbol, at: Date.now() };
    const missing = F.FRAMES.some((id) => !got.bars[id].length);
    if (missing && !got.busy && (got.settled || Date.now() - waitedFor.at > 8000)) fillGaps();
    const key = symbol + "|" + F.FRAMES.map((id) => { const b = got.bars[id]; return b.length + ":" + (b.length ? b[b.length - 1].date : ""); }).join(",") + "|" + Math.floor(Date.now() / 60000);
    if (ten.key !== key) ten = { symbol, key, board: F.frameBoard(got.bars, { crypto: chartCrypto() }) };
    return ten.board;
  }
  const baseBoard = currentBoard;
  window.currentBoard = function (bars) {
    const out = baseBoard.apply(this, arguments);
    try {
      const row = out && out.rows && out.rows.find((r) => r.id === F.RULES.id);
      const all = (state.market && state.market.bars) || [];
      const last = bars && bars[bars.length - 1];
      if (row && row.ready && last && all.length && last.date === all[all.length - 1].date && last.close === all[all.length - 1].close) {
        const live = tenFrames();
        if (live) {
          if (!row.baseCall) row.baseCall = row.call;
          row.call = F.tenFrameCall(row.baseCall, live.verdict);
          row.agree = live.longs;
          row.rungs = live.ready;
        }
      }
    } catch (error) { /* keep the base call */ }
    return out;
  };

  function paintBoard() {
    const on = !!state.layers[RUNG];
    panel.hidden = !on && !state.layers[OB];
    rungBox.hidden = !on;
    obNote.hidden = !state.layers[OB];
    if (!on || !state.market || !panel.offsetParent) return;
    const symbol = symbolNow();
    if (replaying()) {
      if (boardCache.key === "replay") return;
      boardCache = { key: "replay" };
      head.textContent = "Rung Desk · ten timeframes";
      chips.replaceChildren();
      call.textContent = "Timeframe labels are hidden during replay because they read the latest bars.";
      return;
    }
    const got = frameBars();
    if (waitedFor.symbol !== symbol) waitedFor = { symbol, at: Date.now() };
    const missing = F.FRAMES.some((id) => !got.bars[id].length);
    if (missing && !got.busy && (got.settled || Date.now() - waitedFor.at > 8000)) fillGaps();
    const daily = seenBars();
    const crypto = chartCrypto();
    const key = symbol + "|" + F.FRAMES.map((id) => { const b = got.bars[id]; return b.length + ":" + (b.length ? b[b.length - 1].date : ""); }).join(",") +
      "|" + got.busy + "|" + Math.floor(Date.now() / 60000) + "|" + JSON.stringify(prefs.trail);
    if (boardCache.key === key) return;
    boardCache = { key };
    const board = F.frameBoard(got.bars, { crypto, settings: prefs.trail });
    head.textContent = "Rung Desk · " + symbol + " · " + board.longs + " long, " + board.shorts + " short of " + board.ready + " ready" + (got.busy ? " · loading…" : "");
    chips.replaceChildren();
    board.rows.forEach((row) => {
      const chip = el("button", "flow-chip " + (row.dir > 0 ? "long" : row.dir < 0 ? "short" : "none"), row.label);
      chip.type = "button";
      chip.title = row.ready ? (row.dir > 0 ? "Long" : "Short") + " trail " + price(row.trail) + ". Open " + row.frame + "." : row.count ? "Only " + row.count + " closed bars." : "No bars loaded.";
      chip.addEventListener("click", () => { if (typeof showChartFrame === "function") showChartFrame(row.frame); });
      chips.appendChild(chip);
    });
    let text = "";
    try {
      const row = currentBoard(daily).rows.find((r) => r.id === F.RULES.id);
      if (row) text = row.ready ? "Strategy call (default 28 / 5): " + row.call + " · " + row.agree + " of " + row.rungs + " timeframes long" + (row.rungs < F.RULES.minFrames ? " · needs " + F.RULES.minFrames + " ready" : "") + "." : "Strategy call: " + row.why;
    } catch (error) { text = ""; }
    call.textContent = text;
  }

  /* ---------- drawing ---------- */
  function paintChannel(ctx, series, g, line, fill, cloud) {
    for (let i = 0; i < g.count; i += 1) {
      const c = series[g.dropped + i];
      if (!c) continue;
      const x = g.pad + i * g.slot;
      if (cloud && c.cloud) {
        ctx.fillStyle = fill;
        ctx.fillRect(x, g.y(c.high), g.slot + 0.5, Math.max(1, g.y(c.low) - g.y(c.high)));
      }
    }
    [["high", [5, 4]], ["low", [5, 4]], ["avg", []]].forEach(([k, dash]) => {
      ctx.strokeStyle = line;
      ctx.lineWidth = 1;
      ctx.setLineDash(dash);
      ctx.beginPath();
      let prev = null;
      for (let i = 0; i < g.count; i += 1) {
        const c = series[g.dropped + i];
        if (!c) continue;
        const x = g.pad + i * g.slot;
        if (prev !== c[k]) ctx.moveTo(x, g.y(c[k]));
        ctx.lineTo(x + g.slot, g.y(c[k]));
        prev = c[k];
      }
      ctx.stroke();
    });
    ctx.setLineDash([]);
  }

  function paintBlocks(ctx, history, ob, g) {
    const s = ob.settings;
    if (s.showBullChannel) paintChannel(ctx, ob.bull, g, "#8c8c8c", "rgba(110,110,110,0.35)", s.showCloud);
    if (s.showBearChannel) paintChannel(ctx, ob.bear, g, "rgb(33,150,243)", "rgba(33,100,122,0.45)", s.showCloud);
    ctx.font = "10px Segoe UI, sans-serif";
    ctx.textAlign = "center";
    ob.blocks.forEach((b) => {
      const i = b.index - g.dropped;
      if (i < 0 || i >= g.count) return;
      const x = g.pad + i * g.slot + g.slot / 2;
      const half = Math.max(4, g.slot * 0.8);
      const bull = b.side === "bull";
      ctx.strokeStyle = ctx.fillStyle = bull ? "#ffffff" : "rgb(33,150,243)";
      ctx.lineWidth = 2;
      ctx.beginPath();
      [b.high, b.low, b.avg].forEach((v) => { ctx.moveTo(x - half, g.y(v)); ctx.lineTo(x + half, g.y(v)); });
      ctx.stroke();
      const bar = history[b.index];
      ctx.fillText(price(b.avg), x, bull ? g.y(bar.low) + 13 : g.y(bar.high) - 6);
    });
    ctx.textAlign = "start";
  }

  function paintTrail(ctx, rows, g) {
    const bands = [["f1", "f2", 0.12], ["f2", "f3", 0.2], ["f3", "trail", 0.3]];
    for (let i = 0; i < g.count; i += 1) {
      const r = rows[g.dropped + i];
      if (!r) continue;
      const x = g.pad + i * g.slot;
      const tone = r.dir > 0 ? "61,220,151" : "255,107,122";
      bands.forEach(([a, b, alpha]) => {
        const top = Math.min(g.y(r[a]), g.y(r[b]));
        ctx.fillStyle = "rgba(" + tone + "," + alpha + ")";
        ctx.fillRect(x, top, g.slot, Math.abs(g.y(r[a]) - g.y(r[b])));
      });
    }
    ctx.lineWidth = 2;
    let open = false;
    for (let i = 0; i < g.count; i += 1) {
      const r = rows[g.dropped + i];
      if (!r) continue;
      const x = g.pad + i * g.slot;
      if (!open || r.flip) {
        if (open) ctx.stroke();
        ctx.strokeStyle = r.dir > 0 ? "#3ddc97" : "#ff6b7a";
        ctx.beginPath();
        ctx.moveTo(x, g.y(r.trail));
        open = true;
      } else ctx.lineTo(x, g.y(r.trail));
      ctx.lineTo(x + g.slot, g.y(r.trail));
    }
    if (open) ctx.stroke();
  }

  function overlay(ctx, history, dropped, count, y, pad, slot, plotRight, priceBottom) {
    const showOb = !!state.layers[OB];
    const showRung = !!state.layers[RUNG];
    paintBoard();
    if (!showOb && !showRung) return;
    const data = read(history);
    const g = { dropped, count, y, pad, slot };
    ctx.save();
    try {
      ctx.beginPath();
      ctx.rect(pad, 8, plotRight - pad, priceBottom - 8);
      ctx.clip();
      if (showRung) paintTrail(ctx, data.trail.rows, g);
      if (showOb) paintBlocks(ctx, history, data.ob, g);
    } finally {
      ctx.restore();
    }
    if (showOb) {
      const last = data.ob.blocks[data.ob.blocks.length - 1];
      obNote.textContent = "Order blocks · " + data.ob.blocks.length + " confirmed on " + data.frame +
        (last ? " · latest " + last.side + " " + price(last.low) + " – " + price(last.high) + " (confirmed " + last.confirmDate + ")" : "");
    }
  }

  const baseDraw = drawPro;
  window.drawPro = function () {
    try { overlay.apply(null, arguments); } catch (error) { console.error("flow overlay", error); }
    return baseDraw.apply(this, arguments);
  };

  /* ---------- strategies board ---------- */
  const pick = document.getElementById("strat-pick");
  if (pick && !pick.querySelector('option[value="' + F.RULES.id + '"]')) pick.appendChild(new Option(F.RULES.name, F.RULES.id));
  state.boardKey = "";
  const boardBody = document.getElementById("strat-board");
  if (boardBody) delete boardBody.dataset.stamp;
  if (state.market) {
    try { renderStrategies(); } catch (error) { /* next render */ }
    drawCandles();
  }
  let shown = "";
  setInterval(() => {
    if (document.hidden) return;
    paintBoard();
    const live = tenFrames();
    const mark = live ? ten.symbol + live.verdict : "";
    if (mark !== shown) {
      shown = mark;
      if (boardBody) delete boardBody.dataset.stamp;
      try { renderStrategies(); } catch (error) { /* next render */ }
    }
  }, 1500);
})();
