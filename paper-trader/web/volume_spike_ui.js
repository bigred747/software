/* Quants & Volume Spikes tab. Reads real bars only. Paper only. Live locked. */
(function (root) {
  "use strict";

  const ui = {
    bound: false,
    busy: false,
    symbol: "",
    bars: [],
    analysis: null,
    scan: [],
    audit: [],
    autoTrade: false,
    maxNotional: 1000,
    lossPct: 5,
    zoom: 2,
    shown: 0,
  };

  function qvsZoomStop() {
    if (root.deskGraphZoom && typeof root.deskGraphZoom.get === "function") {
      const stop = root.deskGraphZoom.get();
      if (Number.isFinite(Number(stop))) ui.zoom = Math.round(Number(stop));
    }
    return ui.zoom;
  }

  function paintQvsZoom(count) {
    const frames = root.PaperFrames;
    const view = frames && typeof frames.zoomBars === "function"
      ? frames.zoomBars(new Array(Math.max(0, count || 0)), qvsZoomStop())
      : { size: Math.min(count || 0, 80), atMin: true, atMax: true };
    const inn = $("qvs-zoom-in");
    const out = $("qvs-zoom-out");
    const label = $("qvs-zoom-label");
    if (inn) inn.disabled = !!view.atMin;
    if (out) out.disabled = !!view.atMax;
    if (label) label.textContent = view.size ? view.size + " bars" : "";
  }

  function stepQvsZoom(direction) {
    const count = ui.analysis && ui.analysis.rows ? ui.analysis.rows.length : 0;
    const frames = root.PaperFrames;
    if (frames && typeof frames.zoomStep === "function") ui.zoom = frames.zoomStep(qvsZoomStop(), direction, count);
    if (root.deskGraphZoom && typeof root.deskGraphZoom.set === "function") root.deskGraphZoom.set(ui.zoom);
    if (ui.analysis) drawChart(ui.analysis);
    else paintQvsZoom(count);
  }

  function $(id) {
    return document.getElementById(id);
  }

  function desk() {
    return root.PaperDeskQuants || null;
  }

  function fmt(value, digits) {
    if (value == null || !Number.isFinite(Number(value))) return "—";
    return Number(value).toFixed(digits == null ? 2 : digits);
  }

  function setText(id, text) {
    const node = $(id);
    if (node) node.textContent = text;
  }

  function paintSafety() {
    ui.autoTrade = false;
    const auto = $("qvs-auto");
    if (auto) {
      auto.checked = false;
      auto.setAttribute("aria-checked", "false");
    }
    setText("qvs-mode", "Paper Mode · Live locked · Auto-trade OFF");
    const live = $("qvs-live");
    if (live) live.disabled = true;
  }

  function readControls() {
    const maxNode = $("qvs-max");
    const lossNode = $("qvs-loss");
    const maxVal = maxNode ? Number(maxNode.value) : ui.maxNotional;
    const lossVal = lossNode ? Number(lossNode.value) : ui.lossPct;
    ui.maxNotional = Number.isFinite(maxVal) && maxVal > 0 ? maxVal : 1000;
    ui.lossPct = Number.isFinite(lossVal) && lossVal > 0 ? lossVal : 5;
    if (maxNode) maxNode.value = String(ui.maxNotional);
    if (lossNode) lossNode.value = String(ui.lossPct);
    saveLossStop(ui.lossPct);
  }

  function saveLossStop(pct) {
    const bridge = desk();
    if (bridge && typeof bridge.saveLoss === "function") {
      Promise.resolve(bridge.saveLoss(pct)).catch(function () {});
    }
  }

  function formingFlag(symbol, bars) {
    const bridge = desk();
    if (bridge && typeof bridge.forming === "function") return !!bridge.forming(symbol, bars);
    return false;
  }

  function closedBars(symbol, bars) {
    if (!formingFlag(symbol, bars)) return bars || [];
    return (bars || []).slice(0, -1);
  }

  function paintKpis(analysis) {
    const last = analysis && analysis.last;
    setText("qvs-regime", (analysis && analysis.regime) || "Waiting");
    setText("qvs-rvol", last && last.rvol != null ? fmt(last.rvol, 2) + "x" : "—");
    setText("qvs-z", last && last.z != null ? fmt(last.z, 2) : "—");
    setText("qvs-liq", analysis && analysis.liquidity ? analysis.liquidity.status : "No L2 feed · spread unread");
    const alert = analysis && analysis.forming && analysis.forming.liveAlert;
    setText(
      "qvs-live-alert",
      alert ? "Live forming alert · " + alert + " · pulsing · not locked" : "No forming alert · confirmed arrows lock on the close"
    );
  }

  function rangeRead() {
    const math = root.RangePrintEngine;
    if (!math || !ui.bars.length) return null;
    return math.analyze(ui.bars, { forming: formingFlag(ui.symbol, ui.bars) });
  }

  function rangeAt(range, index, forming) {
    if (!range || !range.rows || !range.rows.length) return null;
    for (let i = 0; i < range.rows.length; i += 1) {
      if (range.rows[i].index === index) return range.rows[i];
    }
    // Forming bar does not get its own locked range. Hold the last closed band.
    if (forming && range.last && index > range.last.index) return range.last;
    return null;
  }

  function drawChart(analysis) {
    const canvas = $("qvs-chart");
    if (!canvas || !canvas.getContext || !analysis || !analysis.rows.length) return;
    const ctx = canvas.getContext("2d");
    const width = canvas.width;
    const height = canvas.height;
    ctx.clearRect(0, 0, width, height);
    ctx.fillStyle = "#070b10";
    ctx.fillRect(0, 0, width, height);
    const zoomed = root.PaperFrames && typeof root.PaperFrames.zoomBars === "function"
      ? root.PaperFrames.zoomBars(analysis.rows, qvsZoomStop())
      : { bars: analysis.rows.slice(-90), size: Math.min(90, analysis.rows.length) };
    const rows = zoomed.bars;
    ui.shown = rows.length;
    paintQvsZoom(analysis.rows.length);
    const range = rangeRead();
    const forming = formingFlag(ui.symbol, ui.bars);
    const priceH = Math.floor(height * 0.68);
    const flowTop = priceH + 8;
    const flowH = height - flowTop - 8;
    const padL = 8;
    const padR = 62;
    const slot = (width - padL - padR) / rows.length;
    let hi = -Infinity;
    let lo = Infinity;
    rows.forEach((row) => {
      hi = Math.max(hi, row.high, row.bbUpper || row.high, row.vwap || row.high);
      lo = Math.min(lo, row.low, row.bbLower || row.low, row.vwap || row.low);
      const band = rangeAt(range, row.index, forming);
      if (band) {
        hi = Math.max(hi, band.upper);
        lo = Math.min(lo, band.lower);
      }
    });
    if (!(hi > lo)) return;
    const yPrice = (price) => 18 + ((hi - price) / (hi - lo)) * (priceH - 28);
    rows.forEach((row, i) => {
      const x = padL + i * slot;
      if (row.squeeze) {
        ctx.fillStyle = "rgba(110, 168, 255, 0.10)";
        ctx.fillRect(x, 6, Math.max(1, slot - 1), priceH - 8);
      }
    });
    function strokeSeries(key, color) {
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      let started = false;
      rows.forEach((row, i) => {
        const value = row[key];
        if (value == null) return;
        const x = padL + i * slot + slot / 2;
        const y = yPrice(value);
        if (!started) {
          ctx.moveTo(x, y);
          started = true;
        } else ctx.lineTo(x, y);
      });
      ctx.stroke();
    }
    strokeSeries("bbUpper", "#6ea8ff");
    strokeSeries("bbLower", "#6ea8ff");
    strokeSeries("vwap", "#e2b15a");
    const bandPts = rows.map((row, i) => {
      const band = rangeAt(range, row.index, forming && i === rows.length - 1);
      return band ? { i: i, upper: band.upper, lower: band.lower, state: band.state, locked: !(forming && i === rows.length - 1) } : null;
    });
    if (bandPts.some(Boolean)) {
      ctx.fillStyle = "rgba(226, 177, 90, 0.16)";
      ctx.beginPath();
      let started = false;
      bandPts.forEach((pt) => {
        if (!pt) return;
        const x = padL + pt.i * slot + slot / 2;
        if (!started) {
          ctx.moveTo(x, yPrice(pt.upper));
          started = true;
        } else ctx.lineTo(x, yPrice(pt.upper));
      });
      for (let i = bandPts.length - 1; i >= 0; i -= 1) {
        const pt = bandPts[i];
        if (!pt) continue;
        ctx.lineTo(padL + pt.i * slot + slot / 2, yPrice(pt.lower));
      }
      ctx.closePath();
      ctx.fill();
      function strokeBand(key) {
        ctx.strokeStyle = "#f0c36a";
        ctx.lineWidth = 1.6;
        ctx.setLineDash([6, 4]);
        ctx.beginPath();
        let on = false;
        bandPts.forEach((pt) => {
          if (!pt) return;
          const x = padL + pt.i * slot + slot / 2;
          if (!on) {
            ctx.moveTo(x, yPrice(pt[key]));
            on = true;
          } else ctx.lineTo(x, yPrice(pt[key]));
        });
        ctx.stroke();
        ctx.setLineDash([]);
      }
      strokeBand("upper");
      strokeBand("lower");
    }
    rows.forEach((row, i) => {
      const x = padL + i * slot + slot / 2;
      const up = row.close >= row.open;
      ctx.strokeStyle = up ? "#3ddc97" : "#ff6b7a";
      ctx.fillStyle = up ? "#3ddc97" : "#ff6b7a";
      ctx.beginPath();
      ctx.moveTo(x, yPrice(row.high));
      ctx.lineTo(x, yPrice(row.low));
      ctx.stroke();
      const top = yPrice(Math.max(row.open, row.close));
      const bot = yPrice(Math.min(row.open, row.close));
      ctx.fillRect(x - Math.max(1, slot * 0.28), top, Math.max(2, slot * 0.56), Math.max(1, bot - top));
      if (row.arrow === "BUY") {
        ctx.fillStyle = "#3ddc97";
        ctx.beginPath();
        ctx.moveTo(x, yPrice(row.low) + 12);
        ctx.lineTo(x - 5, yPrice(row.low) + 22);
        ctx.lineTo(x + 5, yPrice(row.low) + 22);
        ctx.closePath();
        ctx.fill();
      } else if (row.arrow === "SELL") {
        ctx.fillStyle = "#ff6b7a";
        ctx.beginPath();
        ctx.moveTo(x, yPrice(row.high) - 12);
        ctx.lineTo(x - 5, yPrice(row.high) - 22);
        ctx.lineTo(x + 5, yPrice(row.high) - 22);
        ctx.closePath();
        ctx.fill();
      } else if (row.liveAlert) {
        ctx.fillStyle = row.liveAlert === "BUY" ? "#3ddc97" : "#ff6b7a";
        ctx.beginPath();
        ctx.arc(x, row.liveAlert === "BUY" ? yPrice(row.low) + 10 : yPrice(row.high) - 10, 3.5, 0, Math.PI * 2);
        ctx.fill();
      }
      const band = bandPts[i];
      if (band && band.locked && band.state === "breach") {
        ctx.fillStyle = row.close >= band.upper ? "#f0c36a" : "#c9a0ff";
        ctx.beginPath();
        ctx.moveTo(x, yPrice(row.close) - 5);
        ctx.lineTo(x + 4, yPrice(row.close));
        ctx.lineTo(x, yPrice(row.close) + 5);
        ctx.lineTo(x - 4, yPrice(row.close));
        ctx.closePath();
        ctx.fill();
      }
    });
    const lastBand = range && range.last;
    if (lastBand) {
      ctx.fillStyle = "#f0c36a";
      ctx.font = "11px sans-serif";
      ctx.textAlign = "left";
      ctx.fillText(fmt(lastBand.upper, 2), width - padR + 6, yPrice(lastBand.upper) + 3);
      ctx.fillText(fmt(lastBand.lower, 2), width - padR + 6, yPrice(lastBand.lower) + 3);
      ctx.fillStyle = "#9fb0c0";
      ctx.fillText("range", width - padR + 6, 14);
    }
    ctx.fillStyle = "#9fb0c0";
    ctx.font = "11px sans-serif";
    ctx.textAlign = "left";
    ctx.fillText("Gold dashes: locked closed-bar range. Diamonds: closed outside that range.", padL, 12);

    let volMax = 1;
    let cvdMin = Infinity;
    let cvdMax = -Infinity;
    rows.forEach((row) => {
      volMax = Math.max(volMax, row.volume);
      cvdMin = Math.min(cvdMin, row.cvd);
      cvdMax = Math.max(cvdMax, row.cvd);
    });
    if (!(cvdMax > cvdMin)) {
      cvdMin -= 1;
      cvdMax += 1;
    }
    rows.forEach((row, i) => {
      const x = padL + i * slot;
      const h = (row.volume / volMax) * (flowH - 6);
      const z = row.z == null ? 0 : row.z;
      ctx.fillStyle = z >= 2 ? "#e2b15a" : z >= 1 ? "#6ea8ff" : "#3d4b5c";
      ctx.fillRect(x + 1, flowTop + flowH - h, Math.max(1, slot - 2), h);
    });
    ctx.strokeStyle = "#dce6ef";
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    rows.forEach((row, i) => {
      const x = padL + i * slot + slot / 2;
      const y = flowTop + ((cvdMax - row.cvd) / (cvdMax - cvdMin)) * (flowH - 4);
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.stroke();
  }

  function paintAudit(rows) {
    const body = $("qvs-audit-body");
    if (!body) return;
    body.replaceChildren();
    if (!rows.length) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = 8;
      td.textContent = "No confirmed arrows on these closed bars.";
      tr.appendChild(td);
      body.appendChild(tr);
      return;
    }
    rows.forEach((row) => {
      const tr = document.createElement("tr");
      [row.date, row.symbol || ui.symbol, row.side, fmt(row.rvol, 2), fmt(row.z, 2), fmt(row.price, 2), String(row.slipBps || 5) + " bps", row.pnl == null ? "—" : fmt(row.pnl, 2)].forEach((text) => {
        const td = document.createElement("td");
        td.textContent = text;
        tr.appendChild(td);
      });
      body.appendChild(tr);
    });
  }

  function paintScan() {
    const body = $("qvs-scan-body");
    if (!body) return;
    body.replaceChildren();
    if (!ui.scan.length) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = 6;
      td.textContent = ui.busy ? "Scanning watched markets…" : "Press Scan watched markets.";
      tr.appendChild(td);
      body.appendChild(tr);
      return;
    }
    ui.scan.forEach((row, index) => {
      const tr = document.createElement("tr");
      tr.tabIndex = 0;
      tr.className = "qvs-scan-row";
      [String(index + 1), row.symbol, String(row.score), row.regime, row.rvol == null ? "—" : fmt(row.rvol, 2), row.z == null ? "—" : fmt(row.z, 2)].forEach((text, cellIndex) => {
        const td = document.createElement("td");
        if (cellIndex === 0 && index < 3) {
          const badge = document.createElement("span");
          badge.className = "trade-rank r" + (index + 1);
          badge.textContent = String(index + 1);
          badge.title = "Rank " + (index + 1);
          td.appendChild(badge);
        } else {
          td.textContent = text;
        }
        tr.appendChild(td);
      });
      const open = () => {
        const bridge = desk();
        if (bridge && typeof bridge.choose === "function") bridge.choose(row.symbol);
        loadSymbol(row.symbol);
      };
      tr.addEventListener("click", open);
      tr.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") open();
      });
      body.appendChild(tr);
    });
  }

  function signalRows(analysis, symbol) {
    return (analysis.arrows || []).map((row) => ({
      date: row.date,
      symbol: symbol,
      side: row.arrow,
      rvol: row.rvol,
      z: row.z,
      price: row.close,
      slipBps: 5,
      pnl: null,
    }));
  }

  async function loadSymbol(symbol) {
    const bridge = desk();
    const note = $("qvs-note");
    if (!bridge || typeof bridge.loadBars !== "function") {
      if (note) note.textContent = "Desk bridge missing. Reload Paper Trader.";
      return;
    }
    const sym = String(symbol || bridge.symbol() || "").toUpperCase();
    if (!sym) {
      if (note) note.textContent = "Open a market first. The desk does not invent a quote.";
      return;
    }
    ui.symbol = sym;
    if (note) note.textContent = "Reading closed bars for " + sym + "…";
    try {
      const bars = await bridge.loadBars(sym);
      if (!bars || !bars.length) throw new Error("No bars returned for " + sym);
      ui.bars = bars;
      const analysis = root.VolumeSpikeEngine.analyze(bars, { forming: formingFlag(sym, bars) });
      ui.analysis = analysis;
      ui.audit = signalRows(analysis, sym);
      paintKpis(analysis);
      drawChart(analysis);
      paintAudit(ui.audit);
      const last = analysis.last;
      if (note) {
        note.textContent = analysis.ready
          ? sym + " · " + analysis.regime + " · " + (analysis.arrows.length || 0) + " confirmed arrows · CVD " + analysis.cvdSource + " · closed bars only · Live locked"
          : sym + " · need more closed bars before RVOL and VWAP can print. No quote invented.";
      }
      if (last && $("qvs-symbol")) $("qvs-symbol").textContent = sym;
    } catch (error) {
      ui.analysis = null;
      if (note) note.textContent = (error && error.message) || "Quote failed. No price invented.";
    }
  }

  async function scanWatched() {
    const bridge = desk();
    if (!bridge || ui.busy) return;
    ui.busy = true;
    paintScan();
    const symbols = [];
    const push = (sym) => {
      const next = String(sym || "").toUpperCase();
      if (next && symbols.indexOf(next) < 0) symbols.push(next);
    };
    push(bridge.symbol());
    (bridge.pins() || []).forEach(push);
    const picked = symbols.slice(0, 12);
    const rows = [];
    for (let i = 0; i < picked.length; i += 1) {
      const sym = picked[i];
      try {
        const bars = await bridge.loadBars(sym);
        const closed = closedBars(sym, bars);
        const read = root.VolumeSpikeEngine.readinessOf(closed, { forming: false });
        if (!read.ready) continue;
        rows.push({
          symbol: sym,
          score: read.score,
          regime: read.regime,
          rvol: read.rvol,
          z: read.z,
        });
      } catch (error) {
        /* Missing quote stays out. Never invent a row. */
      }
    }
    rows.sort((a, b) => b.score - a.score || a.symbol.localeCompare(b.symbol));
    ui.scan = rows;
    ui.busy = false;
    paintScan();
    setText("qvs-scan-note", rows.length ? "Pre-spike readiness · " + rows.length + " watched markets · closed bars only" : "No watched market returned enough closed bars.");
  }

  function runReplay() {
    readControls();
    const bridge = desk();
    if (!ui.bars.length || !root.VolumeSpikeEngine) {
      setText("qvs-replay-note", "Load a market first.");
      return;
    }
    const closed = closedBars(ui.symbol, ui.bars);
    const cash = bridge && typeof bridge.cash === "function" ? bridge.cash() : 10000;
    const result = root.VolumeSpikeEngine.replay(closed, {
      cash: cash > 0 ? cash : 10000,
      maxNotional: ui.maxNotional,
      lossPct: ui.lossPct,
    });
    ui.audit = result.fills.map((fill) => ({
      date: fill.date,
      symbol: ui.symbol,
      side: fill.side,
      rvol: fill.rvol,
      z: fill.z,
      price: fill.price,
      slipBps: fill.slipBps,
      pnl: fill.pnl,
    }));
    if (!ui.audit.length) ui.audit = signalRows(result.analysis, ui.symbol);
    paintAudit(ui.audit);
    setText(
      "qvs-replay-note",
      "Paper replay · " + result.fills.length + " fills · equity " + fmt(result.equity, 2) + " · PnL " + fmt(result.pnl, 2) + " · max " + fmt(ui.maxNotional, 0) + " · long only · Live locked"
    );
  }

  function onAutoChange() {
    const auto = $("qvs-auto");
    const bridge = desk();
    readControls();
    if (!auto || !auto.checked) {
      ui.autoTrade = false;
      setText("qvs-mode", "Paper Mode · Live locked · Auto-trade OFF");
      return;
    }
    // Startup and this tab never place an order by themselves. A buy still needs Trade · Yes.
    ui.autoTrade = true;
    const breaker = bridge && typeof bridge.breaker === "function" ? bridge.breaker() : null;
    if (breaker && breaker.tripped) {
      auto.checked = false;
      ui.autoTrade = false;
      setText("qvs-mode", "Paper Mode · Auto-trade stayed OFF · daily breaker tripped");
      return;
    }
    setText("qvs-mode", "Paper auto-trade armed · still needs Trade · Yes · max " + fmt(ui.maxNotional, 0) + " · loss stop " + fmt(ui.lossPct, 1) + "% · Live locked");
  }

  function bind() {
    if (ui.bound) return;
    ui.bound = true;
    paintSafety();
    const load = $("qvs-load");
    const scan = $("qvs-scan");
    const replayBtn = $("qvs-replay");
    const auto = $("qvs-auto");
    const live = $("qvs-live");
    if (load) load.addEventListener("click", () => loadSymbol(desk() && desk().symbol()));
    if (scan) scan.addEventListener("click", () => scanWatched());
    if (replayBtn) replayBtn.addEventListener("click", () => runReplay());
    if ($("qvs-zoom-in")) $("qvs-zoom-in").addEventListener("click", () => stepQvsZoom(-1));
    if ($("qvs-zoom-out")) $("qvs-zoom-out").addEventListener("click", () => stepQvsZoom(1));
    const chart = $("qvs-chart");
    if (chart) {
      chart.addEventListener("wheel", (event) => {
        event.preventDefault();
        stepQvsZoom(event.deltaY > 0 ? 1 : -1);
      }, { passive: false });
    }
    if (auto) auto.addEventListener("change", onAutoChange);
    const paper = $("qvs-paper");
    if (paper) {
      paper.addEventListener("click", () => {
        paper.setAttribute("aria-pressed", "true");
        setText("qvs-mode", "Paper Mode is already on · Live locked · Auto-trade " + (ui.autoTrade ? "armed" : "OFF"));
      });
    }
    if (live) {
      live.addEventListener("click", () => {
        setText("qvs-mode", "Live locked until you turn Live Trading on. Orders stay paper.");
      });
    }
    if ($("qvs-loss")) $("qvs-loss").addEventListener("change", () => readControls());
  }

  function open() {
    bind();
    paintSafety();
    readControls();
    const bridge = desk();
    loadSymbol(bridge && bridge.symbol());
  }

  root.VolumeSpikeUI = { bind: bind, open: open, state: ui };
})(typeof globalThis !== "undefined" ? globalThis : this);
