/* Range Print tab. Closed bars only. Paper only. Live locked. */
(function (root) {
  "use strict";

  const ui = { bound: false, busy: false, symbol: "", analysis: null, scan: [] };

  function $(id) {
    return document.getElementById(id);
  }

  function desk() {
    return root.PaperDeskQuants || null;
  }

  function engine() {
    return root.RangePrintEngine || null;
  }

  function fmt(value, digits) {
    if (value == null || !Number.isFinite(Number(value))) return "—";
    return Number(value).toFixed(digits == null ? 2 : digits);
  }

  function setText(id, text) {
    const node = $(id);
    if (node) node.textContent = text;
  }

  function formingFlag(symbol, bars) {
    const bridge = desk();
    if (bridge && typeof bridge.forming === "function") return !!bridge.forming(symbol, bars);
    return false;
  }

  function paint(analysis) {
    const last = analysis && analysis.last;
    setText("rp-symbol", ui.symbol || "—");
    setText("rp-state", analysis && analysis.ready ? analysis.state : "Waiting");
    setText("rp-regime", analysis && analysis.ready ? analysis.regime : "Waiting");
    setText("rp-range", last ? fmt(last.range, 2) : "—");
    setText("rp-used", last ? fmt(last.utilization * 100, 0) + "%" : "—");
    setText("rp-score", analysis && analysis.ready ? String(analysis.score) : "—");
    setText("rp-implied", analysis && analysis.implied ? analysis.implied.detail : "No implied feed");
    setText(
      "rp-note",
      analysis && analysis.ready
        ? (analysis.forming && analysis.forming.detail) || analysis.detail
        : (analysis && analysis.detail) || "Open this tab to read the active ticker."
    );
    root.RangePrintLast = analysis && analysis.ready
      ? {
          symbol: ui.symbol,
          state: analysis.state,
          regime: analysis.regime,
          score: analysis.score,
          range: last.range,
          utilization: last.utilization,
        }
      : null;
    draw(analysis);
  }

  function draw(analysis) {
    const canvas = $("rp-chart");
    if (!canvas || !canvas.getContext || !analysis || !analysis.rows || !analysis.rows.length) return;
    const ctx = canvas.getContext("2d");
    const stop = root.deskGraphZoom && typeof root.deskGraphZoom.get === "function" ? root.deskGraphZoom.get() : 2;
    const rows = root.PaperFrames && typeof root.PaperFrames.zoomBars === "function"
      ? root.PaperFrames.zoomBars(analysis.rows, stop).bars
      : analysis.rows.slice(-80);
    const width = canvas.width;
    const height = canvas.height;
    ctx.clearRect(0, 0, width, height);
    ctx.fillStyle = "#070b10";
    ctx.fillRect(0, 0, width, height);
    let hi = -Infinity;
    let lo = Infinity;
    rows.forEach(function (row) {
      hi = Math.max(hi, row.close, row.upper);
      lo = Math.min(lo, row.close, row.lower);
    });
    if (!(hi > lo)) return;
    const pad = 12;
    const slot = (width - pad * 2) / rows.length;
    const y = function (price) {
      return pad + ((hi - price) / (hi - lo)) * (height - pad * 2);
    };
    ctx.fillStyle = "rgba(110, 168, 255, 0.12)";
    ctx.beginPath();
    rows.forEach(function (row, i) {
      const x = pad + i * slot + slot / 2;
      if (i === 0) ctx.moveTo(x, y(row.upper));
      else ctx.lineTo(x, y(row.upper));
    });
    for (let i = rows.length - 1; i >= 0; i -= 1) {
      const x = pad + i * slot + slot / 2;
      ctx.lineTo(x, y(rows[i].lower));
    }
    ctx.closePath();
    ctx.fill();
    ctx.strokeStyle = "#d7e2ee";
    ctx.lineWidth = 1.4;
    ctx.beginPath();
    rows.forEach(function (row, i) {
      const x = pad + i * slot + slot / 2;
      if (i === 0) ctx.moveTo(x, y(row.close));
      else ctx.lineTo(x, y(row.close));
    });
    ctx.stroke();
    rows.forEach(function (row, i) {
      if (row.state !== "breach") return;
      const x = pad + i * slot + slot / 2;
      ctx.fillStyle = row.close >= row.upper ? "#3dcc8a" : "#e06b6b";
      ctx.beginPath();
      ctx.arc(x, y(row.close), 3, 0, Math.PI * 2);
      ctx.fill();
    });
  }

  function paintScan() {
    const body = $("rp-scan-body");
    if (!body) return;
    body.innerHTML = "";
    ui.scan.forEach(function (row, index) {
      const tr = document.createElement("tr");
      tr.innerHTML =
        "<td>" + (index < 3 ? '<span class="trade-rank r' + (index + 1) + '" title="Rank ' + (index + 1) + '">' + (index + 1) + "</span>" : index + 1) + "</td><td>" + row.symbol + "</td><td>" + row.score +
        "</td><td>" + row.state + "</td><td>" + row.regime + "</td><td>" +
        (row.utilization == null ? "—" : fmt(row.utilization * 100, 0) + "%") + "</td>";
      tr.addEventListener("click", function () {
        const bridge = desk();
        if (bridge && typeof bridge.choose === "function") bridge.choose(row.symbol);
        load(row.symbol);
      });
      body.appendChild(tr);
    });
  }

  async function load(symbol) {
    const bridge = desk();
    const math = engine();
    if (!bridge || !math || ui.busy) return;
    const sym = String(symbol || bridge.symbol() || "").trim();
    if (!sym) {
      setText("rp-note", "No ticker is open.");
      return;
    }
    ui.busy = true;
    ui.symbol = sym;
    setText("rp-symbol", sym);
    setText("rp-note", "Reading closed bars for " + sym + ".");
    try {
      const bars = await bridge.loadBars(sym);
      ui.analysis = math.analyze(bars || [], { forming: formingFlag(sym, bars || []) });
      paint(ui.analysis);
    } catch (error) {
      ui.analysis = null;
      paint(null);
      setText("rp-note", String((error && error.message) || "Quote did not answer. No price was invented."));
    }
    ui.busy = false;
  }

  async function scan() {
    const bridge = desk();
    const math = engine();
    if (!bridge || !math) return;
    const pins = (bridge.pins && bridge.pins()) || [];
    const symbols = [];
    pins.forEach(function (pin) {
      const sym = String((pin && (pin.symbol || pin)) || "").trim();
      if (sym && symbols.indexOf(sym) < 0) symbols.push(sym);
    });
    if (ui.symbol && symbols.indexOf(ui.symbol) < 0) symbols.unshift(ui.symbol);
    setText("rp-scan-note", "Scanning " + symbols.length + " watched markets on closed bars.");
    const rows = [];
    for (let i = 0; i < symbols.length; i += 1) {
      const sym = symbols[i];
      try {
        const bars = await bridge.loadBars(sym);
        const read = math.readinessOf(bars || [], { forming: formingFlag(sym, bars || []) });
        rows.push({
          symbol: sym,
          score: read.ready ? read.score : 0,
          state: read.ready ? read.state : "unread",
          regime: read.ready ? read.regime : "unread",
          utilization: read.utilization,
        });
      } catch (error) {
        rows.push({ symbol: sym, score: 0, state: "unread", regime: "unread", utilization: null });
      }
    }
    rows.sort(function (a, b) { return b.score - a.score; });
    ui.scan = rows;
    paintScan();
    setText("rp-scan-note", rows.length ? "Sorted by Range Print score. Click a row to open that ticker." : "No watched markets.");
  }

  function open() {
    const bridge = desk();
    load(bridge && bridge.symbol ? bridge.symbol() : "");
  }

  function bind() {
    if (ui.bound) return;
    ui.bound = true;
    const loadBtn = $("rp-load");
    const scanBtn = $("rp-scan");
    if (loadBtn) loadBtn.addEventListener("click", function () { open(); });
    if (scanBtn) scanBtn.addEventListener("click", function () { scan(); });
  }

  root.RangePrintUI = { bind: bind, open: open, load: load, scan: scan };
})(typeof globalThis !== "undefined" ? globalThis : this);
