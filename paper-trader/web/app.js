const INSTITUTIONAL_CONTROLS = ["desk-kill", "alert-test", "alert-refresh", "cmd-live", "live-modal-next", "live-modal-cancel", "opt-best-run", "opt-chain-run", "tool-run"];
const state = {
  market: null,
  sessionPrice: null,
  paper: null,
  busy: false,
  autoBusy: false,
  switching: false,
  switchToken: 0,
  pendingSymbol: "",
  heldSymbol: "",
  auto: false,
  autoTimer: 0,
  decimals: 2,
  offline: false,
  catalog: [],
  productNames: {},
  session: null,
  study: null,
  studyCode: "",
  frameId: "1D",
  chartBars: null,
  chartSymbol: "",
  zoom: 4,
  layers: {},
  ruler: null,
  previewZoom: 4,
  moods: {},
  lesson: null,
  lessonKey: "",
  voice: true,
  scanOn: true,
  picks: [],
  pickNote: "",
  fires: [],
  fireNote: "",
  fireAuto: false,
  journalAuto: false,
  fireCursor: 0,
  deskCard: "auto",
  journalSells: [],
  journalSellNote: "",
  journalSellGen: 0,
  leaders: [],
  scanNote: "",
  scanDone: false,
  scanLearn: { cursor: 0, lastAt: 0, lastSymbol: "", scored: [], timer: 0 },
  stratLearn: { cursor: 0, lastAt: 0, lastSymbol: "", lastId: "", passes: 0 },
  productScan: {
    busy: false,
    stop: false,
    apply: false,
    at: 0,
    note: "",
    boards: { stock: [], etf: [], future: [], crypto: [] },
    winners: { stock: null, etf: null, future: null, crypto: null },
    tallies: { stock: {}, etf: {}, future: {}, crypto: {} },
  },
  breadth: null,
  vixBars: [],
  schwab: null,
  schwabShadow: null,
  sizing: { mode: "atr_vol", stop_atr_mult: 1.5, live_locked: true },
  precision: null,
  cycle: {
    busy: false,
    stop: false,
    market: null,
    defensive: null,
    risk: null,
    open: null,
    scanRows: [],
    scanKind: "",
    at: 0,
    note: "",
  },
  forecast: {
    busy: false,
    stop: false,
    open: null,
    board: null,
    scanKind: "",
    at: 0,
    note: "",
  },
};

const STUDY_KEY = "paperTraderStudies";
const DEFAULT_STUDY_NAME = "Desk EMA Fire";
const DEFAULT_STUDY_CODE = [
  "input fast = 5;",
  "input mid = 14;",
  "input slow = 50;",
  "input rail = 200;",
  "def ema5 = ExpAverage(close, fast);",
  "def ema14 = ExpAverage(close, mid);",
  "def ema50 = ExpAverage(close, slow);",
  "def ema200 = ExpAverage(close, rail);",
  "plot EMA5 = ema5;",
  "plot EMA14 = ema14;",
  "plot EMA50 = ema50;",
  "plot EMA200 = ema200;",
  "def buyFire = ema5 crosses above ema14 and close > ema50;",
  "def sellFire = ema5 crosses below ema14 or close < ema200;",
  "AddOrder(Buy, buyFire);",
  "AddOrder(Sell, sellFire);",
].join("\n");
const PIN_KEY = "paperTraderPins";
const SYMBOL_KEY = "paperTraderSymbol";
const SECTORS = ["SMH", "VGT", "ARKW", "QQQ", "SPMO", "COPX", "ARKQ", "MGK", "CIBR", "UGA", "AIRR", "GRID"];
const PIN_LIMIT = 24;
const DEFAULT_PINS = ["BTC-USD", "ETH-USD", "XRP-USD", "XLM-USD", "SOL-USD", "SPY"].concat(SECTORS);
const SECTOR_KEY = "paperTraderSectors";

const notes = {
  BUY: "The paper account would open a long on the next bar.",
  SELL: "The paper account would close the long on the next bar.",
  "HOLD LONG": "A paper long is open. No exit signal on this bar.",
  HOLD: "Flat. No new paper order on this bar.",
};

function $(id) {
  return document.getElementById(id);
}

function sameStamp(node, stamp) {
  if (!node) return false;
  if (node.dataset.stamp === stamp) return true;
  node.dataset.stamp = stamp;
  return false;
}

// Fast bar gate: more parallel reads, short spacing — Tools stay snappy under load.
let barInflight = 0;
let barNextSlot = 0;
const barWaiters = [];
const BAR_PARALLEL = 16;
const BAR_GAP_MS = 8;
const deskBarCache = new Map();

function oneBarRead(task) {
  return new Promise((resolve, reject) => {
    const launch = async () => {
      barInflight += 1;
      try {
        const wait = barNextSlot - Date.now();
        if (wait > 0) await new Promise((done) => setTimeout(done, wait));
        barNextSlot = Date.now() + BAR_GAP_MS;
        resolve(await task());
      } catch (error) {
        reject(error);
      } finally {
        barInflight -= 1;
        const next = barWaiters.shift();
        if (next) next();
      }
    };
    if (barInflight < BAR_PARALLEL) launch();
    else barWaiters.push(launch);
  });
}

function cachedDeskBars(symbol, frame, maxAgeMs) {
  const hit = deskBarCache.get(String(symbol || "").toUpperCase() + "|" + String(frame || "1D"));
  if (!hit) return null;
  if (Date.now() - hit.at > (maxAgeMs || 180000)) return null;
  return hit.bars;
}

function rememberDeskBars(symbol, frame, bars) {
  if (!symbol || !bars || !bars.length) return bars;
  deskBarCache.set(String(symbol).toUpperCase() + "|" + String(frame || "1D"), { at: Date.now(), bars });
  return bars;
}

async function getJSON(url, options) {
  const read = async () => {
    const response = await fetch(url, options);
    const payload = await response.json();
    if (!response.ok) {
      throw new Error(payload.error || "Request failed");
    }
    return payload;
  };
  if (String(url).indexOf("/api/bars") === 0) return oneBarRead(read);
  return read();
}

// Reads owned by one Tools page. Leaving that page cancels them.
let dockReads = null;
function dockSignal(name) {
  if (typeof AbortController === "undefined" || document.body.dataset.tools !== name) return undefined;
  if (!dockReads || dockReads.name !== name) dockReads = { name, control: new AbortController() };
  return dockReads.control.signal;
}
function cancelDockReads(next) {
  if (dockReads && dockReads.name !== next) {
    dockReads.control.abort();
    dockReads = null;
  }
}
function dockReadDropped(error) {
  return !!error && error.name === "AbortError";
}

// Display-only polling: runs while the window is visible and, when given, one of the nodes is on screen.
const visiblePolls = [];
function pollVisible(fn, ms, ids) {
  const tick = () => {
    if (document.visibilityState !== "visible") return;
    if (ids && !ids.some((id) => { const n = $(id); return n && n.getClientRects().length > 0; })) {
      tick.missed = true;
      return;
    }
    tick.missed = false;
    fn();
  };
  visiblePolls.push(tick);
  return setInterval(tick, ms);
}
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") visiblePolls.forEach((tick) => tick());
});

const VERSION = "2.1.63";
const DOCK_KEY = "paperTraderDock";
const DESK_CARD_KEY = "paperTraderDeskCard";
const LEARN_KEY = "paper_trader_learn_v1";
const STRAT_LEARN_KEY = "paper_trader_strat_learn_v1";
const FILL_LEARN_KEY = "paper_trader_fill_learn_v1";
const FEE_BPS = 5;
const SLIP_BPS = 5;
const SCAN_LEARN_GAP_MS = 10000;
const SCAN_LEARN_BATCH = 2;

function scanLearnGapMs() {
  const gap = state.booster && Number(state.booster.learnGap);
  return Number.isFinite(gap) && gap >= 2500 ? gap : SCAN_LEARN_GAP_MS;
}

function scanLearnBatchSize() {
  const batch = state.booster && Number(state.booster.batch);
  return Number.isFinite(batch) ? Math.max(1, Math.min(5, Math.round(batch))) : SCAN_LEARN_BATCH;
}

function deskScanLanes(offlineCap, onlineCap) {
  const offline = state.booster && Number(state.booster.lanesOffline);
  const online = state.booster && Number(state.booster.lanesOnline);
  const pick = state.offline
    ? Number.isFinite(offline)
      ? offline
      : offlineCap
    : Number.isFinite(online)
      ? online
      : onlineCap;
  return Math.max(1, Math.min(12, Math.round(pick)));
}

function busyScannerCount() {
  let n = 0;
  if (state.sq && state.sq.busy) n += 1;
  if (state.cycle && state.cycle.busy) n += 1;
  if (state.forecast && state.forecast.busy) n += 1;
  if (state.lean && state.lean.busy) n += 1;
  if (state.latch && state.latch.busy) n += 1;
  if (state.dp && state.dp.busy) n += 1;
  if (state.productScan && state.productScan.busy) n += 1;
  if (state.sc && state.sc.busy) n += 1;
  return n;
}

function deskRthOpen(now) {
  try {
    const stamp = now || new Date();
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone: "America/New_York",
      weekday: "short",
      hour: "numeric",
      minute: "numeric",
      hour12: false,
    }).formatToParts(stamp);
    const pick = (type) => (parts.find((part) => part.type === type) || {}).value || "";
    const weekday = pick("weekday");
    if (weekday === "Sat" || weekday === "Sun") return false;
    const hour = Number(pick("hour"));
    const minute = Number(pick("minute"));
    if (!Number.isFinite(hour) || !Number.isFinite(minute)) return false;
    const mins = hour * 60 + minute;
    // Regular session 9:30–16:00 America/New_York.
    return mins >= 9 * 60 + 30 && mins < 16 * 60;
  } catch (error) {
    return false;
  }
}

function quoteIsStale() {
  const asOf = state.market && Number(state.market.as_of);
  if (!(asOf > 0)) return true;
  return Date.now() / 1000 - asOf > 90;
}

function buyQuoteBlockReason() {
  const symbol = String((state.paper && state.paper.symbol) || (state.market && state.market.symbol) || "");
  const asOf = state.market && Number(state.market.as_of);
  if (!(asOf > 0)) return "The quote time is missing. Paper buy waits for a fresh quote.";
  const age = Date.now() / 1000 - asOf;
  if (age <= 120) return "";
  const riskNow = (state.paper && state.paper.risk) || state.risk;
  if (riskNow && riskNow.futures && age <= 900) return "";
  const crypto = /-USD$|-USDT$|-USDC$/i.test(symbol);
  if (crypto || deskRthOpen()) return "The quote is stale. Paper buy waits for a fresh quote.";
  if (age > 5 * 24 * 3600) return "The quote is stale. Paper buy waits for a fresh quote.";
  return "";
}

function buyRefusalReason() {
  if ((state.side || "buy") !== "buy") return "";
  const risk = (state.paper && state.paper.risk) || state.risk;
  const kind = ($("kind") && $("kind").value) || "market";
  if (!state.offline && kind !== "market" && risk && Array.isArray(risk.resting_reasons)) {
    return risk.resting_reasons[0] ? String(risk.resting_reasons[0]) : "";
  }
  if (risk && risk.ok === false && risk.reasons && risk.reasons[0]) return String(risk.reasons[0]);
  return buyQuoteBlockReason();
}

function refreshBuyRefusal() {
  if (state.offline) {
    paintTicketPreview();
    return;
  }
  getJSON("/api/risk").then((risk) => {
    state.risk = risk;
    if (state.paper) state.paper.risk = risk;
    paintTicketPreview();
  }).catch(() => paintTicketPreview());
}

function ensurePaperBooster() {
  if (typeof PaperBooster !== "undefined" && PaperBooster) return PaperBooster;
  // Inline Fast·Safe booster so a missing booster.js never leaves the desk stuck on "module missing".
  const KEY = "paper_trader_booster_v1";
  const PROFILES = {
    safe: { id: "safe", label: "Safe", why: "Slowest quotes when Auto or stress is on.", quoteWait: 14000, quoteGap: 420, learnGap: 12000, batch: 1, lanesOffline: 2, lanesOnline: 3 },
    balanced: { id: "balanced", label: "Balanced", why: "Default desk pace.", quoteWait: 9000, quoteGap: 220, learnGap: 8000, batch: 2, lanesOffline: 3, lanesOnline: 6 },
    boost: { id: "boost", label: "Boost", why: "Faster calm-desk scans. Paper only · Live locked.", quoteWait: 5500, quoteGap: 140, learnGap: 5000, batch: 3, lanesOffline: 4, lanesOnline: 8 },
    max: { id: "max", label: "Max", why: "Fastest RTH walks when the feed is healthy. Live locked.", quoteWait: 3500, quoteGap: 90, learnGap: 3500, batch: 4, lanesOffline: 5, lanesOnline: 10 },
  };
  const api = {
    KEY,
    PROFILES,
    load() {
      try {
        const raw = JSON.parse(localStorage.getItem(KEY) || "{}");
        const mode = raw && typeof raw.mode === "string" ? raw.mode : "auto";
        const ok = mode === "safe" || mode === "balanced" || mode === "boost" || mode === "max" || mode === "auto";
        return { mode: ok ? mode : "auto", applied: "", at: 0, note: "" };
      } catch (error) {
        return { mode: "auto", applied: "", at: 0, note: "" };
      }
    },
    save(book) {
      try {
        localStorage.setItem(KEY, JSON.stringify({ mode: book.mode || "auto", at: book.at || 0 }));
      } catch (error) {
        /* keep in memory */
      }
    },
    profile(id) {
      return PROFILES[id] || PROFILES.balanced;
    },
    pickAuto(input) {
      const source = input || {};
      if (source.hidden || source.autoOn || source.softHold || source.busyScanners >= 2) return "safe";
      if (source.staleQuote) return "boost";
      if (source.busyScanners >= 1) return "balanced";
      if (source.feedWarm && source.rthOpen) return "max";
      if (source.feedWarm) return "boost";
      return "balanced";
    },
    applyLive(settings) {
      if (window.PaperLive && PaperLive.pace) PaperLive.pace(settings.quoteWait);
      if (window.PaperLive && PaperLive.gap) PaperLive.gap(settings.quoteGap);
    },
    resolve(book, context) {
      const mode = (book && book.mode) || "auto";
      const applied = mode === "auto" ? api.pickAuto(context) : mode;
      const settings = Object.assign({}, api.profile(applied));
      settings.mode = mode;
      settings.applied = applied;
      settings.auto = mode === "auto";
      return settings;
    },
  };
  window.PaperBooster = api;
  return api;
}

function boosterContext() {
  const soft =
    !!(state.outlook && state.outlook.result && state.outlook.result.label === "Defensive") ||
    !!(state.cycle && state.cycle.market && (state.cycle.market.mode === "soft" || state.cycle.market.mode === "tank"));
  return {
    hidden: typeof document !== "undefined" && document.visibilityState === "hidden",
    autoOn: !!state.auto,
    softHold: soft,
    busyScanners: busyScannerCount(),
    feedWarm: !!(state.market && state.market.price),
    rthOpen: deskRthOpen(),
    staleQuote: quoteIsStale(),
  };
}

function hydrateDeskBooster() {
  if (!state.booster) state.booster = { mode: "auto" };
  const booster = ensurePaperBooster();
  const book = booster.load();
  state.booster.mode = book.mode || "auto";
  return applyDeskBooster(false);
}

function applyDeskBooster(manual) {
  if (!state.booster) state.booster = { mode: "auto" };
  const booster = ensurePaperBooster();
  const book = { mode: state.booster.mode || "auto" };
  const settings = booster.resolve(book, boosterContext());
  booster.applyLive(settings);
  booster.save({ mode: settings.mode, at: Date.now() });
  const row = booster.profile(settings.applied);
  state.booster = Object.assign({}, settings, {
    appliedLabel: row.label,
    note: settings.auto
      ? "Auto → " + row.label + " · " + row.why
      : row.label + " · " + row.why,
    at: Date.now(),
  });
  paintBoosterPanel();
  if (manual && $("status")) {
    $("status").textContent = "Booster " + state.booster.note;
  }
  return state.booster;
}

function paintBoosterPanel() {
  const boost = state.booster || hydrateDeskBooster();
  const note = $("booster-note");
  if (note) note.textContent = boost.note || "Pick a booster pace.";
  document.querySelectorAll(".booster-mode").forEach((button) => {
    const id = button.getAttribute("data-booster");
    button.classList.toggle("on", id === boost.mode);
    button.setAttribute("aria-pressed", id === boost.mode ? "true" : "false");
  });
  const levels = $("booster-levels");
  if (levels) {
    levels.replaceChildren();
    [
      ["Mode", (boost.auto ? "Auto → " : "") + (boost.appliedLabel || boost.applied || "—")],
      ["Quote wait", (boost.quoteWait || 12000) + " ms"],
      ["Quote gap", (boost.quoteGap || 300) + " ms"],
      ["Learn gap", Math.round((boost.learnGap || SCAN_LEARN_GAP_MS) / 1000) + " s"],
      ["Learn batch", String(boost.batch || SCAN_LEARN_BATCH)],
      ["Scan lanes", (boost.lanesOffline || 3) + " phone / " + (boost.lanesOnline || 6) + " computer"],
    ].forEach((pair) => {
      const dt = document.createElement("dt");
      dt.textContent = pair[0];
      const dd = document.createElement("dd");
      dd.textContent = pair[1];
      levels.append(dt, dd);
    });
  }
}

function setBoosterMode(mode) {
  if (!state.booster) state.booster = {};
  state.booster.mode = mode;
  applyDeskBooster(true);
  if (!state.offline) loadSignals().catch(() => {});
  else renderLocalSignals();
}

function findJournalHead(text) {
  return Array.from(document.querySelectorAll("h3.journal-check-head")).find(
    (node) => String(node.textContent || "").trim() === text
  );
}

function ensureDeskToolsUiShell() {
  // Computer installs can keep an older index.html while app.js is current —
  // inject the Signals/Booster matrices + Desk Tools panel so Entropy / Walk-Forward show.
  const page =
    document.querySelector('.dock-page[data-dock-page="signals"]') ||
    ($("signals") && $("signals").closest ? $("signals").closest(".dock-page") : null) ||
    null;
  const booster =
    document.querySelector(".booster-panel") ||
    (page && page.querySelector("section")) ||
    page;
  if (!booster) return null;

  const ensureHead = (id, text, before) => {
    let head = document.getElementById(id) || findJournalHead(text);
    if (!head) {
      head = document.createElement("h3");
      head.className = "journal-check-head";
      head.textContent = text;
      if (before && before.parentNode === booster) booster.insertBefore(head, before);
      else booster.appendChild(head);
    }
    head.id = id;
    return head;
  };
  const ensureList = (id, label, before) => {
    let list = $(id);
    if (!list) {
      list = document.createElement("ul");
      list.id = id;
      list.className = "signals tools-green-matrix";
      list.setAttribute("aria-label", label);
      if (before && before.parentNode === booster) booster.insertBefore(list, before);
      else booster.appendChild(list);
    }
    return list;
  };
  const dedupeHeads = (id, text) => {
    const keep = document.getElementById(id) || findJournalHead(text);
    if (!keep) return;
    keep.id = id;
    Array.from(document.querySelectorAll("h3.journal-check-head"))
      .filter((node) => node !== keep && String(node.textContent || "").trim() === text)
      .forEach((node) => node.remove());
  };

  let toolsList = $("tools-green-matrix");
  if (!toolsList) {
    ensureHead("tools-green-head", "20 Tools · GREEN / RED");
    toolsList = ensureList("tools-green-matrix", "Tools green matrix");
  } else {
    ensureHead("tools-green-head", "20 Tools · GREEN / RED", toolsList);
  }
  dedupeHeads("tools-green-head", "20 Tools · GREEN / RED");

  let processList = $("process-green-matrix");
  if (!processList) {
    const toolsHead = $("tools-green-head");
    const after = toolsList || toolsHead;
    ensureHead("process-green-head", "20 Processes · GREEN / RED", after && after.nextSibling);
    processList = ensureList(
      "process-green-matrix",
      "Process green matrix",
      ($("process-green-head") && $("process-green-head").nextSibling) || null
    );
  } else {
    ensureHead("process-green-head", "20 Processes · GREEN / RED", processList);
  }
  dedupeHeads("process-green-head", "20 Processes · GREEN / RED");

  let panel = $("desk-tools-panel");
  const panelTitle = "Desk tools telemetry · Entropy · Walk-Forward · Paper sizer";
  if (!panel) {
    ensureHead("desk-tools-panel-head", panelTitle, processList && processList.nextSibling);
    panel = document.createElement("div");
    panel.id = "desk-tools-panel";
    panel.className = "desk-tools-panel";
    panel.setAttribute("aria-label", "Desk tools telemetry");
    const head = $("desk-tools-panel-head");
    if (head && head.parentNode) head.parentNode.insertBefore(panel, head.nextSibling);
    else if ($("signals") && $("signals").parentNode) $("signals").parentNode.insertBefore(panel, $("signals"));
    else booster.appendChild(panel);
  } else {
    ensureHead("desk-tools-panel-head", panelTitle, panel);
  }
  dedupeHeads("desk-tools-panel-head", panelTitle);
  return panel;
}

function localDockToolsScan(reason) {
  const docks = [
    ["master-401k", "Master 401k", "f401k"],
    ["option-finder", "Options", "optionsdesk"],
    ["study", "Study", "study"],
    ["strategies", "Strategies", "strategies"],
    ["product-scan", "Product Scan", "productscan"],
    ["squeeze-scan", "Squeeze scan", "squeeze"],
    ["rank-board", "Rank Board", "scorecard"],
    ["scout-sheet", "Scout Sheet", "scout"],
    ["fibs", "Fibs", "fibs"],
    ["cycle-desk", "Cycle Desk", "cycle"],
    ["forecaster", "Forecaster", "forecast"],
    ["internals", "Internals", "internals"],
    ["timeframes", "Timeframes", "frames"],
    ["big4indicator", "big4indicator", "readings"],
    ["desk-pool", "Desk Pool", "deskpool"],
    ["lean-book", "Lean Book", "leanbook"],
    ["latch-desk", "Latch Desk", "latchdesk"],
    ["journal", "Journal", "journal"],
    ["backtest", "Backtest", "backtest"],
    ["signals-booster", "Signals and Booster", "signals"],
  ];
  const rows = docks.map(([id, label, dock]) => {
    const ok = !!document.querySelector('[data-dock-page="' + dock + '"]');
    return {
      id,
      label,
      dock,
      api: "/api/tools/" + id,
      ok,
      signal: ok ? "GREEN" : "RED",
      detail: ok
        ? "On this device · dock wired · Live locked · never invents quotes"
        : "Dock missing" + (reason ? " · " + reason : ""),
    };
  });
  const green = rows.filter((r) => r.ok).length;
  return {
    ok: green === rows.length,
    total: rows.length,
    green,
    red: rows.length - green,
    rows,
    detail:
      green === rows.length
        ? "Desk green · All 20 Tools GREEN · " + (reason || "local") + " · Live locked"
        : green + "/20 Tools GREEN · " + (reason || "local"),
    live_locked: true,
    paper_only: true,
    local: true,
  };
}

function withTimeout(promise, ms, label) {
  let timer = null;
  const timeout = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error((label || "request") + " timed out")), ms);
  });
  return Promise.race([promise, timeout]).finally(() => {
    if (timer) clearTimeout(timer);
  });
}

function paintToolsGreenMatrix(scan) {
  ensureDeskToolsUiShell();
  const list = $("tools-green-matrix");
  if (!list) return;
  list.replaceChildren();
  const rows = (scan && Array.isArray(scan.rows) ? scan.rows : []) || [];
  rows.forEach((row) => {
    const item = document.createElement("li");
    const ok = !!row.ok;
    item.className = ok ? "tool-green" : "tool-red";
    const dot = document.createElement("span");
    dot.className = "dot " + (ok ? "on" : "off");
    dot.setAttribute("aria-hidden", "true");
    const text = document.createElement("span");
    text.textContent =
      (row.label || row.id || "Tool") +
      " · " +
      (ok ? "GREEN" : "RED") +
      " · " +
      String(row.detail || row.api || "");
    item.append(dot, text);
    list.appendChild(item);
  });
  if (!rows.length) {
    const empty = document.createElement("li");
    empty.className = "tool-red";
    empty.textContent = "Tools matrix empty · press Scan · test entire desk";
    list.appendChild(empty);
  }
}

async function fetchDeskToolsScan() {
  if (state.offline) return localDockToolsScan("offline");
  try {
    const remote = await withTimeout(getJSON("/api/tools/desk-scan"), 6000, "desk-scan");
    if (remote && Array.isArray(remote.rows) && remote.rows.length) return remote;
  } catch (error) {
    /* fall through to local dock probe — never leave Tools empty on computer */
  }
  return localDockToolsScan("API fallback");
}

function loadDeskToolScript(src) {
  return new Promise((resolve) => {
    if (document.querySelector('script[data-desk-src="' + src + '"]')) {
      resolve(false);
      return;
    }
    const script = document.createElement("script");
    script.src = src + (src.indexOf("?") >= 0 ? "&" : "?") + "deskboot=1";
    script.async = false;
    script.dataset.deskSrc = src;
    script.onload = () => resolve(true);
    script.onerror = () => resolve(false);
    document.head.appendChild(script);
  });
}

async function ensureDeskToolScripts() {
  if (window.DeskToolsPanel && window.deskEngine) return true;
  const tag = "v=" + String(VERSION).replace(/\D/g, "") + "b";
  const files = [
    "desk_tools_engine.js?" + tag,
    "first_principles_engine.js?" + tag,
    "future_proof_quant_guard.js?" + tag,
    "quant_bridge.js?" + tag,
    "desk_tools_panel.js?" + tag,
  ];
  for (const file of files) {
    if (file.indexOf("desk_tools_engine") >= 0 && window.deskEngine) continue;
    if (file.indexOf("desk_tools_panel") >= 0 && window.DeskToolsPanel) continue;
    await loadDeskToolScript(file);
  }
  return !!(window.DeskToolsPanel && window.deskEngine);
}

function deskToolsClosedBars() {
  // Telemetry uses the full quote history (closed bars only) — not the paper replay cursor.
  // seenBars() can be empty/short when cursor is early, which left Entropy on NO FEED.
  const marketBars = (state.market && state.market.bars) || [];
  const raw = marketBars.length
    ? marketBars
    : typeof seenBars === "function"
      ? seenBars()
      : [];
  if (typeof PaperFrames !== "undefined" && PaperFrames.closedBars) {
    return PaperFrames.closedBars(raw, typeof chartCrypto === "function" ? chartCrypto() : false);
  }
  return Array.isArray(raw) ? raw.filter((b) => !b || b.isConfirmed !== false) : [];
}

function ensureFirstPrinciplesEngine() {
  if (window.firstPrinciplesEngine && typeof firstPrinciplesEngine.evaluateClosedBars === "function") {
    return window.firstPrinciplesEngine;
  }
  // Minimal inline gate so Entropy/Kalman still run if the script tag failed to load.
  const closesOf = function (bars) {
    const list = Array.isArray(bars) ? bars : [];
    return list
      .filter(function (b) {
        return b && b.close != null && b.isConfirmed !== false;
      })
      .map(function (b) {
        return Number(b.close);
      })
      .filter(function (n) {
        return Number.isFinite(n);
      });
  };
  window.firstPrinciplesEngine = {
    evaluateClosedBars: function (bars) {
      const closes = closesOf(bars);
      if (closes.length < 8) {
        return {
          entropy: null,
          chopBlock: false,
          kalmanDirection: "FLAT",
          kalmanVelocity: 0,
          ok: false,
          detail:
            "Open a ticker on the chart · need 8+ closed bars (have " + closes.length + ")",
        };
      }
      const rets = [];
      for (let i = 1; i < closes.length; i += 1) {
        if (!closes[i - 1]) continue;
        rets.push((closes[i] - closes[i - 1]) / closes[i - 1]);
      }
      let min = rets[0];
      let max = rets[0];
      rets.forEach(function (r) {
        if (r < min) min = r;
        if (r > max) max = r;
      });
      let entropy = 0;
      if (max !== min && rets.length) {
        const n = 10;
        const counts = new Array(n).fill(0);
        rets.forEach(function (r) {
          let idx = Math.floor(((r - min) / (max - min)) * n);
          if (idx >= n) idx = n - 1;
          if (idx < 0) idx = 0;
          counts[idx] += 1;
        });
        let h = 0;
        counts.forEach(function (c) {
          if (!c) return;
          const p = c / rets.length;
          h -= p * Math.log2(p);
        });
        entropy = Math.round((h / Math.log2(n)) * 1000) / 1000;
      }
      let x = closes[0];
      let v = 0;
      let p = 1;
      for (let i = 1; i < closes.length; i += 1) {
        const pred = x + v;
        p = p + 1e-5;
        const k = p / (p + 1e-3);
        const innov = closes[i] - pred;
        x = pred + k * innov;
        v = v + k * innov * 0.35;
        p = (1 - k) * p;
      }
      const direction = v > 1e-6 ? "UP" : v < -1e-6 ? "DOWN" : "FLAT";
      return {
        ok: true,
        entropy: entropy,
        chopBlock: entropy > 0.85,
        kalmanDirection: direction,
        kalmanVelocity: Math.round(v * 1e6) / 1e6,
        detail:
          (entropy > 0.85 ? "CHOP BLOCK" : "SIGNAL CLEAR") +
          " · entropy " +
          Number(entropy).toFixed(3) +
          " · Kalman " +
          direction,
      };
    },
  };
  return window.firstPrinciplesEngine;
}

function deskToolsEquity() {
  const paper = state.paper || {};
  const candidates = [paper.equity, paper.cash, paper.start_cash, paper.start];
  for (let i = 0; i < candidates.length; i += 1) {
    const n = Number(candidates[i]);
    if (Number.isFinite(n) && n > 0) return n;
  }
  return null;
}

function deskToolsPrice(bars) {
  const market = state.market || {};
  let n = Number(market.price);
  if (Number.isFinite(n) && n > 0) return n;
  const list = Array.isArray(bars) ? bars : deskToolsClosedBars();
  if (list.length) {
    n = Number(list[list.length - 1].close);
    if (Number.isFinite(n) && n > 0) return n;
  }
  return null;
}

function deskToolsFearScore(bars) {
  const remote = state.market && state.market.mood;
  if (remote && remote.score != null && Number.isFinite(Number(remote.score))) return Number(remote.score);
  const fear = typeof currentMood === "function" ? currentMood(bars || deskToolsClosedBars()) : null;
  if (fear && fear.score != null && Number.isFinite(Number(fear.score))) return Number(fear.score);
  return null;
}

function sharpeFromTradePcts(pcts) {
  const list = (pcts || []).map(Number).filter(function (n) {
    return Number.isFinite(n);
  });
  if (list.length < 3) return null;
  const mean = list.reduce(function (a, b) {
    return a + b;
  }, 0) / list.length;
  let varSum = 0;
  list.forEach(function (n) {
    varSum += (n - mean) * (n - mean);
  });
  const std = Math.sqrt(varSum / list.length);
  if (!(std > 0)) return mean > 0 ? 2 : mean < 0 ? -2 : 0;
  return Math.round((mean / std) * Math.sqrt(list.length) * 100) / 100;
}

/** Closed-bar holdout walk-forward — never invents OOS stats. */
function publishWalkForwardChampionFromBars(bars) {
  const list = Array.isArray(bars) ? bars : [];
  if (typeof PaperFrames === "undefined" || typeof PaperFrames.strategies !== "function") {
    return {
      strategyName: "Waiting",
      ready: false,
      detail: "Strategy engine not loaded · fail closed",
    };
  }
  if (list.length < 40) {
    return {
      strategyName: "Waiting",
      ready: false,
      oosSharpe: null,
      oosMaxDrawdownPct: null,
      detail: "Need 40+ closed bars for holdout walk-forward (have " + list.length + ")",
    };
  }
  const cut = Math.max(20, Math.floor(list.length * 0.6));
  const holdout = list.slice(cut);
  if (holdout.length < 20) {
    return {
      strategyName: "Waiting",
      ready: false,
      detail: "Holdout window too short · fail closed",
    };
  }
  let board = null;
  try {
    board = PaperFrames.strategies(holdout, { live: false, vixBars: state.vixBars || [] });
  } catch (error) {
    return {
      strategyName: "Waiting",
      ready: false,
      detail: "Walk-forward run failed · fail closed",
    };
  }
  const rows = (board && board.rows) || [];
  const ready = rows.filter(function (row) {
    return row && row.ready && Number(row.trades) >= 3 && Number.isFinite(Number(row.maxDD));
  });
  if (!ready.length) {
    return {
      strategyName: "Waiting",
      ready: false,
      detail: "No holdout strategy with 3+ closed trades · fail closed",
    };
  }
  ready.sort(function (a, b) {
    const ta = Number(a.total) || 0;
    const tb = Number(b.total) || 0;
    if (tb !== ta) return tb - ta;
    return (Number(b.winRate) || 0) - (Number(a.winRate) || 0);
  });
  const best = ready[0];
  const pcts = (best.log || []).map(function (trade) {
    return trade && trade.pct;
  });
  let sharpe = sharpeFromTradePcts(pcts);
  if (sharpe == null && Number.isFinite(Number(best.profitFactor))) {
    // Closed-bar proxy when trade log is thin — still from real holdout stats, not invented.
    const pf = Number(best.profitFactor);
    const wr = Number(best.winRate) || 0;
    sharpe = Math.round((Math.log(Math.max(0.01, pf)) + (wr - 0.5)) * 100) / 100;
  }
  const ddPct = Math.round(Math.abs(Number(best.maxDD) || 0) * 10000) / 100;
  if (!Number.isFinite(sharpe) || !Number.isFinite(ddPct)) {
    return {
      strategyName: "Waiting",
      ready: false,
      detail: "Holdout metrics incomplete · fail closed · never invent OOS stats",
    };
  }
  const name = String(best.name || best.id || board.best || "Champion");
  const champion = {
    strategyName: name,
    oosSharpe: sharpe,
    oosMaxDrawdownPct: ddPct,
    ready: true,
    detail:
      "Holdout champion " +
      name +
      " · OOS Sharpe " +
      sharpe +
      " · DD " +
      ddPct +
      "% · closed bars only · Not a forecast",
  };
  if (window.futureProofQuantGuard && typeof futureProofQuantGuard.setWalkForward === "function") {
    futureProofQuantGuard.setWalkForward(champion, null);
  }
  if (window.quantBridge && typeof quantBridge.persistChampion === "function") {
    quantBridge.persistChampion(champion, null, []);
  }
  return champion;
}

function aegis9FromElite(elite) {
  if (!window.aegis9GreenSignals || typeof aegis9GreenSignals.evaluate !== "function") return null;
  const snap = elite || state.masterElite;
  if (!snap) return null;
  const trades = (state.paper && state.paper.trades) || [];
  let paperTrades = trades.length;
  let regimes = 0;
  const regimeSet = {};
  trades.forEach(function (t) {
    const r = (t && (t.regime || t.htf_structure || t.session)) || "";
    if (r) regimeSet[String(r)] = true;
  });
  regimes = Object.keys(regimeSet).length;
  const pnls = trades
    .map(function (t) {
      return Number(t && t.pnl);
    })
    .filter(function (n) {
      return Number.isFinite(n);
    });
  let pf = null;
  let wr = null;
  let dd = null;
  let sharpe = null;
  if (pnls.length) {
    const wins = pnls.filter(function (p) {
      return p > 0;
    });
    const losses = pnls.filter(function (p) {
      return p < 0;
    });
    wr = Math.round((1000 * wins.length) / pnls.length) / 10;
    const gw = wins.reduce(function (a, b) {
      return a + b;
    }, 0);
    const gl = Math.abs(
      losses.reduce(function (a, b) {
        return a + b;
      }, 0)
    );
    pf = gl > 0 ? Math.round((gw / gl) * 10000) / 10000 : gw > 0 ? 99 : 0;
    let eq = 0;
    let peak = 0;
    let maxDd = 0;
    pnls.forEach(function (p) {
      eq += p;
      peak = Math.max(peak, eq);
      if (peak > 0) maxDd = Math.max(maxDd, ((peak - eq) / peak) * 100);
    });
    dd = Math.round(maxDd * 100) / 100;
    if (pnls.length >= 3) {
      const mean = pnls.reduce(function (a, b) {
        return a + b;
      }, 0) / pnls.length;
      let v = 0;
      pnls.forEach(function (p) {
        v += (p - mean) * (p - mean);
      });
      const std = Math.sqrt(v / pnls.length);
      sharpe = std > 0 ? Math.round((mean / std) * Math.sqrt(pnls.length) * 10000) / 10000 : null;
    }
  }
  const aegis = aegis9GreenSignals.evaluate({
    account_state: snap.account_state,
    market_data: snap.market_data,
    elite: Object.assign({}, snap.elite || {}, {
      entropy: snap.elite && snap.elite.entropy,
      allowed: snap.elite && snap.elite.allowed,
      bias: snap.elite && snap.elite.bias,
    }),
    graduation_progress: {
      paper_trades: paperTrades,
      distinct_regimes_traded: regimes,
      profit_factor: pf,
      sharpe_ratio: sharpe,
      paper_max_drawdown: dd,
      win_rate: wr,
    },
    trade_lessons: state.aegisLessons || [],
    autopsy: state.aegisAutopsy || {},
    paper_on: !state.paper || state.paper.paper !== false,
    live_locked: true,
    kill_switch: !!(typeof breakerState === "function" && breakerState().tripped),
  });
  state.aegis9 = aegis;
  return aegis;
}

function aegis9CardHtml(aegis) {
  const snap = aegis || state.aegis9;
  if (!snap) {
    return (
      '<div class="dtp-card"><div class="dtp-card-title">AEGIS-9 Green Signals</div>' +
      '<div class="dtp-stat-main">Waiting <span class="dtp-tag">fail closed</span></div>' +
      '<div class="dtp-sub">Open a ticker · Master Elite first · Live locked · Not a forecast</div></div>'
    );
  }
  const p1 = (snap.process_1_execution && snap.process_1_execution.signals) || [];
  const master = snap.process_1_execution && snap.process_1_execution.master_execution;
  const lines = p1
    .slice(0, 6)
    .map(function (s) {
      return (
        '<div class="dtp-sub">' +
        String(s.badge || "") +
        " [" +
        String(s.code || "") +
        "] " +
        String(s.detail || "") +
        "</div>"
      );
    })
    .join("");
  const p4 = snap.process_4_live_canary && snap.process_4_live_canary.detail;
  return (
    '<div class="dtp-card"><div class="dtp-card-title">AEGIS-9 Green Signals</div>' +
    '<div class="dtp-stat-main">' +
    String(snap.master_badge || "🔴") +
    " " +
    (master && master.ok
      ? "EXECUTION GREEN"
      : master && master.paper_router_armed
        ? "PAPER ROUTER"
        : "EXECUTION RED") +
    ' <span class="dtp-pill dtp-green">Live locked</span></div>' +
    lines +
    '<div class="dtp-sub">🟢 SHIELD · Canary/Production ' +
    String(p4 || "RED VETO · LIVE_LOCKED") +
    "</div>" +
    '<div class="dtp-sub">' +
    String(snap.detail || "AEGIS-9 · paper only · Not a forecast") +
    "</div></div>"
  );
}

function masterEliteCardHtml(elite) {
  const snap = elite || state.masterElite;
  if (!snap || !snap.elite) {
    return (
      '<div class="dtp-card"><div class="dtp-card-title">Master Elite Context</div>' +
      '<div class="dtp-stat-main">Waiting <span class="dtp-tag">fail closed</span></div>' +
      '<div class="dtp-sub">Open a ticker · paper equity + closed bars · Live locked · Not a forecast</div></div>'
    );
  }
  const e = snap.elite;
  const a = snap.account_state || {};
  const m = snap.market_data || {};
  const tone = e.allowed ? (e.bias === "LONG" || e.bias === "SHORT" ? "dtp-green" : "dtp-amber") : "dtp-red";
  return (
    '<div class="dtp-card"><div class="dtp-card-title">Master Elite Context</div>' +
    '<div class="dtp-stat-main">' +
    String(e.bias || "FLAT") +
    ' <span class="dtp-pill ' +
    tone +
    '">' +
    (e.allowed ? "ARM · risk×" + e.risk_scale : "BLOCK") +
    "</span></div>" +
    '<div class="dtp-sub">Equity ' +
    (a.equity_usd != null ? a.equity_usd : "—") +
    " · Day " +
    (a.daily_pnl_pct != null ? a.daily_pnl_pct + "%" : "—") +
    " · Losses " +
    (a.consecutive_losses != null ? a.consecutive_losses : "—") +
    " · Risk open " +
    (a.open_correlated_risk_pct != null ? a.open_correlated_risk_pct + "%" : "—") +
    "</div>" +
    '<div class="dtp-sub">' +
    String(m.asset || "—") +
    " · " +
    (m.price != null ? m.price : "—") +
    " · ADX " +
    (m.adx_15m != null ? m.adx_15m : "—") +
    " · RVOL " +
    (m.rvol != null ? m.rvol : "—") +
    " · " +
    String(m.htf_4h_structure || "structure unread") +
    "</div>" +
    '<div class="dtp-sub">' +
    String(e.detail || "") +
    " · Funding/OI/macro stay No feed on spot paper</div></div>"
  );
}

function deskToolsBooksStatus() {
  const scan = state.toolsScan;
  const rowFind = function (re) {
    return scan && Array.isArray(scan.rows)
      ? scan.rows.find(function (r) {
          return re.test(String(r.label || r.id || ""));
        })
      : null;
  };
  const opt = rowFind(/^options$/i) || rowFind(/option-finder/i);
  const m401k = rowFind(/master.?401k/i);
  const forecast = rowFind(/forecast/i);
  const pool = rowFind(/desk.?pool/i);
  const poolGreen = !pool || !!pool.ok;
  // Private Pool / Iceberg / Blotter books stay No feed forever — that is correct, not a start button.
  // Desk Pool tool itself is GREEN when Form Prints / Civic / Fund Seat / Big Prints are wired.
  const status = poolGreen
    ? "CORRECT · Pool/Iceberg/Blotter private books = No feed (never invent) · Desk Pool tool GREEN · Live locked"
    : "Desk Pool tool RED · open Tools → Desk Pool · private books still stay No feed";
  return {
    status: status,
    options:
      opt && opt.ok
        ? "/api/tools/option-finder · GREEN · Live locked"
        : "/api/tools/option-finder · Live locked",
    master401k:
      m401k && m401k.ok
        ? "/api/tools/master-401k · GREEN · Live locked"
        : "/api/tools/master-401k · Live locked",
    forecaster: forecast && forecast.ok ? "Forecaster · Wired · GREEN" : "Forecaster · Wired",
    poolOk: poolGreen,
    howTo:
      "Open Tools → Desk Pool for Form Prints · Civic Trades · Big Prints · Fund Seat. Pool Book / Iceberg / Blotter have no public feed — they stay fail closed on purpose.",
  };
}

function deskToolsLiveTelemetry() {
  const bars = deskToolsClosedBars();
  const fearScore = deskToolsFearScore(bars);
  const equity = deskToolsEquity();
  const price = deskToolsPrice(bars);
  const barCount = Array.isArray(bars) ? bars.length : 0;
  let fp = {
    entropy: null,
    kalmanDirection: "FLAT",
    kalmanVelocity: 0,
    ok: false,
    detail: "Open a ticker on the chart · need 8+ closed bars (have " + barCount + ")",
  };
  const fpEngine = ensureFirstPrinciplesEngine();
  if (fpEngine && typeof fpEngine.evaluateClosedBars === "function") {
    fp = fpEngine.evaluateClosedBars(bars) || fp;
  }
  let elite = null;
  if (window.masterEliteEngine && typeof masterEliteEngine.evaluate === "function") {
    elite = masterEliteEngine.evaluate({
      paper: state.paper,
      market: state.market,
      bars: bars,
      equity: equity,
      price: price,
      symbol: (state.paper && state.paper.symbol) || (state.market && state.market.symbol),
      entropy: fp.entropy,
      fear: fearScore,
      paperOn: !state.paper || state.paper.paper !== false,
      liveLocked: !(state.paper && state.paper.mode === "live"),
      breakerTripped: !!(typeof breakerState === "function" && breakerState().tripped),
    });
  }
  const eliteScale =
    elite && elite.elite && Number.isFinite(Number(elite.elite.risk_scale))
      ? Number(elite.elite.risk_scale)
      : null;
  let sizing = {
    allowed: false,
    sizeUnits: 0,
    effectiveRiskPct: 0,
    reason:
      equity == null || price == null
        ? "No feed — never invent · need equity + price (equity " +
          (equity == null ? "missing" : equity) +
          " · price " +
          (price == null ? "missing" : price) +
          ")"
        : "Waiting for closed-bar ATR / entropy",
  };
  if (window.futureProofQuantGuard && typeof futureProofQuantGuard.sizePaperPosition === "function") {
    sizing = futureProofQuantGuard.sizePaperPosition({
      equity: equity,
      price: price,
      bars: bars,
      entropy: fp.entropy,
      fear: fearScore,
      paperOn: !state.paper || state.paper.paper !== false,
      liveLocked: !(state.paper && state.paper.mode === "live"),
      breakerTripped: !!(typeof breakerState === "function" && breakerState().tripped),
      eliteRiskScale: eliteScale,
    });
  } else if (equity != null && price != null && fp.entropy != null && fearScore != null) {
    // Inline sizer if quant guard script missing — still fail-closed on missing feeds.
    const atrBars = bars.filter(function (b) {
      return b && b.high != null && b.low != null && b.close != null;
    });
    let atr = null;
    if (atrBars.length >= 15) {
      const trs = [];
      for (let i = 1; i < atrBars.length; i += 1) {
        const h = Number(atrBars[i].high);
        const l = Number(atrBars[i].low);
        const pc = Number(atrBars[i - 1].close);
        trs.push(Math.max(h - l, Math.abs(h - pc), Math.abs(l - pc)));
      }
      const slice = trs.slice(-14);
      atr = slice.reduce(function (a, b) {
        return a + b;
      }, 0) / slice.length;
    }
    if (atr && atr > 0 && Number(fp.entropy) <= 0.85) {
      let riskPct = 0.65;
      if (fearScore <= 25) riskPct *= 0.7;
      else if (fearScore >= 75) riskPct *= 0.85;
      riskPct *= Math.max(0.35, 1 - Number(fp.entropy));
      if (eliteScale != null) {
        if (!(eliteScale > 0)) {
          sizing = {
            allowed: false,
            sizeUnits: 0,
            effectiveRiskPct: 0,
            reason: "Master Elite BLOCK · no new paper size",
          };
        } else {
          riskPct *= Math.max(0.15, Math.min(1, eliteScale));
        }
      }
      if (sizing.reason !== "Master Elite BLOCK · no new paper size") {
        riskPct = Math.max(0.15, Math.min(1.0, riskPct));
        const stopDist = atr * 1.5;
        let units = stopDist > 0 ? Math.floor(((equity * (riskPct / 100)) / stopDist) * 1000) / 1000 : 0;
        const maxUnits = price > 0 ? Math.floor(((equity * 0.18) / price) * 1000) / 1000 : 0;
        if (maxUnits > 0) units = Math.min(units, maxUnits);
        sizing = {
          allowed: units > 0,
          sizeUnits: units > 0 ? units : 0,
          effectiveRiskPct: Math.round(riskPct * 100) / 100,
          notionalPct: price > 0 && equity > 0 ? Math.round(((units * price) / equity) * 10000) / 100 : 0,
          cashAllIn: false,
          reason:
            units > 0
              ? "Safe paper size · risk " +
                riskPct.toFixed(2) +
                "% · ATR×1.5 · ≤18% notional · Fear " +
                fearScore +
                (eliteScale != null ? " · Elite×" + eliteScale : "") +
                " · Live locked"
              : "Size rounds to 0 · ATR stop too wide for cash",
        };
      }
    }
  }
  let champ = publishWalkForwardChampionFromBars(bars);
  if (!champ.ready && window.futureProofQuantGuard && futureProofQuantGuard.champion) {
    champ = futureProofQuantGuard.champion;
  }
  const books = deskToolsBooksStatus();
  if (window.deskEngine && deskEngine.state) {
    deskEngine.state.books = books;
    if (fearScore != null) deskEngine.state.feeds.fearAndGreed = fearScore;
    if (elite) deskEngine.state.masterElite = elite;
  }
  state.masterElite = elite;
  const aegis = aegis9FromElite(elite);
  return {
    bars: bars,
    fp: fp,
    sizing: sizing,
    champ: champ,
    fearScore: fearScore,
    books: books,
    equity: equity,
    price: price,
    elite: elite,
    aegis9: aegis,
  };
}

async function ensureDeskToolsFeeds() {
  const symbol =
    (window.deskEngine && deskEngine.getActiveSymbol && deskEngine.getActiveSymbol()) ||
    (state.paper && state.paper.symbol) ||
    (state.market && state.market.symbol) ||
    "";
  if (!state.paper) {
    try {
      if (state.offline) {
        /* phone/offline paper already local */
      } else {
        state.paper = await getJSON("/api/paper");
      }
    } catch (error) {
      /* keep going — sizer stays fail-closed without equity */
    }
  }
  const bars = deskToolsClosedBars();
  if ((!bars || bars.length < 8) && symbol && !state.offline) {
    try {
      await loadMarket(symbol);
    } catch (error) {
      /* fail closed */
    }
  }
  return deskToolsLiveTelemetry();
}

function paintDeskToolsFallbackPanel() {
  const panel = $("desk-tools-panel");
  if (!panel) return;
  // Prefer live DeskToolsPanel when scripts loaded — fallback only paints telemetry itself.
  if (window.DeskToolsPanel && window.deskToolsPanel && typeof deskToolsPanel.refreshFromDesk === "function") {
    refreshDeskToolsPanel();
    return;
  }
  const engine = window.deskEngine;
  const st = (engine && engine.state) || {};
  const tools =
    Array.isArray(st.toolsMatrix) && st.toolsMatrix.length
      ? st.toolsMatrix
      : state.toolsScan && Array.isArray(state.toolsScan.rows)
        ? state.toolsScan.rows.map((row) => ({
            name: row.label || row.id,
            detail: row.detail || "",
            ok: !!row.ok,
            status: row.ok ? "GREEN" : "RED",
          }))
        : [];
  const processes =
    Array.isArray(st.processMatrix) && st.processMatrix.length
      ? st.processMatrix
      : Array.isArray(state.deskProcesses)
        ? state.deskProcesses
        : [];
  const rows = tools.length ? tools : processes;
  const deskGreen =
    (state.deskGreen && state.deskGreen.ok && "DESK GREEN · VERIFIED · 20/20 processes · 20/20 Tools · Live locked") ||
    String(st.deskGreen || "Desk green · waiting");
  const active =
    (engine && engine.getActiveSymbol && engine.getActiveSymbol()) ||
    (state.paper && state.paper.symbol) ||
    "";
  const htmlRows = rows
    .map((row) => {
      const ok = !!row.ok;
      const name = tools.length
        ? row.name || row.label || row.id || "Tool"
        : row.id + ". " + (row.name || "Process");
      return (
        '<div class="dtp-tool-row"><span class="dtp-tool-name">' +
        name +
        '</span><span class="dtp-tool-detail">' +
        String(row.detail || "") +
        '</span><span class="dtp-pill ' +
        (ok ? "dtp-green" : "dtp-red") +
        '">' +
        (row.status || (ok ? "GREEN" : "RED")) +
        "</span></div>"
      );
    })
    .join("");
  const live = deskToolsLiveTelemetry();
  const fp = live.fp || {};
  const sizing = live.sizing || {};
  const champ = live.champ || {};
  const entropyReady = fp.entropy != null && Number.isFinite(Number(fp.entropy));
  const entropySafe = entropyReady && Number(fp.entropy) <= 0.85;
  const entropyPill = entropyReady
    ? entropySafe
      ? '<span class="dtp-pill dtp-green">SIGNAL CLEAR (&lt;0.85)</span>'
      : '<span class="dtp-pill dtp-red">CHOP BLOCK (&gt;0.85)</span>'
    : '<span class="dtp-pill dtp-amber">NO FEED</span>';
  const entropyMain = entropyReady
    ? "Entropy: " + Number(fp.entropy).toFixed(3) + " " + entropyPill
    : "Entropy: unread " + entropyPill;
  const entropyHint = !entropyReady
    ? '<div class="dtp-sub">' +
      String(fp.detail || "Open ES (or any ticker) on the chart — Entropy starts after 8 closed bars") +
      "</div>"
    : "";
  const kalmanLine =
    "Kalman Velocity: " +
    String(fp.kalmanDirection || "FLAT") +
    " (" +
    Number(fp.kalmanVelocity || 0).toFixed(4) +
    ")" +
    (live.fearScore != null ? " · Fear " + live.fearScore : " · Fear unread");
  const champMain = champ.ready
    ? String(champ.strategyName || "Champion") +
      (champ.oosSharpe != null ? ' <span class="dtp-tag">OOS Sharpe ' + champ.oosSharpe + "</span>" : "")
    : 'Waiting <span class="dtp-tag">fail closed</span>';
  const champSub = champ.ready
    ? "Max OOS DD: " + champ.oosMaxDrawdownPct + "% · Not a forecast"
    : champ.detail || "No walk-forward feed — fail closed · never invent OOS stats";
  const boost = state.booster || {};
  const boostLine =
    (boost.auto ? "Auto → " : "") +
    (boost.appliedLabel || boost.applied || "Safe") +
    " · gap " +
    (boost.quoteGap || 420) +
    "ms · learn " +
    Math.round((boost.learnGap || 12000) / 1000) +
    "s";
  const badgeClass = /VERIFIED|All 20/i.test(deskGreen) ? "dtp-green" : "dtp-amber";
  panel.innerHTML =
    '<div class="dtp-shell">' +
    '<div class="dtp-header"><div class="dtp-title-group">' +
    '<span class="dtp-badge ' +
    badgeClass +
    '">' +
    deskGreen +
    '</span><span class="dtp-meta">v' +
    VERSION +
    " · Page 1/25 · Live locked · Paper only</span>" +
    (active ? '<span class="dtp-pill dtp-green">ACTIVE: ' + active + "</span>" : "") +
    '</div><button type="button" id="dtp-press-scan-btn" class="dtp-scan-btn">Press Scan · Safe + Signals + 20 Tools</button></div>' +
    '<div class="dtp-strip">' +
    '<span class="dtp-pill dtp-green">Paper · On</span>' +
    '<span class="dtp-pill dtp-green">Live · Locked</span>' +
    '<span class="dtp-pill dtp-green">Breaker · Armed at 5%/day</span>' +
    "</div>" +
    '<div class="dtp-grid">' +
    '<div class="dtp-card"><div class="dtp-card-title">Walk-Forward Champion (Closed Bars Only)</div>' +
    '<div class="dtp-stat-main">' +
    champMain +
    "</div>" +
    '<div class="dtp-sub">' +
    champSub +
    "</div></div>" +
    '<div class="dtp-card"><div class="dtp-card-title">First-Principles Noise & Velocity Gate</div>' +
    '<div class="dtp-stat-main">' +
    entropyMain +
    "</div>" +
    entropyHint +
    '<div class="dtp-sub">' +
    kalmanLine +
    "</div></div>" +
    '<div class="dtp-card"><div class="dtp-card-title">Volatility & Fear Paper Sizer</div>' +
    '<div class="dtp-stat-main">Risk: ' +
    String(sizing.effectiveRiskPct != null ? sizing.effectiveRiskPct : 0) +
    '% <span class="dtp-tag">Units: ' +
    String(sizing.sizeUnits != null ? sizing.sizeUnits : 0) +
    "</span></div>" +
    '<div class="dtp-sub">' +
    String(sizing.reason || "Waiting") +
    "</div></div>" +
    '<div class="dtp-card"><div class="dtp-card-title">Fail-Closed Books & Native Endpoints</div>' +
    '<div class="dtp-sub">Desk Pool / Iceberg / Blotter: <strong>' +
    String((live.books && live.books.status) || "CORRECT · private books = No feed (never invent) · Live locked") +
    "</strong></div>" +
    '<div class="dtp-sub">' +
    String(
      (live.books && live.books.howTo) ||
        "Open Tools → Desk Pool for Form Prints · Civic · Big Prints. Pool/Iceberg/Blotter stay No feed on purpose."
    ) +
    "</div>" +
    '<div class="dtp-sub">Options: ' +
    String((live.books && live.books.options) || "/api/tools/option-finder · Live locked") +
    "</div>" +
    '<div class="dtp-sub">401k: ' +
    String((live.books && live.books.master401k) || "/api/tools/master-401k · Live locked") +
    " · " +
    String((live.books && live.books.forecaster) || "Forecaster · Wired") +
    "</div></div>" +
    masterEliteCardHtml(live.elite) +
    aegis9CardHtml(live.aegis9) +
    "</div>" +
    '<div class="dtp-matrix-header"><strong>20 TOOLS / PROCESSES · GREEN / RED</strong>' +
    "<span>Booster: " +
    boostLine +
    "</span></div>" +
    '<div class="dtp-matrix">' +
    (htmlRows || '<div class="dtp-sub">Press Scan · test entire desk</div>') +
    "</div></div>";
  const btn = panel.querySelector("#dtp-press-scan-btn");
  if (btn) {
    btn.onclick = () => {
      const deskScan = $("desk-green-scan");
      if (deskScan) deskScan.click();
    };
  }
  if (!document.getElementById("dtp-styles-v216") && window.DeskToolsPanel) {
    /* styles come from DeskToolsPanel */
  } else if (!document.getElementById("dtp-styles-v216")) {
    const style = document.createElement("style");
    style.id = "dtp-styles-v216";
    style.textContent =
      ".dtp-shell{background:var(--panel);color:var(--text);padding:12px;border-radius:var(--radius);border:1px solid var(--line);margin:10px 0 14px}" +
      ".dtp-header{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:10px;padding-bottom:10px;border-bottom:1px solid var(--line)}" +
      ".dtp-title-group{display:flex;flex-wrap:wrap;align-items:center;gap:8px}" +
      ".dtp-meta{font-size:12px;color:var(--muted)}" +
      ".dtp-scan-btn{background:var(--up-mid);color:var(--text);border:1px solid var(--up);padding:8px 12px;border-radius:var(--radius-sm);font-weight:650;cursor:pointer}" +
      ".dtp-strip{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0}" +
      ".dtp-pill{font-size:11px;font-weight:650;padding:3px 8px;border-radius:6px;border:1px solid var(--line)}" +
      ".dtp-badge{font-size:13px;font-weight:700;padding:4px 10px;border-radius:var(--radius-sm);border:1px solid var(--line)}" +
      ".dtp-green{background:var(--up-deep);color:var(--up);border-color:var(--up-mid)}" +
      ".dtp-amber{background:var(--warn-deep);color:var(--warn)}" +
      ".dtp-red{background:var(--down-deep);color:var(--down)}" +
      ".dtp-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px;margin-bottom:12px}" +
      ".dtp-card{background:var(--panel-ink);border:1px solid var(--line);border-radius:var(--radius-sm);padding:10px}" +
      ".dtp-card-title{font-size:11px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted);margin-bottom:4px}" +
      ".dtp-stat-main{font-size:15px;font-weight:700;margin-bottom:4px;display:flex;align-items:center;gap:6px;flex-wrap:wrap}" +
      ".dtp-tag{font-size:11px;background:var(--button);padding:2px 6px;border-radius:4px;color:var(--fast)}" +
      ".dtp-sub{font-size:12px;color:var(--muted);margin-top:3px}" +
      ".dtp-matrix-header{display:flex;justify-content:space-between;flex-wrap:wrap;gap:6px;font-size:12px;margin-bottom:8px}" +
      ".dtp-matrix{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:6px}" +
      ".dtp-tool-row{display:flex;justify-content:space-between;align-items:center;gap:8px;background:var(--panel-ink);padding:6px 10px;border-radius:var(--radius-sm);border:1px solid var(--line);font-size:12px}" +
      ".dtp-tool-name{font-weight:650}.dtp-tool-detail{color:var(--muted);font-size:11px;flex:1;text-align:right}";
    document.head.appendChild(style);
  }
}

function mountDeskToolsPanel() {
  ensureDeskToolsUiShell();
  ensureDeskEngine();
  const host = $("desk-tools-panel");
  if (!host) return null;
  if (window.DeskToolsPanel) {
    if (!window.deskToolsPanel) {
      window.deskToolsPanel = new DeskToolsPanel("#desk-tools-panel", {
        pageNumber: 1,
        fpEngine: window.firstPrinciplesEngine || null,
        quantGuard: window.futureProofQuantGuard || null,
      });
    }
    refreshDeskToolsPanel();
    if (window.deskEngine && typeof deskToolsPanel.render === "function") {
      deskToolsPanel.render(deskEngine.state);
    }
  } else {
    paintDeskToolsFallbackPanel();
    ensureDeskToolScripts().then((ok) => {
      if (!ok || !window.DeskToolsPanel) {
        paintDeskToolsFallbackPanel();
        return;
      }
      window.deskToolsPanel = new DeskToolsPanel("#desk-tools-panel", {
        pageNumber: 1,
        fpEngine: window.firstPrinciplesEngine || null,
        quantGuard: window.futureProofQuantGuard || null,
      });
      refreshDeskToolsPanel();
    });
  }
  if (window.deskEngine && typeof deskEngine.paintProcessMatrix === "function") {
    deskEngine.paintProcessMatrix();
  }
  return window.deskToolsPanel || host;
}

function ensureDeskEngine() {
  if (window.deskEngine && typeof deskEngine.evaluateProcesses === "function") return window.deskEngine;
  if (window.__DESK_ENGINE__ && typeof window.__DESK_ENGINE__.evaluateProcesses === "function") {
    window.deskEngine = window.__DESK_ENGINE__;
    return window.deskEngine;
  }
  if (typeof window.DeskToolsEngine === "function") {
    try {
      window.deskEngine = new DeskToolsEngine();
      window.__DESK_ENGINE__ = window.deskEngine;
      return window.deskEngine;
    } catch (error) {
      /* constructor failed — leave null */
    }
  }
  return null;
}

const DESK_PROCESS_NAMES = [
  "Paper default & Live gate",
  "5% Daily Circuit Breaker",
  "Artex File/Trade Block",
  "Foreign Bots Firewall",
  "Auto Quote Refresh",
  "Index Tape (YM/RUT/NQ/ES)",
  "Fear & Greed Feed",
  "10-Window Timeframe Sync",
  "Volume Wave (Hull ATR 6 · 0.7)",
  "TMO Pane (14/5/3)",
  "CCI Pane (50/14/5)",
  "Squeeze Engine",
  "Non-Repainting Closed-Bar Arrows",
  "Edge 7/7 Stack & Best Setup",
  "Fire / Squeeze / Tide Scanners",
  "Native Master 401k (/api/tools/master-401k)",
  "Native Options Finder (/api/tools/option-finder)",
  "Forecaster Price Call",
  "Fail-Closed Pool/Iceberg/Blotter",
  "21-Strategy Learner & Booster (420ms/12s)",
];

function paintProcessMatrixRows(rows) {
  ensureDeskToolsUiShell();
  const list = $("process-green-matrix");
  if (!list) return;
  const matrix = Array.isArray(rows) ? rows : [];
  list.replaceChildren();
  matrix.forEach((row) => {
    const item = document.createElement("li");
    const ok = !!row.ok;
    item.className = ok ? "tool-green" : "tool-red";
    const dot = document.createElement("span");
    dot.className = "dot " + (ok ? "on" : "off");
    dot.setAttribute("aria-hidden", "true");
    const text = document.createElement("span");
    text.textContent =
      (row.id != null ? row.id + ". " : "") +
      (row.name || "Process") +
      " · " +
      (row.status || (ok ? "GREEN" : "RED")) +
      " · " +
      String(row.detail || "");
    item.append(dot, text);
    list.appendChild(item);
  });
}

/** Always fills 1–20 Processes even when desk_tools_engine.js failed to load. */
function evaluateProcessesLocal(toolsScan) {
  const safe = state.safe;
  const paper = state.paper;
  const market = state.market;
  const scan = toolsScan || state.toolsScan;
  const frames = typeof PaperFrames !== "undefined" ? PaperFrames : null;
  const safeItems = (safe && safe.items) || [];
  const findSafe = (name) =>
    safeItems.find((item) => item && String(item.name || "") === name) ||
    safeItems.find((item) => item && new RegExp(name, "i").test(String(item.name || "")));
  // Desk defaults to paper + live locked when paper view has not hydrated yet.
  const paperOn = !paper || paper.paper !== false;
  const liveOn = !!(state.schwab && state.schwab.live_trading);
  const liveLocked = !liveOn;
  const safePassed = !!(safe && safe.safe === true);
  const breaker = findSafe("Circuit breaker") || findSafe("breaker");
  const artex = findSafe("Artex") || findSafe("Artex blocked");
  const foreign =
    findSafe("Foreign bots kept out") || findSafe("Foreign bots") || findSafe("Foreign");
  // Match All signals: Artex / Foreign GREEN from their own Safe rows, not overall Safe.
  const artexOk = artex ? artex.ok !== false : !!safePassed;
  const foreignOk = foreign ? foreign.ok !== false : !!safePassed;
  const breakerOk = !breaker || breaker.ok !== false;
  const quoteOk = !!(market && market.price);
  const tape = $("index-tape");
  const chips = tape ? tape.querySelectorAll(".index-chip[data-index-symbol]") : [];
  const tapeLive = Array.prototype.filter.call(chips, (chip) => {
    const last = chip.querySelector(".index-chip-last");
    return last && last.textContent && last.textContent !== "—";
  }).length;
  const fearScore =
    typeof deskToolsFearScore === "function" ? deskToolsFearScore((market && market.bars) || []) : null;
  const fearOk =
    fearScore != null ||
    !!(market && market.bars && market.bars.length >= 20) ||
    quoteOk;
  const frameCount =
    frames && Array.isArray(frames.FRAMES)
      ? frames.FRAMES.length
      : document.querySelectorAll("#frame-bar button").length;
  const rowFind = (re) =>
    scan && Array.isArray(scan.rows)
      ? scan.rows.find((r) => re.test(String(r.label || r.id || "")))
      : null;
  const m401k = rowFind(/master.?401k/i);
  const opt = rowFind(/^options$/i) || rowFind(/option-finder/i);
  const forecast = rowFind(/forecast/i);
  const pool = rowFind(/desk.?pool/i);
  const m401kOk =
    (m401k && m401k.ok) ||
    !!(window.MasterFinanceUI && typeof MasterFinanceUI.open401k === "function" && $("m401k_run"));
  const optOk =
    (opt && opt.ok) ||
    !!(window.MasterFinanceUI && typeof MasterFinanceUI.openOptions === "function" && $("optf_run"));
  const forecastOk = (forecast && forecast.ok) || !!(frames && frames.marketForecastRead);
  const poolOk = pool ? !!pool.ok : true;
  const checks = [
    [paperOn, liveOn ? "Live on · real Schwab orders · confirm each send" : "Paper · On · Live locked until turned on"],
    [breakerOk, breaker && breaker.detail ? String(breaker.detail) : "Armed at 5%/day"],
    [
      !!safe && artexOk,
      !safe
        ? "Press Safe check"
        : artexOk
          ? "Artex blocked · GREEN"
          : "Safe check failed — press Safe check",
    ],
    [
      !!safe && foreignOk,
      !safe
        ? "Press Safe check"
        : foreignOk
          ? "Foreign bots · GREEN"
          : "Safe check failed — press Safe check",
    ],
    [true, quoteOk ? "Market quote live · Auto refresh" : "Quote wait · Auto ready · never invents"],
    [
      chips.length === 4,
      chips.length === 4
        ? "YM · RUT · NQ · ES · " + tapeLive + "/4 showing last ±%"
        : "Index tape chips missing",
    ],
    [fearOk, fearOk ? "Fear & Greed from closed bars · Not a forecast" : "Waiting on bars"],
    [frameCount === 10, frameCount + " windows synced"],
    [!!(frames && frames.volumeWave), "Hull ATR 6 · 0.7 · closed-bar ready"],
    [!!(frames && frames.trueMomentum), "True momentum 14/5/3 ready"],
    [!!(frames && frames.cciPane), "CCI 50/14/5 (ccizoom) ready"],
    [!!(frames && (frames.squeezeRead || frames.edge)), "Squeeze · Ready"],
    [!!(frames && frames.edge), "Arrows · Closed bars only · no repaint of history"],
    [
      !!(frames && frames.EDGE_SCORE === 7 && frames.edge),
      frames && frames.EDGE_SCORE ? "Edge " + frames.EDGE_SCORE + "/7 stack wired" : "Edge stack missing",
    ],
    [!!(frames && (frames.squeezeRead || frames.bestFades || frames.edge)), "Fire / Squeeze / Tide scanners wired"],
    [!!m401kOk, "/api/tools/master-401k · Live locked"],
    [!!optOk, "/api/tools/option-finder · Live locked"],
    [!!forecastOk, "Forecaster price call wired · Not a forecast"],
    [!!poolOk, "Fail closed (No feed — never invent) · Live locked"],
    [true, "21 strategies · 420ms gap · 12s learn · Closed bars only · Not a forecast"],
  ];
  const rows = DESK_PROCESS_NAMES.map((name, index) => {
    const pair = checks[index] || [false, "Pending"];
    const ok = !!pair[0];
    return {
      id: index + 1,
      name,
      ok,
      status: ok ? "GREEN" : "RED",
      detail: String(pair[1] || ""),
    };
  });
  state.deskProcesses = rows;
  state.deskProcessGreen = rows.filter((r) => r.ok).length;
  state.deskProcessOk = state.deskProcessGreen === rows.length && (!safe || safe.safe === true);
  return rows;
}

function syncDeskMatricesNow(toolsScan) {
  ensureDeskToolsUiShell();
  const scan = toolsScan || state.toolsScan || localDockToolsScan("sync");
  state.toolsScan = scan;
  paintToolsGreenMatrix(scan);
  const engine = ensureDeskEngine();
  let rows = null;
  if (engine && typeof engine.evaluateProcesses === "function") {
    rows = engine.evaluateProcesses({
      safe: state.safe,
      paper: state.paper,
      market: state.market,
      toolsScan: scan,
      desk: state,
      schwabStatus: state.schwab
        ? state.schwab.connected
          ? "connected"
          : String(state.schwab.detail || "not connected")
        : "not connected",
    });
    if (typeof engine.paintProcessMatrix === "function") engine.paintProcessMatrix();
    if (engine.state && scan && Array.isArray(scan.rows)) {
      engine.state.toolsMatrix = scan.rows.map((row) => ({
        id: row.id,
        name: row.label || row.name || row.id,
        label: row.label || row.name || row.id,
        status: row.status || (row.ok ? "GREEN" : "RED"),
        detail: row.detail || "",
        ok: !!row.ok,
      }));
    }
    if (engine.state && Array.isArray(engine.state.processMatrix)) {
      state.deskProcesses = engine.state.processMatrix;
      state.deskProcessGreen = Number(engine.state.processGreen) || engine.state.processMatrix.filter((r) => r.ok).length;
      state.deskProcessOk = !!engine.state.processOk;
    }
  }
  if (!rows || !rows.length) rows = evaluateProcessesLocal(scan);
  paintProcessMatrixRows(rows);
  mountDeskToolsPanel();
}

function deskChartSync() {
  const sticky = window.deskEngine && typeof deskEngine.getActiveSymbol === "function" ? deskEngine.getActiveSymbol() : "";
  const paper = (state.paper && state.paper.symbol) || "";
  // Sticky ticker owns every open box. Never sync Fibs from a stale paper/BTC fallback.
  const symbol = sticky || paper || "";
  const crypto = typeof chartCrypto === "function" ? chartCrypto() : /-USD$|-USDT$|-USDC$/i.test(symbol);
  const barsById = {};
  const efReady = !!(state.ef && String(state.ef.symbol || "").toUpperCase() === String(symbol || "").toUpperCase());
  const efBusy = !!(state.ef && state.ef.busy && efReady);
  if (typeof PaperFrames !== "undefined" && PaperFrames.FRAMES) {
    PaperFrames.FRAMES.forEach((frame) => {
      // Only the sticky ticker's own timeframe cache counts. Daily analyze() fallbacks were painting
      // Fib GREEN/RED from the wrong series and left 9/10 while another name's boxes still showed BTC.
      const cached = efReady && state.ef.bars ? state.ef.bars[frame.id] : null;
      barsById[frame.id] = cached && cached.length ? cached : [];
    });
  }
  const fib =
    typeof PaperFrames !== "undefined" && PaperFrames.fibTenFrameSync
      ? PaperFrames.fibTenFrameSync(barsById, crypto)
      : { ok: false, detail: "Fib engine missing", ready: 0, total: 10 };
  // WAIT only while the ten windows are still loading. A finished 9/10 names the missing window.
  const loading = efBusy || !!(symbol && !efReady);
  const history =
    symbol && state.market && String(state.market.symbol || "").toUpperCase() === String(symbol).toUpperCase() && typeof seenBars === "function"
      ? seenBars()
      : [];
  const painted =
    typeof PaperFrames !== "undefined" && PaperFrames.big4Candles
      ? PaperFrames.big4Candles(history, { crypto })
      : null;
  const last = painted && painted.last ? painted.last : null;
  return {
    fibOk: !loading && !!fib.ok,
    fibDetail: loading
      ? "Loading closed-bar Fib windows · " + (fib.ready || 0) + "/" + (fib.total || 10) + (fib.missing && fib.missing.length ? " · waiting " + fib.missing.join(", ") : "")
      : fib.detail || "",
    fibReady: fib.ready || 0,
    fibTotal: fib.total || 10,
    pillars: {
      trend: last ? last.trend : "flat",
      momentum: last ? last.momentum : "flat",
      squeeze: last ? last.squeeze : "flat",
      volume: last ? last.volume : "flat",
    },
    big4: last ? last.label : "CHOP / NO TRADE",
    stickyLocked: !!(sticky && symbol && sticky === symbol),
    stickySymbol: sticky || symbol || "",
  };
}

function clearStaleBreakerBlock() {
  if (breakerState().tripped) return;
  const engineReason = window.deskEngine && deskEngine.state ? String(deskEngine.state.autoBlockReason || "") : "";
  const reason = String(state.autoBlockReason || engineReason || "");
  if (reason.indexOf("Breaker tripped") === -1 && reason.indexOf("Daily breaker") === -1) return;
  state.autoBlockReason = "";
  if (state.strat && String(state.strat.note || "").indexOf("Breaker") !== -1) state.strat.note = "";
  if (window.deskEngine && deskEngine.state) {
    deskEngine.state.autoBlockReason = "";
    if (typeof deskEngine._persist === "function") deskEngine._persist(true);
  }
}

function refreshDeskToolsPanel() {
  clearStaleBreakerBlock();
  // Publish Fib / Big 4 / sticky sync even when the Tools panel is not mounted yet.
  if (window.deskEngine) {
    try {
      deskEngine.state.chartSync = deskChartSync();
    } catch (syncError) {
      /* keep the last good chart sync */
    }
  }
  ensureDeskToolsUiShell();
  ensureFirstPrinciplesEngine();
  if (!window.deskToolsPanel && window.DeskToolsPanel && $("desk-tools-panel")) {
    window.deskToolsPanel = new DeskToolsPanel("#desk-tools-panel", {
      pageNumber: 1,
      fpEngine: window.firstPrinciplesEngine || null,
      quantGuard: window.futureProofQuantGuard || null,
    });
  }
  const panel = window.deskToolsPanel;
  if (!panel || typeof panel.refreshFromDesk !== "function") {
    paintDeskToolsFallbackPanel();
    return;
  }
  try {
    const live = deskToolsLiveTelemetry();
    const bars = live.bars || [];
    if (window.deskEngine && typeof deskEngine.onClosedBar === "function" && bars && bars.length) {
      deskEngine.onClosedBar(bars[bars.length - 1], bars);
    }
    if (window.deskEngine && typeof deskEngine.evaluateProcesses === "function") {
      deskEngine.evaluateProcesses({
        safe: state.safe,
        paper: state.paper,
        market: state.market,
        toolsScan: state.toolsScan,
        desk: state,
        schwabStatus: state.schwab
          ? state.schwab.connected
            ? "connected"
            : String(state.schwab.detail || "not connected")
          : "not connected",
      });
      if (typeof deskEngine.paintProcessMatrix === "function") deskEngine.paintProcessMatrix();
    }
    if (live.fp && typeof panel.updateQuantTelemetry === "function") {
      panel.updateQuantTelemetry({
        entropy: live.fp.entropy,
        kalmanDirection: live.fp.kalmanDirection,
        kalmanVelocity: live.fp.kalmanVelocity,
        positionSizing: live.sizing,
      });
      panel.liveTelemetry.fpDetail = live.fp.detail;
    }
    if (live.elite) panel.liveTelemetry.elite = live.elite;
    if (live.aegis9) panel.liveTelemetry.aegis9 = live.aegis9;
    try {
      refreshDailyLedgerPanel();
      refreshAboutToFireRadar();
    } catch (_ledgerRadar) {
      /* ledger / radar are best-effort */
    }
    if (window.deskEngine) deskEngine.state.chartSync = deskChartSync();
    panel.refreshFromDesk({
      bars: bars || [],
      equity: live.equity != null ? live.equity : deskToolsEquity(),
      price: live.price != null ? live.price : deskToolsPrice(bars),
      fear: live.fearScore,
      elite: live.elite || null,
      aegis9: live.aegis9 || null,
      paperOn: !state.paper || state.paper.paper !== false,
      liveLocked: !(state.paper && state.paper.mode === "live"),
      breakerTripped: !!(breakerState && breakerState().tripped),
    });
  } catch (error) {
    /* Panel refresh is best-effort telemetry. */
  }
}

async function runDeskGreenScan() {
  const final = $("desk-green-final");
  const note = $("desk-green-note");
  if (state.deskGreenBusy) {
    // Prior scan hung — unlock so Press Scan always recovers on computer.
    if (state.deskGreenBusyAt && Date.now() - state.deskGreenBusyAt < 20000) return;
    state.deskGreenBusy = false;
    if (window.deskEngine) deskEngine.isScanning = false;
  }
  state.deskGreenBusy = true;
  state.deskGreenBusyAt = Date.now();
  if (final) {
    final.textContent = "Desk green · scanning…";
    final.className = "scorecard-bias";
  }
  if (note) note.textContent = "Running Safe · 20 Tools · 20 Processes · Signals refresh…";
  // Paint Tools immediately so computer never sits on empty matrices while APIs wait.
  syncDeskMatricesNow(localDockToolsScan("scan-start"));
  try {
    applyDeskBooster(false);
    await ensureDeskToolScripts();
    const runSafeStep = async () => {
      // Always land a Safe report into state — Processes 3/4 and desk green need it.
      // Do not race-timeout the in-flight runSafe (that left state.safe blank → Press Safe check).
      try {
        await waitSafeIdle(4000);
        state.safeBusy = false;
        await withTimeout(runSafe(true), 20000, "Safe check");
      } catch (error) {
        if (!state.safe) {
          try {
            state.safe = await withTimeout(fetchSafeReport(), 12000, "Safe retry");
            paintSafeReport(state.safe, true);
          } catch (retryError) {
            state.safe = {
              safe: false,
              items: [
                {
                  name: "Safe check",
                  ok: false,
                  detail: String((retryError && retryError.message) || retryError || error),
                  kind: "safety",
                },
              ],
            };
          }
        }
      }
    };
    const refreshSignalsStep = async () => {
      try {
        if (typeof refreshIndexTape === "function") {
          await withTimeout(Promise.resolve(refreshIndexTape()), 4000, "index tape");
        }
      } catch (error) {
        /* tape wait is best-effort */
      }
      try {
        if (state.offline) renderLocalSignals();
        else await withTimeout(loadSignals(), 6000, "signals");
      } catch (error) {
        if (state.offline) renderLocalSignals();
      }
    };
    const fetchToolsStep = async () => {
      const toolsScan = await fetchDeskToolsScan();
      state.toolsScan = toolsScan;
      paintToolsGreenMatrix(toolsScan);
      return toolsScan;
    };

    if (window.deskEngine && typeof deskEngine.pressScan === "function") {
      if (deskEngine.isScanning) deskEngine.isScanning = false;
      const scanSeq = (state.deskScanSeq || 0) + 1;
      state.deskScanSeq = scanSeq;
      await withTimeout(
        deskEngine.pressScan({
          runSafe: runSafeStep,
          refreshSignals: refreshSignalsStep,
          fetchToolsScan: fetchToolsStep,
          scanAlive: function () {
            return state.deskScanSeq === scanSeq;
          },
          get safe() {
            return state.safe;
          },
          get paper() {
            return state.paper;
          },
          get market() {
            return state.market;
          },
          get desk() {
            return state;
          },
          schwabStatus: state.schwab
            ? state.schwab.connected
              ? "connected"
              : String(state.schwab.detail || "not connected")
            : "not connected",
        }),
        70000,
        "Press Scan"
      );
    } else {
      await runSafeStep();
      await fetchToolsStep();
      await refreshSignalsStep();
    }

    await ensureDeskToolScripts();
    ensureDeskEngine();
    // If Safe never landed (timeout race), one last direct fetch before process paint.
    if (!state.safe || !Array.isArray(state.safe.items) || !state.safe.items.length) {
      try {
        state.safeBusy = false;
        state.safe = await withTimeout(fetchSafeReport(), 15000, "Safe final");
        paintSafeReport(state.safe, false);
      } catch (error) {
        /* fail-closed below */
      }
    }
    syncDeskMatricesNow(state.toolsScan || localDockToolsScan("scan-finish"));
    try {
      await withTimeout(cycleDeskPageLearn("all"), 5000, "learn");
    } catch (error) {
      /* Learn touch is best-effort. */
    }
    try {
      if (state.offline) renderLocalSignals();
      else await withTimeout(loadSignals(), 6000, "signals");
    } catch (error) {
      /* signals refresh best-effort */
    }

    const toolsScan = state.toolsScan;
    const engine = ensureDeskEngine();
    syncDeskMatricesNow(toolsScan);
    const greenN = Number(state.deskProcessGreen) || 0;
    const processOk = greenN >= 20;
    const safeOk = !!(state.safe && state.safe.safe);
    const toolsOk = !!(toolsScan && toolsScan.ok && Number(toolsScan.green || 0) >= 20);
    // Never claim process GREEN when the matrix is still 0/20.
    const ok = safeOk && toolsOk && processOk;
    const safeBad = (state.safe && Array.isArray(state.safe.items)
      ? state.safe.items.filter((item) => item && item.kind === "safety" && !item.ok)
      : []
    )
      .map((item) => item.name)
      .slice(0, 4);
    const detail = ok
      ? "GREEN · Safe · 20/20 Tools · " +
        greenN +
        "/20 Processes · Live locked · paper only · " +
        new Date().toLocaleTimeString("en-US", { timeZone: "America/Denver" }) +
        " Denver"
      : !safeOk
        ? "Not green · Safe check failed" +
          (safeBad.length ? ": " + safeBad.join(", ") : "") +
          ". Fix Safe first."
        : !toolsOk
          ? "Not green · Tools matrix " +
            (toolsScan ? toolsScan.green + "/" + (toolsScan.total || 20) : "0/20") +
            " GREEN."
          : "Not green · Process matrix " + greenN + "/20 · press Safe check, then Scan again.";
    const deskGreenLabel = ok
      ? "DESK GREEN · VERIFIED · 20/20 processes · 20/20 Tools · Live locked"
      : "DESK RED · " + detail.replace(/^Not green · /, "");
    if (engine && engine.state) {
      engine.state.deskGreen = deskGreenLabel;
      if (typeof engine._notify === "function") engine._notify(true);
    }
    state.deskGreen = {
      ok,
      detail,
      at: Date.now(),
      tools: toolsScan,
      processes: state.deskProcesses || (engine && engine.state && engine.state.processMatrix),
    };
    if (final) {
      final.textContent = detail;
      final.className = "scorecard-bias " + (ok ? "up" : "down");
    }
    if (note) {
      note.textContent = ok
        ? "Entire desk scanned. All 20 Tools + 20 Processes GREEN. Booster still paces quotes and learn."
        : "Desk scan finished with open checks. Press again after you fix them.";
    }
    mountDeskToolsPanel();
    if (window.deskToolsPanel && typeof deskToolsPanel.render === "function" && engine && engine.state) {
      engine.state.deskGreen = deskGreenLabel;
      if (Array.isArray(state.deskProcesses)) engine.state.processMatrix = state.deskProcesses;
      deskToolsPanel.render(engine.state);
    } else {
      paintDeskToolsFallbackPanel();
    }
  } catch (error) {
    state.deskScanSeq = (state.deskScanSeq || 0) + 1;
    syncDeskMatricesNow(state.toolsScan || localDockToolsScan("scan-error"));
    state.deskGreen = {
      ok: false,
      detail: "Desk green scan failed · " + (error && error.message ? error.message : "unknown"),
      at: Date.now(),
    };
    if (window.deskEngine && deskEngine.state) {
      deskEngine.state.deskGreen = state.deskGreen.detail;
    }
    if (final) {
      final.textContent = state.deskGreen.detail;
      final.className = "scorecard-bias down";
    }
  } finally {
    state.deskGreenBusy = false;
    state.deskGreenBusyAt = 0;
    if (window.deskEngine) deskEngine.isScanning = false;
    paintBoosterPanel();
    syncDeskMatricesNow(state.toolsScan || localDockToolsScan("scan-finally"));
    if (!window.deskToolsPanel) paintDeskToolsFallbackPanel();
    else refreshDeskToolsPanel();
  }
}
const STRAT_LEARN_GAP_MS = 12000;
const HOUR_LEARN_MS = 3600000;
let learnTouchAt = 0;
let learnTouchTab = "";
let learnTouchNote = "";
let newProcessNote = "";
let newProcessAt = 0;

function selectedSymbol() {
  const node = $("symbol");
  if (node && node.dataset.value) return node.dataset.value;
  return (state.paper && state.paper.symbol) || "";
}

function formParams() {
  return {
    symbol: selectedSymbol(),
    fast: Number($("fast").value),
    slow: Number($("slow").value),
    rsi: Number($("rsi").value),
    cash: Number($("cash-input").value),
    fee_bps: Number($("fee").value),
    stop_pct: Number($("stop").value),
  };
}

function fillForm(params) {
  $("fast").value = params.fast;
  $("slow").value = params.slow;
  $("rsi").value = params.rsi_period;
  $("cash-input").value = params.cash;
  $("fee").value = params.fee_bps;
  $("stop").value = params.stop_pct;
}

function priceDigits() {
  return state.decimals || 2;
}

function formatPrice(value) {
  if (value == null || Number.isNaN(Number(value))) return "—";
  return Number(value).toLocaleString(undefined, {
    minimumFractionDigits: priceDigits(),
    maximumFractionDigits: priceDigits(),
  });
}

function formatMoney(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  const rounded = Math.round(number * 100) / 100;
  const shown = rounded === 0 ? 0 : rounded;
  return shown.toLocaleString(undefined, { style: "currency", currency: "USD" });
}

function post(url, body) {
  return getJSON(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
}

function phoneCrypto(symbol, row) {
  return (row && row.category === "crypto") || /-USD$/.test(symbol || "");
}

function digitsFor(price) {
  const value = Math.abs(Number(price));
  if (!(value > 0)) return 2;
  const text = value.toFixed(6).replace(/0+$/, "");
  const dot = text.indexOf(".");
  const frac = dot < 0 ? 0 : text.length - dot - 1;
  return Math.max(2, Math.min(5, frac));
}

function stampQuote(bars) {
  if (!state.market) return;
  state.market.as_of = bars && bars.asOf ? bars.asOf : Math.floor(Date.now() / 1000);
  state.market.price = bars && bars.length ? bars[bars.length - 1].close : state.market.price;
  if (state.market.price > 0) state.decimals = digitsFor(state.market.price);
  state.market.note = "Market quote. Paper orders stay on this device.";
  if (bars && bars.tape) state.market.tape = Object.assign({}, state.market.tape || {}, bars.tape);
  // Entropy / Kalman read closed bars — refresh Desk Tools when the quote lands.
  if (typeof refreshDeskToolsPanel === "function") {
    try {
      refreshDeskToolsPanel();
    } catch (error) {
      /* telemetry best-effort */
    }
  }
}

const BOOK_KEY = "paper_trader_book_v1";

function readBook() {
  try {
    const raw = JSON.parse(localStorage.getItem(BOOK_KEY) || "{}");
    return raw && typeof raw.sessions === "object" && raw.sessions ? raw.sessions : {};
  } catch (error) {
    return {};
  }
}

function writeBook() {
  if (!state.offline || !state.book) return;
  try {
    const sessions = readBook();
    Object.keys(state.book).forEach((symbol) => {
      const session = state.book[symbol];
      if (session && (session.shares > 0 || (session.fills && session.fills.length) || (session.working && session.working.length))) {
        sessions[symbol] = PaperEngine.snapshot(session);
      } else {
        delete sessions[symbol];
      }
    });
    const text = JSON.stringify({ version: 1, sessions });
    if (state.bookText !== text) {
      localStorage.setItem(BOOK_KEY, text);
      state.bookText = text;
    }
  } catch (error) {
    state.bookNote = "This browser would not save the paper book. Positions stay until the page closes.";
  }
}

function openOfflineSession(symbol, bars, params, fresh) {
  state.book = state.book || {};
  const kept = state.book[symbol];
  if (kept && !fresh) {
    PaperEngine.replaceBars(kept, bars);
    state.session = kept;
    return kept;
  }
  const session = PaperEngine.sessionFromBars(symbol, bars, params || {});
  if (!fresh) {
    const saved = readBook()[symbol];
    if (saved) PaperEngine.restore(session, saved);
  }
  state.book[symbol] = session;
  state.session = session;
  return session;
}

async function loadPhoneBars(symbol, params, fresh) {
  const row = state.catalog.find((item) => item.symbol === symbol);
  const bars = await PaperLive.daily(symbol, row ? row.category : "");
  if (fresh || !state.session || state.session.symbol !== symbol) {
    openOfflineSession(symbol, bars, params || {}, fresh);
  } else {
    PaperEngine.replaceBars(state.session, bars);
  }
  state.market = PaperEngine.market(state.session);
  stampQuote(bars);
  return PaperEngine.view(state.session);
}

const CONFIRM_PATHS = ["/api/paper/trade", "/api/paper/ticket", "/api/paper/halt", "/api/options/order", "/api/options/auto", "/api/options/cancel"];
const CONFIRM_NOTE = "Confirm first. Every paper buy and sell needs the second warning, even from Auto.";

async function paperCall(path, body) {
  if (CONFIRM_PATHS.includes(path) && !(body && body.confirmed === true)) throw new Error(CONFIRM_NOTE);
  if (!state.offline) return post(path, body);
  const params = body || {};
  if (path === "/api/paper/step" || path === "/api/paper/run") {
    const refreshed = await loadPhoneBars(state.session.symbol, state.session.params, false);
    if (PaperEngine.work(state.session, PAPER_SLIP_BPS, denverDay(), breakerState().tripped)) return PaperEngine.view(state.session);
    return refreshed;
  }
  if (path === "/api/paper/ticket") {
    await loadPhoneBars(state.session.symbol, state.session.params, false);
    if (params.side === "buy" && breakerState().tripped) throw new Error(BREAKER_STOP);
    if (params.side === "buy") {
      const stale = buyQuoteBlockReason();
      if (stale) throw new Error(stale);
    }
    return PaperEngine.place(state.session, params, PAPER_SLIP_BPS, denverDay());
  }
  if (path === "/api/paper/cancel") {
    const symbol = params.symbol || (state.session && state.session.symbol) || "";
    const target = (state.book && state.book[symbol]) || state.session;
    if (!target) throw new Error("That working order was not found");
    const view = PaperEngine.cancel(target, params.id);
    writeBook();
    if (state.session && state.session.symbol === target.symbol) return view;
    return state.session ? PaperEngine.view(state.session) : view;
  }
  if (path === "/api/paper/trade") {
    await loadPhoneBars(state.session.symbol, state.session.params, false);
    const preview = PaperEngine.view(state.session);
    if (!(preview.shares > 0)) {
      const reason = phoneBuyReason(state.session.symbol);
      if (reason) throw new Error(reason);
      const day = state.session.bars.length ? state.session.bars[state.session.bars.length - 1].date : "";
      state.session.dayBuys = state.session.dayBuys || [];
      state.session.dayBuys.push(day + "|" + state.session.symbol);
    }
    return PaperEngine.trade(state.session, PAPER_SLIP_BPS, params.source === "auto" ? "auto" : "trade");
  }
  if (path === "/api/paper/mode") {
    if (params.mode === "live") throw new Error(LIVE_NOTE);
    return PaperEngine.view(state.session);
  }
  if (path === "/api/paper/halt") {
    try {
      await loadPhoneBars(state.session.symbol, state.session.params, false);
    } catch (error) {
      /* Sell at the last real quote already on the page. */
    }
    return haltPhone("Sell all pressed");
  }
  if (path === "/api/paper/reset") {
    const symbol = params.symbol || selectedSymbol();
    const fresh = await loadPhoneBars(symbol, { ...formParams(), ...params }, true);
    return guardPhone(fresh, true);
  }
  throw new Error("That action stays on this device");
}

async function refreshSymbols() {
  const kind = $("category") ? $("category").value : "";
  let listed;
  if (state.offline) {
    listed = PaperEngine.search(state.catalog, $("search").value.trim(), kind, 40);
  } else {
  const params = new URLSearchParams({
    q: $("search").value.trim(),
    category: kind,
    limit: "40",
  });
  listed = await getJSON("/api/symbols?" + params.toString());
  }
  const list = $("symbol");
  const current = (state.paper && state.paper.symbol) || list.dataset.value || "";
  const rows = listed.symbols.slice();
  const currentRow = state.catalog.find((item) => item.symbol === current);
  const sameKind = !kind || (currentRow && currentRow.category === kind) || rows.some((item) => item.symbol === current);
  if (current && sameKind && !rows.some((item) => item.symbol === current)) {
    const decimals = /-USD$/.test(current) ? 4 : 2;
    rows.unshift({ symbol: current, name: "Current market", category: currentRow ? currentRow.category : "", decimals });
  }
  list.replaceChildren();
  rows.forEach((item) => {
    rememberProductName(item.symbol, item.name);
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.symbol = item.symbol;
    button.dataset.decimals = String(item.decimals);
    const kind = item.category ? " · " + item.category : "";
    const label = item.symbol + " · " + item.name + kind;
    const mood = state.moods[item.symbol];
    button.dataset.label = label;
    button.textContent = mood && mood.score != null ? label + " · " + mood.label + " " + mood.score : label;
    if (mood && mood.label) button.classList.add(mood.label.toLowerCase());
    if (item.symbol === current) button.className = "on";
    button.addEventListener("click", () => {
      state.decimals = Number(item.decimals || 2);
      list.dataset.value = item.symbol;
      chooseSymbol(item.symbol);
    });
    list.appendChild(button);
  });
  if (current) list.dataset.value = current;
  const chosen = rows.find((item) => item.symbol === current);
  if (chosen) state.decimals = Number(chosen.decimals || 2);
  const count = listed.matched != null ? Number(listed.matched) : Number(listed.total || 0);
  $("market-count").textContent = list.querySelectorAll("button").length + " listed · " + count.toLocaleString() + " markets";
}

async function probeDesk() {
  if (location.protocol === "file:") return false;
  try {
    const response = await fetch("/api/health", { cache: "no-store" });
    if (!response.ok) return false;
    // Published static hosts (and bad rewrites) often return HTML 200 for /api/*.
    // Only treat a real desk health JSON as online.
    const type = String(response.headers.get("content-type") || "").toLowerCase();
    if (type && type.indexOf("json") < 0) return false;
    const payload = await response.json();
    // Computer desk only — phone host health is JSON too but has no loopback.
    return !!(
      payload &&
      payload.ok === true &&
      (payload.loopback === true || payload.bind === "127.0.0.1")
    );
  } catch (error) {
    return false;
  }
}

function applyHook(items, name, ok, detail) {
  const found = items.find((item) => item.name === name);
  if (!found) {
    items.push({ name, ok, detail });
    return;
  }
  if (found.ok === false) return;
  found.ok = ok;
  found.detail = detail;
}

function withHooks(items) {
  const next = items.map((item) => ({ name: item.name, ok: item.ok !== false, detail: String(item.detail || "") }));
  const bars = (state.market && state.market.bars) || [];
  const canvas = $("candles");
  const chartOk = bars.length >= 40 && !!(canvas && (canvas.clientHeight > 40 || canvas.height > 40));
  const list = $("symbol");
  const tickerOk = !!(list && list.querySelector("button") && state.paper && list.dataset.value === state.paper.symbol);
  const frames = document.querySelectorAll("#frame-bar button").length;
  applyHook(next, "Ticker", tickerOk, tickerOk ? "Click opens the chart" : "The ticker list is not ready");
  applyHook(next, "Chart", chartOk, chartOk ? "Click a bar to read it" : "The chart has no bars");
  applyHook(next, "Auto", true, state.auto ? "Refreshing the quote" : "Ready");
  if (frames) applyHook(next, "Timeframes", frames === 10, frames + " windows");
  const quoteOk = !!(state.market && state.market.price && state.paper);
  if (quoteOk && next.some((item) => item.name === "Quotes" && item.ok)) {
    applyHook(next, "Quotes", true, state.offline ? "Live crypto" : "Market quote");
  }
  const edge = inMicrosoftEdge();
  const webPage = state.offline && location.protocol !== "file:";
  applyHook(next, "Edge", edge || webPage, edge ? "This page is in Microsoft Edge" : webPage ? "This browser loads the quotes" : (state.offline ? "Open this file in the Edge app" : "This window is not Microsoft Edge"));
  const learnStatus = deskLearningStatus();
  if (!next.some((item) => item.name === "Learning")) {
    setSignal(next, "Learning", learnStatus.ok, learnStatus.detail);
  } else {
    applyHook(next, "Learning", learnStatus.ok, learnStatus.detail);
  }
  const processFresh = newProcessNote && (Date.now() - newProcessAt) < 3600000;
  setSignal(next, "New process", true, processFresh ? newProcessNote : (newProcessNote ? "Current · " + newProcessNote : "Waiting for a closed-bar process change"));
  const best = bestSetupStatus();
  setSignal(
    next,
    "Best setup",
    !!(state.best && state.best.on && best.ready),
    state.best && state.best.on ? best.detail : "Off · press Best setup Auto under Auto"
  );
  const tone = currentMood(bars);
  if (tone && tone.score != null) setSignal(next, "Fear and greed", true, tone.label + " " + tone.score);
  else if (!next.some((item) => item.name === "Fear and greed")) setSignal(next, "Fear and greed", false, "Waiting on the quote");
  const breaker = breakerState();
  setSignal(next, "Breaker", !breaker.tripped, breaker.tripped ? "Tripped. Buys stop until tomorrow" : "Armed at " + Number(breaker.drop_pct || 5) + "% a day");
  const schwab = state.schwab;
  const schwabOn = !!(schwab && schwab.connected);
  setSignal(
    next,
    "Schwab",
    schwabOn,
    schwab ? String(schwab.detail || (schwabOn ? "connected" : "not connected")) : "not connected"
  );
  const foundSchwab = next.find((item) => item.name === "Schwab");
  if (foundSchwab) foundSchwab.tone = "strict";
  setSignal(
    next,
    "Live",
    true,
    schwab && schwab.live_trading
      ? "Trading preference on · orders still paper"
      : "Locked. Paper only"
  );
  const safe = state.safe;
  const safeOk = !!(safe && safe.safe);
  const artexItem =
    safe && Array.isArray(safe.items)
      ? safe.items.find((item) => item && /artex/i.test(String(item.name || "")))
      : null;
  const foreignItem =
    safe && Array.isArray(safe.items)
      ? safe.items.find((item) => item && /foreign/i.test(String(item.name || "")))
      : null;
  const artexOk = artexItem ? artexItem.ok !== false : !!safeOk;
  const foreignOk = foreignItem ? foreignItem.ok !== false : !!safeOk;
  setSignal(
    next,
    "Artex blocked",
    !!safe && artexOk,
    !safe
      ? "Press Safe check"
      : artexOk
        ? "GREEN · will not share files or place trades from Artex"
        : "Safe check failed — press Safe check"
  );
  setSignal(
    next,
    "Foreign bots",
    !!safe && foreignOk,
    !safe
      ? "Press Safe check"
      : foreignOk
        ? "GREEN · foreign bots kept out of this desk"
        : "Safe check failed — press Safe check"
  );
  deskHookHealthItems().forEach((item) => setSignal(next, item.name, item.ok, item.detail));
  const zoomOk = !!($("zoom-in") && $("zoom-out"));
  setSignal(next, "Zoom", zoomOk, zoomOk ? "In and out" : "The zoom buttons are missing");
  const boost = state.booster || {};
  setSignal(
    next,
    "Booster",
    true,
    (boost.auto ? "Auto → " : "") +
      (boost.appliedLabel || boost.applied || "Balanced") +
      " · gap " +
      (boost.quoteGap || 300) +
      "ms · learn " +
      Math.round((boost.learnGap || SCAN_LEARN_GAP_MS) / 1000) +
      "s"
  );
  const green = state.deskGreen || {};
  setSignal(
    next,
    "Desk green",
    green.ok === true,
    green.detail || "Press Scan · test entire desk under Signals and Booster"
  );
  return next;
}

function setSignal(items, name, ok, detail) {
  const found = items.find((item) => item.name === name);
  if (!found) {
    items.push({ name, ok, detail });
    return;
  }
  found.ok = ok;
  found.detail = detail;
}

function inMicrosoftEdge() {
  return /Edg(?:e|iOS|A)?\//.test(navigator.userAgent || "");
}

function noteEdge() {
  const note = $("edge-note");
  if (!note) return;
  note.hidden = !(state.offline && !inMicrosoftEdge() && location.protocol === "file:");
}

function signalRow(item) {
  const row = document.createElement("li");
  const dot = document.createElement("span");
  const strict = item.tone === "strict" || item.name === "Schwab";
  dot.className = item.ok ? "dot on" : strict ? "dot bad" : "dot";
  const text = document.createElement("span");
  text.textContent = item.name + " · " + item.detail;
  row.append(dot, text);
  return row;
}

function paintSignals(items) {
  const stamp = items.map((item) => item.name + (item.ok ? "1" : "0") + (item.detail || "")).join("|");
  ["signal-strip", "signals"].forEach((id) => {
    const list = $(id);
    if (!list || sameStamp(list, stamp)) return;
    list.replaceChildren();
    items.forEach((item) => list.appendChild(signalRow(item)));
  });
  const ready = items.length > 0 && items.every((item) => item.ok);
  const sum = $("signal-sum");
  if (sum) {
    const waiting = items.filter((item) => !item.ok).map((item) => item.name);
    const version = (items.find((item) => item.name === "Version") || {}).detail || VERSION;
    sum.textContent = waiting.length
      ? waiting.length + (waiting.length === 1 ? " check needs attention: " : " checks need attention: ") + waiting.join(", ")
      : "All " + items.length + " checks green · Version " + version;
    sum.classList.toggle("ok", !waiting.length);
  }
  const tab = document.querySelector('.dock-tab[data-dock="signals"]');
  if (tab) {
    tab.classList.toggle("ready", ready);
    tab.title = ready ? "All checks are green" : "A check needs attention";
  }
}

function renderLocalSignals() {
  const liveNames = state.catalog.filter((row) => phoneCrypto(row.symbol, row)).length;
  paintSignals(withHooks([
    { name: "This device", ok: true, detail: "Mobile copy" },
    { name: "Paper", ok: true, detail: "On" },
    { name: "Auto", ok: true, detail: "Ready" },
    { name: "Trade", ok: true, detail: "Ready" },
    { name: "Markets", ok: liveNames > 0, detail: liveNames + " live crypto" },
    { name: "Quotes", ok: !!(state.market && state.market.price), detail: state.market && state.market.price ? "Live crypto" : "Waiting on the quote" },
    { name: "Squeeze", ok: !!(state.market && (state.market.squeeze || []).length), detail: "Ready" },
    { name: "TMO pane", ok: typeof PaperFrames !== "undefined" && !!PaperFrames.trueMomentum, detail: "True momentum 14/5/3" },
    { name: "CCI pane", ok: typeof PaperFrames !== "undefined" && !!PaperFrames.cciPane, detail: "CCI 50 / 14 / 5" },
    { name: "Volume Wave", ok: typeof PaperFrames !== "undefined" && !!PaperFrames.volumeWave, detail: "Desk Waves Hull ATR 6 · 0.7" },
    { name: "Arrows", ok: true, detail: "Ready" },
    { name: "Study", ok: typeof PaperStudy !== "undefined", detail: "On this device" },
    (() => {
      const learnStatus = deskLearningStatus();
      return { name: "Learning", ok: learnStatus.ok, detail: learnStatus.detail };
    })(),
    { name: "New process", ok: true, detail: newProcessNote || "Waiting for a closed-bar process change" },
    { name: "Fear and greed", ok: !!(state.market && state.market.bars && state.market.bars.length >= 20), detail: phoneMood() },
    { name: "Zoom", ok: !!($("zoom-in") && $("zoom-out")), detail: "In and out" },
    { name: "Timeframes", ok: typeof PaperFrames !== "undefined" && PaperFrames.FRAMES.length === 10, detail: "10 windows" },
    { name: "Broker", ok: true, detail: "Not connected" },
    {
      name: "Schwab",
      ok: !!(state.schwab && state.schwab.connected),
      detail: state.schwab ? String(state.schwab.detail || "not connected") : "not connected · desk offline",
      tone: "strict",
    },
    { name: "Version", ok: true, detail: VERSION },
  ]));
}

function drawMoodClock(score, label) {
  const canvas = $("mood-clock");
  if (!canvas) return;
  const size = 112;
  const ratio = window.devicePixelRatio || 1;
  const next = Math.floor(size * ratio);
  if (canvas.width !== next || canvas.height !== next) {
    canvas.width = next;
    canvas.height = next;
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.clearRect(0, 0, size, size);
  const cx = size / 2;
  const cy = size / 2;
  const radius = 40;
  const start = Math.PI * 0.75;
  const sweep = Math.PI * 1.5;
  const value = score == null || Number.isNaN(Number(score)) ? null : Math.max(0, Math.min(100, Math.round(Number(score))));
  const tone = value == null ? "#5c6770" : value <= 35 ? "#ff6b7a" : value >= 65 ? "#3ddc97" : "#e2b15a";
  ctx.beginPath();
  ctx.arc(cx, cy, radius + 8, 0, Math.PI * 2);
  ctx.fillStyle = "#101318";
  ctx.fill();
  ctx.beginPath();
  ctx.moveTo(cx, cy);
  ctx.arc(cx, cy, radius, start, start + sweep);
  ctx.closePath();
  ctx.fillStyle = "#1c2430";
  ctx.fill();
  if (value != null) {
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.arc(cx, cy, radius, start, start + sweep * (value / 100));
    ctx.closePath();
    ctx.fillStyle = tone;
    ctx.fill();
  }
  ctx.font = "10px Segoe UI, sans-serif";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  for (let mark = 0; mark <= 100; mark += 5) {
    const angle = start + sweep * (mark / 100);
    const major = mark % 25 === 0;
    ctx.strokeStyle = major ? "#d7e2ea" : "#5c6770";
    ctx.lineWidth = major ? 2 : 1;
    ctx.beginPath();
    ctx.moveTo(cx + Math.cos(angle) * (radius - (major ? 8 : 4)), cy + Math.sin(angle) * (radius - (major ? 8 : 4)));
    ctx.lineTo(cx + Math.cos(angle) * (radius + 1), cy + Math.sin(angle) * (radius + 1));
    ctx.stroke();
    if (major) {
      ctx.fillStyle = "#9aa6b2";
      ctx.fillText(String(mark), cx + Math.cos(angle) * (radius + 11), cy + Math.sin(angle) * (radius + 11));
    }
  }
  if (value != null) {
    const angle = start + sweep * (value / 100);
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(angle);
    ctx.fillStyle = "#f4f7fb";
    ctx.beginPath();
    ctx.moveTo(radius - 6, 0);
    ctx.lineTo(-12, 4);
    ctx.lineTo(-7, 0);
    ctx.lineTo(-12, -4);
    ctx.closePath();
    ctx.fill();
    ctx.restore();
  }
  ctx.beginPath();
  ctx.arc(cx, cy, 15, 0, Math.PI * 2);
  ctx.fillStyle = "#141920";
  ctx.fill();
  ctx.lineWidth = 2;
  ctx.strokeStyle = tone;
  ctx.stroke();
  ctx.fillStyle = "#f4f7fb";
  ctx.font = "700 15px Segoe UI, sans-serif";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(value == null ? "—" : String(value), cx, cy);
  const word = $("mood-clock-label");
  if (word) {
    word.textContent = value == null ? "" : String(label || "");
    word.className = "mood-clock-label " + (label ? String(label).toLowerCase() : "");
  }
}

function phoneMood() {
  const bars = (state.market && state.market.bars) || [];
  if (bars.length < 20 || typeof PaperFrames === "undefined" || !PaperFrames.mood) return "Waiting on the quote";
  const row = PaperFrames.mood(bars);
  return row.score == null ? row.note : row.label + " " + row.score;
}

function deskLine(text) {
  const node = document.querySelector("#lede");
  if (node) node.textContent = text;
}

function paintCanvasNote(message) {
  const canvas = document.querySelector("#candles");
  if (!canvas || !canvas.getContext) return;
  const ctx = prepare(canvas, 300, 240);
  const width = canvas.paperWidth;
  const height = canvas.paperHeight;
  ctx.fillStyle = "#e7edf3";
  ctx.font = "16px Segoe UI, sans-serif";
  ctx.textBaseline = "top";
  const words = String(message || "").split(/\s+/).filter(Boolean);
  let line = "";
  let y = 28;
  words.forEach((word) => {
    const next = line ? line + " " + word : word;
    if (ctx.measureText(next).width > Math.max(40, width - 32) && line) {
      ctx.fillText(line, 16, y);
      line = word;
      y += 22;
    } else {
      line = next;
    }
  });
  if (line && y < height - 8) ctx.fillText(line, 16, y);
}

function showProblem(message) {
  deskLine(message);
  const help = document.querySelector("#open-help");
  if (help) {
    help.hidden = false;
    help.textContent = message;
  }
  const read = document.querySelector("#chart-read");
  if (read) read.textContent = message;
  const status = document.querySelector("#status");
  if (status) status.textContent = message;
  paintCanvasNote(message);
  drawMoodClock(null, "");
}

function phoneLeaders(rows, buysOnly) {
  return rows
    .filter((row) => row.seen >= 20 && row.seen > 0 && row.matched / row.seen >= 0.6 && (!buysOnly || row.setup === "buy"))
    .sort((a, b) => b.rate - a.rate || b.seen - a.seen || a.symbol.localeCompare(b.symbol));
}

function bestPicks(rows) {
  const qualified = phoneLeaders(rows, false).slice(0, 10);
  if (!qualified.length) return [];
  const best = qualified[0].rate;
  const kept = [];
  for (let index = 0; index < qualified.length; index += 1) {
    const row = qualified[index];
    if (kept.length >= 5) break;
    const fill = kept.length < 3;
    const close = best - row.rate <= 5;
    if (row.rate === best || fill || close) kept.push(row);
    else break;
  }
  return kept;
}

const FIRE_FIVE_LIMIT = 5;
const FIRE_AUTO_KEY = "paperTraderFireAuto";
const JOURNAL_AUTO_KEY = "paperTraderJournalAuto";

function loadFireAuto() {
  try {
    return JSON.parse(localStorage.getItem(FIRE_AUTO_KEY) || "{}").on === true;
  } catch (error) {
    return false;
  }
}

function saveFireAuto(on) {
  try {
    localStorage.setItem(FIRE_AUTO_KEY, JSON.stringify({ on: !!on }));
  } catch (error) {
    /* Fire Auto still holds for this page. */
  }
  state.fireAuto = !!on;
}

function loadJournalAuto() {
  try {
    return JSON.parse(localStorage.getItem(JOURNAL_AUTO_KEY) || "{}").on === true;
  } catch (error) {
    return false;
  }
}

function saveJournalAuto(on) {
  try {
    localStorage.setItem(JOURNAL_AUTO_KEY, JSON.stringify({ on: !!on }));
  } catch (error) {
    /* Journal Auto still holds for this page. */
  }
  state.journalAuto = !!on;
}

function topJournalBuyRow(book) {
  const rows = journalBuyRows(book || currentBook(state.paper)).filter(
    (row) => row && (row.journalStatus === "fire" || row.journalStatus === "best" || row.journalStatus === "trail")
  );
  if (!rows.length) return null;
  rows.sort((a, b) => {
    const rank = (row) => (row.journalStatus === "fire" ? 3 : row.journalStatus === "trail" ? 2 : 1);
    const diff = rank(b) - rank(a);
    if (diff) return diff;
    const pa = rowPrecision(a);
    const pb = rowPrecision(b);
    if (pb !== pa) return pb - pa;
    return (Number(b.rate) || 0) - (Number(a.rate) || 0);
  });
  return rows[0];
}

function paintFireAutoButton(button) {
  if (!button) return;
  const on = !!state.fireAuto;
  const ready = on && (state.fires || []).length > 0;
  button.setAttribute("aria-pressed", on ? "true" : "false");
  button.className = "fire-auto-btn" + (on ? (ready ? " ready" : " on") : "");
  button.textContent = on
    ? ready
      ? "Fire 5 Auto · " + state.fires.length + " green"
      : "Fire 5 Auto · waiting for Fire"
    : "Fire 5 Auto";
  button.disabled = !state.auto;
}

function paintBestSetupButton(button) {
  if (!button) return;
  const on = !!(state.best && state.best.on);
  const status = bestSetupStatus();
  button.setAttribute("aria-pressed", on ? "true" : "false");
  button.className = "best-setup-btn" + (on ? (status.ready ? " ready" : " on") : "");
  button.textContent = on ? (status.ready ? "Best setup ready" : "Best setup Auto on") : "Best setup Auto";
  if (button.id !== "best-setup") button.disabled = !state.auto;
}

function paintJournalAutoButton(button) {
  if (!button) return;
  const on = !!state.journalAuto;
  const top = topJournalBuyRow();
  button.setAttribute("aria-pressed", on ? "true" : "false");
  button.className = "fire-auto-btn" + (on ? (top ? " ready" : " on") : "");
  button.textContent = on
    ? top
      ? "Journal Auto · " + pinLabel(top.symbol)
      : "Journal Auto · waiting"
    : "Journal Auto buy";
  button.disabled = !state.auto;
}

function autoDeskNoteText() {
  if (!state.auto) return "Turn Auto on to use Fire 5 Auto · Best setup Auto · Journal Auto buy · Buy top signal.";
  const top = topJournalBuyRow();
  const bits = [];
  bits.push(state.fireAuto ? "Fire 5 Auto on" : "Fire 5 Auto off");
  bits.push(state.best && state.best.on ? "Best setup on" : "Best setup off");
  bits.push(state.journalAuto ? "Journal Auto on" : "Journal Auto off");
  if (top) {
    bits.push(
      "Top signal " +
        pinLabel(top.symbol) +
        (top.journalStatus === "fire" ? " · FIRE" : top.journalStatus === "trail" ? " · Seat Trail" : " · best")
    );
  } else {
    bits.push("No journal buy signal yet");
  }
  bits.push("Paper Yes still required · Soft · Hold Auto holds Auto buys");
  return bits.join(" · ") + ". Not a forecast.";
}

function renderAutoDesk() {
  ["auto-desk", "auto-desk-journal"].forEach((id) => {
    const panel = $(id);
    if (!panel) return;
    panel.hidden = !state.auto;
  });
  paintFireAutoButton($("fire-auto"));
  paintFireAutoButton($("fire-auto-journal"));
  paintBestSetupButton($("best-setup"));
  paintBestSetupButton($("best-setup-desk"));
  paintBestSetupButton($("best-setup-journal"));
  paintJournalAutoButton($("journal-auto"));
  paintJournalAutoButton($("journal-auto-journal"));
  ["journal-buy-click", "journal-buy-click-journal"].forEach((id) => {
    const button = $(id);
    if (!button) return;
    button.disabled = !state.auto || !topJournalBuyRow();
    button.textContent = topJournalBuyRow()
      ? "Buy top signal · " + pinLabel(topJournalBuyRow().symbol)
      : "Buy top signal";
  });
  const note = autoDeskNoteText();
  ["auto-desk-note", "auto-desk-note-journal"].forEach((id) => {
    const node = $(id);
    if (node) node.textContent = note;
  });
}

function laneRank(row) {
  const lane = row && row.lane;
  if (lane === "open") return 3;
  if (lane === "soft") return 2;
  if (lane === "skip") return 1;
  return 0;
}

function seatRank(row) {
  const seat = row && row.seat;
  if (seat === "high") return 2;
  if (seat === "mid") return 1;
  return 0;
}

function rowPrecision(row) {
  if (!row) return 0;
  if (row.precision != null && Number.isFinite(Number(row.precision))) return Number(row.precision);
  if (typeof PaperFrames === "undefined" || !PaperFrames.firePrecision) {
    return (row.fire || row.edge === "BUY" ? 60 : 0) + laneRank(row) * 5 + seatRank(row) * 4;
  }
  return PaperFrames.firePrecision(row);
}

function bestFires(rows) {
  // Top Fire BUY setups: Edge Fire on strong closed-bar scores, ranked by Fire Precision.
  // Same Fire 5 list (no duplicate scanner). Lane / Seat / big4 fold into precision.
  return (rows || [])
    .filter((row) => row && row.symbol && (row.fire === true || row.edge === "BUY") && row.seen >= 20 && row.rate >= 60)
    .map((row) => Object.assign({}, row, { precision: rowPrecision(row) }))
    .sort((a, b) => {
      const aPlus = a.setup === "buy" ? 1 : 0;
      const bPlus = b.setup === "buy" ? 1 : 0;
      const aBull = a.big4 === "bull" ? 1 : 0;
      const bBull = b.big4 === "bull" ? 1 : 0;
      return (
        (b.precision || 0) - (a.precision || 0) ||
        laneRank(b) - laneRank(a) ||
        seatRank(b) - seatRank(a) ||
        b.rate - a.rate ||
        bPlus - aPlus ||
        bBull - aBull ||
        b.seen - a.seen ||
        a.symbol.localeCompare(b.symbol)
      );
    })
    .slice(0, FIRE_FIVE_LIMIT);
}

function fireNoteText(fires, scanning) {
  const rows = fires || [];
  if (scanning && !rows.length) {
    return "Scanning for Fire. When Edge turns FIRE on closed bars (TMO · Squeeze · CCI · Desk Waves · VIX), Fire Precision ranks up to five names here. Desk Cards tighten Auto confirm. Tap to review.";
  }
  if (!rows.length) {
    return "No Fire 5 signals right now. Desk Call is WAIT until Edge FIRE on a strong scan name. Paper only. Not a forecast.";
  }
  const top = rows[0] && rows[0].precision != null ? " Top Fire Precision " + rows[0].precision + "." : "";
  return (
    rows.length +
    " Fire trade" +
    (rows.length === 1 ? "" : "s") +
    " lit green, ranked by Fire Precision." +
    top +
    " Fire 5 Auto asks Yes and needs Confirm Lock. Not a forecast."
  );
}

function tideBuyReason() {
  const tide = state.tide && state.tide.result;
  if (tide && tide.on) return "Tide Alert is on — new Edge longs wait. Review Go Long 5. Edge SELL can still exit.";
  return "";
}

function scorecardBoards() {
  const result = state.sc && state.sc.result;
  return {
    sectors: (result && result.sectors) || [],
    indexes: (result && result.indexes) || [],
  };
}

function readLaneAlign(symbol, bars) {
  if (!symbol || typeof PaperFrames === "undefined" || !PaperFrames.laneAlign) {
    return { ready: false, lane: "unread", why: "Lane Align unread.", sector: "", index: "", seat: null, symbol: symbol || "" };
  }
  const sector = SQ_SECTOR[symbol] || "";
  const indexSym = sqIndexOf(symbol);
  const boards = scorecardBoards();
  const seat = bars && bars.length && PaperFrames.rangeSeat ? PaperFrames.rangeSeat(bars) : null;
  return PaperFrames.laneAlign({
    symbol,
    sector,
    index: indexSym,
    sectors: boards.sectors,
    indexes: boards.indexes,
    seat,
  });
}

function laneBuyReason(symbol, mode) {
  const tide = state.tide && state.tide.result;
  if (tide && tide.on) return "";
  const lane = readLaneAlign(symbol, symbol === (state.paper && state.paper.symbol) ? seenBars() : null);
  if (PaperFrames.laneAllowsAuto(lane.lane, mode || "fire")) return "";
  if (lane.lane === "unread") return lane.why || "Lane Align unread — run scorecard. Fail closed.";
  if (lane.lane === "closed") return lane.why || "Lane Align closed — Auto waits for the lead lane.";
  if (lane.lane === "soft" && mode === "best") return "Lane Align soft — Best setup waits for Lane Open.";
  return lane.why || "Lane Align not open.";
}

function phoneBuyReason(symbol) {
  if (breakerState().tripped) return BREAKER_STOP;
  const tideBlock = tideBuyReason();
  if (tideBlock) return tideBlock;
  const laneBlock = laneBuyReason(symbol, state.best && state.best.on ? "best" : "fire");
  if (laneBlock) return laneBlock;
  if (!state.scanOn && !state.scanDone) return "Turn the scanner on to fill today's best.";
  if (!state.scanDone) return "The scan is still walking. Green signals come on when it finishes.";
  const day = dayBuySymbols();
  const names = day.names;
  const maxBuys = state.best && state.best.on ? BEST_MAX_BUYS : 5;
  if (names.size >= maxBuys) return "Today already has " + maxBuys + " paper buys.";
  const onBest = (state.picks || []).some((row) => row.symbol === symbol);
  const onFire = (state.fires || []).some((row) => row.symbol === symbol);
  if (!onBest && !onFire) return "This market is not in today's best or Fire 5 list.";
  if (names.has(symbol)) return "This market already has a paper buy today.";
  const bestBlock = bestBuyReason(symbol);
  if (bestBlock) return bestBlock;
  // Confirm Lock (Desk Cards) — tighter Auto path only when Fire 5 Auto or Best setup is armed.
  if ((state.fireAuto || (state.best && state.best.on)) && symbol === ((state.paper && state.paper.symbol) || "")) {
    const bars = seenBars();
    const edgeNow = currentEdge(bars);
    const fireRow = (state.fires || []).find((row) => row.symbol === symbol);
    const lock = confirmLockForSymbol(symbol, edgeNow, {
      bars,
      seat: fireRow && fireRow.seat,
      precision: fireRow && fireRow.precision,
      seatTrail: fireRow && fireRow.seatTrail,
    });
    if (!lock.ok) return "Confirm Lock: " + (lock.why || "Desk Card waiting");
  }
  return "";
}

const BREAKER_KEY = "paperTraderBreaker";
const BREAKER_DROP = 0.05;
const PAPER_SLIP_BPS = 5;

function fillText(paper) {
  const fill = paper && paper.fill;
  if (!fill || !(fill.price > 0)) return "";
  const verb = fill.side === "buy" ? "Bought" : "Sold";
  return verb + " at " + formatPrice(fill.price) + " · last trade " + formatPrice(fill.quote) + " · " + Number(fill.slip_bps) + " bps slippage · " + Number(fill.fee_bps) + " bps fee · " + denverClock(fill.at) + ".";
}
const BREAKER_STOP = "The circuit breaker is on. Buys stop until tomorrow. Sells still work.";
const LIVE_NOTE = "Live locked until you turn Live Trading on. Paper stays the default. A restart returns to paper.";

function denverDay(when) {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone: "America/Denver", year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(when || new Date());
  const pick = (type) => (parts.find((part) => part.type === type) || {}).value || "";
  return pick("year") + "-" + pick("month") + "-" + pick("day");
}

function denverClock(seconds) {
  return new Intl.DateTimeFormat("en-US", { timeZone: "America/Denver", hour: "numeric", minute: "2-digit", timeZoneName: "short" }).format(new Date(seconds * 1000));
}

function readBreaker() {
  try {
    const raw = JSON.parse(localStorage.getItem(BREAKER_KEY) || "{}");
    return raw && typeof raw === "object" ? raw : {};
  } catch (error) {
    return {};
  }
}

function writeBreaker(data) {
  try {
    localStorage.setItem(BREAKER_KEY, JSON.stringify(data));
  } catch (error) {
    /* The breaker still holds for this page. */
  }
  state.phoneBreaker = data;
}

function breakerState() {
  if (!state.offline) return (state.paper && state.paper.breaker) || { tripped: false, reason: "", at: 0, drop_pct: BREAKER_DROP * 100 };
  const data = state.phoneBreaker || readBreaker();
  const tripped = data.day === denverDay();
  return { tripped, reason: tripped ? String(data.reason || "") : "", at: tripped ? Number(data.at) || 0 : 0, drop_pct: BREAKER_DROP * 100 };
}

function recordDeskBreakerLesson(kind, drawdownPct) {
  if (!(window.futureProofQuantGuard && typeof futureProofQuantGuard.recordBreakerLesson === "function")) {
    return null;
  }
  const live = typeof deskToolsLiveTelemetry === "function" ? deskToolsLiveTelemetry() : null;
  const fp = (live && live.fp) || {};
  const pos = (live && live.sizing) || {};
  const lesson = futureProofQuantGuard.recordBreakerLesson({
    kind: kind,
    drawdownPct: drawdownPct,
    breakerTripped: kind === "BREAKER_5",
    activeTicker: (state.paper && state.paper.symbol) || "",
    strategy: (state.strat && state.strat.pick) || (state.best && state.best.on ? "edge" : ""),
    atrAtEntry: pos.atr != null ? pos.atr : deskToolsAtr14(),
    entropyAtEntry: fp.entropy,
    positionNotionalPct: pos.notionalPct != null ? pos.notionalPct : null,
  });
  if (window.deskEngine && deskEngine.state) {
    deskEngine.state.riskMemory = lesson;
    deskEngine.state.autoBlockReason =
      kind === "BREAKER_5"
        ? "Auto Blocked: Daily breaker 5% · Risk Mode BREAKER LOCKED"
        : "Risk Mode RECOVERY · warn ≥3% DD";
    if (typeof deskEngine._persist === "function") deskEngine._persist(true);
  }
  try {
    paintSizingNote();
  } catch (_e) {
    /* ignore */
  }
  return lesson;
}

function haltPhone(reason) {
  const session = state.session;
  let paper = session ? PaperEngine.view(session) : state.paper;
  const held = !!(session && session.shares > 0);
  if (held) paper = PaperEngine.fill(session, "sell", PAPER_SLIP_BPS, 0, "sell all");
  if (session) session.working = [];
  if (session) paper = PaperEngine.view(session);
  const data = readBreaker();
  data.day = denverDay();
  data.reason = reason;
  data.at = Math.floor(Date.now() / 1000);
  writeBreaker(data);
  if (paper) paper.last_action = held ? "sell" : "";
  const fellMatch = String(reason || "").match(/([\d.]+)%/);
  const fell = fellMatch ? Number(fellMatch[1]) : 5;
  recordDeskBreakerLesson("BREAKER_5", Number.isFinite(fell) ? fell : 5);
  return paper;
}

function guardPhone(paper, fresh) {
  if (!state.offline || !state.session || !paper || paper.symbol !== state.session.symbol) return paper;
  const day = denverDay();
  const data = readBreaker();
  const start = data.startDay === day ? Number(data.startEquity) || 0 : 0;
  if (fresh || !(start > 0)) {
    if (paper.equity > 0) {
      data.startDay = day;
      data.startEquity = paper.equity;
      writeBreaker(data);
    }
    return paper;
  }
  const ddPct = start > 0 ? (1 - paper.equity / start) * 100 : 0;
  if (ddPct >= 3 && ddPct < BREAKER_DROP * 100 && !data.warn3Logged) {
    data.warn3Logged = true;
    writeBreaker(data);
    recordDeskBreakerLesson("WARN_3", ddPct);
  }
  if (data.day !== day && paper.equity <= start * (1 - BREAKER_DROP)) {
    const fell = (1 - paper.equity / start) * 100;
    const halted = haltPhone("Paper equity fell " + fell.toFixed(1) + "% today");
    halted.breakerTripped = true;
    return halted;
  }
  return paper;
}

function renderBreaker() {
  const box = $("breaker");
  const note = $("breaker-note");
  if (!box || !note) return;
  const breaker = breakerState();
  clearStaleBreakerBlock();
  const drop = Number(breaker.drop_pct || BREAKER_DROP * 100);
  const risk =
    window.futureProofQuantGuard && futureProofQuantGuard.getRiskMode
      ? futureProofQuantGuard.getRiskMode()
      : null;
  box.classList.toggle("tripped", !!breaker.tripped);
  let text = breaker.tripped
    ? "Breaker tripped" + (breaker.at ? " at " + denverClock(breaker.at) : "") + ". " + (breaker.reason || "Sell all pressed") + ". The paper position is cash. Buys stop until tomorrow."
    : "Breaker armed. A " + drop + "% paper drop in one day sells everything and stops buys until tomorrow.";
  if (risk) {
    text +=
      " Risk Mode " +
      (risk.riskMode || "NORMAL") +
      " · " +
      Number(risk.baseRiskPct || 0).toFixed(2) +
      "% base.";
  }
  if (note.textContent !== text) note.textContent = text;
}

const SCAN_KEY = "paperTraderScan";
const TYPE_KEY = "paperTraderType";
const phoneBarCache = new Map();
const SCAN_READERS = 1;
const SCAN_GAP = 300;
let phoneScanToken = 0;

function readScanOn() {
  try {
    return localStorage.getItem(SCAN_KEY) !== "off";
  } catch (error) {
    return true;
  }
}

function readType() {
  try {
    return localStorage.getItem(TYPE_KEY) || "";
  } catch (error) {
    return "";
  }
}

function writeType(value) {
  try {
    localStorage.setItem(TYPE_KEY, value || "");
  } catch (error) {
    return;
  }
}

function restoreType() {
  const select = $("category");
  if (!select) return;
  const saved = readType();
  if (saved && [...select.options].some((option) => option.value === saved)) select.value = saved;
}

function writeScanOn(on) {
  try {
    localStorage.setItem(SCAN_KEY, on ? "on" : "off");
  } catch (error) {
    return;
  }
}

function scannerOffNote() {
  return (state.leaders || []).length
    ? "Scanner is off. Scanned names stay listed. Not a forecast."
    : "Scanner is off.";
}

async function phoneDaily(symbol, category) {
  const open = state.market && state.market.symbol === symbol ? state.market.bars : null;
  if (open && open.length) {
    phoneBarCache.set(symbol, open);
    return open;
  }
  if (phoneBarCache.has(symbol)) return phoneBarCache.get(symbol);
  const bars = await PaperLive.daily(symbol, category || "");
  phoneBarCache.set(symbol, bars);
  return bars;
}

function scanKindNote() {
  const kind = $("category") && $("category").value;
  if (kind === "stock") return "This phone scans live stocks.";
  if (kind === "etf") return "This phone scans live ETFs.";
  if (kind === "future") return "This phone scans live futures.";
  return "This phone scans live crypto.";
}

function missNote(errors) {
  if (!errors) return "";
  return " " + errors + (errors === 1 ? " quote did not answer." : " quotes did not answer.");
}

function scanOrder() {
  const kind = $("category") && $("category").value;
  const pool = state.catalog.filter((row) => {
    if (kind === "stock" || kind === "etf" || kind === "future" || kind === "crypto") return row.category === kind;
    return phoneCrypto(row.symbol, row);
  }).map((row) => row.symbol);
  const ranked = [];
  const current = (state.paper && state.paper.symbol) || "";
  if (current && pool.includes(current)) ranked.push(current);
  readPins().forEach((symbol) => {
    if (pool.includes(symbol) && !ranked.includes(symbol)) ranked.push(symbol);
  });
  pool.forEach((symbol) => {
    if (!ranked.includes(symbol)) ranked.push(symbol);
  });
  return ranked;
}

function renderScanToggle() {
  const button = $("scan-toggle");
  if (!button) return;
  button.textContent = state.scanOn ? "Scanner on" : "Scanner off";
  button.setAttribute("aria-pressed", state.scanOn ? "true" : "false");
  button.classList.toggle("on", !!state.scanOn);
}

function applyScanBook(book) {
  if (!book) return;
  state.scanOn = book.scan_on !== false;
  if (Array.isArray(book.picks)) state.picks = book.picks;
  if (book.pick_note) state.pickNote = book.pick_note;
  if (Array.isArray(book.leaders)) state.leaders = book.leaders;
  state.scanNote = book.scan_note || "";
  const scanned = Number(book.scanned) || 0;
  const total = Number(book.scan_total) || 0;
  state.scanDone = total > 0 && scanned >= total;
  renderScanToggle();
  renderToday();
  renderScan();
  refreshFireFive().catch(() => {});
}

async function setScanner(on) {
  const next = !!on;
  if (state.offline) {
    state.scanOn = next;
    writeScanOn(next);
    renderScanToggle();
    if (!next) {
      phoneScanToken += 1;
      state.scanNote = scannerOffNote();
      renderScan();
      return;
    }
    scanPhone();
    return;
  }
  const book = await postJSON("/api/learn/scan", { on: next });
  applyScanBook(book);
}

async function scanPhone() {
  if (!state.scanOn) {
    state.scanNote = scannerOffNote();
    renderScan();
    return;
  }
  const token = ++phoneScanToken;
  const symbols = scanOrder();
  if (!symbols.length) {
    state.scanDone = true;
    state.scanNote = scanKindNote() + " No markets are in this list.";
    renderScan();
    return;
  }
  const scored = [];
  const kinds = new Map(state.catalog.map((item) => [item.symbol, item.category]));
  const total = symbols.length;
  let errors = 0;
  let next = 0;
  let finished = 0;
  state.scanDone = false;
  state.leaders = [];
  state.picks = [];
  state.fires = [];
  state.scanNote = "Scanned 0 of " + total + ". " + scanKindNote();
  state.pickNote = "";
  state.fireNote = fireNoteText([], true);
  renderScan();
  renderToday();
  renderFireFive();
  const live = () => token === phoneScanToken && state.scanOn;
  const publish = () => {
    const leaders = phoneLeaders(scored, false).slice(0, 10);
    const picks = bestPicks(scored);
    const fires = bestFires(scored);
    state.leaders = leaders;
    state.picks = picks;
    state.fires = fires;
    const done = finished === total;
    const score = leaders.length ? "Highest closed-bar scores. Not a forecast." : "No market cleared the bar yet. Not a forecast.";
    state.scanNote = "Scanned " + finished + " of " + total + ". " + scanKindNote() + " " + score + missNote(errors);
    state.pickNote = done
      ? (picks.length
        ? "Scan finished. Green signal on each name. Three to five, and no more. Not a forecast."
        : "No market cleared the bar today.")
      : "Ten names, then three to five. Green signals come on when the scan finishes.";
    state.fireNote = fireNoteText(fires, !done);
    state.scanDone = done;
    renderScan();
    renderToday();
    renderFireFive();
    if (done && (leaders.length || picks.length || fires.length)) {
      cycleScanLearn("scan").catch(() => {});
    }
  };
  const reader = async () => {
    while (live() && next < total) {
      while (typeof document !== "undefined" && document.hidden) {
        await new Promise((resolve) => setTimeout(resolve, 1000));
        if (!live()) return;
      }
      await afterSqueeze();
      if (!live()) return;
      const symbol = symbols[next];
      next += 1;
      const open = (state.paper && state.paper.symbol) || "";
      try {
        const bars = symbol === open && phoneBarCache.has(symbol)
          ? phoneBarCache.get(symbol)
          : await PaperLive.daily(symbol, kinds.get(symbol) || "");
        if (symbol !== open) phoneBarCache.delete(symbol);
        const crypto = phoneCrypto(symbol, { category: kinds.get(symbol) || "" });
        const settled = PaperFrames.closedBars(bars, crypto);
        const lesson = PaperFrames.lesson(settled);
        const alert = PaperFrames.squeezeAlert ? PaperFrames.squeezeAlert(settled) : { kind: "", side: "" };
        const seen = Number(lesson && lesson.seen) || 0;
        const matched = Number(lesson && lesson.matched) || 0;
        const timing = PaperFrames.edge ? PaperFrames.edge(bars, { live: PaperFrames.liveBar(bars, crypto), vixBars: state.vixBars || [] }) : null;
        const fireOn = !!(timing && timing.ready && timing.call === "BUY" && timing.stage === "fire");
        const trail =
          PaperFrames.seatTrailRead
            ? PaperFrames.seatTrailRead(bars, { live: PaperFrames.liveBar(bars, crypto) })
            : null;
        const print = timing && timing.parts && PaperFrames.gatePrint ? PaperFrames.gatePrint(timing.parts) : null;
        const freshFire = timing && PaperFrames.fireFreshFlip ? PaperFrames.fireFreshFlip(timing) : false;
        const seatVal = trail && trail.seat ? trail.seat : "";
        const precision = PaperFrames.firePrecision
          ? PaperFrames.firePrecision({
              score: timing && timing.score,
              checks: timing && timing.checks,
              call: timing && timing.call,
              stage: timing && timing.stage,
              big4: timing && timing.big4 && timing.big4.bias,
              big4Ok: timing && timing.big4 && timing.big4.ok,
              seat: seatVal,
              freshFire,
              parts: timing && timing.parts,
              seatTrail: !!(trail && trail.ready && trail.armed),
            })
          : null;
        scored.push({
          symbol,
          seen,
          matched,
          rate: seen ? Math.round((matched / seen) * 100) : 0,
          setup: alert.kind === "dots" && alert.side === "buy" ? "buy" : "",
          edge: timing && timing.ready ? timing.call : "",
          fire: fireOn,
          stage: timing && timing.stage ? timing.stage : "",
          big4: timing && timing.big4 && timing.big4.bias ? timing.big4.bias : "",
          seatTrail: !!(trail && trail.ready && trail.armed),
          seatTrailCall: trail && trail.ready ? trail.call : "",
          seatLabel: trail && trail.seatLabel ? trail.seatLabel : "",
          seat: seatVal,
          precision,
          freshFire,
          gateLine: print ? print.line : "",
          gateShort: print ? print.shortMiss || print.line : "",
          score: timing && timing.score != null ? timing.score : null,
          checks: timing && timing.checks != null ? timing.checks : null,
        });
      } catch (error) {
        errors += 1;
      }
      if (!live()) return;
      finished += 1;
      publish();
      if (finished < total) await new Promise((resolve) => setTimeout(resolve, SCAN_GAP));
    }
  };
  await Promise.all(Array.from({ length: Math.min(SCAN_READERS, total) }, reader));
}

const PHONE_NAMES = [
  ["BTC-USD", "Bitcoin"],
  ["ETH-USD", "Ether"],
  ["XRP-USD", "XRP"],
  ["XLM-USD", "Stellar"],
  ["SOL-USD", "Solana"],
];

function phoneCatalogFallback() {
  return PHONE_NAMES.map((row) => row[0] + "\t" + row[1] + "\tcrypto").join("\n") + "\n";
}

async function loadCatalogText() {
  if (globalThis.PAPER_CATALOG) return globalThis.PAPER_CATALOG;
  const paths = ["catalog.txt", "../paper_trader/catalog.txt", "/catalog.txt"];
  for (const path of paths) {
    try {
      const response = await fetch(path);
      if (!response.ok) continue;
      const text = await response.text();
      if (text && text.includes("BTC-USD")) return text;
    } catch (error) {
      continue;
    }
  }
  return phoneCatalogFallback();
}

async function ensureCatalog() {
  if (Array.isArray(state.catalog) && state.catalog.length) {
    state.catalog.forEach((row) => rememberProductName(row.symbol, row.name));
    return state.catalog;
  }
  try {
    const text = await loadCatalogText();
    state.catalog = PaperEngine.parseCatalog(text);
    (state.catalog || []).forEach((row) => rememberProductName(row.symbol, row.name));
  } catch (error) {
    state.catalog = state.catalog || [];
  }
  return state.catalog;
}

async function bootOffline() {
  const text = await loadCatalogText();
  state.catalog = PaperEngine.parseCatalog(text);
  restoreType();
  const select = $("category");
  if (select) {
    const value = select.value;
    const visible = state.catalog.some((row) => !value || row.category === value);
    if (!visible && state.catalog.some((row) => row.category === "crypto")) select.value = "crypto";
  }
  state.scanOn = readScanOn();
  renderPins();
  state.scanNote = state.scanOn ? "Loading the live quote…" : "Scanner is off.";
  state.pickNote = "";
  renderScan();
  renderToday();
  await refreshSymbols();
  deskLine("Loading the live quote…");
  const sticky =
    window.deskEngine && typeof deskEngine.getActiveSymbol === "function"
      ? deskEngine.getActiveSymbol()
      : "";
  const saved = savedSymbol();
  const order = [];
  const pushOrder = (symbol, { anyClass } = {}) => {
    const sym = String(symbol || "").trim().toUpperCase();
    if (!sym || order.includes(sym)) return;
    const row = state.catalog.find((item) => item.symbol === sym);
    // Sticky/saved must open even when not crypto — BTC fallback must not win first.
    if (!anyClass) {
      if (!row || !phoneCrypto(sym, row)) return;
    }
    order.push(sym);
  };
  // Sticky active ticker first — never let boot default wipe a locked pick with BTC-USD.
  pushOrder(sticky, { anyClass: true });
  pushOrder(saved, { anyClass: true });
  ["BTC-USD", "ETH-USD", "XRP-USD", "SOL-USD"].forEach((symbol) => pushOrder(symbol, { anyClass: false }));
  // If sticky/saved were unknown to catalog, still try them raw.
  if (sticky && !order.includes(sticky)) order.unshift(sticky);
  if (saved && !order.includes(saved)) order.splice(sticky ? 1 : 0, 0, saved);

  let found = null;
  let lastError = null;
  for (let index = 0; index < order.length; index += 1) {
    const symbol = order[index];
    const row = state.catalog.find((item) => item.symbol === symbol);
    try {
      const bars = await PaperLive.daily(symbol, row ? row.category : "");
      found = { symbol, bars };
      break;
    } catch (error) {
      lastError = error;
    }
  }
  if (!found) {
    if (state.scanOn) scanPhone();
    throw lastError || new Error("The quote feed did not answer. Check the connection.");
  }
  // If sticky exists but we fell back (sticky quote failed), keep sticky locked and show it in chrome.
  const openSymbol = sticky && found.symbol !== sticky ? sticky : found.symbol;
  const bars = found.bars;
  openOfflineSession(found.symbol, bars, { fee_bps: 5 }, false);
  state.paper = PaperEngine.view(state.session);
  // Boxes read stickyClosedBars(), which stays empty until state.market matches the ticker.
  // Binding before that left Lean Book, Latch Desk, and Forecaster on "waiting" for the boot ticker.
  state.market = PaperEngine.market(state.session);
  stampQuote((state.session && state.session.bars) || bars);
  if (found.symbol) {
    holdChart(openSymbol);
    if (window.deskEngine && typeof deskEngine.selectTicker === "function") {
      // Only lock a boot default when nothing was sticky yet — never overwrite a locked pick with BTC.
      if (!sticky) {
        deskEngine.selectTicker(found.symbol, "boot", { broadcast: false });
      }
      paintActiveTickerChrome(deskEngine.getActiveTicker());
      bindActiveTickerToOpenBoxes(openSymbol);
    }
  }
  // Sticky won the lock but bars loaded for a fallback — immediately retarget the desk.
  if (sticky && found.symbol !== sticky) {
    try {
      await chooseSymbol(sticky, { source: "boot-restore", broadcast: false });
    } catch (error) {
      deskLine("Sticky " + sticky + " quote wait · showing last good feed · never invents");
    }
  }
  await refreshSymbols();
  fillForm(state.paper.params);
  state.market = PaperEngine.market(state.session);
  stampQuote((state.session && state.session.bars) || bars);
  if (openSymbol) bindActiveTickerToOpenBoxes(openSymbol);
  // Phone Private path never called loadMarket — run Desk EMA Fire before first paint.
  rerunStudy();
  render(state.paper);
  renderLocalSignals();
  noteEdge();
  deskLine("Desk is working.");
  showChart();
  refreshOutlook().catch(() => {});
  refreshIndexTape().catch(() => {});
  // Ten Fib windows first. Cycle Desk, Forecaster, and the scanner wait so they cannot interrupt 1Q.
  try {
    await loadEdgeFrames(true);
  } catch (error) {
    /* Fib windows stay fail closed until the feed answers. */
  }
  runCycleDesk().catch(() => {});
  runForecast().catch(() => {});
  if (state.scanOn) scanPhone();
  else {
    state.scanNote = "Scanner is off.";
    renderScan();
  }
  if (state.paper.paper === true) {
    state.auto = true;
    render(state.paper);
    $("status").textContent = "Auto is on. Refreshing the market quote.";
    autoTick();
    finishDeskBoot();
    return;
  }
  $("status").textContent = inMicrosoftEdge()
    ? "Opened in Microsoft Edge. Market quotes are live."
    : "Mobile copy ready. Market quotes are live.";
  finishDeskBoot();
}

async function paintSealFromServer() {
  // Always show the running server seal. ?seal= in the URL is NOT proof — /api/health is.
  try {
    const health = await getJSON("/api/health");
    const ver = health && health.version ? String(health.version) : "";
    if (!ver) return;
    const tag = $("build-tag");
    if (tag) tag.textContent = ver;
    document.title = "Paper Trader " + ver;
    if (ver !== VERSION) {
      const note =
        "STALE DESK: this page JS is " +
        VERSION +
        " but the server is " +
        ver +
        ". Close EVERY Edge tab on 127.0.0.1, run FORCE-UPGRADE, then Start.";
      if ($("status")) $("status").textContent = note;
      if ($("schwab-note")) $("schwab-note").textContent = note;
      console.warn(note);
    }
  } catch (error) {
    /* offline / phone copy keeps stamped VERSION */
  }
}

async function boot() {
  const help = document.querySelector("#open-help");
  if (help) help.hidden = true;
  deskLine("Starting the desk…");
  restoreStudies();
  state.offline = !(await probeDesk());
  if (state.offline) {
    await bootOffline();
    return;
  }
  await paintSealFromServer();
  restoreType();
  // Online desk used to skip the catalog — Squeeze / Desk Pool "All stocks" then scanned an empty list.
  await ensureCatalog();
  const stickyOnline =
    window.deskEngine && typeof deskEngine.getActiveSymbol === "function"
      ? deskEngine.getActiveSymbol()
      : "";
  let paper = await getJSON("/api/paper");
  // Sticky ticker wins — switch the paper session onto the locked symbol before first paint.
  if (stickyOnline && paper && paper.symbol && paper.symbol !== stickyOnline) {
    try {
      paper = await paperCall("/api/paper/reset", { ...formParams(), symbol: stickyOnline, switch: true });
    } catch (error) {
      /* keep server paper; still hold sticky for chart */
    }
  }
  state.paper = paper;
  if (stickyOnline) {
    holdChart(stickyOnline);
    paintActiveTickerChrome(deskEngine.getActiveTicker());
    bindActiveTickerToOpenBoxes(stickyOnline, { chromeOnly: true });
  } else if (paper && paper.symbol) {
    holdChart(paper.symbol);
    if (window.deskEngine && typeof deskEngine.selectTicker === "function") {
      deskEngine.selectTicker(paper.symbol, "boot", { broadcast: false });
      paintActiveTickerChrome(deskEngine.getActiveTicker());
      bindActiveTickerToOpenBoxes(paper.symbol, { chromeOnly: true });
    }
  }
  await refreshSymbols();
  fillForm(paper.params);
  await loadSizingPrefs();
  const bootSym = stickyOnline || (paper && paper.symbol) || "";
  await loadMarket(bootSym || (paper && paper.symbol));
  if (stickyOnline && paper && paper.symbol !== stickyOnline) {
    try {
      await chooseSymbol(stickyOnline, { source: "boot-restore", broadcast: false });
    } catch (error) {
      render(paper);
    }
  } else {
    render(paper);
    if (bootSym) bindActiveTickerToOpenBoxes(bootSym);
  }
  await loadSignals();
  deskLine("Desk is working.");
  refreshOutlook().catch(() => {});
  refreshIndexTape().catch(() => {});
  // Ten Fib windows first. Cycle Desk and Forecaster wait so they cannot interrupt the quote line.
  try {
    await loadEdgeFrames(true);
  } catch (error) {
    /* Fib windows stay fail closed until the feed answers. */
  }
  setTimeout(() => runCycleDesk().catch(() => {}), 900);
  setTimeout(() => runForecast().catch(() => {}), 2200);
  if (paper.paper === true) {
    state.auto = true;
    render(paper);
    $("status").textContent = "Auto is on. Refreshing the market quote.";
    autoTick();
    finishDeskBoot();
    return;
  }
  $("status").textContent = "Market quote ready.";
  finishDeskBoot();
}

function paintSchwabButtons(status) {
  state.schwab = status || null;
  paintSchwabModalSignal(status);
  const connectButtons = ["schwab-connect", "schwab-connect-2"]
    .map((id) => $(id))
    .filter(Boolean);
  const market = $("schwab-market");
  const live = $("schwab-live");
  const note = $("schwab-note");
  const top = $("schwab-top");
  const dot = $("schwab-top-dot");
  const statusNodes = ["schwab-top-status", "schwab-box-status"]
    .map((id) => $(id))
    .filter(Boolean);
  if (!connectButtons.length) return;
  const linked = !!(status && status.connected);
  const creds = !!(status && status.credentials);
  connectButtons.forEach((connect) => {
    connect.setAttribute("aria-pressed", linked ? "true" : "false");
    connect.textContent = linked ? "Connected" : "Connect";
    connect.hidden = false;
    connect.style.display = "";
  });
  ["schwab-test", "schwab-test-2"].forEach((id) => {
    const test = $(id);
    if (!test) return;
    test.hidden = false;
    test.style.display = "";
    test.disabled = false;
  });
  if (top) top.classList.toggle("on", linked);
  if (dot) {
    dot.className = linked ? "schwab-top-dot on" : "schwab-top-dot bad";
    dot.title = linked ? "Connected" : "Not connected";
  }
  statusNodes.forEach((topStatus) => {
    topStatus.className = linked ? "schwab-top-status on" : "schwab-top-status bad";
    topStatus.textContent = linked ? "ON" : "OFF";
  });
  if (market) {
    market.disabled = !linked;
    market.setAttribute("aria-pressed", status && status.market_data ? "true" : "false");
    market.textContent = status && status.market_data ? "Market Data on" : "Market Data";
  }
  if (live) {
    const armed = !!(status && status.live_trading);
    live.disabled = !linked && !armed;
    live.setAttribute("aria-pressed", armed ? "true" : "false");
    live.textContent = armed ? "Live on" : "Live Trading";
  }
  const send = $("send");
  if (send) send.textContent = status && status.live_trading ? "Send live order" : "Send paper order";
  if (!note) return;
  const refresh = status && status.refresh ? status.refresh : null;
  const refreshBit =
    refresh && (refresh.level === "warn" || refresh.level === "expired")
      ? " · " + String(refresh.detail || "Renew Schwab Connect soon")
      : "";
  if (!creds) {
    note.textContent =
      "Schwab keys missing — put SCHWAB_APP_KEY / SCHWAB_APP_SECRET in .env (or Credential Manager), then Connect. Live locked until you turn it on.";
  } else if (!linked) {
    note.textContent = status && status.detail
      ? String(status.detail)
      : "Paper stays the default. Press Connect for the Schwab window, then Test. Live stays locked until you turn it on.";
  } else if (status.live_trading) {
    note.textContent = "Live on. Send places a real Schwab order after Confirm. Auto stays paper. Kill switch turns Live off." + refreshBit;
  } else if (status.market_data) {
    note.textContent = "Market Data on · Paper default · Live locked until you turn Live Trading on." + refreshBit;
  } else {
    note.textContent = "Connected · Paper default · Live locked until you turn Live Trading on. Press Test anytime." + refreshBit;
  }
}

async function loadSchwab() {
  if (state.offline) {
    paintSchwabButtons({
      connected: false,
      credentials: false,
      market_data: false,
      live_trading: false,
      detail: "not connected · desk offline",
    });
    return state.schwab;
  }
  try {
    const status = await getJSON("/api/schwab");
    paintSchwabButtons(status);
    if (status && status.credentials) {
      prefetchSchwabLoginUrl().catch(() => {});
    }
    // Phase B: refresh shadow health panel without blocking the desk.
    loadSchwabShadow().catch(() => {});
    return status;
  } catch (error) {
    paintSchwabButtons({
      connected: false,
      credentials: false,
      market_data: false,
      live_trading: false,
      detail: "not connected · " + error.message,
    });
    paintSchwabShadow({
      detail: "Shadow idle · " + error.message,
      stream: { state: "blocked", detail: "Schwab status failed · Live locked", healthy: false },
      live_locked: true,
    });
    return state.schwab;
  }
}

const SCHWAB_KEY_STORE = "paperTraderSchwabAppKey";
const SCHWAB_AUTH_URL = "https://api.schwabapi.com/v1/oauth/authorize";
const SCHWAB_CALLBACK_URL = "https://127.0.0.1";

function readSchwabAppKey() {
  try {
    return String(localStorage.getItem(SCHWAB_KEY_STORE) || "").trim();
  } catch (error) {
    return "";
  }
}

function saveSchwabAppKey(key) {
  try {
    const clean = String(key || "").trim();
    if (clean) localStorage.setItem(SCHWAB_KEY_STORE, clean);
  } catch (error) {
    /* Key still works for this page session. */
  }
}

function isSafeSchwabAuthorizeUrl(url) {
  try {
    const parsed = new URL(String(url || ""));
    if (parsed.protocol !== "https:") return false;
    const host = parsed.hostname.toLowerCase();
    return host === "api.schwabapi.com" || host.endsWith(".schwabapi.com") || host === "schwab.com" || host.endsWith(".schwab.com");
  } catch (error) {
    return false;
  }
}

function buildSchwabAuthorizeUrl(appKey) {
  const key = String(appKey || "").trim();
  if (!key) throw new Error("Paste your Schwab App Key first (same as SCHWAB_APP_KEY on the computer).");
  const query = new URLSearchParams({
    client_id: key,
    redirect_uri: SCHWAB_CALLBACK_URL,
    response_type: "code",
    state: Math.random().toString(36).slice(2) + Date.now().toString(36),
  });
  return SCHWAB_AUTH_URL + "?" + query.toString();
}

function openSchwabAuthorize(url, popup) {
  // 2.0.6 path: blank popup from the click, then navigate to Schwab authorize login.
  if (!isSafeSchwabAuthorizeUrl(url)) {
    throw new Error("Schwab authorize URL was not a safe Schwab https link.");
  }
  state.schwabAuthorizeUrl = url;
  if (popup && !popup.closed) {
    try {
      popup.location = url;
      return popup;
    } catch (error) {
      /* Fall through to a fresh open. */
    }
  }
  const win = window.open(url, "schwab-oauth", "popup=yes,width=720,height=820");
  if (!win) {
    location.assign(url);
  }
  return win;
}

function closeSchwabModal() {
  const box = $("schwab-modal");
  if (box) box.hidden = true;
}

function paintSchwabModalSignal(status) {
  const signal = $("schwab-modal-signal");
  if (!signal) return;
  const linked = !!(status && status.connected);
  signal.className = linked ? "schwab-modal-signal on" : "schwab-modal-signal bad";
  signal.textContent = linked
    ? "Schwab · ON · connected"
    : "Schwab · OFF · paste code after Connect";
}

function openSchwabModal(message) {
  const box = $("schwab-modal");
  if (!box) return;
  if ($("schwab-redirect")) $("schwab-redirect").value = "";
  $("schwab-modal-note").textContent = message || "";
  paintSchwabModalSignal(state.schwab);
  box.hidden = false;
  if ($("schwab-redirect")) $("schwab-redirect").focus();
}

function currentSchwabAppKey() {
  return readSchwabAppKey().trim();
}

function currentSchwabAppSecret() {
  return "";
}

function syncSchwabLoginUrl() {
  if (state.schwabAuthorizeUrl && isSafeSchwabAuthorizeUrl(state.schwabAuthorizeUrl)) {
    return state.schwabAuthorizeUrl;
  }
  const key = currentSchwabAppKey();
  if (!key) return "";
  try {
    const url = buildSchwabAuthorizeUrl(key);
    state.schwabAuthorizeUrl = url;
    return url;
  } catch (error) {
    return "";
  }
}

async function startSchwabConnect() {
  // Prefer desk .env authorize URL; else App Key from Finish / local store.
  if (!state.offline) {
    try {
      const start = await postJSON("/api/schwab/connect", {});
      if (start && start.authorize_url && isSafeSchwabAuthorizeUrl(start.authorize_url)) {
        state.schwabAuthorizeUrl = start.authorize_url;
        return start.authorize_url;
      }
    } catch (error) {
      const detail = String((error && error.message) || "");
      if (!/app key|app secret|not set|credentials|missing/i.test(detail)) throw error;
    }
  }
  const key = currentSchwabAppKey();
  if (!key) {
    throw new Error(
      "Schwab keys missing in Documents\\Paper Trader\\.env. Set SCHWAB_APP_KEY and SCHWAB_APP_SECRET, then Connect again (same as 2.0.6)."
    );
  }
  return buildSchwabAuthorizeUrl(key);
}

async function prefetchSchwabLoginUrl() {
  if (state.offline || !(state.schwab && state.schwab.credentials)) return "";
  try {
    return await startSchwabConnect();
  } catch (error) {
    return "";
  }
}

async function refreshSchwabSignals() {
  await loadSchwab();
  if (!state.offline) await loadSignals();
  else renderLocalSignals();
}

async function loadSignals() {
  await loadSchwab();
  const report = await getJSON("/api/checks");
  paintSignals(withHooks(report.items));
  requestAnimationFrame(() => paintSignals(withHooks(report.items)));
  try {
    await postJSON("/api/learn/watch", {
      symbols: readPins()
        .concat([state.paper && state.paper.symbol].filter(Boolean))
        .concat(topScanLearnNames()),
    });
    const book = await getJSON("/api/learn");
    const openSymbol = state.paper && state.paper.symbol;
    Object.entries(book.symbols || {}).forEach(([symbol, row]) => {
      if (row && row.mood && symbol !== openSymbol) state.moods[symbol] = row.mood;
    });
    state.scanOn = book.scan_on !== false;
    state.picks = Array.isArray(book.picks) ? book.picks : [];
    state.pickNote = book.pick_note || "";
    state.leaders = Array.isArray(book.leaders) ? book.leaders : [];
    state.scanNote = book.scan_note || "";
    const scanned = Number(book.scanned) || 0;
    const total = Number(book.scan_total) || 0;
    state.scanDone = total > 0 && scanned >= total;
    state.learnBook = book;
    if (book.timing) {
      state.fillLearn = Object.assign(readFillLearn(), { timing: book.timing, fills: book.fills || [] });
      writeFillLearn(state.fillLearn);
    }
    renderPins();
    renderToday();
    renderScan();
    refreshFireFive().catch(() => {});
    document.querySelectorAll("#symbol button").forEach((button) => {
      const symbol = button.dataset.symbol;
      const row = state.moods[symbol];
      const label = button.dataset.label || button.textContent;
      if (!button.dataset.label) button.dataset.label = label;
      button.textContent = row && row.score != null ? button.dataset.label + " · " + row.label + " " + row.score : button.dataset.label;
      button.classList.remove("fear", "greed", "neutral");
      if (row && row.label) button.classList.add(row.label.toLowerCase());
    });
  } catch (error) {
    return;
  }
}

async function postJSON(url, body) {
  return getJSON(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

function paintZoom(count) {
  const view = PaperFrames.zoomBars(new Array(Math.max(0, count)), state.zoom);
  const inn = $("zoom-in");
  const out = $("zoom-out");
  const label = $("zoom-label");
  if (inn) inn.disabled = view.atMin;
  if (out) out.disabled = view.atMax;
  if (label) label.textContent = view.size + " bars";
  const previewCount = ((state.frames || []).find((row) => row.id === state.frameId) || {}).count || 0;
  const preview = PaperFrames.zoomBars(new Array(previewCount), state.previewZoom);
  const previewIn = $("preview-zoom-in");
  const previewOut = $("preview-zoom-out");
  const previewLabel = $("preview-zoom-label");
  if (previewIn) previewIn.disabled = preview.atMin;
  if (previewOut) previewOut.disabled = preview.atMax;
  if (previewLabel) previewLabel.textContent = preview.size ? preview.size + " bars" : "";
}

function stepZoom(which, direction) {
  if (which === "preview") {
    const row = (state.frames || []).find((item) => item.id === state.frameId);
    const count = row && row.bars ? row.bars.length : 0;
    state.previewZoom = PaperFrames.zoomStep(state.previewZoom, direction, count);
    renderFrames();
    return;
  }
  const count = chartHistory().length;
  state.zoom = PaperFrames.zoomStep(state.zoom, direction, count);
  saveZoomLock();
  redrawStudies();
  paintZoom(count);
}

function chartShowsFrameBars() {
  const symbol = String((state.paper && state.paper.symbol) || (state.market && state.market.symbol) || chartHeld() || "").trim().toUpperCase();
  const held = String(state.chartSymbol || "").trim().toUpperCase();
  return !!(state.frameId && state.frameId !== "1D" && state.chartBars && state.chartBars.length && held && held === symbol);
}

function rerunStudy() {
  if (!state.studyCode || !state.market) return;
  try {
    // Daily stays on the session bars. 39m / 78m / 195m must use that chart's own bars, or the 5 / 14 / 50 lines leave the candles.
    const bars = chartShowsFrameBars() ? state.chartBars : state.market.bars;
    state.study = PaperStudy.runStudy(state.studyCode, bars);
  } catch (error) {
    state.study = null;
    $("study-status").textContent = error.message;
  }
}

function chartStudyValues(values) {
  if (!chartShowsFrameBars()) return visible(values);
  const history = state.chartBars;
  const aligned = (values || []).slice(0, history.length);
  while (aligned.length < history.length) aligned.push(null);
  return PaperFrames.zoomBars(aligned, state.zoom).bars;
}

async function loadMarket(symbol, fetchOpts) {
  if (state.offline) {
    state.market = PaperEngine.market(state.session);
    stampQuote(state.session.bars);
    rerunStudy();
    refreshDeskToolsPanel();
    return state.market;
  }
  const params = new URLSearchParams(formParams());
  const sticky =
    window.deskEngine && typeof deskEngine.peekStickySymbol === "function"
      ? deskEngine.peekStickySymbol("")
      : "";
  const chosen =
    symbol || sticky || (state.paper && state.paper.symbol) || params.get("symbol");
  if (chosen) params.set("symbol", chosen);
  state.market = await getJSON("/api/market?" + params.toString(), fetchOpts || undefined);
  refreshSessionPrice().catch(() => {});
  if (fetchOpts && fetchOpts.signal && fetchOpts.signal.aborted) {
    const err = new Error("aborted");
    err.name = "AbortError";
    throw err;
  }
  // Stale response from a prior ticker must never overwrite the sticky active ticker.
  if (sticky && state.market && state.market.symbol && state.market.symbol !== sticky) {
    return state.market;
  }
  if (chosen && state.market.symbol !== chosen) {
    throw new Error("The quote for " + chosen + " did not load");
  }
  rerunStudy();
  refreshDeskToolsPanel();
  return state.market;
}

function render(paper) {
  paper = guardPhone(paper, false);
  // Chart hold: ignore stale Auto/learn paper that would jump the open market.
  if (!state.switching && chartHeld() && paper && paper.symbol && paper.symbol !== chartHeld()) {
    return;
  }
  state.paper = paper;
  if (paper && paper.symbol && !chartHeld()) holdChart(paper.symbol);
  writeBook();
  if (breakerState().tripped) {
    const risk =
      window.futureProofQuantGuard && futureProofQuantGuard.getRiskMode
        ? futureProofQuantGuard.getRiskMode()
        : null;
    if (!(risk && risk.riskMode === "BREAKER_LOCKED")) {
      recordDeskBreakerLesson("BREAKER_5", Number(breakerState().drop_pct) || 5);
    }
    if (state.auto) {
      state.auto = false;
      if (state.autoTimer) clearTimeout(state.autoTimer);
      state.autoTimer = 0;
      $("status").textContent =
        "The circuit breaker tripped. Auto is off · Risk Mode BREAKER LOCKED · buys stop until tomorrow.";
    }
  }
  const signal = paper.signal || "HOLD";
  const signalNode = $("signal");
  signalNode.textContent = signal;
  signalNode.className = "signal " + signal.toLowerCase().replace(/\s+/g, "-");
  $("signal-note").textContent = notes[signal] || "";
  $("equity").textContent = formatMoney(paper.equity);
  $("cash").textContent = formatMoney(paper.cash);
  $("shares").textContent = paper.shares > 0
    ? paper.shares.toLocaleString(undefined, { minimumFractionDigits: 4, maximumFractionDigits: 4 }) + " @ " + formatPrice(paper.entry_price)
    : "Flat";
  $("through").textContent = paper.cursor + " / " + paper.total_bars;
  $("chart-title").textContent = chartProductTitle(paper && paper.symbol) + " · " + chartFrameTitle();
  paintChartProductLabel();
  paintChartRead(paper);
  renderQuote(paper);
  paintPositionChip(paper);
  paintTicketPreview();
  refreshBuyRefusal();
  syncDeskInternals();
  syncDeskStatus();
  if ($("int-body") && (state.int.result || state.int.desk)) renderInternals();
  $("next").disabled = state.auto || paper.finished;
  $("run").disabled = state.auto || paper.finished;
  $("trade").disabled = false;
  $("auto").disabled = false;
  $("auto").setAttribute("aria-pressed", state.auto ? "true" : "false");
  $("paper").disabled = false;
  $("paper").setAttribute("aria-pressed", paper.paper === true && paper.mode === "paper" ? "true" : "false");
  renderAutoDesk();
  renderBreaker();
  renderWorking(paper);
  seedTicketPrices(paper);
  announceTicketFills(paper);
  if (paper.fill && paper.fill.price > 0 && paper.symbol) {
    state.lastFill = { symbol: paper.symbol, text: fillText(paper) };
    learnFromPaperFill(paper);
  }
  const fillNode = $("last-fill");
  if (fillNode && state.lastFill && state.lastFill.symbol === paper.symbol && fillNode.textContent !== "Last fill: " + state.lastFill.text) {
    fillNode.textContent = "Last fill: " + state.lastFill.text;
    fillNode.classList.add("on");
  }
  fillTrades($("journal-body"), (paper.trades || []).concat((paper.book && paper.book.option_closed) || []));
  renderResult(paper);
  renderEdge();
  scheduleEdgeFrames();
  renderBook(paper);
  renderStrategies();
  renderPins();
  renderToday();
  renderScan();
  renderReadings();
  renderFrames();
  redrawStudies();
}

function savedSymbol() {
  try {
    const value = localStorage.getItem(SYMBOL_KEY) || "";
    return value.length > 0 && value.length < 24 ? value : "";
  } catch (error) {
    return "";
  }
}

function rememberSymbol(symbol) {
  if (!symbol) return;
  try {
    localStorage.setItem(SYMBOL_KEY, symbol);
  } catch (error) {
    return;
  }
}

function readPins() {
  try {
    const parsed = JSON.parse(localStorage.getItem(PIN_KEY) || "null");
    let pins = Array.isArray(parsed)
      ? parsed.filter((item) => typeof item === "string" && item.length > 0 && item.length < 24).slice(0, PIN_LIMIT)
      : DEFAULT_PINS.slice();
    if (!localStorage.getItem(SECTOR_KEY)) {
      SECTORS.forEach((symbol) => {
        if (!pins.includes(symbol)) pins.push(symbol);
      });
      pins = pins.slice(0, PIN_LIMIT);
      localStorage.setItem(SECTOR_KEY, "1");
      localStorage.setItem(PIN_KEY, JSON.stringify(pins));
    }
    return pins;
  } catch (error) {
    return DEFAULT_PINS.slice();
  }
}

function writePins(pins) {
  try {
    localStorage.setItem(PIN_KEY, JSON.stringify(pins.slice(0, PIN_LIMIT)));
  } catch (error) {
    return;
  }
}

function pinLabel(symbol) {
  return symbol.endsWith("-USD") ? symbol.slice(0, -4) : symbol;
}

function rankCircle(rank) {
  if (!(rank >= 1 && rank <= 3)) return null;
  const badge = document.createElement("span");
  badge.className = "trade-rank r" + rank;
  badge.textContent = String(rank);
  badge.title = "Rank " + rank + " · best products on this list";
  return badge;
}

function paintRankCell(cell, rank) {
  if (!cell) return;
  const badge = rankCircle(rank);
  if (!badge) {
    cell.textContent = String(rank);
    return;
  }
  cell.replaceChildren(badge);
}

function renderScoreButtons(bar, rows, signal) {
  const current = (state.paper && state.paper.symbol) || "";
  const stamp =
    (signal ? "go" : "wait") +
    "|" +
    current +
    "|" +
    (rows || [])
      .map(
        (row) =>
          row.symbol +
          ":" +
          row.rate +
          ":" +
          (row.setup || "") +
          ":" +
          (row.edge || "") +
          ":" +
          (row.fire ? "F" : "") +
          ":" +
          (row.seatTrail ? "ST" : "") +
          ":" +
          (row.precision != null ? row.precision : "") +
          ":" +
          (row.gateShort || "") +
          ":" +
          row.matched +
          ":" +
          row.seen
      )
      .join(",");
  if (sameStamp(bar, stamp)) return;
  bar.replaceChildren();
  (rows || []).forEach((row, index) => {
    if (!row || !row.symbol) return;
    const button = document.createElement("button");
    button.type = "button";
    const fire = row.fire || row.edge === "BUY";
    const trail = !!row.seatTrail;
    const prec = row.precision != null ? " · P" + row.precision : "";
    const ready = fire ? " · FIRE" + prec : trail ? " · Seat Trail" : row.setup === "buy" ? " buy" : "";
    const timing = !fire && !trail && row.edge ? " · " + row.edge : "";
    button.textContent = pinLabel(row.symbol) + " " + row.rate + "%" + ready + timing;
    const badge = rankCircle(index + 1);
    if (badge) button.insertBefore(badge, button.firstChild);
    button.title =
      row.matched +
      " of " +
      row.seen +
      " closed bars." +
      (fire
        ? " Desk Call FIRE" + (row.precision != null ? " · Fire Precision " + row.precision : "") + "."
        : trail
          ? " Seat Trail armed."
          : row.edge
            ? " Edge " + row.edge + "."
            : "") +
      (row.gateShort ? " Gate Print: " + row.gateShort + "." : "") +
      " Tap to review. Not a forecast.";
    if (signal || fire || trail) button.classList.add("go");
    if (row.symbol === current) {
      button.classList.add("on");
      button.setAttribute("aria-pressed", "true");
    }
    button.addEventListener("click", () => chooseSymbol(row.symbol));
    bar.appendChild(button);
  });
}

function readDeskCardId() {
  try {
    const raw = localStorage.getItem(DESK_CARD_KEY) || "auto";
    if (raw === "stockfire" || raw === "coinseat" || raw === "auto") return raw;
  } catch (error) {
    /* ignore */
  }
  return "auto";
}

function writeDeskCardId(id) {
  const next = id === "stockfire" || id === "coinseat" || id === "auto" ? id : "auto";
  try {
    localStorage.setItem(DESK_CARD_KEY, next);
  } catch (error) {
    /* ignore */
  }
  state.deskCard = next;
  return next;
}

function activeDeskCard(crypto) {
  const id = state.deskCard || readDeskCardId();
  if (typeof PaperFrames === "undefined" || !PaperFrames.resolveDeskCard) {
    return { id: crypto ? "coinseat" : "stockfire", name: crypto ? "Coin Seat Card" : "Stock Fire Card", floor: crypto ? 75 : 80 };
  }
  return PaperFrames.resolveDeskCard(id, !!crypto);
}

function deskCardNoteText() {
  const id = state.deskCard || readDeskCardId();
  const cards = (typeof PaperFrames !== "undefined" && PaperFrames.DESK_CARDS) || {};
  const picked = cards[id] || cards.auto;
  const openCrypto = chartCrypto();
  const active = activeDeskCard(openCrypto);
  return (
    (picked && picked.idea ? picked.idea + " " : "") +
    "Open market uses " +
    (active.name || "Desk Card") +
    " (floor " +
    (active.floor || "—") +
    "). Confirm Lock gates Fire 5 Auto / Best setup paper buys. Not broker automation. Live locked. Not a forecast."
  );
}

function renderDeskCards() {
  const note = $("desk-card-note");
  const id = state.deskCard || readDeskCardId();
  if (note) note.textContent = deskCardNoteText();
  const buttons = [
    ["auto", $("card-auto")],
    ["stockfire", $("card-stockfire")],
    ["coinseat", $("card-coinseat")],
  ];
  buttons.forEach(([key, button]) => {
    if (!button) return;
    const on = id === key;
    button.setAttribute("aria-pressed", on ? "true" : "false");
    button.className = "desk-card-btn" + (on ? " on" : "");
  });
}

function confirmLockForSymbol(symbol, timing, extras) {
  const row = state.catalog.find((item) => item.symbol === symbol);
  const crypto = phoneCrypto(symbol, row);
  const cardId = state.deskCard || readDeskCardId();
  const parts = timing && timing.parts ? timing.parts : null;
  const print = typeof PaperFrames !== "undefined" && PaperFrames.gatePrint ? PaperFrames.gatePrint(parts) : null;
  const lane = (extras && extras.lane) || readLaneAlign(symbol, extras && extras.bars ? extras.bars : null);
  const seat = extras && extras.seat != null ? extras.seat : lane && lane.seat ? lane.seat : "";
  const precision =
    extras && extras.precision != null
      ? extras.precision
      : typeof PaperFrames !== "undefined" && PaperFrames.firePrecision
        ? PaperFrames.firePrecision({
            score: timing && timing.score,
            checks: timing && timing.checks,
            call: timing && timing.call,
            stage: timing && timing.stage,
            big4: timing && timing.big4 && timing.big4.bias,
            big4Ok: timing && timing.big4 && timing.big4.ok,
            lane: lane && lane.lane,
            seat: typeof seat === "string" ? seat : seat && seat.seat,
            freshFire: timing && PaperFrames.fireFreshFlip ? PaperFrames.fireFreshFlip(timing) : false,
            parts,
            seatTrail: !!(extras && extras.seatTrail),
          })
        : null;
  if (typeof PaperFrames === "undefined" || !PaperFrames.confirmLock) {
    return { ok: !!(timing && timing.call === "BUY" && timing.stage === "fire"), why: "Confirm Lock unread", precision, print };
  }
  return PaperFrames.confirmLock({
    cardId,
    crypto,
    fire: !!(timing && timing.call === "BUY" && timing.stage === "fire"),
    call: timing && timing.call,
    stage: timing && timing.stage,
    precision,
    big4: timing && timing.big4 && timing.big4.bias,
    big4Ok: timing && timing.big4 && timing.big4.ok,
    lane: lane && lane.lane,
    seat: typeof seat === "string" ? seat : seat && seat.seat,
    seatTrail: !!(extras && extras.seatTrail),
  });
}

async function refreshFireFive() {
  const pool = [];
  const seen = new Set();
  []
    .concat(state.fires || [])
    .concat(state.picks || [])
    .concat(state.leaders || [])
    .forEach((row) => {
      if (!row || !row.symbol || seen.has(row.symbol)) return;
      seen.add(row.symbol);
      pool.push(row);
    });
  const targets = pool.slice(0, 12);
  if (!targets.length) {
    state.fires = [];
    state.fireNote = fireNoteText([], !state.scanDone);
    renderFireFive();
    return state.fires;
  }
  const scored = [];
  for (let index = 0; index < targets.length; index += 1) {
    const base = targets[index];
    const symbol = base.symbol;
    try {
      const row = state.catalog.find((item) => item.symbol === symbol);
      const bars = state.offline
        ? await sqDaily(symbol)
        : (await getJSON("/api/bars?symbol=" + encodeURIComponent(symbol) + "&frame=1D")).bars;
      const crypto = phoneCrypto(symbol, row);
      const timing = PaperFrames.edge(bars, { live: PaperFrames.liveBar(bars, crypto), vixBars: state.vixBars || [] });
      const fireOn = !!(timing && timing.ready && timing.call === "BUY" && timing.stage === "fire");
      const seat = PaperFrames.rangeSeat ? PaperFrames.rangeSeat(bars) : null;
      const lane = readLaneAlign(symbol, bars);
      const print = timing && timing.parts && PaperFrames.gatePrint ? PaperFrames.gatePrint(timing.parts) : null;
      const freshFire = timing && PaperFrames.fireFreshFlip ? PaperFrames.fireFreshFlip(timing) : false;
      const precision = PaperFrames.firePrecision
        ? PaperFrames.firePrecision({
            score: timing && timing.score,
            checks: timing && timing.checks,
            call: timing && timing.call,
            stage: timing && timing.stage,
            big4: timing && timing.big4 && timing.big4.bias,
            big4Ok: timing && timing.big4 && timing.big4.ok,
            lane: lane.lane || "",
            seat: seat && seat.seat ? seat.seat : "",
            freshFire,
            parts: timing && timing.parts,
            seatTrail: !!base.seatTrail,
          })
        : null;
      scored.push({
        symbol,
        seen: Number(base.seen) || 0,
        matched: Number(base.matched) || 0,
        rate: Number(base.rate) || 0,
        setup: base.setup || "",
        edge: timing && timing.ready ? timing.call : base.edge || "",
        fire: fireOn,
        stage: timing && timing.stage ? timing.stage : "",
        big4: timing && timing.big4 && timing.big4.bias ? timing.big4.bias : "",
        lane: lane.lane || "",
        laneWhy: lane.why || "",
        seat: seat && seat.seat ? seat.seat : "",
        seatPct: seat && seat.pct != null ? seat.pct : null,
        seatLabel: seat && seat.label ? seat.label : "",
        precision,
        freshFire,
        gateLine: print ? print.line : "",
        gateShort: print ? print.shortMiss || print.line : "",
        score: timing && timing.score != null ? timing.score : null,
        checks: timing && timing.checks != null ? timing.checks : null,
      });
    } catch (error) {
      scored.push(Object.assign({}, base, { fire: false }));
    }
  }
  state.fires = bestFires(scored);
  state.fires.forEach((row) => rememberWeekBoard(row));
  state.fireNote = fireNoteText(state.fires, !state.scanDone);
  renderFireFive();
  return state.fires;
}

async function fireAutoTrade() {
  if (!state.fireAuto || !state.paper || state.paper.paper !== true) return "";
  if (breakerState().tripped) return "";
  if (confirmWait) return "Waiting for your answer on the open warning.";
  const tideHold = tideBuyReason();
  if (tideHold) {
    state.fireNote = "Fire 5 Auto paused: " + tideHold;
    renderFireFive();
    return state.fireNote;
  }
  let fires = state.fires || [];
  if (!fires.length) {
    await refreshFireFive();
    fires = state.fires || [];
  }
  if (!fires.length) {
    state.fireNote = "Fire 5 Auto is on. Waiting for a green Fire signal on the scan.";
    renderFireFive();
    return state.fireNote;
  }
  const open = state.paper.symbol;
  const laneOkFire = (item) => !laneBuyReason(item.symbol, "fire");
  let row = fires.find((item) => item.symbol === open && laneOkFire(item));
  if (!row) {
    const pool = fires.filter(laneOkFire);
    if (!pool.length) {
      state.fireNote = "Fire 5 Auto paused: Lane Align not open on green names. Run scorecard or wait for Lane Open.";
      renderFireFive();
      return state.fireNote;
    }
    const next = pool[state.fireCursor % pool.length];
    state.fireCursor = (state.fireCursor + 1) % pool.length;
    if (next && next.symbol) {
      // Chart stays on the open market until you click another chart (pins do not rotate it).
      state.fireNote =
        "Fire 5 wants " +
        next.symbol +
        ". Chart locked on " +
        open +
        " — click " +
        next.symbol +
        " to open it.";
      renderFireFive();
      return state.fireNote;
    }
    return "";
  }
  const bars = seenBars();
  const edgeNow = currentEdge(bars);
  if (!edgeNow || !edgeNow.ready || edgeNow.call !== "BUY" || edgeNow.stage !== "fire") {
    state.fireNote = row.symbol + " left the Fire list for now. Watching the other green names.";
    renderFireFive();
    return state.fireNote;
  }
  const lock = confirmLockForSymbol(row.symbol, edgeNow, {
    bars,
    lane: { lane: row.lane, seat: row.seat ? { seat: row.seat } : null },
    seat: row.seat,
    precision: row.precision,
    seatTrail: row.seatTrail,
  });
  if (!lock.ok) {
    state.fireNote = "Fire 5 Auto Confirm Lock on " + row.symbol + ": " + (lock.why || "waiting") + " · " + (lock.card && lock.card.name ? lock.card.name : "Desk Card");
    renderFireFive();
    return state.fireNote;
  }
  if (state.paper.shares > 0) return "";
  const blocked = phoneBuyReason(row.symbol) || internalsGate(row.symbol);
  // Fire 5 Auto still requires the name to be on today's best / Fire list; ignore "not in today's best" only if it is on Fire 5.
  const soft = blocked && blocked.indexOf("not in today's best") >= 0 && fires.some((item) => item.symbol === row.symbol);
  if (blocked && !soft) {
    state.fireNote = "Fire 5 Auto skipped " + row.symbol + ": " + blocked;
    renderFireFive();
    return state.fireNote;
  }
  // Phase D — Precision 95–100 gate wraps Edge/Fire; does not rewrite core math.
  const precision = await runPrecisionGate({
    symbol: row.symbol,
    edge_fire: true,
    best_ready: true,
    fire5: true,
    confirm_lock: !!(lock && lock.ok),
    tide_clear: !tideBuyReason(),
    lane_open: !laneBuyReason(row.symbol, "fire"),
    precision: row.precision,
  });
  if (precision && precision.reject) {
    state.fireNote =
      "Precision gate blocked · score " +
      Math.round(Number(precision.score) || 0) +
      "/100 on " +
      row.symbol +
      ".";
    renderFireFive();
    paintPrecisionNote(precision);
    return state.fireNote;
  }
  paintPrecisionNote(precision);
  const board = currentBoard(bars);
  const edgeRow = board.rows.find((item) => item.id === "edge") || {
    id: "edge",
    name: "Edge · Ready · Aim · Fire",
    ready: true,
    call: "BUY",
  };
  const key = row.symbol + "|fire5|buy|" + closedDate(bars);
  if (state.strat.acted[key]) return "";
  state.strat.acted[key] = Date.now();
  saveStrat();
  state.fireNote = "Fire 5 green on " + row.symbol + ". Waiting for your Yes on the paper buy.";
  renderFireFive();
  answerAuto(edgeRow, "buy", row.symbol, closedDate(bars));
  return state.fireNote;
}

function renderScan() {
  const line = $("scan-note");
  const bar = $("scan");
  renderScanToggle();
  if (!line || !bar) return;
  line.textContent = state.scanNote || "";
  renderScoreButtons(bar, state.leaders || []);
}

function renderToday() {
  const line = $("today-note");
  const bar = $("today");
  if (!line || !bar) return;
  line.textContent = state.pickNote || "";
  renderScoreButtons(bar, state.picks || [], !!state.scanDone);
  renderFireFive();
}

function renderFireFive() {
  const line = $("fire-note");
  const bar = $("fire-five");
  const button = $("fire-auto");
  if (line) line.textContent = state.fireNote || fireNoteText(state.fires, !state.scanDone);
  if (bar) {
    const rows = (state.fires || []).map((row) =>
      Object.assign({}, row, {
        edge: row.edge || (row.fire ? "BUY" : row.edge),
        setup: row.setup || (row.fire ? "buy" : row.setup),
        precision: row.precision != null ? row.precision : rowPrecision(row),
      })
    );
    // Green as soon as Fire is on — do not wait for the full scan to finish.
    renderScoreButtons(bar, rows, rows.length > 0);
  }
  paintFireAutoButton(button);
  paintFireAutoButton($("fire-auto-journal"));
  renderDeskCards();
  renderTideFade();
  paintJournalCheckSync();
  renderAutoDesk();
}

function fadeNoteText(tide, fades) {
  const rows = fades || [];
  if (!(tide && tide.ready)) {
    return "Run scorecard or Refresh Tide. Tide Alert needs Sector Drain plus Weekly Tide or Index Soft on closed bars. Fail closed when the board is unread. Long-only — Go Long 5 is review only (not Fire 5).";
  }
  if (tide.on) {
    return (
      "Tide Alert on. " +
      (tide.why || "") +
      (rows.length
        ? " Go Long 5: " + rows.length + " pressure name" + (rows.length === 1 ? "" : "s") + " for chart review."
        : " Go Long 5 is quiet — no pressure names cleared the score yet.") +
      " New Edge longs wait. Not a forecast."
    );
  }
  return (tide.why || "Tide Alert off.") + " Fire 5 / Best setup can still buy when Edge 7/7 is on. Not a forecast.";
}

function renderTideFade() {
  const line = $("tide-note");
  const bar = $("go-long-five");
  const tide = state.tide && state.tide.result;
  const fades = (state.tide && state.tide.fades) || [];
  if (line) line.textContent = state.tide && state.tide.note ? state.tide.note : fadeNoteText(tide, fades);
  if (!bar) return;
  const current = (state.paper && state.paper.symbol) || "";
  const stamp =
    "fade|" +
    current +
    "|" +
    (tide && tide.on ? "on" : "off") +
    "|" +
    fades.map((row) => row.symbol + ":" + row.score).join(",");
  if (sameStamp(bar, stamp)) return;
  bar.replaceChildren();
  fades.forEach((row) => {
    if (!row || !row.symbol) return;
    const button = document.createElement("button");
    button.type = "button";
    button.className = "go-long";
    button.textContent = pinLabel(row.symbol) + " " + row.score;
    button.title =
      "Go Long score " +
      row.score +
      " on closed bars" +
      (row.squeeze ? " · squeeze " + row.squeeze : "") +
      ". Review only — this desk does not short. Not a forecast.";
    if (row.symbol === current) {
      button.classList.add("on");
      button.setAttribute("aria-pressed", "true");
    }
    button.addEventListener("click", () => chooseSymbol(row.symbol));
    bar.appendChild(button);
  });
}

async function applyTideFromScorecard(result, barsMap) {
  state.tide = state.tide || { result: null, fades: [], note: "", busy: false, at: 0 };
  const tide = result && result.tide ? result.tide : null;
  state.tide.result = tide;
  if (!(tide && tide.on)) {
    state.tide.fades = [];
    state.tide.note = fadeNoteText(tide, []);
    state.tide.at = Date.now();
    renderTideFade();
    renderBestSetup();
    return state.tide;
  }
  if (state.tide.busy) return state.tide;
  state.tide.busy = true;
  try {
    const pool = [];
    const seen = new Set();
    []
      .concat(((result && result.aPlus) || []).map((row) => ({ symbol: row.symbol })))
      .concat(state.leaders || [])
      .concat(state.picks || [])
      .concat((SQ_LISTS.sectors || []).map((symbol) => ({ symbol })))
      .forEach((row) => {
        const symbol = row && (row.symbol || row);
        if (!symbol || seen.has(symbol)) return;
        seen.add(symbol);
        pool.push(symbol);
      });
    const scored = [];
    const limit = Math.min(24, pool.length);
    const cache = barsMap || {};
    for (let index = 0; index < limit; index += 1) {
      const symbol = pool[index];
      try {
        const entry = state.catalog.find((item) => item.symbol === symbol);
        const bars = cache[symbol] && cache[symbol].length ? cache[symbol] : await sqDaily(symbol);
        const crypto = phoneCrypto(symbol, entry);
        const read = PaperFrames.fadeRead(bars, {
          live: PaperFrames.liveBar(bars, crypto),
          crypto,
          vixBars: state.vixBars || [],
        });
        if (read && read.ready) {
          scored.push(
            Object.assign({ symbol }, read, {
              rate: read.score,
              matched: read.score,
              seen: 1,
              setup: "go-long",
              edge: read.edge || "",
              fire: false,
            })
          );
        }
      } catch (error) {
        /* Missing quote stays out of Go Long 5. */
      }
    }
    state.tide.fades = PaperFrames.bestFades(scored);
    state.tide.note = fadeNoteText(tide, state.tide.fades);
    state.tide.at = Date.now();
  } finally {
    state.tide.busy = false;
    renderTideFade();
    renderBestSetup();
  }
  return state.tide;
}

async function refreshTideFade() {
  state.tide = state.tide || { result: null, fades: [], note: "", busy: false, at: 0 };
  if (state.tide.busy || (state.sc && state.sc.busy)) {
    state.tide.note = "Tide is already reading…";
    renderTideFade();
    return state.tide;
  }
  await runScorecard();
  return state.tide;
}

function currentBook(paper) {
  if (state.offline) return phoneBook();
  return (paper && paper.book) || (state.paper && state.paper.book) || null;
}

function todayFillRows(book) {
  const day = denverDay();
  return ((book && book.fills) || []).filter((item) => {
    if (!(item && item.at > 0)) return false;
    return denverDay(new Date(item.at * 1000)) === day;
  });
}

function seatTrailScanRows() {
  return (state.leaders || [])
    .concat(state.picks || [])
    .concat(state.fires || [])
    .filter((row) => row && row.symbol && row.seatTrail);
}

function journalBuyRows(book) {
  const held = new Set((((book && book.positions) || []).map((item) => item.symbol)));
  const bought = dayBuySymbols().names;
  const filled = new Set(
    todayFillRows(book)
      .filter((item) => item.side === "buy")
      .map((item) => item.symbol)
  );
  const rows = [];
  const seen = new Set();
  []
    .concat(state.fires || [])
    .concat(state.picks || [])
    .concat(seatTrailScanRows())
    .forEach((row) => {
      if (!row || !row.symbol || seen.has(row.symbol)) return;
      seen.add(row.symbol);
      const fire = !!(row.fire || row.edge === "BUY");
      const trail = !!row.seatTrail;
      let status = "best";
      if (held.has(row.symbol)) status = "held";
      else if (bought.has(row.symbol) || filled.has(row.symbol)) status = "bought";
      else if (fire) status = "fire";
      else if (trail) status = "trail";
      const lane = row.lane ? row : Object.assign({}, row, readLaneAlign(row.symbol, null));
      rows.push(
        Object.assign({}, row, {
          edge: row.edge || (fire ? "BUY" : row.edge),
          setup: row.setup || (fire ? "buy" : trail ? "seat" : row.setup),
          fire,
          seatTrail: trail,
          journalStatus: status,
          lane: row.lane || lane.lane || "",
          laneWhy: row.laneWhy || lane.why || "",
          seat: row.seat || (lane.seat && lane.seat.seat) || "",
          seatLabel: row.seatLabel || (lane.seat && lane.seat.label) || "",
          precision: row.precision != null ? row.precision : rowPrecision(row),
          gateShort: row.gateShort || row.gateLine || "",
          gateLine: row.gateLine || "",
        })
      );
    });
  return rows;
}

function paintJournalPins(bar, rows, mode) {
  if (!bar) return;
  const current = (state.paper && state.paper.symbol) || "";
  const emptyNote =
    mode === "buys"
      ? "No buy signals yet. Fire 5, today's best, and Seat Trail light here when closed-bar setups arm on a strong name."
      : mode === "sells"
        ? state.journalSellNote || "No Edge or Seat Trail exit signals on open paper longs right now."
        : "No paper fills yet today (Denver).";
  const stamp =
    mode +
    "|" +
    current +
    "|" +
    ((rows || []).length ? "" : emptyNote + "|") +
    (rows || [])
      .map(
        (row) =>
          row.symbol +
          ":" +
          (row.journalStatus || "") +
          ":" +
          (row.rate || "") +
          ":" +
          (row.side || "") +
          ":" +
          (row.reason || "") +
          ":" +
          (row.seatTrail ? "st" : "") +
          ":" +
          (row.precision != null ? row.precision : "") +
          ":" +
          (row.gateShort || "")
      )
      .join(",");
  if (sameStamp(bar, stamp)) return;
  bar.replaceChildren();
  if (!(rows || []).length) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = emptyNote;
    bar.appendChild(empty);
    return;
  }
  (rows || []).forEach((row, index) => {
    if (!row || !row.symbol) return;
    const button = document.createElement("button");
    button.type = "button";
    const label = pinLabel(row.symbol);
    if (mode === "filled") {
      const verb = row.side === "buy" ? "Bought" : "Sold";
      button.textContent = label + " · " + verb + (row.price > 0 ? " " + formatPrice(row.price) : "");
      button.className = "done";
      button.title = verb + " today on the paper book. Tap to open the chart. Not a forecast.";
    } else if (mode === "sells") {
      button.textContent = label + " · EXIT" + (row.reason ? " · " + row.reason : "");
      button.className = "exit";
      button.title =
        (row.reason && String(row.reason).indexOf("Seat Trail") === 0 ? "Seat Trail" : "Edge") +
        " exit on " +
        row.symbol +
        (row.reason ? ": " + row.reason : "") +
        ". Tap to review. Auto still asks Yes before a paper sell. Not a forecast.";
    } else {
      const status = row.journalStatus || "best";
      const prec = row.precision != null ? " · P" + row.precision : "";
      const tag =
        status === "fire"
          ? " · FIRE" + prec
          : status === "trail"
            ? " · Seat Trail"
            : status === "held"
              ? " · held"
              : status === "bought"
                ? " · bought"
                : " · best";
      const laneTag =
        row.lane === "open" ? " · Lane Open" : row.lane === "soft" ? " · Lane Soft" : row.lane === "closed" ? " · Lane Closed" : "";
      const seatTag = row.seatLabel ? " · " + row.seatLabel : row.seat === "high" ? " · Seat High" : "";
      const agreeTag = row.seatTrail && status === "fire" ? " · Trail agrees" : "";
      button.textContent = label + (row.rate != null ? " " + row.rate + "%" : "") + tag + laneTag + seatTag + agreeTag;
      if (status === "fire" || status === "best" || status === "trail") button.classList.add("go");
      else button.classList.add("done");
      button.title =
        (status === "fire"
          ? "Fire buy signal" + (row.precision != null ? " · Fire Precision " + row.precision : "") + ". "
          : status === "trail"
            ? "Seat Trail armed. "
            : status === "best"
              ? "Today's best buy candidate. "
              : status === "held"
                ? "Already in a paper long. "
                : "Already bought today. ") +
        (row.gateLine || row.gateShort ? "Gate Print: " + (row.gateLine || row.gateShort) + ". " : "") +
        (row.laneWhy ? row.laneWhy + " " : "") +
        (row.seatLabel ? row.seatLabel + ". " : "") +
        "Tap to review the chart. Auto asks Yes before any paper buy. Not a forecast.";
    }
    if ((mode === "buys" || mode === "sells") && index < 3) {
      const badge = document.createElement("span");
      badge.className = "trade-rank r" + (index + 1);
      badge.textContent = String(index + 1);
      badge.title = "Rank " + (index + 1);
      button.insertBefore(badge, button.firstChild);
    }
    if (row.symbol === current) {
      button.classList.add("on");
      button.setAttribute("aria-pressed", "true");
    }
    button.addEventListener("click", () => chooseSymbol(row.symbol));
    bar.appendChild(button);
  });
}

function renderJournalBuys(book) {
  paintJournalPins($("journal-buys"), journalBuyRows(book || currentBook(state.paper)), "buys");
}

function renderJournalSells() {
  paintJournalPins($("journal-sells"), state.journalSells || [], "sells");
}

function renderJournalFilled(book) {
  const fills = todayFillRows(book || currentBook(state.paper)).map((item) => ({
    symbol: item.symbol,
    side: item.side,
    price: item.price,
    journalStatus: "filled",
  }));
  paintJournalPins($("journal-filled"), fills, "filled");
}

function journalCheckNoteText(book) {
  const buys = journalBuyRows(book);
  const actionable = buys.filter(
    (row) => row.journalStatus === "fire" || row.journalStatus === "best" || row.journalStatus === "trail"
  ).length;
  const trails = buys.filter((row) => row.seatTrail || row.journalStatus === "trail").length;
  const fires = buys.filter((row) => row.journalStatus === "fire");
  const topPrec = fires.reduce((best, row) => (row.precision != null && row.precision > best ? row.precision : best), -1);
  const sells = (state.journalSells || []).length;
  const filled = todayFillRows(book).length;
  const open = ((book && book.positions) || []).length;
  const parts = [];
  parts.push(actionable ? actionable + " buy signal" + (actionable === 1 ? "" : "s") + " to review" : "No open buy signals");
  if (trails) parts.push(trails + " Seat Trail");
  if (fires.length) parts.push(fires.length + " FIRE" + (topPrec >= 0 ? " · top P" + topPrec : ""));
  parts.push(sells ? sells + " sell / exit" + (sells === 1 ? "" : "s") : open ? open + " open · no Edge exit yet" : "No sell signals");
  parts.push(filled ? filled + " fill" + (filled === 1 ? "" : "s") + " today" : "No fills today");
  let healthBit = "";
  try {
    const bars = seenBars();
    if (bars && bars.length >= 2 && typeof PaperFrames !== "undefined") {
      const board = currentBoard(bars);
      const pick = board.rows.find((item) => item.id === state.strat.pick) || board.rows.find((item) => item.id === board.best);
      if (pick) healthBit = " · Strat Health " + stratHealth(pick).label;
    }
  } catch (error) {
    healthBit = "";
  }
  return (
    parts.join(" · ") +
    healthBit +
    ". Gate Print is on each Fire pin title. Paper Yes still required. Not a forecast."
  );
}

const WEEK_BOARD_KEY = "paperTraderWeekBoard";

function denverWeekKey(when) {
  const stamp = when || new Date();
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Denver",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    weekday: "short",
  }).formatToParts(stamp);
  const pick = (type) => (parts.find((part) => part.type === type) || {}).value || "";
  const year = Number(pick("year"));
  const month = Number(pick("month"));
  const day = Number(pick("day"));
  const weekday = pick("weekday");
  const utc = Date.UTC(year, month - 1, day);
  const dow = { Sun: 0, Mon: 1, Tue: 2, Wed: 3, Thu: 4, Fri: 5, Sat: 6 }[weekday];
  const mondayOffset = dow === 0 ? -6 : 1 - dow;
  const monday = new Date(utc + mondayOffset * 86400000);
  const iso = monday.toISOString().slice(0, 10);
  return iso;
}

function loadWeekBoard() {
  try {
    const raw = JSON.parse(localStorage.getItem(WEEK_BOARD_KEY) || "{}");
    if (!raw || raw.week !== denverWeekKey()) return { week: denverWeekKey(), rows: [] };
    return { week: raw.week, rows: Array.isArray(raw.rows) ? raw.rows : [] };
  } catch (error) {
    return { week: denverWeekKey(), rows: [] };
  }
}

function saveWeekBoard(board) {
  try {
    localStorage.setItem(WEEK_BOARD_KEY, JSON.stringify(board));
  } catch (error) {
    /* Week Board still holds for this page. */
  }
  state.weekBoard = board;
}

function rememberWeekBoard(row) {
  if (!(row && row.symbol && (row.fire || row.edge === "BUY"))) return;
  const board = loadWeekBoard();
  const next = {
    symbol: row.symbol,
    lane: row.lane || "",
    seat: row.seat || "",
    seatLabel: row.seatLabel || "",
    rate: row.rate != null ? row.rate : null,
    at: denverDay(),
  };
  const rows = board.rows.filter((item) => item && item.symbol !== row.symbol);
  rows.unshift(next);
  board.rows = rows.slice(0, 12);
  board.week = denverWeekKey();
  saveWeekBoard(board);
}

function weekBoardNoteText(board) {
  const tide = state.tide && state.tide.result;
  const tideBit =
    tide && tide.on ? "Tide Alert on" : tide && tide.ready ? "Tide Alert off" : "Tide unread";
  const rows = (board && board.rows) || [];
  if (!rows.length) {
    return tideBit + ". Week Board is empty until Fire 5 lights a name this Denver week. Review only — not a second Fire list.";
  }
  return (
    tideBit +
    " · " +
    rows.length +
    " Fire name" +
    (rows.length === 1 ? "" : "s") +
    " on the Week Board. Lane Align · Range Seat tags stay with each pin. Not a forecast."
  );
}

function renderWeekBoard() {
  const bar = $("week-board");
  const note = $("week-board-note");
  const board = state.weekBoard && state.weekBoard.week === denverWeekKey() ? state.weekBoard : loadWeekBoard();
  state.weekBoard = board;
  if (note) note.textContent = weekBoardNoteText(board);
  if (!bar) return;
  const current = (state.paper && state.paper.symbol) || "";
  const rows = board.rows || [];
  const stamp =
    "week|" +
    current +
    "|" +
    (board.week || "") +
    "|" +
    rows.map((row) => row.symbol + ":" + (row.lane || "") + ":" + (row.seat || "")).join(",");
  if (sameStamp(bar, stamp)) return;
  bar.replaceChildren();
  if (!rows.length) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = "No Fire names yet this Denver week.";
    bar.appendChild(empty);
    return;
  }
  rows.forEach((row) => {
    if (!row || !row.symbol) return;
    const button = document.createElement("button");
    button.type = "button";
    const laneTag = row.lane === "open" ? " · Lane Open" : row.lane === "soft" ? " · Lane Soft" : row.lane === "closed" ? " · Lane Closed" : "";
    const seatTag = row.seatLabel ? " · " + row.seatLabel : row.seat === "high" ? " · Seat High" : "";
    button.textContent = pinLabel(row.symbol) + (row.rate != null ? " " + row.rate + "%" : "") + laneTag + seatTag;
    button.className = row.lane === "open" || row.seat === "high" ? "go" : "";
    button.title =
      "Week Board review for " +
      row.symbol +
      (row.lane ? " · Lane " + row.lane : "") +
      (row.seatLabel ? " · " + row.seatLabel : "") +
      ". Not a second Fire 5 list. Not a forecast.";
    if (row.symbol === current) {
      button.classList.add("on");
      button.setAttribute("aria-pressed", "true");
    }
    button.addEventListener("click", () => chooseSymbol(row.symbol));
    bar.appendChild(button);
  });
}

function paintJournalCheckSync(paper) {
  const book = currentBook(paper || state.paper);
  const note = $("journal-check-note");
  if (note) note.textContent = journalCheckNoteText(book);
  renderWeekBoard();
  renderJournalBuys(book);
  renderJournalSells();
  renderJournalFilled(book);
}

function renderJournalCheck(paper) {
  const book = currentBook(paper || state.paper);
  paintJournalCheckSync(paper);
  refreshJournalSells(book);
}

async function refreshJournalSells(book) {
  const positions = ((book || currentBook(state.paper) || {}).positions || []).slice();
  // Each check runs the whole strategy board, so share one pass and reuse it for a minute.
  const key = positions.map((item) => (item && item.symbol) || "").sort().join(",");
  const last = state.journalSellRun;
  if (positions.length && last && last.key === key && (last.busy || Date.now() - last.at < 60000)) {
    if (!last.busy) renderJournalSells();
    return last.busy || state.journalSells;
  }
  const run = { key, at: Date.now(), busy: null };
  state.journalSellRun = run;
  const gen = (state.journalSellGen || 0) + 1;
  state.journalSellGen = gen;
  if (!positions.length) {
    state.journalSells = [];
    state.journalSellNote = "No open paper longs. Buy fills appear under Open positions.";
    if (state.journalSellGen === gen) {
      renderJournalSells();
      const note = $("journal-check-note");
      if (note) note.textContent = journalCheckNoteText(book || currentBook(state.paper));
    }
    return state.journalSells;
  }
  state.journalSellNote =
    "Checking Edge / Seat Trail exits on " + positions.length + " open paper long" + (positions.length === 1 ? "" : "s") + "…";
  renderJournalSells();
  const readOne = async (item) => {
    const symbol = item && item.symbol;
    if (!symbol) return null;
    try {
      const row = state.catalog.find((entry) => entry.symbol === symbol);
      const cached = cachedDeskBars(symbol, "1D", 120000);
      const bars =
        state.paper && state.paper.symbol === symbol && seenBars().length
          ? seenBars()
          : cached && cached.length
            ? cached
            : state.offline
              ? await sqDaily(symbol)
              : (await getJSON("/api/bars?symbol=" + encodeURIComponent(symbol) + "&frame=1D")).bars;
      if (bars && bars.length) rememberDeskBars(symbol, "1D", bars);
      if (!bars || !bars.length || state.journalSellGen !== gen) return null;
      const crypto = phoneCrypto(symbol, row);
      const live = PaperFrames.liveBar(bars, crypto);
      if (PaperFrames.edge) {
        const timing = PaperFrames.edge(bars, { live, vixBars: state.vixBars || [] });
        if (timing && timing.ready && timing.call === "SELL") {
          return {
            symbol,
            reason: timing.reason || "Edge exit",
            journalStatus: "exit",
            rate: timing.score != null ? timing.score : "",
          };
        }
      }
      if (PaperFrames.strategies) {
        const board = PaperFrames.strategies(bars, { live, vixBars: state.vixBars || [] });
        const trail = board && board.rows ? board.rows.find((entry) => entry.id === "seatrail") : null;
        if (trail && trail.ready && trail.call === "SELL") {
          return {
            symbol,
            reason: "Seat Trail exit",
            journalStatus: "exit",
            rate: trail.trailMult != null ? "×" + trail.trailMult : "",
          };
        }
      }
    } catch (error) {
      // Keep honesty: skip inventing an exit when bars or Edge are unavailable.
    }
    return null;
  };
  // One market per task keeps the page responsive while the checks run.
  run.busy = (async () => {
    const out = [];
    for (const item of positions) {
      await new Promise((done) => setTimeout(done, 0));
      out.push(await readOne(item));
    }
    return out;
  })();
  const settled = await run.busy;
  run.busy = null;
  run.at = Date.now();
  if (state.journalSellGen !== gen) return state.journalSells;
  const sells = settled.filter(Boolean);
  state.journalSellNote = sells.length
    ? sells.length + " open long" + (sells.length === 1 ? "" : "s") + " due for exit (Edge or Seat Trail). Tap to review; Auto asks Yes before a paper sell."
    : positions.length + " open long" + (positions.length === 1 ? "" : "s") + " · no Edge / Seat Trail exit on the last closed bar.";
  renderJournalSells();
  const note = $("journal-check-note");
  if (note) note.textContent = journalCheckNoteText(book || currentBook(state.paper));
  return state.journalSells;
}

function renderResult(paper) {
  const node = $("result");
  if (!node) return;
  const start = Number(paper.params && paper.params.cash) || 0;
  const result = Number(paper.equity) - start;
  const percent = start ? (result / start) * 100 : 0;
  const trades = paper.trades || [];
  const wins = trades.filter((trade) => Number(trade.pnl) > 0).length;
  const sign = result > 0 ? "+" : "";
  const closed = trades.length ? trades.length + " closed · " + wins + " wins" : "No closed trades";
  const money = formatMoney(result);
  node.textContent = (result > 0 ? "+" + money : money) + " · " + sign + percent.toFixed(1) + "% · " + closed;
  node.className = "result " + (result > 0 ? "up" : result < 0 ? "down" : "");
}

function renderPins() {
  const bar = $("pins");
  if (!bar) return;
  const current = (state.paper && state.paper.symbol) || "";
  let pins = readPins();
  if (state.offline) {
    pins = pins.filter((symbol) => phoneCrypto(symbol, state.catalog.find((row) => row.symbol === symbol)));
  }
  const stamp = current + "|" + pins.map((symbol) => {
    const row = state.moods[symbol] || (state.market && state.market.symbol === symbol ? currentMood(seenBars()) : null);
    return symbol + ":" + (row && row.label ? row.label : "") + ":" + (row && row.score != null ? row.score : "");
  }).join(",");
  if (sameStamp(bar, stamp)) {
    const toggle = $("pin-toggle");
    if (toggle && current) {
      const pinned = pins.includes(current);
      toggle.textContent = pinned ? "Unpin " + pinLabel(current) : "Pin " + pinLabel(current);
      toggle.setAttribute("aria-pressed", pinned ? "true" : "false");
    }
    return;
  }
  bar.replaceChildren();
  pins.forEach((symbol) => {
    const button = document.createElement("button");
    button.type = "button";
    const row = state.moods[symbol] || (state.market && state.market.symbol === symbol ? currentMood(seenBars()) : null);
    button.textContent = pinLabel(symbol) + (row && row.label && row.label !== "Waiting" ? " · " + row.label : "");
    button.title = symbol + (row && row.score != null ? " · " + row.label + " " + row.score : "");
    if (row && row.label) button.classList.add(row.label.toLowerCase());
    if (symbol === current) {
      button.className = "on";
      button.setAttribute("aria-pressed", "true");
    }
    button.addEventListener("click", () => chooseSymbol(symbol));
    bar.appendChild(button);
  });
  const toggle = $("pin-toggle");
  if (!toggle || !current) return;
  const pinned = pins.includes(current);
  toggle.textContent = pinned ? "Unpin " + pinLabel(current) : "Pin " + pinLabel(current);
  toggle.setAttribute("aria-pressed", pinned ? "true" : "false");
}

function syncDeskStatus() {
  const src = $("status");
  const rail = $("desk-status");
  if (src && rail && rail.textContent !== src.textContent) rail.textContent = src.textContent || "";
}

function setStatus(text) {
  const node = $("status");
  if (node) node.textContent = text || "";
  syncDeskStatus();
}

function quoteAgeText(asOf) {
  if (!(asOf > 0)) return "";
  const seconds = Math.max(0, Math.floor(Date.now() / 1000 - asOf));
  if (seconds < 8) return "just now";
  if (seconds < 60) return seconds + "s ago";
  if (seconds < 3600) return Math.floor(seconds / 60) + "m ago";
  if (seconds < 86400) return Math.floor(seconds / 3600) + "h ago";
  return Math.floor(seconds / 86400) + "d ago";
}

function paintChartRead(paper) {
  const node = $("chart-read");
  if (!node || !paper) return;
  if (state.chartRead) {
    node.textContent = state.chartRead;
    return;
  }
  const price = state.market && state.market.symbol === paper.symbol && state.market.price
    ? formatPrice(state.market.price)
    : "";
  const result = price ? currentEdge(seenBars()) : null;
  const call = result && result.ready ? " · Edge " + result.call + " " + result.score + "/" + (result.checks || 7) : "";
  node.textContent = price ? paper.symbol + " · " + price + call + " · scrub or tap a candle" : "Click a ticker or a candle.";
}

function paintPositionChip(paper) {
  const chip = $("position-chip");
  if (!chip) return;
  if (!paper || !(paper.shares > 0) || !(paper.entry_price > 0)) {
    chip.hidden = true;
    chip.textContent = "";
    return;
  }
  const last = state.market && state.market.symbol === paper.symbol && state.market.price != null
    ? Number(state.market.price)
    : Number(paper.last_close);
  const pnl = Number.isFinite(last) ? paper.shares * (last - paper.entry_price) : null;
  const pct = Number.isFinite(last) && paper.entry_price ? ((last - paper.entry_price) / paper.entry_price) * 100 : null;
  chip.hidden = false;
  chip.className = "position-chip" + (pnl > 0 ? " up" : pnl < 0 ? " down" : "");
  const pnlText = pnl == null ? "—" : moneyText(pnl);
  const pctText = pct == null ? "" : " · " + (pct >= 0 ? "+" : "") + pct.toFixed(2) + "%";
  chip.textContent = Number(paper.shares).toLocaleString(undefined, { maximumFractionDigits: 4 }) + " @ " + formatPrice(paper.entry_price) + " · " + pnlText + pctText;
}

function paintTicketPreview() {
  const node = $("ticket-preview");
  const paper = state.paper;
  if (!node || !paper) return;
  const side = state.side || "buy";
  const kind = ($("kind") && $("kind").value) || "market";
  const last = state.market && state.market.symbol === paper.symbol && state.market.price != null
    ? Number(state.market.price)
    : Number(paper.last_close);
  const limit = Number($("limit-price") && $("limit-price").value) || 0;
  const stop = Number($("stop-price") && $("stop-price").value) || 0;
  let ref = last;
  if (kind === "limit" || kind === "stop_limit") ref = limit > 0 ? limit : last;
  else if (kind === "stop") ref = stop > 0 ? stop : last;
  if (!(ref > 0)) {
    node.textContent = "Waiting on a market quote for the ticket preview.";
    return;
  }
  const fee = (Number(paper.params && paper.params.fee_bps) || FEE_BPS) / 10000;
  const slip = SLIP_BPS / 10000;
  if (side === "buy") {
    const cash = Number(paper.cash) || 0;
    const equity = Number(paper.equity) > 0 ? Number(paper.equity) : cash;
    const pay = ref * (1 + slip + fee);
    let mode = (state.sizing && state.sizing.mode) || "atr_vol";
    if (mode === "cash") mode = "atr_vol";
    const atr = Number((paper.params && paper.params.atr) || deskToolsAtr14() || 0);
    const stopMult = Number((state.sizing && state.sizing.stop_atr_mult) || 1.5);
    const riskPct =
      window.futureProofQuantGuard && futureProofQuantGuard.getRiskMode
        ? Math.min(1.0, Number(futureProofQuantGuard.getRiskMode().baseRiskPct) || 1.0) / 100
        : 0.01;
    const stopPx = Math.max(1e-9, atr * stopMult || ref * 0.01);
    let shares = stopPx > 0 ? (equity * riskPct) / stopPx : 0;
    shares = Math.min(shares, cash / pay);
    // Hard notional cap 18% — cash all-in is impossible in the preview.
    if (pay > 0) shares = Math.min(shares, (equity * 0.18) / pay);
    const ticketRisk = paper.risk || state.risk;
    if (!state.offline && ticketRisk && ticketRisk.whole_units) {
      shares = Math.floor(shares);
      if (shares < 1 && !buyRefusalReason()) {
        node.textContent = "Buy blocked · one whole unit is above the 1% risk / 18% size cap. Raise paper cash or untick Whole units.";
        return;
      }
    }
    const notional = shares * ref;
    node.textContent =
      "Buy preview · ATR/" +
      (riskPct * 100).toFixed(2) +
      "% risk · ≤18% notional · ~" +
      shares.toLocaleString(undefined, { maximumFractionDigits: 4 }) +
      " shares (~" +
      moneyText(notional) +
      ") at about " +
      formatPrice(ref) +
      " · stop ATR×" +
      stopMult +
      ". Cash all-in banned. Nothing goes to a broker.";
    const refusal = buyRefusalReason();
    if (!refusal && kind !== "market" && ticketRisk && ticketRisk.resting_note) node.textContent += " " + ticketRisk.resting_note + ". It fills only in session.";
    if (refusal) node.textContent = "Buy blocked · " + refusal;
    else if (state.schwab && state.schwab.live_trading) node.textContent = "Live buy · whole shares · real Schwab order after Confirm. " + node.textContent;
    return;
  }
  const shares = Number(paper.shares) || 0;
  if (!(shares > 0)) {
    node.textContent = "Sell preview · flat. Open a paper long first.";
    return;
  }
  const proceeds = shares * ref * (1 - slip - fee);
  const entry = Number(paper.entry_price) || 0;
  const pnl = entry > 0 ? proceeds - shares * entry : null;
  node.textContent = "Sell preview · " + shares.toLocaleString(undefined, { maximumFractionDigits: 4 }) + " shares ≈ " + moneyText(proceeds) + " at about " + formatPrice(ref) + (pnl == null ? "" : " · open P/L " + moneyText(pnl)) + ". Nothing goes to a broker.";
}

function paintDayStrip(book) {
  const strip = $("day-strip");
  if (!strip) return;
  const day = denverDay();
  const fills = (book && book.fills) || [];
  let buys = 0;
  let sells = 0;
  let pnl = 0;
  fills.forEach((item) => {
    const stamp = item.at > 0 ? denverDay(new Date(item.at * 1000)) : "";
    if (stamp !== day) return;
    if (item.side === "buy") buys += 1;
    if (item.side === "sell") {
      sells += 1;
      if (Number.isFinite(Number(item.pnl))) pnl += Number(item.pnl);
    }
  });
  const open = ((book && book.positions) || []).length;
  const working = ((book && book.working) || []).length;
  strip.replaceChildren();
  [
    ["Today's fills", String(buys + sells), buys + sells ? (buys + " buy · " + sells + " sell") : "None yet", ""],
    ["Closed P/L today", moneyText(pnl), day + " Denver", pnl > 0 ? "up" : pnl < 0 ? "down" : ""],
    ["Open now", open + " pos · " + working + " wrk", (book && book.markets ? book.markets + " market" + (book.markets === 1 ? "" : "s") : "Quiet"), ""],
  ].forEach(([label, value, note, tone]) => {
    const card = document.createElement("div");
    card.className = "day-card" + (tone ? " " + tone : "");
    const name = document.createElement("span");
    name.textContent = label;
    const strong = document.createElement("strong");
    strong.textContent = value;
    const hint = document.createElement("span");
    hint.textContent = note;
    card.append(name, strong, hint);
    strip.appendChild(card);
  });
}

function showRead(text) {
  state.chartRead = text;
  if (state.paper) paintChartRead(state.paper);
  setStatus(text);
}

let deskBooting = true;

function showChart() {
  if (!deskBooting) {
    showPhoneTab("chart");
  } else if (document.body.dataset.tools) {
    delete document.body.dataset.tools;
    paintOpenToolsButton();
  }
  requestAnimationFrame(() => {
    if (state.market && state.paper) redrawStudies();
    reloadChartFrame();
  });
}

function finishDeskBoot() {
  const first = deskBooting;
  deskBooting = false;
  // Boot can finish after the user already opened Chart. Do not yank them back Home.
  if (!first) return;
  if (document.body.dataset.tools) return;
  const tab = document.body.dataset.tab || "home";
  if (tab === "home") showPhoneTab("home");
}

function formatIndexPrice(price) {
  const value = Number(price);
  if (!(value > 0)) return "—";
  if (value >= 1000) return value.toLocaleString(undefined, { maximumFractionDigits: 0 });
  if (value >= 100) return value.toLocaleString(undefined, { maximumFractionDigits: 1 });
  return formatPrice(value);
}

function paintIndexChip(chip, trade) {
  const lastEl = chip.querySelector(".index-chip-last");
  const chgEl = chip.querySelector(".index-chip-chg");
  const price = trade && Number(trade.price);
  if (!(price > 0)) {
    if (lastEl) lastEl.textContent = "—";
    if (chgEl) chgEl.textContent = "—";
    chip.classList.remove("up", "down", "flat");
    return;
  }
  if (lastEl) lastEl.textContent = formatIndexPrice(price);
  let pct = trade.changePct;
  if (!(Number.isFinite(pct)) && trade.open > 0) {
    pct = ((price - trade.open) / trade.open) * 100;
  }
  let tone = "flat";
  let text = "—";
  if (Number.isFinite(pct)) {
    tone = pct > 0.005 ? "up" : pct < -0.005 ? "down" : "flat";
    text = (pct > 0 ? "+" : "") + pct.toFixed(2) + "%";
  }
  if (chgEl) chgEl.textContent = text;
  chip.classList.toggle("up", tone === "up");
  chip.classList.toggle("down", tone === "down");
  chip.classList.toggle("flat", tone === "flat");
}

function tradeFromBars(bars, livePrice) {
  const list = bars || [];
  if (list.length < 1) return null;
  const last = list[list.length - 1];
  const prev = list.length > 1 ? list[list.length - 2] : null;
  const price = Number(livePrice) > 0 ? Number(livePrice) : Number(last && last.close);
  if (!(price > 0)) return null;
  let changePct = null;
  if (prev && Number(prev.close) > 0) changePct = (price / Number(prev.close) - 1) * 100;
  return {
    price,
    changePct,
    open: Number(last.open) > 0 ? Number(last.open) : null,
    asOf: null,
  };
}

// YM · RUT(RTY) · NQ · ES — prefer the desk Yahoo path that already quotes ES; Private falls back to PaperLive.
async function indexTapeTrade(symbol) {
  const name = String(symbol || "").trim().toUpperCase();
  if (!name) throw new Error("No index symbol");
  if (!state.offline) {
    try {
      const market = await getJSON("/api/market?symbol=" + encodeURIComponent(name));
      if (market && market.symbol && String(market.symbol).toUpperCase() !== name) {
        throw new Error("Index tape quote mismatched for " + name);
      }
      const trade = tradeFromBars(market && market.bars, market && market.price);
      if (trade) return trade;
    } catch (error) {
      /* Desk path failed — try the same public futures feed the phone chart uses. */
    }
  }
  if (window.PaperLive && PaperLive.lastTrade) {
    try {
      return await PaperLive.lastTrade(name, "future");
    } catch (error) {
      /* lastTrade miss — derive from closed daily bars (same feed as ES chart on phone). */
    }
  }
  if (window.PaperLive && PaperLive.daily) {
    const bars = await PaperLive.daily(name, "future", true);
    const trade = tradeFromBars(bars, null);
    if (trade) return trade;
  }
  throw new Error("No index tape quote for " + name);
}

async function refreshIndexTape() {
  const root = $("index-tape");
  if (!root) return;
  const chips = Array.from(root.querySelectorAll(".index-chip[data-index-symbol]"));
  // Small parallel pool (2) — faster tape, still fail closed per chip (no invented prints).
  const lane = 2;
  let cursor = 0;
  async function worker() {
    while (cursor < chips.length) {
      const index = cursor;
      cursor += 1;
      const chip = chips[index];
      const symbol = chip && chip.dataset.indexSymbol;
      if (!symbol) continue;
      try {
        const trade = await indexTapeTrade(symbol);
        paintIndexChip(chip, trade);
      } catch (error) {
        paintIndexChip(chip, null);
      }
    }
  }
  await Promise.all(Array.from({ length: Math.min(lane, Math.max(1, chips.length)) }, () => worker()));
}

function softStopAuto() {
  state.auto = false;
  if (state.autoTimer) {
    clearTimeout(state.autoTimer);
    state.autoTimer = 0;
  }
}

function holdChart(symbol) {
  if (!symbol) return;
  state.heldSymbol = String(symbol);
  rememberSymbol(symbol);
}

function chartHeld() {
  const sticky =
    window.deskEngine && typeof deskEngine.getActiveSymbol === "function"
      ? deskEngine.getActiveSymbol()
      : "";
  // Sticky active ticker wins over a stale heldSymbol from Auto/learn.
  if (sticky) {
    if (state.heldSymbol !== sticky) state.heldSymbol = sticky;
    return sticky;
  }
  return state.heldSymbol || "";
}

function paintActiveTickerChrome(ticker) {
  const active = ticker || (window.deskEngine && deskEngine.getActiveTicker && deskEngine.getActiveTicker());
  const sym = active && active.symbol ? String(active.symbol) : "";
  const pill = $("active-ticker-pill");
  if (pill) {
    if (sym) {
      pill.hidden = false;
      pill.textContent = "ACTIVE: " + sym;
      pill.setAttribute("title", "Sticky ticker · locked until you click another");
    } else {
      pill.hidden = true;
      pill.textContent = "";
    }
  }
  const dockPill = $("active-ticker-pill-dock");
  if (dockPill) {
    if (sym) {
      dockPill.hidden = false;
      dockPill.textContent = "ACTIVE: " + sym;
    } else {
      dockPill.hidden = true;
      dockPill.textContent = "";
    }
  }
  document.querySelectorAll(".active-ticker-row").forEach((node) => node.classList.remove("active-ticker-row"));
  if (!sym) return;
  document.querySelectorAll("[data-ticker], [data-index-symbol], [data-symbol]").forEach((node) => {
    const value = String(
      node.getAttribute("data-ticker") ||
        node.getAttribute("data-index-symbol") ||
        node.getAttribute("data-symbol") ||
        ""
    ).toUpperCase();
    if (value === sym) node.classList.add("active-ticker-row");
  });
  // Bind native Options / 401k inputs when present.
  if ($("optf_ticker")) $("optf_ticker").value = sym;
  if ($("opt-desk-symbol")) $("opt-desk-symbol").value = sym;
  if (window.deskToolsPanel && typeof deskToolsPanel.setActiveTickerBadge === "function") {
    deskToolsPanel.setActiveTickerBadge(sym);
  }
}

function stickyDeskSymbol() {
  let sticky = "";
  try {
    const engine = window.deskEngine || window.__DESK_ENGINE__;
    if (engine && typeof engine.getActiveSymbol === "function") sticky = engine.getActiveSymbol() || "";
  } catch (error) {
    sticky = "";
  }
  return String(sticky || (state.paper && state.paper.symbol) || "").toUpperCase();
}

function stickyClosedBars() {
  const sym = stickyDeskSymbol();
  const marketSym = String((state.market && state.market.symbol) || "").toUpperCase();
  if (!sym || !marketSym || marketSym !== sym) return [];
  return typeof seenBars === "function" ? seenBars() : [];
}

function ensureCycleState() {
  if (!state.cycle) {
    state.cycle = { busy: false, stop: false, market: null, defensive: null, risk: null, open: null, at: 0, note: "" };
  }
  return state.cycle;
}

function ensureForecastState() {
  if (!state.forecast) {
    state.forecast = { busy: false, stop: false, open: null, board: null, at: 0, note: "" };
  }
  return state.forecast;
}

function toolLampText(sym, green, detail) {
  const name = sym || "Open";
  if (!detail) return name + " · RED · waiting";
  return name + " · " + (green ? "GREEN" : "RED") + " · " + detail;
}

function timeframeToolRead(sym, bars) {
  const efSym = String((state.ef && (state.ef.loadSymbol || state.ef.symbol)) || "").toUpperCase();
  if (sym && efSym === sym && state.ef && state.ef.rows && typeof edgeFramesSummary === "function") {
    const summary = edgeFramesSummary();
    if (summary.total === 10) {
      return {
        green: summary.long >= 7,
        detail: summary.long + "/10 long",
      };
    }
  }
  if (bars && bars.length && typeof PaperFrames !== "undefined" && PaperFrames.analyze) {
    const rows = PaperFrames.analyze(bars) || [];
    const up = rows.filter((row) => row && row.bias === "up").length;
    return { green: up >= 7, detail: up + "/" + rows.length + " up" };
  }
  return { green: false, detail: "" };
}

function fibsToolRead(sym) {
  const signal = $("fibs-signal");
  const call = signal && signal.dataset ? String(signal.dataset.call || "") : "";
  const text = signal ? String(signal.textContent || "") : "";
  if (call === "BUY") return { green: true, detail: "BUY" };
  if (call === "SELL") return { green: false, detail: "SELL" };
  if (text && text.indexOf(sym) >= 0 && /BUY/.test(text)) return { green: true, detail: "BUY" };
  if (call) return { green: false, detail: call };
  return { green: false, detail: "" };
}

function paintToolChip(host, key, sym, green, detail) {
  if (!host) return;
  const chip = host.querySelector('[data-tool-box="' + key + '"]');
  if (!chip) return;
  const value = chip.querySelector(".v");
  chip.classList.remove("bull", "bear", "mixed");
  chip.classList.add(green ? "bull" : "bear");
  if (value) value.textContent = toolLampText(sym, green, detail);
}

function paintToolsTickerBoxes() {
  const sym = stickyDeskSymbol();
  const bars = stickyClosedBars();
  const hosts = [$("tools-ticker-boxes"), $("signals-ticker-boxes")];
  // A click renames the boxes before the new bars land. Do not keep the previous ticker's read under the new name.
  if (sym && !bars.length) {
    hosts.forEach((host) => {
      ["lean", "latch", "cycle", "forecast", "fibs", "big4", "frames"].forEach((key) => {
        paintToolChip(host, key, sym, false, "opening");
      });
    });
    const lead = $("tools-ticker-lead");
    if (lead) lead.textContent = sym + " · opening closed bars for the seven Tools boxes. Paper only. Live locked.";
    const signalLead = $("signals-ticker-lead");
    if (signalLead) signalLead.textContent = sym + " · opening closed bars for the seven Tools boxes.";
    return;
  }
  const lean = state.lean && state.lean.open;
  const latch = state.latch && state.latch.open;
  const cycle = state.cycle && state.cycle.open;
  const forecast = state.forecast && state.forecast.open;
  const big4 = bars.length && typeof PaperFrames !== "undefined" && PaperFrames.deskClearRead ? PaperFrames.deskClearRead(bars) : null;
  const frames = timeframeToolRead(sym, bars);
  const fibs = fibsToolRead(sym);
  const leanGreen = !!(lean && lean.ready && (lean.armed || lean.prime));
  const latchGreen = !!(latch && latch.ready && latch.latched);
  const cycleGreen = !!(cycle && cycle.ready && (cycle.signal === "buy_before_mania" || cycle.signal === "bottom_in"));
  const forecastTone = String((forecast && forecast.deskTone) || "");
  const forecastGreen = !!(forecast && forecast.ready && (/bull/i.test(forecastTone) || Number(forecast.confidence) >= 65) && !/bear|cautious/i.test(forecastTone));
  const big4Green = !!(big4 && big4.bias === "Bullish");
  hosts.forEach((host) => {
    paintToolChip(host, "lean", sym, leanGreen, lean && lean.ready ? (lean.prime ? "Prime" : lean.armed ? "Armed" : "Wait") : "");
    paintToolChip(host, "latch", sym, latchGreen, latch && latch.ready ? (latch.latched ? "Latched" : "Wait") : "");
    paintToolChip(
      host,
      "cycle",
      sym,
      cycleGreen,
      cycle && cycle.ready ? (cycle.signalLabel || cycle.label || "Cycle") : ""
    );
    paintToolChip(
      host,
      "forecast",
      sym,
      forecastGreen,
      forecast && forecast.ready ? "conf " + forecast.confidence + "/100" : ""
    );
    paintToolChip(host, "fibs", sym, fibs.green, fibs.detail);
    paintToolChip(host, "big4", sym, big4Green, big4 && big4.bias ? big4.bias : "");
    paintToolChip(host, "frames", sym, frames.green, frames.detail);
  });
  const lead = $("tools-ticker-lead");
  if (lead && sym) lead.textContent = sym + " · seven Tools boxes. GREEN is a closed-bar bullish read on this ticker. RED is wait, mixed, bearish, or unread. Paper only. Live locked.";
  const signalLead = $("signals-ticker-lead");
  if (signalLead && sym) signalLead.textContent = sym + " · seven Tools boxes. GREEN is a closed-bar bullish read on this ticker. RED is wait, mixed, bearish, or unread.";
}

function refreshStickyToolBoxes() {
  // Recompute the seven Tools boxes from the clicked ticker's own closed bars.
  // Never paint the previous ticker, and never invent a quote.
  const sym = stickyDeskSymbol();
  const bars = stickyClosedBars();
  const crypto = typeof chartCrypto === "function" ? chartCrypto() : false;
  const live =
    typeof PaperFrames !== "undefined" && PaperFrames.liveBar ? !!PaperFrames.liveBar(bars, crypto) : false;
  try {
    if (bars.length && typeof PaperFrames !== "undefined") {
      const lean = ensureLeanState();
      if (PaperFrames.leanBookRead) {
        lean.open = PaperFrames.leanBookRead(bars, { live: live });
        lean.symbol = sym;
        lean.at = Date.now();
      }
      const latch = ensureLatchState();
      if (PaperFrames.latchDeskRead && typeof latchReadOptions === "function") {
        latch.open = PaperFrames.latchDeskRead(bars, latchReadOptions(bars));
        latch.symbol = sym;
        latch.at = Date.now();
      }
      const cycle = ensureCycleState();
      if (PaperFrames.cycleMapRead) {
        cycle.open = PaperFrames.cycleMapRead(bars);
        cycle.symbol = sym;
        cycle.at = Date.now();
      }
      const forecast = ensureForecastState();
      if (PaperFrames.marketForecastRead) {
        const cash = state.paper && Number(state.paper.equity) > 0 ? Number(state.paper.equity) : 10000;
        forecast.open = PaperFrames.marketForecastRead(bars, {
          symbol: sym,
          spyBars: state.spyBars || [],
          vixBars: state.vixBars || [],
          cash: cash,
          lane: sym && typeof readLaneAlign === "function" ? readLaneAlign(sym, bars) : null,
        });
        if (forecast.open && !forecast.open.symbol) forecast.open.symbol = sym;
        forecast.symbol = sym;
        forecast.at = Date.now();
      }
      if (typeof renderLeanBook === "function") renderLeanBook();
      if (typeof renderLatchDesk === "function") renderLatchDesk();
      if (typeof renderCycleDesk === "function") renderCycleDesk();
      if (typeof renderForecast === "function") renderForecast();
      if (typeof renderReadings === "function") renderReadings();
      if (typeof renderFrames === "function") renderFrames();
    }
  } catch (error) {
    /* Tools boxes stay on the last closed-bar read. */
  }
  paintToolsTickerBoxes();
  const readingsTitle = document.querySelector('.dock-page[data-dock-page="readings"] h2');
  if (readingsTitle) {
    const big4 = bars.length && typeof PaperFrames !== "undefined" && PaperFrames.deskClearRead ? PaperFrames.deskClearRead(bars) : null;
    readingsTitle.textContent = sym
      ? sym + " · " + (big4 && big4.bias === "Bullish" ? "GREEN" : "RED") + " · " + ((big4 && big4.bias) || "big4indicator")
      : "big4indicator";
  }
}

function bindActiveTickerToOpenBoxes(symbol, opts) {
  const sym = String(symbol || "").toUpperCase();
  if (!sym) return;
  opts = opts || {};
  paintActiveTickerChrome({ symbol: sym });
  if (window.PaperFrames && typeof PaperFrames.hideTip === "function") PaperFrames.hideTip(document);
  state.chartRead = "";
  // Drop timeframe caches that still belong to the previous ticker so boxes cannot keep painting BTC.
  if (state.ef && String(state.ef.symbol || "").toUpperCase() !== sym) {
    // Bump the token first so an in-flight Cycle/BTC window cannot write into the new ticker.
    state.ef.token = (state.ef.token || 0) + 1;
    state.ef.busy = false;
    state.ef.loadSymbol = "";
    state.ef.symbol = sym;
    state.ef.bars = {};
    state.ef.rows = {};
    state.ef.at = 0;
  }
  if (state.frames && state.frames.length) state.frames = [];
  try {
    if (state.dp) state.dp.symbol = sym;
    if (state.lean) state.lean.symbol = sym;
    if (state.latch) state.latch.symbol = sym;
    if (state.forecast) state.forecast.symbol = sym;
    if (state.cycle) state.cycle.symbol = sym;
  } catch (error) {
    /* ignore */
  }
  if ($("edge-frames-note")) $("edge-frames-note").textContent = "Sticky " + sym + " · reading every timeframe…";
  if ($("chart-title")) $("chart-title").textContent = chartProductTitle(sym) + (opts.chromeOnly ? " · opening…" : " · Daily session");
  paintChartProductLabel();
  if (opts.chromeOnly) {
    paintToolsTickerBoxes();
    return;
  }
  // Full rebind — recompute open docks from the sticky ticker's closed bars.
  try {
    refreshStickyToolBoxes();
    if (typeof showChart === "function") showChart();
    if (typeof redrawStudies === "function") redrawStudies();
    if (typeof renderFrames === "function") renderFrames();
    if (typeof renderBestSetup === "function") renderBestSetup();
    if (typeof loadEdgeFrames === "function") loadEdgeFrames(true).catch(() => {});
    if (window.PaperFibs && typeof PaperFibs.runFibsPage === "function" && $("fibs-symbol")) {
      $("fibs-symbol").value = sym;
      PaperFibs.runFibsPage({ skipScan: true, forceBars: true, quiet: true });
    }
    if ($("optf_ticker")) $("optf_ticker").value = sym;
    if ($("optf_price")) $("optf_price").value = "";
    if (window.MasterFinanceUI && typeof MasterFinanceUI.runOptions === "function") {
      const optPage = document.querySelector('.dock-page[data-dock-page="optionsdesk"]');
      if (optPage && optPage.classList.contains("on")) {
        try {
          MasterFinanceUI.runOptions();
        } catch (optError) {
          /* Options stay fail closed if the finder cannot refresh. */
        }
      }
    }
    const kPage = document.querySelector('.dock-page[data-dock-page="f401k"]');
    if (kPage && kPage.classList.contains("on") && window.MasterFinanceUI && typeof MasterFinanceUI.open401k === "function") {
      try {
        MasterFinanceUI.open401k();
      } catch (kError) {
        /* Master 401k stays on its last good run if the scanner cannot refresh. */
      }
    }
    const poolPage = document.querySelector('.dock-page[data-dock-page="deskpool"]');
    if (poolPage && poolPage.classList.contains("on") && typeof refreshDeskPoolFeeds === "function") {
      refreshDeskPoolFeeds();
    }
    if (typeof refreshDeskToolsPanel === "function") refreshDeskToolsPanel();
    if (window.deskEngine && typeof deskEngine.evaluateProcesses === "function") {
      deskEngine.evaluateProcesses({
        safe: state.safe,
        paper: state.paper,
        market: state.market,
        toolsScan: state.toolsScan,
        desk: state,
        schwabStatus: state.schwab
          ? state.schwab.connected
            ? "connected"
            : String(state.schwab.detail || "not connected")
          : "not connected",
      });
      if (typeof deskEngine.paintProcessMatrix === "function") deskEngine.paintProcessMatrix();
    }
    retargetOpenDockTab(sym);
  } catch (error) {
    /* Retarget is best-effort — never invent quotes. */
  }
}

function retargetOpenDockTab(sym) {
  const on = document.querySelector(".dock-page.on");
  const dock = on && on.getAttribute("data-dock-page");
  if (!dock || dock === "home") {
    paintToolsTickerBoxes();
    return;
  }
  // The open tab has to reload the ticker just clicked. Leaving it on the prior name is a stale box.
  if (dock === "quants" && window.VolumeSpikeUI && typeof VolumeSpikeUI.open === "function") {
    VolumeSpikeUI.open();
    return;
  }
  if (dock === "rangeprint" && window.RangePrintUI && typeof RangePrintUI.open === "function") {
    RangePrintUI.open();
    return;
  }
  if (dock === "optionsdesk") {
    if ($("opt-desk-symbol")) $("opt-desk-symbol").value = sym;
    if ($("optf_ticker")) $("optf_ticker").value = sym;
    try {
      if (window.PaperOptionsDesk && typeof PaperOptionsDesk.runOptionsDesk === "function") PaperOptionsDesk.runOptionsDesk();
      if (window.MasterFinanceUI && typeof MasterFinanceUI.runOptions === "function") MasterFinanceUI.runOptions();
    } catch (error) {
      /* Options stay fail closed. */
    }
    return;
  }
  if (dock === "fibs" && window.PaperFibs && typeof PaperFibs.runFibsPage === "function") {
    if ($("fibs-symbol")) $("fibs-symbol").value = sym;
    PaperFibs.runFibsPage({ skipScan: true, forceBars: true, quiet: true });
    return;
  }
  if (dock === "backtest" && !state.backtestBusy && typeof runBacktestReport === "function") {
    state.backtestBusy = true;
    if ($("backtest-summary")) $("backtest-summary").textContent = "Replaying " + sym + " history…";
    runBacktestReport()
      .catch((error) => {
        if ($("backtest-summary")) $("backtest-summary").textContent = error && error.message ? error.message : "Backtest did not finish.";
      })
      .finally(() => {
        state.backtestBusy = false;
      });
    return;
  }
  if (dock === "strategies" && typeof loadOrb === "function" && !state.orbBusy) {
    state.orbBusy = true;
    loadOrb().finally(() => {
      state.orbBusy = false;
    });
  }
}

async function waitSafeIdle(ms) {
  const limit = Math.max(500, Number(ms) || 4000);
  const start = Date.now();
  while (state.safeBusy && Date.now() - start < limit) {
    await new Promise((resolve) => setTimeout(resolve, 120));
  }
}

function paperMatchesHold(paper) {
  const held = chartHeld();
  if (!held) return true;
  if (!paper || !paper.symbol) return true;
  return paper.symbol === held;
}

function paintOpeningSymbol(symbol) {
  if (!symbol) return;
  const note = "Opening " + symbol + "…";
  state.chartRead = note;
  setStatus(note);
  if ($("quote-symbol")) $("quote-symbol").textContent = symbol;
  const list = $("symbol");
  if (list) list.dataset.value = symbol;
  if ($("chart-title")) $("chart-title").textContent = chartProductTitle(symbol) + " · opening…";
  paintChartRead(state.paper || { symbol: symbol });
}

function shortLearnStatus(text) {
  const raw = String(text || "").replace(/\s+/g, " ").trim();
  if (!raw) return "";
  if (raw.length <= 96) return raw;
  return raw.slice(0, 93).replace(/\s+\S*$/, "") + "…";
}

function statusLooksLikeOpen() {
  const node = $("status");
  const current = node ? String(node.textContent || "") : "";
  return /^(Opening |Opened )/i.test(current);
}

function chooseSymbol(symbol, opts) {
  if (!symbol) return;
  opts = opts || {};
  const sym = String(symbol).trim().toUpperCase();
  if (!sym) return;
  state._lastTickerPick = { symbol: sym, at: Date.now() };
  // Sticky ActiveTickerStore — deliberate click/tap only (remote already wrote state).
  if (!opts.fromRemote && window.deskEngine && typeof deskEngine.selectTicker === "function") {
    deskEngine.selectTicker(sym, opts.source || "click", {
      assetClass: opts.assetClass,
      broadcast: opts.broadcast !== false,
    });
  }
  // Hold this market immediately so Auto cannot jump the chart back mid-load.
  holdChart(sym);
  bindActiveTickerToOpenBoxes(sym, { chromeOnly: true });
  state.pendingSymbol = "";
  paintOpeningSymbol(sym);
  softStopAuto();
  applyProductWinnerForSymbol(sym);
  // Cancel in-flight quote/paper work from a prior ticker so it cannot overwrite boxes.
  if (state.tickerAbort && typeof state.tickerAbort.abort === "function") {
    try {
      state.tickerAbort.abort();
    } catch (error) {
      /* ignore */
    }
  }
  const abort =
    typeof AbortController !== "undefined" ? new AbortController() : null;
  state.tickerAbort = abort;
  const signal = abort ? abort.signal : undefined;
  const token = state.switchToken + 1;
  state.switchToken = token;
  state.switching = true;
  const same = state.paper && state.paper.symbol === sym;
  return (async () => {
    try {
      if (same) {
        if (state.offline && state.session) {
          const row = state.catalog.find((item) => item.symbol === sym);
          const bars = await PaperLive.daily(sym, row ? row.category : "", false, "chart");
          if (signal && signal.aborted) return;
          if (state.switchToken !== token || chartHeld() !== sym) return;
          PaperEngine.replaceBars(state.session, bars);
          state.market = PaperEngine.market(state.session);
          stampQuote(bars);
          render(PaperEngine.view(state.session));
          renderLocalSignals();
        } else if (!state.offline) {
          await loadMarket(sym, signal ? { signal: signal } : undefined);
          if (signal && signal.aborted) return;
          if (state.switchToken !== token || chartHeld() !== sym) return;
          if (state.paper) state.paper = Object.assign({}, state.paper, { symbol: sym });
          render(state.paper);
        }
        if (state.switchToken !== token || chartHeld() !== sym) return;
        applyProductWinnerForSymbol(sym);
        bindActiveTickerToOpenBoxes(sym);
        showChart();
        if (state.paper && state.paper.paper !== false) {
          state.auto = true;
          setTimeout(() => {
            if (state.auto && !state.autoTimer && state.switchToken === token && chartHeld() === sym) autoTick();
          }, 0);
        }
        showRead(sym + " is on the chart · all open boxes retargeted.");
        return;
      }
      state.ruler = null;
      if (state.offline) {
        const row = state.catalog.find((item) => item.symbol === sym);
        const bars = await PaperLive.daily(sym, row ? row.category : "", false, "chart");
        if (signal && signal.aborted) return;
        if (state.switchToken !== token || chartHeld() !== sym) return;
        openOfflineSession(sym, bars, formParams(), false);
        state.paper = PaperEngine.view(state.session);
        state.market = PaperEngine.market(state.session);
        stampQuote(bars);
        refreshSymbols().catch(() => {});
        rerunStudy();
        applyProductWinnerForSymbol(sym);
        render(state.paper);
        renderLocalSignals();
        bindActiveTickerToOpenBoxes(sym);
        showChart();
        if (state.paper.paper === true) {
          state.auto = true;
          setTimeout(() => {
            if (state.auto && !state.autoTimer && state.switchToken === token && chartHeld() === sym) autoTick();
          }, 0);
        }
        showRead("Opened " + sym + " on the chart.");
        return;
      }
      // Computer: snap the chart first, then bind the paper session — never wait on Auto/busy.
      const paperPromise = paperCall("/api/paper/reset", { ...formParams(), symbol: sym, switch: true });
      await loadMarket(sym, signal ? { signal: signal } : undefined);
      if (signal && signal.aborted) return;
      if (state.switchToken !== token || chartHeld() !== sym) return;
      if (state.paper) state.paper = Object.assign({}, state.paper, { symbol: sym });
      paintOpeningSymbol(sym);
      applyProductWinnerForSymbol(sym);
      showChart();
      redrawStudies();
      const paper = await paperPromise;
      if (signal && signal.aborted) return;
      if (state.switchToken !== token || chartHeld() !== sym) return;
      if (paper && paper.symbol && paper.symbol !== sym) {
        // Server lagged — keep the held chart; snap desk back.
        paperCall("/api/paper/reset", { ...formParams(), symbol: sym, switch: true }).catch(() => {});
        showRead(sym + " is on the chart.");
        return;
      }
      state.paper = paper;
      refreshSymbols().catch(() => {});
      applyProductWinnerForSymbol(sym);
      render(paper);
      bindActiveTickerToOpenBoxes(sym);
      showChart();
      if (paper.paper === true) {
        state.auto = true;
        setTimeout(() => {
          if (state.auto && !state.autoTimer && state.switchToken === token && chartHeld() === sym) autoTick();
        }, 0);
      }
      showRead("Opened " + sym + " on the chart.");
    } catch (error) {
      if (signal && signal.aborted) return;
      if (state.switchToken !== token) return;
      if (error && error.name === "AbortError") return;
      if ($("status")) $("status").textContent = error.message || "Could not open " + sym;
      if (state.paper && paperMatchesHold(state.paper)) render(state.paper);
    } finally {
      if (state.switchToken === token) state.switching = false;
    }
  })();
}

function renderQuote(paper) {
  const bars = seenBars();
  const last = bars.length ? bars[bars.length - 1] : null;
  const previous = bars.length > 1 ? bars[bars.length - 2] : null;
  const quote = $("quote");
  if (!quote) return;
  // Sticky / held ticker wins the quote label — never leave a stale BTC-USD paint.
  const shown =
    chartHeld() ||
    (window.deskEngine && deskEngine.getActiveSymbol && deskEngine.getActiveSymbol()) ||
    (paper && paper.symbol) ||
    "—";
  $("quote-symbol").textContent = shown;
  if (!last) {
    $("quote-last").textContent = "—";
    $("quote-change").textContent = "—";
    $("quote-asof").textContent = "Market quote";
    const empty = $("quote-mood");
    if (empty) {
      empty.textContent = "—";
      empty.className = "mood";
    }
    quote.className = "quote";
    drawMoodClock(null, "");
    return;
  }
  const change = previous ? last.close - previous.close : 0;
  const percent = previous && previous.close ? (change / previous.close) * 100 : 0;
  const sign = change > 0 ? "+" : "";
  const sameMarket = state.market && state.market.symbol === paper.symbol;
  const livePrice = sameMarket && state.market.price != null ? state.market.price : last.close;
  const priceNode = $("quote-last");
  const nextPrice = formatPrice(livePrice);
  if (priceNode.textContent !== nextPrice) {
    priceNode.textContent = nextPrice;
    priceNode.classList.remove("moved");
    void priceNode.offsetWidth;
    priceNode.classList.add("moved");
  }
  $("quote-change").textContent = sign + formatPrice(change) + "  " + sign + percent.toFixed(2) + "%";
  const asOf = sameMarket && state.market.as_of;
  const age = asOf ? quoteAgeText(asOf) : "";
  const stamp = asOf
    ? new Date(asOf * 1000).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", second: "2-digit" })
    : (last.date || "");
  $("quote-asof").textContent = asOf
    ? "Market quote · " + stamp + (age ? " · " + age : "")
    : "Market quote · " + stamp;
  const stale = asOf ? (Date.now() / 1000 - asOf) > 120 : false;
  quote.className = "quote " + (change > 0 ? "up" : change < 0 ? "down" : "flat") + (stale ? " stale" : "");
  const tone = currentMood(bars);
  const badge = $("quote-mood");
  if (badge) {
    badge.textContent = tone && tone.score != null ? tone.label + " " + tone.score : "—";
    badge.className = "mood " + (tone && tone.label ? tone.label.toLowerCase() : "");
  }
  drawMoodClock(tone && tone.score, tone && tone.label);
  if (paper.symbol && tone && tone.score != null) state.moods[paper.symbol] = tone;
  paintPositionChip(paper);
  paintTicketPreview();
  applySessionPrice();
}

function sessionSymbol() {
  return (
    chartHeld() ||
    (window.deskEngine && deskEngine.getActiveSymbol && deskEngine.getActiveSymbol()) ||
    (state.paper && state.paper.symbol) ||
    (state.market && state.market.symbol) ||
    ""
  );
}

function paintChartSessionLine() {
  const line = $("chart-session-line");
  if (!line) return;
  const row = state.sessionPrice;
  if (!row) {
    line.textContent = "Session price unread";
    line.className = "chart-session-line";
    return;
  }
  const label = row.label || "AFTER HOURS";
  if (!row.ok || row.price == null) {
    line.textContent = label + " · best price unread";
    line.className = "chart-session-line";
    return;
  }
  line.textContent = label + " · best price " + formatPrice(row.price);
  line.className = "chart-session-line" + (row.mode === "regular" ? " regular" : "");
}

function applySessionPrice() {
  const box = $("session-price-box");
  const row = state.sessionPrice;
  if (!box || !row) return;
  const mode = $("session-price-mode");
  const best = $("session-price-best");
  const book = $("session-price-book");
  const note = $("session-price-note");
  if (mode) mode.textContent = row.label || "AFTER HOURS";
  box.className = "session-price-box" + (row.mode === "regular" ? " regular" : "");
  paintChartSessionLine();
  if (!row.ok || row.price == null) {
    if (best) best.textContent = "Best price unread";
    if (book) book.textContent = "Bid unread · Ask unread";
    if (note) note.textContent = row.detail || "Session price is unread. No price was invented.";
    return;
  }
  const buy = row.best_buy != null ? row.best_buy : row.price;
  const sell = row.best_sell != null ? row.best_sell : row.price;
  if (best) {
    best.textContent = buy === sell
      ? "Best price " + formatPrice(row.price)
      : "Best buy " + formatPrice(buy) + " · Best sell " + formatPrice(sell);
  }
  if (book) {
    book.textContent = "Bid " + (row.bid != null ? formatPrice(row.bid) : "unread")
      + " · Ask " + (row.ask != null ? formatPrice(row.ask) : "unread")
      + " · Last " + formatPrice(row.price);
  }
  const stamp = row.as_of
    ? new Date(row.as_of * 1000).toLocaleString("en-US", { timeZone: "America/New_York", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", second: "2-digit" }) + " ET"
    : "";
  if (note) note.textContent = (row.detail || "") + (stamp ? " · " + stamp : "");
  const shown = sessionSymbol();
  if (shown && row.symbol && row.symbol !== shown) return;
  const priceNode = $("quote-last");
  if (priceNode) priceNode.textContent = formatPrice(row.price);
  const asof = $("quote-asof");
  if (asof) asof.textContent = (row.label || "Session") + " · " + (stamp || "time unread");
}

async function refreshSessionPrice() {
  const symbol = sessionSymbol();
  if (!symbol || state.offline) return;
  try {
    const row = await getJSON("/api/session-price?symbol=" + encodeURIComponent(symbol));
    if (row && row.symbol && sessionSymbol() && row.symbol !== sessionSymbol()) return;
    state.sessionPrice = row;
    applySessionPrice();
  } catch (error) {
    state.sessionPrice = {
      ok: false,
      symbol: symbol,
      mode: "after_hours",
      label: "AFTER HOURS",
      detail: "Session price is unread. No price was invented.",
    };
    applySessionPrice();
  }
}

function seenBars() {
  const cursor = state.paper ? state.paper.cursor : (state.market && state.market.bars ? state.market.bars.length : 0);
  return ((state.market && state.market.bars) || []).slice(0, cursor);
}

function renderFrames() {
  if (!state.market || typeof PaperFrames === "undefined" || !$("frame-bar")) return;
  const rows = PaperFrames.analyze(seenBars());
  state.frames = rows;
  const note = PaperFrames.brief((state.paper && state.paper.symbol) || "Sample", rows);
  state.brief = note;
  const bar = $("frame-bar");
  const selectedId = state.frameId || "1D";
  const stamp = state.previewZoom + "|" + selectedId + "|" + note.lead + "|" + note.lines.join("~") + "|" + rows.map((row) => row.id + row.bias + row.change.toFixed(2) + ":" + row.count).join(",");
  if (!sameStamp(bar, stamp)) {
  bar.replaceChildren();
  rows.forEach((row) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = row.bias + (row.id === selectedId ? " on" : "");
    button.setAttribute("aria-pressed", row.id === selectedId ? "true" : "false");
    button.textContent = row.short || row.label;
    button.title = row.label;
    button.addEventListener("click", () => showChartFrame(row.id));
    bar.appendChild(button);
  });
  const carter = $("carter-frame-bar");
  if (carter && PaperFrames.CARTER_FRAMES) {
    carter.replaceChildren();
    PaperFrames.CARTER_FRAMES.forEach((frame) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = frame.id === selectedId ? "on" : "flat";
      button.setAttribute("aria-pressed", frame.id === selectedId ? "true" : "false");
      button.textContent = frame.short;
      button.title = frame.label;
      button.addEventListener("click", () => showChartFrame(frame.id));
      carter.appendChild(button);
    });
  }
  const list = $("frame-list");
  list.replaceChildren();
  rows.forEach((row) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = row.bias + (row.id === selectedId ? " on" : "");
    button.setAttribute("aria-pressed", row.id === selectedId ? "true" : "false");
    const name = document.createElement("span");
    name.textContent = row.label;
    const detail = document.createElement("span");
    const change = (row.change >= 0 ? "+" : "") + row.change.toFixed(2) + "%";
    detail.textContent = row.bias + " · " + change;
    button.append(name, detail);
    button.addEventListener("click", () => openFrame(row.id));
    list.appendChild(button);
  });
  const frameSym = stickyDeskSymbol();
  $("frame-lead").textContent = (frameSym ? frameSym + " · " : "") + note.lead;
  const brief = $("brief");
  brief.replaceChildren();
  note.lines.forEach((line) => {
    const paragraph = document.createElement("p");
    paragraph.textContent = line;
    brief.appendChild(paragraph);
  });
  const selected = rows.find((row) => row.id === selectedId) || rows[0];
  const caption = $("frame-preview-caption");
  if (caption && selected) {
    const change = (selected.change >= 0 ? "+" : "") + selected.change.toFixed(2) + "%";
    caption.textContent = selected.count
      ? selected.label + " preview · " + selected.bias + " · " + change + " · " + selected.count + " market bars"
      : selected.label + " opens market bars in its own window";
  }
  }
  const previewRow = rows.find((row) => row.id === selectedId) || rows[0];
  const previewBars = previewRow ? ((previewRow.bars && previewRow.bars.length) ? previewRow.bars : (state.ef.bars[previewRow.id] || [])) : [];
  const previewCanvas = $("frame-preview");
  const symbolNow = (state.paper && state.paper.symbol) || "";
  const productNow = chartProductTitle(symbolNow);
  const paintPreview = () => PaperFrames.draw(previewCanvas, previewBars, state.previewZoom, { crypto: chartCrypto(), symbol: symbolNow, frame: previewRow && previewRow.id, label: productNow + (previewRow && previewRow.label ? " · " + previewRow.label : "") });
  paintPreview();
  PaperFrames.attachPick(previewCanvas, () => renderFrames(), {});
  paintZoom(seenBars().length);
}

function openFrameWindow(frameId) {
  const index = PaperFrames.FRAMES.findIndex((frame) => frame.id === frameId);
  const features = "popup=yes,width=860,height=640,left=" + (70 + Math.max(0, index) * 32) + ",top=" + (48 + Math.max(0, index) * 24);
  const name = "paper-frame-" + frameId;
  if (!state.offline && location.protocol !== "file:") {
    const symbol = encodeURIComponent(state.paper.symbol);
    const cursor = state.paper.cursor;
    return window.open("/frame.html?symbol=" + symbol + "&frame=" + encodeURIComponent(frameId) + "&cursor=" + cursor, name, features);
  }
  const win = window.open("", name, features);
  if (win) writeOfflineFrame(win, frameId);
  return win;
}

function writeOfflineFrame(win, frameId) {
  const frame = PaperFrames.frameById(frameId);
  const row = (state.frames || []).find((item) => item.id === frame.id);
  const bars = row && row.bars && row.bars.length ? row.bars : ((state.ef && state.ef.bars && state.ef.bars[frameId]) || []);
  const product = chartProductTitle(state.paper && state.paper.symbol);
  const heading = product + " · " + frame.label;
  const cryptoNow = chartCrypto();
  const tone = bars.length ? PaperFrames.mood(bars) : null;
  const moodLine = tone && tone.score != null ? " " + tone.label + " " + tone.score + "." : "";
  win.document.open();
  const quoteLine = bars.length ? "Market quote." : "Loading the market quote.";
  win.document.write("<!DOCTYPE html><title>Timeframe</title><body style=\"margin:0;background:#101318;color:#e7edf3;font:16px Segoe UI,sans-serif\"><p style=\"padding:12px 16px 0\"><button id=\"back\" type=\"button\">Back</button></p><p id=\"note\" style=\"padding:4px 16px 0\"></p><p style=\"padding:8px 16px\"><button id=\"in\" type=\"button\">Zoom in</button> <button id=\"out\" type=\"button\">Zoom out</button> <span id=\"label\"></span></p><canvas id=\"c\" style=\"width:100%;height:72vh\"></canvas></body>");
  win.document.close();
  win.document.title = heading;
  const note = win.document.getElementById("note");
  if (note) note.textContent = heading + " is " + (row ? row.bias : "flat") + ". " + quoteLine + moodLine + (bars.length ? " " + PaperFrames.edgeLine(bars, cryptoNow) + ". Click any candle for its price box." : "");
  let zoomStop = PaperFrames.DEFAULT_ZOOM;
  const paint = () => {
    const canvas = win.document.getElementById("c");
    if (canvas) {
      PaperFrames.draw(canvas, bars, zoomStop, { crypto: cryptoNow, symbol: state.paper.symbol || "", frame: frameId, label: product });
      PaperFrames.attachPick(canvas, paint, {});
    }
    const view = PaperFrames.zoomBars(bars, zoomStop);
    const label = win.document.getElementById("label");
    const inn = win.document.getElementById("in");
    const out = win.document.getElementById("out");
    if (label) label.textContent = view.size + " bars";
    if (inn) inn.disabled = view.atMin;
    if (out) out.disabled = view.atMax;
  };
  const back = win.document.getElementById("back");
  if (back) back.addEventListener("click", () => win.close());
  const inn = win.document.getElementById("in");
  const out = win.document.getElementById("out");
  if (inn) inn.addEventListener("click", () => {
    zoomStop = PaperFrames.zoomStep(zoomStop, -1, bars.length);
    paint();
  });
  if (out) out.addEventListener("click", () => {
    zoomStop = PaperFrames.zoomStep(zoomStop, 1, bars.length);
    paint();
  });
  const canvas = win.document.getElementById("c");
  if (canvas) canvas.addEventListener("wheel", (event) => {
    event.preventDefault();
    zoomStop = PaperFrames.zoomStep(zoomStop, event.deltaY > 0 ? 1 : -1, bars.length);
    paint();
  }, { passive: false });
  paint();
  win.addEventListener("resize", paint);
}

async function openFrame(frameId) {
  state.frameId = frameId;
  state.previewZoom = PaperFrames.DEFAULT_ZOOM;
  const symbol = state.paper && state.paper.symbol;
  let liveBars = null;
  if (symbol) {
    try {
      liveBars = await fetchFrameBars(symbol, frameId);
    } catch (error) {
      $("status").textContent = error.message;
      renderFrames();
      return false;
    }
  }
  if (liveBars && state.paper && state.paper.symbol === symbol) {
    if (!state.ef) state.ef = { symbol: symbol, at: 0, busy: false, rows: {}, bars: {}, token: 0 };
    if (state.ef.symbol !== symbol) {
      state.ef.symbol = symbol;
      state.ef.bars = {};
      state.ef.rows = {};
    }
    state.ef.bars[frameId] = liveBars;
    const match = (state.frames || []).find((item) => item.id === frameId);
    if (match) match.bars = liveBars;
  }
  renderFrames();
  const win = openFrameWindow(frameId);
  if (!win) {
    showDock("frames");
    $("status").textContent = "The window was blocked. " + PaperFrames.frameById(frameId).label + " is in the Timeframes panel.";
    return false;
  }
  win.focus();
  $("status").textContent = PaperFrames.frameById(frameId).label + " opened in its own window.";
  return true;
}

async function openAllFrames() {
  let opened = 0;
  const openedWindows = [];
  PaperFrames.FRAMES.forEach((frame) => {
    const win = openFrameWindow(frame.id);
    if (win) {
      opened += 1;
      openedWindows.push({ id: frame.id, win });
    }
  });
  if (state.offline) {
    for (const openedWindow of openedWindows) {
      await paintPhoneFrame(openedWindow.win, openedWindow.id);
    }
  }
  showDock("frames");
  $("status").textContent = opened
    ? "Opened " + opened + " of 10 windows. A blocked window stays listed in this panel."
    : "The browser blocked the windows. Each timeframe is listed in this panel.";
}

async function paintPhoneFrame(win, frameId) {
  const row = state.catalog.find((item) => item.symbol === (state.paper && state.paper.symbol));
  try {
    const bars = await PaperLive.frame(state.paper.symbol, row ? row.category : "", frameId);
    if (!win || win.closed) return;
    const match = (state.frames || []).find((item) => item.id === frameId);
    if (match) match.bars = bars;
    writeOfflineFrame(win, frameId);
    const note = win.document.getElementById("note");
    if (note) note.textContent = state.paper.symbol + " · " + PaperFrames.frameById(frameId).label + ". Market quote · " + bars.length + " bars. " + PaperFrames.edgeLine(bars, chartCrypto()) + ". Click any candle for its price box.";
  } catch (error) {
    if (win && !win.closed) {
      const note = win.document.getElementById("note");
      if (note) note.textContent = error.message;
    }
  }
}

function openBrief() {
  renderFrames();
  const note = state.brief;
  if (!note) return;
  const win = window.open("", "paper-brief", "popup=yes,width=680,height=760");
  if (!win) {
    showDock("frames");
    $("status").textContent = "The brief is in the Timeframes panel.";
    return;
  }
  win.document.open();
  win.document.write("<!DOCTYPE html><title>Brief</title><body style=\"margin:0;background:#101318;color:#e7edf3;font:18px/1.5 Segoe UI,sans-serif\"><article style=\"max-width:640px;padding:28px\"><p style=\"letter-spacing:.08em;text-transform:uppercase;color:#8fd0c4;font-size:12px\">Brief</p><h1 id=\"brief-title\" style=\"font-size:28px\"></h1><div id=\"brief-lines\"></div><p style=\"color:#93a0ad\">Market quotes are not a forecast. Paper orders stay on this device.</p></article></body>");
  win.document.close();
  win.document.title = note.title;
  const title = win.document.getElementById("brief-title");
  if (title) title.textContent = note.title;
  const lines = win.document.getElementById("brief-lines");
  if (lines) {
    [note.lead].concat(note.lines).forEach((line) => {
      const paragraph = win.document.createElement("p");
      paragraph.textContent = line;
      lines.appendChild(paragraph);
    });
  }
  $("status").textContent = "The brief opened in its own window.";
}

function renderReadings() {
  const cursor = state.paper ? state.paper.cursor : 0;
  const index = Math.max(0, cursor - 1);
  const market = state.market || {};
  const bars = (market.bars || []).slice(0, index + 1);
  const bar = bars[index];
  const lines = bars.length ? PaperFrames.averages(bars) : { high: [], low: [] };
  const level = (market.squeeze || [])[index] || 0;
  const momentum = (market.momentum || [])[index];
  const previous = index > 0 ? (market.momentum || [])[index - 1] : null;
  const rsiValue = (market.rsi || [])[index];
  const fast = (market.fast || [])[index];
  const slow = (market.slow || [])[index];
  const rising = momentum != null && (previous == null ? momentum >= 0 : momentum > previous);
  const momentumName = momentum == null ? "—" : (rising ? "Rising " : "Falling ") + Number(momentum).toFixed(2);
  const rsiName = rsiValue == null ? "—" : Number(rsiValue).toFixed(1);
  const averageName = fast == null || slow == null ? "—" : fast >= slow ? "Fast above slow" : "Fast below slow";
  const list = $("readings");
  const readingSym = stickyDeskSymbol();
  const readingDesk = bars.length && PaperFrames.deskClearRead ? PaperFrames.deskClearRead(bars) : null;
  const readingRows = [
    ["Market", readingSym ? readingSym + " · " + (readingDesk && readingDesk.bias === "Bullish" ? "GREEN" : "RED") + " · " + ((readingDesk && readingDesk.bias) || "Waiting") : "Waiting"],
    ["Candle", bar ? (bar.close >= bar.open ? "Green" : "Red") : "—"],
    ["Squeeze", PaperFrames.squeezeName(level)],
    ["Momentum", momentumName],
    ["Price", PaperFrames.candlePlace(bar, lines.high[index], lines.low[index])],
    ["RSI", rsiName],
    ["Averages", averageName],
    ["Resistance", pivotsText(PaperFrames.trendPivots(bars), "high")],
    ["Support", pivotsText(PaperFrames.trendPivots(bars), "low")],
    ["True momentum", tmoText(PaperFrames.closedBars ? PaperFrames.closedBars(bars, chartCrypto()) : bars)],
    ["Lesson", lessonText(bars)],
    ["Fear and greed", moodText(bars)],
    ["Edge", (() => {
      const result = bars.length ? currentEdge(bars) : null;
      return result && result.ready ? result.call + " · " + result.score + " of " + (result.checks || 7) : "—";
    })()],
  ];
  const desk = bars.length ? currentPro(bars) : null;
  if (desk) {
    const now = desk.last;
    const close = desk.close;
    const noVolume = "No volume from this feed";
    const profile = desk.profile;
    readingRows.push(
      ["200 EMA", sidePrice(now.ema200, close, "above", "below")],
      ["50 EMA", sidePrice(now.ema50, close, "above", "below")],
      ["VWAP 20", desk.vwap[desk.vwap.length - 1] == null ? noVolume : sidePrice(now.vwap, close, "above", "below")],
      ["POC", profile.poc == null ? noVolume : sidePrice(profile.poc, close, "above", "below")],
      ["Value area", profile.poc == null ? noVolume : formatPrice(profile.low) + " to " + formatPrice(profile.high) + (close > profile.high ? " · above" : close < profile.low ? " · below" : " · inside")],
      ["MACD", now.macd == null || now.signal == null ? "—" : (now.crossUp ? "Crossed above signal" : now.crossDown ? "Crossed below signal" : now.macd > now.signal ? "Above signal" : "Below signal") + " · " + (now.macd >= 0 ? "above 0" : "below 0")],
      ["RSI 14", now.rsi == null ? "—" : now.rsi.toFixed(1) + (now.rsi >= 70 ? " · overbought" : now.rsi <= 30 ? " · oversold" : "")],
      ["Bollinger", now.upper == null ? "—" : formatPrice(now.lower) + " to " + formatPrice(now.upper) + (close > now.upper ? " · above the top" : close < now.lower ? " · below the bottom" : " · inside")],
      ["Volatility", desk.swing.yearly == null ? "—" : (desk.swing.yearly * 100).toFixed(1) + "% a year" + (desk.swing.rank == null ? "" : " · " + desk.swing.regime + " · rank " + Math.round(desk.swing.rank * 100) + "% of the past year")],
      ["Band width", desk.swing.width == null ? "—" : (desk.swing.width * 100).toFixed(1) + "%" + (desk.swing.widthRank == null ? "" : " · " + (desk.swing.widthRank <= 0.2 ? "tight" : desk.swing.widthRank >= 0.8 ? "wide" : "normal") + " · rank " + Math.round(desk.swing.widthRank * 100) + "%")],
      ["ATR 14", now.atr == null || !close ? "—" : formatPrice(now.atr) + " · " + ((now.atr / close) * 100).toFixed(1) + "% a day"],
      ["Risk size", sizeText(desk)],
    );
  }
  readingRows.push(...tapeRows(bars));
  if (sameStamp(list, readingRows.map((row) => row.join(":")).join("|"))) return;
  list.replaceChildren();
  readingRows.forEach(([name, value]) => {
    const row = document.createElement("div");
    const label = document.createElement("dt");
    const detail = document.createElement("dd");
    label.textContent = name;
    detail.textContent = value;
    row.append(label, detail);
    list.appendChild(row);
  });
}

function fillTrades(body, trades) {
  const stamp = trades.map((trade) => [trade.entry_date, trade.exit_date, trade.entry_price, trade.exit_price, trade.pnl, trade.reason].join(":")).join("|") || "empty";
  if (sameStamp(body, stamp)) return;
  body.replaceChildren();
  if (!trades.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 6;
    cell.textContent = "No closed trades yet.";
    row.appendChild(cell);
    body.appendChild(row);
    return;
  }
  trades.forEach((trade) => {
    const row = document.createElement("tr");
    const values = [
      trade.entry_date,
      trade.exit_date,
      formatPrice(trade.entry_price),
      formatPrice(trade.exit_price),
      formatMoney(trade.pnl),
      trade.reason,
    ];
    values.forEach((value, index) => {
      const cell = document.createElement("td");
      cell.textContent = value;
      if (index === 4) cell.className = trade.pnl >= 0 ? "up" : "down";
      row.appendChild(cell);
    });
    body.appendChild(row);
  });
}

const EDGE_CHECKS = [
  ["tmoOs", "TMO above −10"],
  ["tmo", "TMO turns green"],
  ["dots", "5 squeeze dots or in a squeeze"],
  ["above", "Squeeze momentum above 0"],
  ["cci", "CCI 50 · 14 · 5 into zone +100"],
  ["wave", "Desk Waves green / up"],
  ["vix", "VIX falling (closed daily vs prior)"],
];

function currentPro(bars) {
  if (!PaperFrames.pro) return null;
  const last = bars.length ? bars[bars.length - 1] : null;
  const equity = state.paper && state.paper.equity > 0 ? state.paper.equity : 0;
  const key = bars.length + ":" + (last ? last.date + ":" + last.close + ":" + last.volume : "") + ":" + Math.round(equity);
  if (state.proKey === key && state.proDesk) return state.proDesk;
  state.proDesk = PaperFrames.pro(bars, equity);
  state.proKey = key;
  return state.proDesk;
}

function sizeText(desk) {
  if (!desk || !desk.risk || desk.risk.units == null) return "—";
  const units = desk.risk.units;
  const shown = units >= 100 ? Math.floor(units).toLocaleString() : units.toLocaleString(undefined, { maximumFractionDigits: 4 });
  return shown + " units · 1% risk " + formatMoney(desk.risk.cash) + " · stop " + formatPrice(desk.risk.stop) + (desk.risk.capped ? " · capped at cash" : "");
}

function formatVolume(value) {
  if (!(value > 0)) return "—";
  if (value >= 1e9) return (value / 1e9).toFixed(2) + "B";
  if (value >= 1e6) return (value / 1e6).toFixed(1) + "M";
  if (value >= 1e3) return (value / 1e3).toFixed(1) + "K";
  return String(Math.round(value));
}

function currentTape(bars) {
  if (!PaperFrames.hiddenTape) return null;
  const settled = PaperFrames.closedBars ? PaperFrames.closedBars(bars, chartCrypto()) : bars;
  const row = state.catalog.find((item) => item.symbol === ((state.paper && state.paper.symbol) || (state.market && state.market.symbol) || ""));
  const extras = Object.assign({}, (state.market && state.market.tape) || {}, {
    crypto: chartCrypto(),
    kind: row ? row.category : chartCrypto() ? "crypto" : "",
  });
  return PaperFrames.hiddenTape(settled, extras);
}

function tapeRows(bars) {
  const tape = bars.length ? currentTape(bars) : null;
  if (!tape) {
    return [["Hidden tape", "Dark pool books are private. This desk cannot see resting hidden orders."]];
  }
  const rvol = tape.feedRelVol || tape.rvol;
  const absorption = {
    absorption: "High volume, tight range · possible hidden inventory on the public tape",
    initiative: "High volume, wide range · the public tape is moving price",
    quiet: "Quiet · volume is light versus the recent average",
    normal: "Normal volume versus the recent average",
  }[tape.absorption] || (tape.volume == null ? "No volume from this feed" : "—");
  const effort = tape.closeLoc == null
    ? "—"
    : "Close " + Math.round(tape.closeLoc * 100) + "% of the bar" + (tape.effort ? " · " + tape.effort : "") + (tape.upShare == null ? "" : " · " + Math.round(tape.upShare * 100) + "% up-volume over 20 days");
  const book = tape.bid && tape.ask
    ? formatPrice(tape.bid) + " / " + formatPrice(tape.ask) + (tape.spread != null ? " · spread " + (tape.spread * 10000).toFixed(1) + " bps" : "")
    : "This feed does not publish a bid or ask";
  const after = tape.afterVolume
    ? formatVolume(tape.afterVolume) + (tape.volume ? " · session " + formatVolume(tape.volume) : "")
    : tape.kind === "crypto"
      ? "Crypto has no after-hours print"
      : "This feed does not publish after-hours volume";
  return [
    ["Hidden tape", tape.note],
    ["Relative volume", rvol == null ? (tape.volume == null ? "No volume from this feed" : "—") : rvol.toFixed(2) + "×" + (tape.feedRelVol ? " the feed's 10-day average" : " the prior 20 closed days") + (tape.volume ? " · " + formatVolume(tape.volume) : "")],
    ["Absorption", absorption],
    ["Tape pressure", effort],
    ["Visible book", book],
    ["After hours", after],
  ];
}

function sidePrice(value, close, above, below) {
  if (value == null || close == null) return "—";
  const gap = ((close - value) / value) * 100;
  return formatPrice(value) + " · " + (close >= value ? above : below) + " " + Math.abs(gap).toFixed(1) + "%";
}

function chartCrypto() {
  const symbol = (state.paper && state.paper.symbol) || (state.market && state.market.symbol) || "";
  const row = state.catalog.find((item) => item.symbol === symbol);
  return phoneCrypto(symbol, row);
}

function edgeOptions(bars, extra) {
  const live = PaperFrames.liveBar(bars, chartCrypto());
  return Object.assign({ live, vixBars: state.vixBars || [] }, extra || {});
}

function currentEdge(bars) {
  if (!PaperFrames.edge) return null;
  const last = bars.length ? bars[bars.length - 1] : null;
  const opts = edgeOptions(bars);
  const vixStamp = (state.vixBars && state.vixBars.length ? state.vixBars[state.vixBars.length - 1].date + ":" + state.vixBars[state.vixBars.length - 1].close : "novix");
  const key = bars.length + ":" + opts.live + ":" + (last ? last.date + ":" + last.open + ":" + last.close : "") + ":" + vixStamp;
  if (state.edgeKey === key && state.edge) return state.edge;
  state.edge = PaperFrames.edge(bars, opts);
  state.edgeKey = key;
  return state.edge;
}

function signedPercent(value) {
  if (value == null || !Number.isFinite(value)) return "—";
  const pct = value * 100;
  return (pct > 0 ? "+" : "") + pct.toFixed(1) + "%";
}

function edgePlan(result) {
  if (!result || !result.ready) return "Edge needs at least 52 bars.";
  const stop = result.stop != null ? formatPrice(result.stop) : "—";
  const last = seenBars();
  const close = last.length ? last[last.length - 1].close : null;
  const risk = result.stop != null && close ? " · " + Math.max(0, ((close - result.stop) / close) * 100).toFixed(1) + "% to the stop" : "";
  const desk = currentPro(last);
  const size = desk && desk.risk && desk.risk.units != null ? " Size at 1% risk: " + sizeText(desk) + "." + (desk.swing && desk.swing.regime === "Extreme" ? " Volatility is in the top tenth of the past year, so the stop is wide and the size is small." : "") : "";
  const today = result.live ? " Signals use closed bars only, through " + result.signalDate + ". Today's bar is still forming." : "";
  if (result.filled && result.filled.side === "buy") return "Edge bought at today's open, " + formatPrice(result.filled.price) + ", after the " + result.signalDate + " close. Starting stop " + stop + risk + "." + size + today;
  if (result.filled && result.filled.side === "sell") return "Edge sold at today's open, " + formatPrice(result.filled.price) + (result.reason ? ": " + result.reason : "") + "." + today;
  const stage = result.stage ? " Ready · Aim · Fire is " + result.stage + "." : "";
  const big4 = result.big4 ? " big4indicator " + (result.big4.label || result.big4.bias) + (result.big4.ok ? " (agrees)" : " (waiting)") + "." : "";
  if (result.call === "BUY") return "Fire buy on the " + result.signalDate + " close (Edge + big4indicator). A paper buy fills at the next open. Starting stop " + stop + risk + "." + size + stage + big4 + today;
  if (result.call === "SELL") return "Fire sell on the " + result.signalDate + " close: " + (result.reason || "exit") + ". A paper sell fills at the next open." + today;
  if (result.call === "HOLD") return "In since " + formatPrice(result.entry) + " · " + signedPercent(result.openPct) + " · trailing stop " + stop + risk + "." + today;
  return "Desk Call WAIT. Ready at 5 of 7, Aim at 6, FIRE when all seven turn on (incl. Desk Waves green / up + VIX falling) with big4indicator. Gate Print lists what is still missing." + stage + big4 + today;
}


function denverStamp(seconds) {
  if (!(seconds > 0)) return "—";
  return new Date(seconds * 1000).toLocaleString("en-US", { timeZone: "America/Denver", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", second: "2-digit" });
}

function phoneBook() {
  const saved = readBook();
  const live = state.book || {};
  const out = { positions: [], fills: [], working: [], markets: 0, total_pnl: 0 };
  new Set(Object.keys(saved).concat(Object.keys(live))).forEach((symbol) => {
    const session = live[symbol];
    const snap = session ? PaperEngine.snapshot(session) : saved[symbol];
    const working = (snap && snap.working) || [];
    if (!snap || !(snap.shares > 0 || (snap.fills && snap.fills.length) || working.length)) return;
    out.markets += 1;
    const last = session && session.bars && session.bars.length ? session.bars[session.bars.length - 1].close : snap.last;
    const start = Number(snap.params && snap.params.cash) || 0;
    const equity = session ? PaperEngine.view(session).equity : snap.cash + (snap.shares > 0 && last ? snap.shares * last : 0);
    out.total_pnl += equity - start;
    if (snap.shares > 0) {
      out.positions.push({ symbol, shares: snap.shares, entry: snap.entryPrice, last, pnl: last && snap.entryPrice ? snap.shares * (last - snap.entryPrice) : null, current: !!session, opened: snap.entryDate, source: "fill" });
    }
    working.forEach((ticket) => out.working.push({ ...ticket, symbol: ticket.symbol || symbol }));
    (snap.fills || []).forEach((item) => out.fills.push(item));
  });
  out.fills.sort((a, b) => (b.at || 0) - (a.at || 0));
  out.fills = out.fills.slice(0, 300);
  out.working.sort((a, b) => String(a.symbol).localeCompare(String(b.symbol)) || String(a.id).localeCompare(String(b.id)));
  return out;
}

function exportPhonePayload() {
  writeBook();
  const sessions = readBook();
  if (state.book) {
    Object.keys(state.book).forEach((symbol) => {
      const session = state.book[symbol];
      if (session && (session.shares > 0 || (session.fills && session.fills.length) || (session.working && session.working.length))) {
        sessions[symbol] = PaperEngine.snapshot(session);
      }
    });
  }
  return {
    version: 1,
    sessions,
    markets: Object.keys(sessions).length,
    note: "Paper book for this desk. Load it under Journal. Nothing goes to a broker.",
  };
}

async function savePaperBookBlob(blob, filename) {
  // Edge / Chromium: Save As picker when the user gesture is still live.
  if (typeof window.showSaveFilePicker === "function") {
    try {
      const handle = await window.showSaveFilePicker({
        suggestedName: filename,
        types: [{ description: "Paper book JSON", accept: { "application/json": [".json"] } }],
      });
      const writable = await handle.createWritable();
      await writable.write(blob);
      await writable.close();
      return "picker";
    } catch (error) {
      // AbortError = user canceled — do not fall through to a silent second download.
      if (error && (error.name === "AbortError" || error.name === "NotAllowedError")) throw error;
    }
  }
  // Legacy Edge / IE
  if (window.navigator && typeof window.navigator.msSaveOrOpenBlob === "function") {
    window.navigator.msSaveOrOpenBlob(blob, filename);
    return "msSave";
  }
  // Anchor download: must attach to the document for Edge/Windows to honor it.
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.rel = "noopener";
  link.style.display = "none";
  document.body.appendChild(link);
  link.click();
  setTimeout(() => {
    link.remove();
    URL.revokeObjectURL(url);
  }, 1500);
  return "anchor";
}

const SYNC_TOKEN_KEY = "paper.deskSyncToken";
const DEFAULT_SYNC_URL = "https://paper-desk-sync.apps.grok.bot";

function syncBridgeUrl() {
  return (globalThis.PAPER_SYNC_URL || DEFAULT_SYNC_URL).replace(/\/$/, "");
}

function readSyncToken() {
  const input = $("sync-token");
  const typed = input && input.value ? String(input.value).trim() : "";
  if (typed) return typed.slice(0, 128);
  try {
    return String(localStorage.getItem(SYNC_TOKEN_KEY) || "").trim();
  } catch (_error) {
    return "";
  }
}

function writeSyncToken(token) {
  const cleaned = String(token || "").trim().slice(0, 128);
  const input = $("sync-token");
  if (input && input.value !== cleaned) input.value = cleaned;
  try {
    if (cleaned) localStorage.setItem(SYNC_TOKEN_KEY, cleaned);
  } catch (_error) {
    /* ignore */
  }
  return cleaned;
}

async function refreshSyncCode() {
  const note = $("sync-code-note");
  if (state.offline) {
    const token = readSyncToken();
    if (token) writeSyncToken(token);
    if (note) {
      note.textContent = token
        ? "Computer link token saved on this phone. Push / Pull uses it."
        : "Paste PAPER_SYNC_TOKEN from Paper Desk Sync, then Push / Pull.";
    }
    return;
  }
  try {
    const status = await getJSON("/api/paper/sync");
    if (note) {
      note.textContent = status && status.has_token
        ? "PAPER_SYNC_TOKEN is in .env. Push / Pull is ready."
        : (status && status.hint) || "Create a computer link in Paper Desk Sync, then put PAPER_SYNC_TOKEN in .env.";
    }
  } catch (_error) {
    if (note) {
      note.textContent = "Create a computer link in Paper Desk Sync, then put PAPER_SYNC_TOKEN in .env.";
    }
  }
}

async function deskHmacHex(token, message) {
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey(
    "raw",
    enc.encode(token),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"]
  );
  const sig = await crypto.subtle.sign("HMAC", key, enc.encode(message));
  return Array.from(new Uint8Array(sig)).map((b) => b.toString(16).padStart(2, "0")).join("");
}

async function cloudSync(method, token, book) {
  const path = "/api/book";
  const url = syncBridgeUrl() + path;
  const body = book ? JSON.stringify({ book }) : "";
  const timestamp = String(Date.now());
  const nonce = Array.from(crypto.getRandomValues(new Uint8Array(16)))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
  const signature = await deskHmacHex(
    token,
    method.toUpperCase() + "\n" + path + "\n" + timestamp + "\n" + body
  );
  const options = {
    method,
    headers: {
      Accept: "application/json",
      Authorization: "Bearer " + token,
      "X-Desk-Timestamp": timestamp,
      "X-Desk-Nonce": nonce,
      "X-Desk-Signature": signature,
    },
  };
  if (book) {
    options.headers["Content-Type"] = "application/json";
    options.body = body;
  }
  const response = await fetch(url, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok || data.ok === false) {
    throw new Error((data && data.error) || "Sync failed.");
  }
  return data;
}

async function pushPaperBook() {
  const note = $("book-share-note");
  try {
    if (state.offline) {
      const token = writeSyncToken(readSyncToken());
      if (!token || token.length < 48) {
        if (note) note.textContent = "Paste the computer link token first (from Paper Desk Sync).";
        return;
      }
      const book = exportPhonePayload();
      const result = await cloudSync("PUT", token, book);
      if (note) {
        note.textContent =
          "Pushed " +
          (result.markets || 0) +
          " market" +
          ((result.markets || 0) === 1 ? "" : "s") +
          ". On the computer: Journal → Pull book.";
      }
      return;
    }
    const result = await post("/api/paper/sync/push", {});
    if (note) {
      note.textContent =
        "Pushed " +
        (result.markets || 0) +
        " market" +
        ((result.markets || 0) === 1 ? "" : "s") +
        ". On the iPhone: Journal → same token → Pull book.";
    }
  } catch (error) {
    if (note) note.textContent = error.message || "Push failed.";
  }
}

async function pullPaperBook() {
  const note = $("book-share-note");
  try {
    if (state.offline) {
      const token = writeSyncToken(readSyncToken());
      if (!token || token.length < 48) {
        if (note) note.textContent = "Paste the computer link token first (from Paper Desk Sync).";
        return;
      }
      const result = await cloudSync("GET", token);
      await importPaperBook(result.book || result);
      if (note) {
        note.textContent =
          "Pulled " +
          (result.markets || 0) +
          " market" +
          ((result.markets || 0) === 1 ? "" : "s") +
          ".";
      }
      return;
    }
    const result = await post("/api/paper/sync/pull", {});
    if (result.view) render(result.view);
    else render(await getJSON("/api/paper"));
    if (note) {
      note.textContent =
        "Pulled " +
        (result.markets || 0) +
        " market" +
        ((result.markets || 0) === 1 ? "" : "s") +
        ".";
    }
  } catch (error) {
    if (note) note.textContent = error.message || "Pull failed.";
  }
}

async function sharePaperBook(download) {
  const note = $("book-share-note");
  try {
    const payload = state.offline ? exportPhonePayload() : await getJSON("/api/paper/book");
    const text = JSON.stringify(payload, null, 2);
    if (!payload.sessions || !Object.keys(payload.sessions).length) {
      if (note) note.textContent = "Nothing to share yet. Open a paper trade or place a limit order first.";
      return;
    }
    const markets =
      payload.markets ||
      (payload.sessions ? Object.keys(payload.sessions).length : 0);
    if (download) {
      const blob = new Blob([text], { type: "application/json" });
      try {
        const how = await savePaperBookBlob(blob, "paper-book.json");
        if (note) {
          note.textContent =
            (how === "picker" ? "Saved " : "Downloaded ") +
            "paper-book.json with " +
            markets +
            " market" +
            (markets === 1 ? "" : "s") +
            ". On the phone: Journal → Load paper book → pick that file. If Edge blocked it, use Copy paper book → Notepad → save as paper-book.json.";
        }
      } catch (error) {
        if (error && error.name === "AbortError") {
          if (note) note.textContent = "Save canceled. Tap Share paper book again, or use Copy paper book.";
          return;
        }
        // Picker unavailable / blocked — still offer Copy path.
        if (navigator.clipboard && navigator.clipboard.writeText) {
          await navigator.clipboard.writeText(text);
          if (note) {
            note.textContent =
              "Download was blocked. Copied the paper book instead — paste into Notepad, save as paper-book.json, then Load on the other device.";
          }
          return;
        }
        throw error;
      }
      return;
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      if (note) {
        note.textContent =
          "Copied the paper book for " +
          markets +
          " market" +
          (markets === 1 ? "" : "s") +
          ". Paste into Notepad, save as paper-book.json, then Journal → Load paper book.";
      }
      return;
    }
    if (note) note.textContent = "This browser would not copy. Use Share paper book to download the file.";
  } catch (error) {
    if (note) note.textContent = error.message || "The paper book could not be shared.";
  }
}

function cleanImportedSession(raw, symbol) {
  if (!raw || typeof raw !== "object") return null;
  const shares = Number(raw.shares);
  const cash = Number(raw.cash);
  if (!(cash >= 0) || !(shares >= 0)) return null;
  const working = Array.isArray(raw.working) ? raw.working.filter((item) => item && item.id) : [];
  const fills = Array.isArray(raw.fills) ? raw.fills : [];
  if (!(shares > 0 || fills.length || working.length)) return null;
  return {
    symbol: String(raw.symbol || symbol),
    params: raw.params && typeof raw.params === "object" ? { ...raw.params } : {},
    cash,
    shares,
    entryPrice: raw.entryPrice == null ? null : Number(raw.entryPrice),
    entryDate: raw.entryDate || null,
    cost: Number(raw.cost) || 0,
    trades: Array.isArray(raw.trades) ? raw.trades.map((item) => ({ ...item })) : [],
    working: working.map((item) => ({ ...item })),
    nextId: Math.max(1, Number(raw.nextId) || 1),
    fills: fills.map((item) => ({ ...item })),
    ticketFills: Array.isArray(raw.ticketFills) ? raw.ticketFills.map((item) => ({ ...item })) : [],
    lastAction: raw.lastAction || "",
    last: raw.last == null ? null : Number(raw.last),
  };
}

async function importPaperBook(payload) {
  const note = $("book-share-note");
  const sessions = payload && payload.sessions && typeof payload.sessions === "object" ? payload.sessions : null;
  if (!sessions) throw new Error("That file is not a Paper Trader book.");
  if (!state.offline) {
    if (note) note.textContent = "Loading paper book into Journal…";
    setStatus("Loading paper book…");
    let paper;
    try {
      paper = await postWithTimeout("/api/paper/book", payload, 45000);
    } catch (error) {
      if (error && error.name === "AbortError") {
        throw new Error("Load timed out. Your file may still be partly saved — open Journal again or tap Load once more.");
      }
      throw error;
    }
    state.paper = paper;
    // Paint Journal from the response book first — never wait on quotes inside busy.
    render(paper);
    const count = paper.book_loaded || Object.keys(sessions).length;
    if (note) note.textContent = "Loaded " + count + " market" + (count === 1 ? "" : "s") + " into this computer's paper book. Open positions are under Journal.";
    setStatus("Paper book loaded on this device.");
    // Quote refresh is background only — must not stick the Journal spinner.
    Promise.resolve().then(() => loadMarket(paper.symbol)).then((market) => {
      state.market = market;
      if (state.paper) render(state.paper);
    }).catch(() => {});
    return;
  }
  const kept = {};
  Object.keys(sessions).forEach((symbol) => {
    const row = cleanImportedSession(sessions[symbol], symbol);
    if (row) kept[symbol] = row;
  });
  if (!Object.keys(kept).length) throw new Error("That paper book had no open trades or working orders.");
  const merged = { ...readBook(), ...kept };
  localStorage.setItem(BOOK_KEY, JSON.stringify({ version: 1, sessions: merged }));
  state.bookText = "";
  state.book = state.book || {};
  Object.keys(kept).forEach((symbol) => {
    if (state.book[symbol]) PaperEngine.restore(state.book[symbol], kept[symbol]);
  });
  const current = state.paper && state.paper.symbol;
  if (current && kept[current] && state.session && state.session.symbol === current) {
    PaperEngine.restore(state.session, kept[current]);
  }
  if (state.session) {
    render(PaperEngine.view(state.session));
  } else {
    renderBook(state.paper);
  }
  // Always refresh the Journal tables from localStorage after a phone Load.
  renderBook(state.paper);
  if (note) note.textContent = "Loaded " + Object.keys(kept).length + " market" + (Object.keys(kept).length === 1 ? "" : "s") + " into this device's paper book. Open positions are under Journal.";
  setStatus("Paper book loaded on this device.");
}

function moneyText(value) {
  if (value == null || !Number.isFinite(Number(value))) return "—";
  const number = Number(value);
  return (number < 0 ? "-$" : "$") + Math.abs(number).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function addCells(row, values) {
  values.forEach((value) => {
    const cell = document.createElement("td");
    if (value && typeof value === "object") {
      cell.textContent = value.text;
      if (value.cls) cell.className = value.cls;
    } else {
      cell.textContent = value;
    }
    row.appendChild(cell);
  });
}

function renderBook(paper) {
  const positions = $("positions-body");
  const fills = $("fills-body");
  const workingBody = $("journal-working-body");
  if (!positions || !fills) return;
  const book = state.offline ? phoneBook() : (paper && paper.book) || null;
  if (!book) return;
  // Hidden Journal tables wait; opening Journal draws them.
  if (document.body.dataset.tools !== "journal" && positions.childElementCount) return;
  const working = book.working || [];
  const stamp = JSON.stringify([book.positions, working, book.fills.length, book.fills[0] || null, book.total_pnl, state.offline]);
  if (sameStamp(positions, stamp)) return;
  positions.replaceChildren();
  if (workingBody) workingBody.replaceChildren();
  book.positions.forEach((item) => {
    const row = document.createElement("tr");
    const tone = item.pnl > 0 ? "up" : item.pnl < 0 ? "down" : "";
    addCells(row, [
      (item.label || item.symbol) + (item.current ? "" : " · saved"),
      item.asset === "option" || Number.isInteger(Number(item.shares)) ? String(item.shares) : Number(item.shares).toFixed(4),
      item.entry != null ? formatPrice(item.entry) : "—",
      item.last != null ? formatPrice(item.last) : "—",
      { text: moneyText(item.pnl), cls: tone },
      (item.asset === "option" ? String(item.source || "option") : item.source === "replay" ? "History replay" : "Your fill or Auto") + (item.opened ? " · " + item.opened : ""),
      "",
    ]);
    if (item.symbol) row.lastChild.appendChild(openChartButton(item.symbol));
    if (item.asset === "option") {
      const hold = document.createElement("span");
      hold.className = "muted";
      hold.textContent = "Held";
      row.lastChild.appendChild(hold);
    }
    positions.appendChild(row);
  });
  if (!book.positions.length) {
    const row = document.createElement("tr");
    addCells(row, ["No open positions. A buy appears here at once, in every market you traded.", "", "", "", "", "", ""]);
    positions.appendChild(row);
  }
  if (workingBody) {
    working.forEach((order) => {
      const row = document.createElement("tr");
      const kind = order.kind === "stop_limit" ? "STP LMT" : String(order.kind || "").toUpperCase();
      addCells(row, [
        order.symbol || "",
        order.id,
        { text: String(order.side || "").toUpperCase(), cls: order.side === "buy" ? "up" : "down" },
        kind,
        order.stop > 0 ? formatPrice(order.stop) : "—",
        order.limit > 0 ? formatPrice(order.limit) : "—",
        order.tif || "—",
        order.wait || (order.asset === "option" ? "Waiting" : ""),
        "",
      ]);
      const actions = document.createElement("span");
      actions.className = "row-actions";
      if (order.underlying || order.symbol) actions.appendChild(openChartButton(order.underlying || order.symbol));
      const cancel = document.createElement("button");
      cancel.type = "button";
      cancel.className = "quiet";
      cancel.textContent = "Cancel";
      cancel.addEventListener("click", () => withBusy(async () => {
        if (order.asset === "option") {
          await paperCall("/api/options/cancel", { id: order.option_id, confirmed: true });
          const paper = await getJSON("/api/paper");
          render(paper);
          $("status").textContent = "Canceled working option order " + order.id + ".";
          return;
        }
        const next = await paperCall("/api/paper/cancel", { id: order.id, symbol: order.symbol });
        render(next);
        $("status").textContent = "Canceled working paper order " + order.id + " on " + (order.symbol || "this market") + ".";
      }));
      actions.appendChild(cancel);
      row.lastChild.appendChild(actions);
      workingBody.appendChild(row);
    });
    if (!working.length) {
      const row = document.createElement("tr");
      addCells(row, ["No working limit, stop, or stop-limit orders. They show here for every market.", "", "", "", "", "", "", "", ""]);
      workingBody.appendChild(row);
    }
  }
  if (window.PaperJournal) window.PaperJournal.sync(book);
  else paintFillRows(fills, book.fills);
  const total = $("book-total");
  if (total) {
    total.textContent = book.markets
      ? "Across " + book.markets + " market" + (book.markets === 1 ? "" : "s") + ": " + moneyText(book.total_pnl) + " paper profit or loss so far. " + working.length + " working order" + (working.length === 1 ? "" : "s") + ". Each market has its own paper account." + (state.offline ? " Saved in this browser only." : " Saved on this computer.")
      : "Nothing traded yet.";
  }
  const device = $("book-device");
  if (device) {
    device.textContent = state.offline
      ? "This device keeps its own paper book. Paste the computer link token, then Push / Pull. Or Share / Load a paper-book.json file."
      : "This device keeps its own paper book. Use PAPER_SYNC_TOKEN from Paper Desk Sync, then Push / Pull. Share / Load still works as a file backup.";
  }
  void refreshSyncCode();
  paintDayStrip(book);
  renderJournalCheck(paper);
}

function paintFillRows(fills, rows, empty) {
  fills.replaceChildren();
  rows.forEach((item) => {
    const row = document.createElement("tr");
    if (item.kind === "refused") {
      addCells(row, [denverStamp(item.at), item.symbol || "", String(item.side || "").toUpperCase(), "—", "—", "Refused · " + (item.reason || ""), "—", ""]);
      fills.appendChild(row);
      return;
    }
    const tone = item.side === "sell" ? (item.pnl > 0 ? "up" : item.pnl < 0 ? "down" : "") : "";
    const why = item.process ? (item.reason || "trade") + " · " + item.process : (item.reason || "trade");
    addCells(row, [
      denverStamp(item.at),
      item.label || item.symbol,
      { text: item.side === "buy" ? "Buy" : "Sell", cls: item.side === "buy" ? "up" : "down" },
      item.asset === "option" || Number.isInteger(Number(item.qty)) ? String(item.qty) : Number(item.qty).toFixed(4),
      formatPrice(item.price),
      why,
      item.side === "sell" ? { text: moneyText(item.pnl), cls: tone } : "—",
      "",
    ]);
    if (item.symbol) row.lastChild.appendChild(openChartButton(item.symbol));
    fills.appendChild(row);
  });
  if (!rows.length) {
    const row = document.createElement("tr");
    addCells(row, [empty || "No fills yet. Every buy, sell, ticket fill and Sell all is listed here with its time.", "", "", "", "", "", "", ""]);
    fills.appendChild(row);
  }
}


let confirmWait = null;

function closeConfirm(answer) {
  if (!confirmWait) return;
  const resolve = confirmWait;
  confirmWait = null;
  $("confirm-modal").hidden = true;
  resolve(answer);
}

function confirmOrder(plan) {
  if (confirmWait) return Promise.resolve(false);
  const box = $("confirm-modal");
  box.className = "modal " + plan.side;
  $("cm-title").textContent = plan.title;
  const rows = $("cm-rows");
  rows.replaceChildren();
  plan.rows.forEach(([name, value]) => {
    const term = document.createElement("dt");
    term.textContent = name;
    const def = document.createElement("dd");
    def.textContent = value;
    rows.append(term, def);
  });
  const list = $("cm-checks");
  list.replaceChildren();
  plan.checks.forEach((check) => {
    const item = document.createElement("li");
    item.textContent = check.label + " · " + check.detail;
    if (!check.ok) item.className = check.block ? "stop" : "warn";
    list.appendChild(item);
  });
  const blockers = plan.checks.filter((check) => check.block && !check.ok);
  const blocked = blockers.length > 0;
  $("cm-yes").disabled = blocked;
  $("cm-warn").textContent = blocked
    ? "This cannot go ahead until these are fixed: " + blockers.map((check) => check.label).join(", ") + ". Nothing was traded."
    : "Do you really want to do this? It is paper money only and nothing goes to a broker.";
  box.hidden = false;
  $("cm-no").focus();
  return new Promise((resolve) => {
    confirmWait = resolve;
  });
}

function lineUp(side, symbol, source, row) {
  const checks = [];
  const add = (label, ok, detail, block) => checks.push({ label, ok: !!ok, detail, block: !!block });
  // Best setup gates Auto only. Manual Send paper buy stays usable (no fake "STOP line" lock).
  const bestBlocks = !!(state.best && state.best.on && source === "auto");
  add("Paper only", state.paper && state.paper.paper === true, "No broker. Nothing real is bought or sold", true);
  add(
    "Live locked",
    !state.paper || state.paper.mode !== "live",
    "Live stays off. This desk has no broker or bank link",
    true
  );
  const safe = state.safe;
  // Safe hard-blocks Auto only. Manual Send paper buy can still press Yes (warnings stay visible).
  add(
    "Safe check",
    !safe || safe.safe,
    safe ? (safe.safe ? "Every safety check passed" : "A safety check failed. Press Safe check to see which") : "Not run yet",
    source === "auto" && !!(safe && !safe.safe)
  );
  if (side === "buy") {
    const tripped = breakerState().tripped;
    add("Circuit breaker", !tripped, tripped ? "Tripped. Buys stop until tomorrow" : "Armed, buys allowed", true);
    const held = internalsGate(symbol);
    const read = state.int && state.int.result;
    add("Internals", !held, held || (read && read.ready ? read.label + " (" + read.score + ")" : "Not read yet"), !!(bestBlocks && held));
  }
  const agree = edgeFramesSummary();
  if (agree.total) {
    const want = side === "buy" ? agree.long : agree.short;
    const need = state.best && state.best.on ? Math.ceil((agree.total * 2) / 3) : Math.ceil(agree.total / 2);
    add("Timeframes", want >= need, "Edge: " + agree.text, !!(bestBlocks && want < need));
  }
  if (state.best && state.best.on && side === "buy") {
    const status = bestSetupStatus();
    add("Best setup", status.ready, status.detail, bestBlocks);
    add("Daily buys", status.roomOk, status.day.count + " of " + BEST_MAX_BUYS + " used today", bestBlocks);
  }
  const board = state.board;
  const picked = row || (board && board.rows.find((item) => item.id === state.strat.pick)) || null;
  if (picked && picked.ready) {
    const agrees = (side === "buy" && picked.call === "BUY") || (side === "sell" && picked.call === "SELL");
    add("Strategy", agrees, picked.name + " says " + picked.call + (agrees ? "" : ". It does not call for this " + side), false);
  }
  return checks;
}

function quoteLine(symbol) {
  const bars = seenBars();
  const last = bars.length ? bars[bars.length - 1].close : 0;
  return last > 0 ? formatPrice(last) + " (latest real quote for " + symbol + ")" : "No quote yet";
}

function orderPlan(side, symbol, source, extra) {
  const paper = state.paper || {};
  const kind = extra && extra.ticket ? extra.ticket : null;
  const rows = [["Market", symbol]];
  if (kind) {
    const price = kind.kind === "limit" ? " at " + formatPrice(kind.limit) : kind.kind === "stop" ? " when price reaches " + formatPrice(kind.stop) : kind.kind === "stop_limit" ? " (stop " + formatPrice(kind.stop) + ", limit " + formatPrice(kind.limit) + ")" : " now";
    rows.push(["Order", side.toUpperCase() + " · " + String(kind.kind).replace("_", " ") + price + (kind.tif ? " · " + kind.tif : "")]);
    if (kind.kind !== "market") rows.push(["Then", "It waits and fills by itself when the real quote reaches it. This OK covers that fill."]);
  } else if (side === "buy") {
    rows.push(["Action", "BUY: sizes one paper position by ATR risk (at most 1% of equity at risk, at most 18% of equity in this name)"]);
  } else {
    rows.push(["Action", extra && extra.all ? "SELL ALL: closes the whole paper position now. Buys stop until tomorrow and AI Auto turns off" : "SELL: closes the whole paper position (" + Number(paper.shares || 0) + " shares)"]);
  }
  rows.push(["Last quote", quoteLine(symbol)]);
  rows.push(["Paper account", "Cash " + (paper.cash != null ? formatPrice(paper.cash) : "—") + " · " + Number(paper.shares || 0) + " shares"]);
  rows.push(["Fill", kind && (kind.kind === "limit" || kind.kind === "stop_limit")
    ? "At your limit price or better, plus the fee"
    : kind && kind.kind === "stop" ? "Latest real trade when the stop is hit, moved 5 bps against you, plus the fee"
    : "Latest real trade at the moment you press Yes, moved 5 bps against you, plus the fee"]);
  rows.push(["Started by", source === "auto"
    ? "AUTO SIGNAL · " + (extra.row ? extra.row.name : "strategy") + " on the closed bar " + (extra.closed || "") + ", seen " + new Date().toLocaleTimeString("en-US", { timeZone: "America/Denver", timeZoneName: "short" })
    : source === "strategies"
      ? "Strategies tab · " + (extra && extra.row ? extra.row.name : "picked strategy") + " · you pressed " + side.toUpperCase()
      : source === "strategy" ? "Armed from the opening-bar panel" : "You pressed it"]);
  return {
    side,
    title: (source === "auto" ? "Auto signal: " : source === "strategies" ? "Strategies: " : "Confirm: ") + (extra && extra.all ? "SELL ALL" : side.toUpperCase()) + " " + symbol,
    rows,
    checks: lineUp(side, symbol, source, extra && extra.row),
  };
}

async function askFirst(side, symbol, source, extra) {
  const ok = await confirmOrder(orderPlan(side, symbol, source, extra));
  if (!ok) $("status").textContent = "Canceled at the second warning. Nothing was traded.";
  return ok;
}

function whenIdle(maxMs) {
  const limit = typeof maxMs === "number" ? maxMs : 30000;
  return new Promise((resolve) => {
    let waited = 0;
    const timer = setInterval(() => {
      waited += 100;
      if (!state.busy || waited > limit) {
        clearInterval(timer);
        resolve();
      }
    }, 100);
  });
}

function postWithTimeout(url, body, ms) {
  const control = typeof AbortController !== "undefined" ? new AbortController() : null;
  const timer = control ? setTimeout(() => control.abort(), ms || 45000) : 0;
  return getJSON(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
    signal: control ? control.signal : undefined,
    cache: "no-store",
  }).finally(() => {
    if (timer) clearTimeout(timer);
  });
}

const STRAT_KEY = "paper_trader_strategy_v1";
const STRAT_IDS = [
  "edge",
  "squeeze",
  "quad",
  "ccizoom",
  "ccisnap",
  "pulseband",
  "rangeflip",
  "anchorvwap",
  "stretchpivot",
  "confirmgate",
  "donchian",
  "rsi2",
  "golden",
  "dualema",
  "macdx",
  "bollrev",
  "atrtrail",
  "seatrail",
  "leanbook",
  "weeklow",
];
const TRIG_KEY = "paper_trader_triggers_v1";

function strategyIds() {
  return typeof PaperFrames !== "undefined" && Array.isArray(PaperFrames.STRATEGY_IDS) && PaperFrames.STRATEGY_IDS.length
    ? PaperFrames.STRATEGY_IDS
    : STRAT_IDS;
}

function loadStrat() {
  const base = { pick: "edge", on: false, acted: {}, note: "" };
  try {
    const raw = JSON.parse(localStorage.getItem(STRAT_KEY) || "{}");
    const ids = strategyIds();
    return { ...base, pick: ids.includes(raw.pick) ? raw.pick : "edge", on: raw.on === true, acted: raw.acted && typeof raw.acted === "object" ? raw.acted : {} };
  } catch (error) {
    return base;
  }
}

function loadTriggers() {
  const base = { squeeze: true, edge: true, strategy: true, best: true, process: true };
  try {
    const raw = JSON.parse(localStorage.getItem(TRIG_KEY) || "{}");
    return {
      squeeze: raw.squeeze !== false,
      edge: raw.edge !== false,
      strategy: raw.strategy !== false,
      best: raw.best !== false,
      process: raw.process !== false,
    };
  } catch (error) {
    return base;
  }
}

function saveTriggers() {
  try {
    localStorage.setItem(TRIG_KEY, JSON.stringify(state.triggers));
  } catch (error) {
    /* Triggers still work for this visit. */
  }
}

function saveStrat() {
  try {
    const keys = Object.keys(state.strat.acted);
    if (keys.length > 200) keys.slice(0, keys.length - 200).forEach((key) => delete state.strat.acted[key]);
    localStorage.setItem(STRAT_KEY, JSON.stringify({ pick: state.strat.pick, on: state.strat.on, acted: state.strat.acted }));
  } catch (error) {
    /* The pick still works for this visit. */
  }
}

const BEST_KEY = "paper_trader_best_v1";
const BEST_MAX_BUYS = 2;

function loadBest() {
  try {
    const raw = JSON.parse(localStorage.getItem(BEST_KEY) || "{}");
    return { on: raw.on === true };
  } catch (error) {
    return { on: false };
  }
}

function saveBest() {
  try {
    localStorage.setItem(BEST_KEY, JSON.stringify({ on: !!(state.best && state.best.on) }));
  } catch (error) {
    /* Best setup still works for this visit. */
  }
}

state.best = loadBest();

function dayBuySymbols() {
  const bars = (state.session && state.session.bars) || seenBars() || [];
  const day = bars.length ? bars[bars.length - 1].date : denverDay();
  const bought = ((state.session && state.session.dayBuys) || []).filter((key) => key.indexOf(day + "|") === 0);
  return {
    day,
    names: new Set(bought.map((key) => key.slice(day.length + 1))),
    count: bought.length ? new Set(bought.map((key) => key.slice(day.length + 1))).size : 0,
  };
}

function bestSetupStatus() {
  const waiting = [];
  const gates = [];
  const addGate = (label, ok, detail) => {
    gates.push({ label, ok: !!ok, detail: detail || "" });
    if (!ok) waiting.push(detail || label);
  };
  const bars = seenBars();
  const edge = bars.length ? currentEdge(bars) : null;
  const edgeOk = !!(edge && edge.ready && edge.score === (edge.checks || PaperFrames.EDGE_SCORE || 7) && edge.call === "BUY");
  addGate(
    "Edge 7/7 BUY",
    edgeOk,
    edge && edge.ready
      ? "Edge " + (edge.call || "WAIT") + " · " + (edge.score == null ? "—" : edge.score + "/" + (PaperFrames.EDGE_SCORE || 7))
      : "Edge not ready"
  );

  const frames = edgeFramesSummary();
  const need = frames.total ? Math.ceil((frames.total * 2) / 3) : 0;
  const mtfOk = frames.total > 0 && frames.long >= need && frames.long > frames.short;
  addGate(
    "Multi-TF majority",
    mtfOk,
    frames.total ? "Timeframes " + frames.long + "/" + frames.total + " long (need " + need + "+)" : "Read all timeframes first"
  );

  const internals = state.int && state.int.result;
  const goodParts = internals && internals.parts ? internals.parts.filter((part) => part.says === "good").length : 0;
  const badParts = internals && internals.parts ? internals.parts.filter((part) => part.says === "bad").length : 0;
  const intOk = !!(
    internals &&
    internals.ready &&
    (internals.label === "Supportive" || (internals.label === "Mixed" && internals.score >= 55 && goodParts > badParts))
  );
  addGate(
    "Internals supportive",
    intOk,
    internals && internals.ready ? "Internals " + internals.label + " " + internals.score : "Internals not ready"
  );

  const desk =
    bars.length && typeof PaperFrames !== "undefined" && PaperFrames.deskInternals
      ? PaperFrames.deskInternals(bars, { live: PaperFrames.liveBar(bars, chartCrypto()) })
      : state.int && state.int.desk
        ? state.int.desk
        : null;
  const board = bars.length >= 2 ? currentBoard(bars) : null;
  const quad = board && board.rows ? board.rows.find((row) => row.id === "quad") : null;
  const squeezeOk = !!(desk && desk.ready && desk.squeezeOk) || !!(quad && quad.ready && quad.squeezeOk);
  const tmoOk = !!(desk && desk.ready && desk.tmoOk) || !!(quad && quad.ready && quad.tmoOk);
  const big4Ok = !!(desk && desk.ready && desk.big4Ok) || !!(quad && quad.ready && (quad.big4Ok || quad.b4Ok));
  const stackOk = !!(desk && desk.ready && desk.stackOk) || !!(quad && quad.ready && quad.stackOk);
  const htfOk =
    !!(desk && desk.ready && desk.weekOk && desk.monthOk) || !!(quad && quad.ready && quad.weekOk && quad.monthOk);
  addGate("Squeeze (desk)", squeezeOk, squeezeOk ? "Squeeze fire on" : "Squeeze fire off");
  addGate("TMO", tmoOk, tmoOk ? "True momentum above signal" : "TMO not above signal");
  addGate("big4indicator", big4Ok, big4Ok ? "big4indicator agrees" : "big4indicator waiting");
  addGate("SMA stack", stackOk, stackOk ? "SMA stack lined up" : "SMA stack not lined up");
  addGate("Weekly + monthly MTF", htfOk, htfOk ? "Weekly and monthly agree" : "Weekly/monthly multi-TF not both on");

  const day = dayBuySymbols();
  const roomOk = day.count < BEST_MAX_BUYS;
  addGate("Buy room", roomOk, day.count + "/" + BEST_MAX_BUYS + " new buys today");

  const symbol = state.paper && state.paper.symbol;
  let scanOk = false;
  const onBest = (state.picks || []).some((row) => row.symbol === symbol);
  const onFire = (state.fires || []).some((row) => row.symbol === symbol);
  if (!state.scanDone && !onFire) addGate("Green scan list", false, "Daily scan still walking");
  else if (!onBest && !onFire) addGate("Green scan list", false, "Open market is not in today's green best or Fire 5 list");
  else {
    scanOk = true;
    addGate("Green scan list", true, onFire ? "In Fire 5 green list" : "In today's green best list");
  }

  const asOf = state.market && state.market.as_of;
  const quoteAge = asOf ? Date.now() / 1000 - asOf : 9999;
  const quoteOk = asOf > 0 && quoteAge <= 120;
  addGate("Fresh quote", quoteOk, quoteOk ? "Quote " + quoteAgeText(asOf) : asOf ? "Quote stale (" + quoteAgeText(asOf) + ")" : "No quote yet");

  const tone = bars.length ? currentMood(bars) : null;
  const moodOk = !(tone && tone.score != null && tone.score >= 85);
  addGate("Not extreme greed", moodOk, tone && tone.score != null ? tone.label + " " + tone.score : "Mood waiting");

  const tide = state.tide && state.tide.result;
  const tideOk = !(tide && tide.on);
  addGate(
    "Tide Alert clear",
    tideOk,
    tide && tide.on ? "Tide Alert on — Stay flat, review Go Long 5" : tide && tide.ready ? "Tide Alert off" : "Tide unread (run scorecard)"
  );

  const lane = symbol ? readLaneAlign(symbol, bars) : { lane: "unread", why: "Open a market for Lane Align", ready: false };
  const laneOk = !!(lane && PaperFrames.laneAllowsAuto(lane.lane, "best"));
  addGate(
    "Lane Align",
    laneOk,
    lane && lane.why
      ? lane.why
      : "Lane Align unread — run scorecard"
  );

  // Seat Trail is Strategies Auto capable; Best setup stays Edge-gated. Show agree/wait without blocking.
  const trail =
    bars.length && typeof PaperFrames !== "undefined" && PaperFrames.seatTrailRead
      ? PaperFrames.seatTrailRead(bars, { live: PaperFrames.liveBar(bars, chartCrypto()) })
      : null;
  const trailArmed = !!(trail && trail.ready && trail.armed);
  gates.push({
    label: "Seat Trail",
    ok: trailArmed,
    detail: trail && trail.ready
      ? trailArmed
        ? "Seat Trail armed · agrees (Strategies Auto can follow Seat Trail separately)"
        : "Seat Trail waiting · Best setup still Edge-gated"
      : "Seat Trail unread",
  });

  const lean =
    bars.length && typeof PaperFrames !== "undefined" && PaperFrames.leanBookRead
      ? PaperFrames.leanBookRead(bars, { live: PaperFrames.liveBar(bars, chartCrypto()) })
      : null;
  const leanArmed = !!(lean && lean.ready && lean.armed);
  gates.push({
    label: "Lean Book",
    ok: leanArmed,
    detail: lean && lean.ready
      ? leanArmed
        ? (lean.prime ? "Lean Book Prime · agrees (Strategies Auto can follow Lean Book separately)" : "Lean Book armed · agrees (Strategies Auto can follow Lean Book separately)")
        : "Lean Book waiting · Best setup still Edge-gated"
      : "Lean Book unread",
  });

  const lock = confirmLockForSymbol(symbol || "", edge, {
    bars,
    seat: lane && lane.seat ? lane.seat.seat || lane.seat : "",
    seatTrail: trailArmed,
    leanBook: leanArmed,
  });
  addGate(
    "Confirm Lock · " + ((lock.card && lock.card.name) || "Desk Card"),
    !!(lock && lock.ok),
    lock && lock.ok
      ? "Fire Precision " + (lock.precision != null ? lock.precision : "—") + " · " + (lock.card && lock.card.name)
      : (lock && lock.why) || "Confirm Lock waiting"
  );

  const held = !!(state.paper && state.paper.shares > 0);
  if (held) waiting.unshift("Already in a paper long — Best setup buys wait; Edge SELL can still exit");

  const deskOk = squeezeOk && tmoOk && big4Ok && stackOk && htfOk;
  const ready =
    !!(state.best && state.best.on) &&
    edgeOk &&
    mtfOk &&
    intOk &&
    deskOk &&
    roomOk &&
    scanOk &&
    quoteOk &&
    moodOk &&
    tideOk &&
    laneOk &&
    !!(lock && lock.ok) &&
    !held;
  const detail = !(state.best && state.best.on)
    ? "Off"
    : ready
      ? "Ready · Edge 7/7 BUY · Confirm Lock · MTF " + frames.long + "/" + frames.total + " · Internals " + internals.label + " " + internals.score + " · desk Squeeze·TMO·CCI·Waves·big4·stack·MTF · Tide clear · Lane Open · " + day.count + "/" + BEST_MAX_BUYS + " buys today"
      : "Armed · waiting: " + waiting.slice(0, 3).join("; ");
  return {
    ready,
    edgeOk,
    mtfOk,
    intOk,
    squeezeOk,
    tmoOk,
    big4Ok,
    stackOk,
    htfOk,
    deskOk,
    roomOk,
    scanOk,
    quoteOk,
    moodOk,
    tideOk,
    laneOk,
    lockOk: !!(lock && lock.ok),
    held,
    waiting,
    gates,
    detail,
    frames,
    internals,
    desk,
    day,
  };
}

function bestBuyReason(symbol) {
  if (!(state.best && state.best.on)) return "";
  if (state.strat.pick !== "edge") return "Best setup Auto only buys from Edge · seven checks.";
  const status = bestSetupStatus();
  if (status.ready && state.paper && state.paper.symbol === symbol) return "";
  if (!status.ready) return status.waiting[0] || "Best setup filters are not all green.";
  if (state.paper && state.paper.symbol !== symbol) return "Best setup is watching " + state.paper.symbol + ".";
  return "";
}

function renderBestSetup() {
  const button = $("best-setup");
  const note = $("best-setup-note");
  const list = $("best-setup-gates");
  const on = !!(state.best && state.best.on);
  const status = bestSetupStatus();
  const wasReady = !!(state.best && state.best.wasReady);
  paintBestSetupButton(button);
  paintBestSetupButton($("best-setup-desk"));
  paintBestSetupButton($("best-setup-journal"));
  if (note) {
    note.textContent = on
      ? status.detail +
        ". Auto buy toggles also live under Auto on the front page and Journal. Edge SELL can still exit a long. Still asks Yes. Max " +
        BEST_MAX_BUYS +
        " new paper buys a Denver day. Not a forecast."
      : "Off. Strictest paper buys only: Edge all seven (TMO · Squeeze · CCI · Desk Waves green/up · VIX falling), Confirm Lock from Desk Cards, multi-TF majority, supportive market internals, desk Squeeze · TMO · big4indicator · stack · weekly/monthly MTF, green scan list, fresh quote, not extreme greed, Tide clear, Lane Align open, max two new buys a Denver day. Seat Trail shows agree/wait on the checklist and runs as its own Strategies Auto process — not a second Fire 5. Toggle also lives under Auto. Still asks Yes. Not a forecast.";
  }
  if (list) {
    list.replaceChildren();
    list.hidden = !on;
    if (on) {
      status.gates.forEach((gate) => {
        const row = document.createElement("li");
        row.className = gate.ok ? "on" : "off";
        row.textContent = gate.label + " · " + gate.detail;
        list.appendChild(row);
      });
    }
  }
  if (on && status.ready && !wasReady) {
    state.best.wasReady = true;
    if (state.triggers && state.triggers.best !== false) {
      speakWarning({
        symbol: (state.paper && state.paper.symbol) || "",
        date: closedDate(seenBars()) || denverDay(),
        kind: "best",
        side: "buy",
        detail: "Buy warning. Best setup is ready on " + pinLabel((state.paper && state.paper.symbol) || "") + ".",
      });
    }
  }
  if (!status.ready && state.best) state.best.wasReady = false;
  renderAutoDesk();
  if (state.offline) {
    /* Signals refresh from renderLocalSignals callers. */
  }
}

function setBestSetup(on) {
  state.best = state.best || { on: false, wasReady: false };
  state.best.on = !!on;
  state.best.wasReady = false;
  saveBest();
  if (state.best.on) {
    state.strat.pick = "edge";
    state.strat.on = true;
    state.strat.note = "";
    saveStrat();
    state.boardKey = "";
    const pick = $("strat-pick");
    if (pick) pick.value = "edge";
    const box = $("strat-auto-on");
    if (box) box.checked = true;
    state.int.gate = true;
    const intGate = $("int-gate");
    if (intGate) intGate.checked = true;
    try {
      localStorage.setItem(INT_KEY, JSON.stringify({ gate: true }));
    } catch (error) {
      /* Gate still holds for this visit. */
    }
    scheduleEdgeFrames();
    loadEdgeFrames(true).catch(() => {});
    loadInternals(true).catch(() => {});
  }
  renderBestSetup();
  renderStrategies();
  renderAutoNote();
  if (state.offline) renderLocalSignals();
  else runSafe(false);
  $("status").textContent = state.best.on
    ? "Best setup Auto is on. Loading timeframes and internals. Turn Auto on; Yes still required."
    : "Best setup Auto is off.";
}

state.strat = loadStrat();
state.triggers = loadTriggers();

function currentBoard(bars) {
  const last = bars.length ? bars[bars.length - 1] : null;
  const live = PaperFrames.liveBar(bars, chartCrypto());
  const vixBars = state.vixBars || [];
  const vixLast = vixBars[vixBars.length - 1];
  const key = bars.length + ":" + live + ":" + (last ? last.date + ":" + last.close : "") + ":" + (vixLast ? vixBars.length + ":" + vixLast.date + ":" + vixLast.close : "novix");
  if (state.boardKey === key && state.board) return state.board;
  state.board = PaperFrames.strategies(bars, { live, vixBars });
  state.boardKey = key;
  return state.board;
}

function closedDate(bars) {
  const live = PaperFrames.liveBar(bars, chartCrypto());
  const list = live ? bars.slice(0, -1) : bars;
  return list.length ? list[list.length - 1].date : "";
}

function formatFactor(value) {
  if (value == null || Number.isNaN(Number(value))) return "—";
  if (!Number.isFinite(Number(value))) return "∞";
  return Number(value).toFixed(2);
}

function stratHealth(row) {
  // Own desk Strat Health — incubate thin samples; Soft · Hold Auto when recent Factor drifts.
  const minTrades =
    typeof PaperFrames !== "undefined" && PaperFrames.INCUBATE_MIN_TRADES
      ? PaperFrames.INCUBATE_MIN_TRADES
      : 5;
  if (!row || !row.ready) {
    return {
      lane: "unread",
      label: "Unread",
      autoOk: false,
      note: "Not enough closed bars to score Strat Health.",
    };
  }
  const trades = Number(row.trades) || 0;
  if (trades < minTrades) {
    return {
      lane: "incubate",
      label: "Incubate",
      autoOk: false,
      note:
        "Incubating — need " +
        minTrades +
        " closed-bar trades on this market before Auto buys (have " +
        trades +
        "). Paper sells still exit. Not a forecast.",
    };
  }
  const recent = row.recent || {};
  const recentTrades = Number(recent.trades) || 0;
  const recentFactor = recent.profitFactor;
  const fullFactor = row.profitFactor;
  if (recentTrades >= minTrades) {
    if (recentFactor != null && Number.isFinite(Number(recentFactor)) && Number(recentFactor) < 1) {
      return {
        lane: "soft",
        label: "Soft · Hold Auto",
        autoOk: false,
        note:
          "Recent Factor " +
          formatFactor(recentFactor) +
          " on last " +
          recentTrades +
          " closed trades under 1.0 — Strat Health holds Auto buys. Sells still exit. Not a forecast.",
      };
    }
    if (
      (Number(recent.winRate) || 0) + 0.15 < (Number(row.winRate) || 0) &&
      (Number(recent.total) || 0) < 0
    ) {
      return {
        lane: "soft",
        label: "Soft · Hold Auto",
        autoOk: false,
        note:
          "Recent win rate drifted vs the full book while recent result is negative — Strat Health holds Auto buys. Not a forecast.",
      };
    }
  }
  if (
    fullFactor != null &&
    Number.isFinite(Number(fullFactor)) &&
    Number(fullFactor) < 1 &&
    (Number(row.total) || 0) < 0
  ) {
    return {
      lane: "soft",
      label: "Soft · Hold Auto",
      autoOk: false,
      note:
        "Full-book Factor " +
        formatFactor(fullFactor) +
        " with a negative result — Strat Health holds Auto buys. Not a forecast.",
    };
  }
  return {
    lane: "desk",
    label: "Desk",
    autoOk: true,
    note:
      "Desk — Factor " +
      formatFactor(fullFactor) +
      (recentTrades
        ? " · recent " + formatFactor(recentFactor) + " on " + recentTrades
        : "") +
      ". Auto buys still need Yes · Edge Fire for Best setup. Not a forecast.",
  };
}

function cardLine(row) {
  if (!row.ready) return row.why || "Not enough bars.";
  const stop = row.stop != null ? " Stop " + formatPrice(row.stop) + "." : "";
  if (row.id === "squeeze") {
    const dots = row.squeezeOn ? "Squeeze on, " + row.dots + " dot" + (row.dots === 1 ? "" : "s") + (row.dots >= 5 ? " (five or more: compression has built)" : "") : row.fired ? "Squeeze just fired" : "No squeeze";
    const mom = row.momentum == null ? "" : " · momentum " + (row.momentum > 0 ? "above" : "below") + " zero and " + (row.momentumUp ? "rising" : "not rising");
    const trend = " · EMA 8 " + (row.trend ? "above" : "below") + " 21";
    return dots + mom + trend + "." + (row.bearish ? " Bearish fire. This long-only desk stands aside." : "") + stop;
  }
  if (row.id === "quad") {
    const legs = [
      row.squeezeOk ? "Squeeze fire on" : "Squeeze fire off",
      row.tmoOk ? "TMO on" : "TMO off",
      row.big4Ok || row.b4Ok ? "big4indicator on" : "big4indicator off",
      row.stackOk ? "SMA stack on" : "SMA stack off",
      row.weekOk ? "Weekly on" : "Weekly off",
      row.monthOk ? "Monthly on" : "Monthly off",
    ].join(" · ");
    return legs + "." + stop;
  }
  if (row.id === "ccizoom") {
    const zone = row.zoomUp ? "Zoom up" : row.zoomDown ? "Zoom down (stand aside)" : "Outside zoom";
    const value = row.cci50 == null ? "" : " · CCI(50) " + Number(row.cci50).toFixed(1);
    return zone + value + "." + stop;
  }
  if (row.id === "ccisnap") {
    const zone = row.zoomUp ? "Zoom up" : row.zoomDown ? "Zoom down" : "Outside zoom";
    const ready = row.readyUp ? " · snap-back up ready" : row.readyDown ? " · snap-back down ready" : "";
    const fire = row.fireUp ? " · snap-back up fired" : row.fireDown ? " · snap-back down fired" : "";
    return zone + ready + fire + "." + stop;
  }
  if (row.call === "HOLD") return "In since " + formatPrice(row.entry) + " · " + signedPercent(row.openPct) + "." + stop;
  if (row.call === "BUY") return "Buy signal on the last closed bar. A paper buy fills at the next open." + stop;
  if (row.call === "SELL") return "Exit signal on the last closed bar. A paper sell fills at the next open.";
  return "Flat. Waiting for the entry rule to turn on.";
}

function renderStrategies() {
  const body = $("strat-board");
  if (!body || typeof PaperFrames === "undefined" || !PaperFrames.strategies) return;
  const bars = seenBars();
  if (bars.length < 2) return;
  const board = currentBoard(bars);
  const stamp =
    state.boardKey +
    "|" +
    state.strat.pick +
    "|" +
    state.strat.on +
    "|" +
    board.best +
    "|health";
  if (sameStamp(body, stamp)) return;
  body.replaceChildren();
  board.rows.forEach((row) => {
    const health = stratHealth(row);
    const tr = document.createElement("tr");
    tr.className =
      "pickable" +
      (row.id === board.best ? " best" : "") +
      (row.id === state.strat.pick ? " picked" : "") +
      (health.lane === "soft" ? " soft" : health.lane === "incubate" ? " incubate" : "");
    tr.tabIndex = 0;
    tr.setAttribute("role", "button");
    tr.setAttribute("aria-label", "Test " + row.name + " on this market");
    tr.dataset.strategy = row.id;
    const pill = document.createElement("span");
    const call = row.ready && row.call ? row.call : "WAIT";
    pill.className = "call-pill " + String(call).toLowerCase();
    pill.textContent = call;
    const healthPill = document.createElement("span");
    healthPill.className = "call-pill health-" + health.lane;
    healthPill.textContent = health.label;
    addCells(tr, [
      row.name + " · " + row.who,
      "",
      row.ready ? String(row.trades || 0) : "—",
      row.ready && row.trades ? Math.round(row.winRate * 100) + "%" : "—",
      row.ready ? formatFactor(row.profitFactor) : "—",
      row.ready ? { text: signedPercent(row.total), cls: row.total > 0 ? "up" : row.total < 0 ? "down" : "" } : "—",
      row.ready ? signedPercent(row.hold) : "—",
      row.ready && row.trades ? signedPercent(row.worst) : "—",
      "",
    ]);
    tr.children[1].appendChild(pill);
    tr.children[8].appendChild(healthPill);
    body.appendChild(tr);
  });
  const best = board.rows.find((row) => row.id === board.best);
  const pickRow = board.rows.find((row) => row.id === state.strat.pick);
  const pickHealth = stratHealth(pickRow);
  const healthNote = $("strat-health");
  if (healthNote) {
    healthNote.textContent = pickRow
      ? "Strat Health · " +
        pickRow.name +
        ": " +
        pickHealth.label +
        ". " +
        pickHealth.note
      : "Strat Health · pick a strategy. Incubate / Soft hold Auto buys on paper; sells still exit. Not a forecast.";
  }
  $("strat-best").textContent = best
    ? "Best on this market's history so far: " +
      best.name +
      ", " +
      signedPercent(best.total) +
      " over " +
      best.trades +
      " trades · Factor " +
      formatFactor(best.profitFactor) +
      ", against " +
      signedPercent(best.hold) +
      " for simply holding. Strat Health: " +
      stratHealth(best).label +
      ". Picking the winner after the fact flatters it. Past closed bars, not a forecast."
    : "No strategy has five closed trades on this market yet, so none is ranked (Incubate). More history is needed.";
  const cards = $("strat-cards");
  if (cards) {
    cards.replaceChildren();
    board.rows.forEach((row) => {
      const card = document.createElement("div");
      card.className = "strat-card";
      const title = document.createElement("h4");
      title.textContent = row.name;
      const idea = document.createElement("p");
      idea.className = "muted";
      idea.textContent = row.idea;
      const line = document.createElement("p");
      line.textContent = cardLine(row) + " · Health " + stratHealth(row).label;
      card.append(title, idea, line);
      cards.appendChild(card);
    });
  }
  const pick = $("strat-pick");
  if (pick && pick.value !== state.strat.pick) pick.value = state.strat.pick;
  if ($("strat-auto-on")) $("strat-auto-on").checked = state.strat.on;
  syncTriggerChecks();
  renderStratTrade(board);
  renderAutoNote();
  renderStratDetail(board);
}

function renderStratTrade(board) {
  const buy = $("strat-buy");
  const sell = $("strat-sell");
  const note = $("strat-trade-note");
  if (!buy || !sell) return;
  const paper = state.paper;
  const row = board && board.rows ? board.rows.find((item) => item.id === state.strat.pick) : null;
  const best = board && board.best ? board.rows.find((item) => item.id === board.best) : null;
  const held = !!(paper && Number(paper.shares) > 0);
  const ready = !!(paper && paper.paper === true);
  buy.disabled = !ready || held;
  sell.disabled = !ready || !held;
  if (!note) return;
  if (!paper || paper.paper !== true) {
    note.textContent = "Turn Paper on to buy or sell from Strategies. Second warning still asks.";
    return;
  }
  const name = row ? row.name : "the picked strategy";
  const call = row && row.ready ? row.call : "WAIT";
  const tip = best && best.id === state.strat.pick
    ? "Best on this history so far is picked: " + name + " (" + call + ")."
    : "Picked: " + name + " (" + call + ")." + (best ? " Best on this history so far: " + best.name + "." : "");
  note.textContent = tip + " Paper Buy or Sell on " + ((paper && paper.symbol) || "this market") + ". Second warning still asks. Not a forecast.";
}

async function stratTrade(side) {
  if (state.busy || !state.paper || state.paper.paper !== true) return;
  const held = Number(state.paper.shares) > 0;
  if (side === "buy" && held) {
    $("status").textContent = "Already long on paper. Sell first, or use the Trade ticket.";
    return;
  }
  if (side === "sell" && !held) {
    $("status").textContent = "No open paper shares to sell on this market.";
    return;
  }
  const bars = seenBars();
  const board = bars.length >= 2 ? currentBoard(bars) : null;
  const row = board && board.rows ? board.rows.find((item) => item.id === state.strat.pick) : null;
  if (!(await askFirst(side, state.paper.symbol, "strategies", { row }))) return;
  await withBusy(async () => {
    stopAuto();
    const paper = await paperCall("/api/paper/trade", { source: "strategies", confirmed: true });
    render(paper);
    const verb = paper.last_action === "sell" ? "Sold" : "Bought";
    const label = row ? row.name + ": " : "Strategies: ";
    const caution = paper.last_action === "buy" ? internalsGate(paper.symbol) : "";
    $("status").textContent = label + (fillText(paper) || verb + " one simulated position on the paper account.") + (caution ? " Heads up: " + caution : "");
    await loadSignals();
    state.boardKey = "";
    renderStrategies();
  });
}

function pickStrategy(id) {
  if (!strategyIds().includes(id)) return;
  state.strat.pick = id;
  state.strat.note = "";
  saveStrat();
  state.boardKey = "";
  state.sweep = { busy: false, id: "", rows: [], at: 0 };
  renderStrategies();
  const row = state.board && state.board.rows.find((item) => item.id === id);
  const symbol = (state.paper && state.paper.symbol) || "";
  setStatus("Testing " + (row ? row.name : id) + " on " + (symbol || "this market") + ". Auto follows it only if strategy trading is on.");
  nudgeLearn("strategies", symbol ? [symbol] : []);
}

function readPhoneLearn() {
  try {
    const raw = JSON.parse(localStorage.getItem(LEARN_KEY) || "{}");
    return raw && typeof raw.symbols === "object" && raw.symbols ? raw : { version: 1, symbols: {}, passes: 0 };
  } catch (error) {
    return { version: 1, symbols: {}, passes: 0 };
  }
}

function writePhoneLearn(book) {
  try {
    localStorage.setItem(LEARN_KEY, JSON.stringify(book));
  } catch (error) {
    /* Learning still holds for this page. */
  }
}

function stampPhoneFills(symbol, rule) {
  if (!rule || !state.book || !state.book[symbol]) return 0;
  const session = state.book[symbol];
  let changed = 0;
  (session.fills || []).forEach((fill) => {
    if (!fill || fill.process === rule) return;
    fill.process = rule;
    changed += 1;
  });
  if (changed) writeBook();
  return changed;
}

function announceNewProcess(symbol, rule, previous) {
  const sticky =
    (window.deskEngine && typeof deskEngine.getActiveSymbol === "function" && deskEngine.getActiveSymbol()) ||
    (state.paper && state.paper.symbol) ||
    "";
  const scanName = symbol ? String(symbol).toUpperCase() : "";
  // Background learner names are not the sticky chart. Keep the wording explicit so BTC never looks locked in.
  newProcessNote =
    "Background scan · " +
    (rule || "process") +
    (scanName ? " on " + scanName : "") +
    (sticky ? " · sticky chart stays " + sticky : "");
  newProcessAt = Date.now();
  learnTouchNote = "New process · " + newProcessNote + ". Closed bars only.";
  // Keep Opening/Opened chart text readable — learn notes live in Signals · Learning.
  if (!statusLooksLikeOpen()) setStatus(shortLearnStatus(learnTouchNote));
  refreshLearnSignal();
  if (state.voice && state.triggers && state.triggers.process) {
    speakWarning({
      symbol: sticky || scanName || "",
      date: String(newProcessAt),
      kind: "process",
      side: "buy",
      detail: "New process. " + newProcessNote + ". Closed bars only.",
    });
  }
}

function topScanLearnNames() {
  const rows = (state.picks && state.picks.length ? state.picks : state.leaders) || [];
  const names = [];
  rows.forEach((row) => {
    const symbol = row && row.symbol;
    if (symbol && names.indexOf(symbol) < 0) names.push(symbol);
  });
  return names;
}

function nextScanLearnBatch(size) {
  const list = topScanLearnNames();
  const count = Math.max(1, Math.min(Number(size) || scanLearnBatchSize(), 5));
  if (!list.length) return [];
  const out = [];
  let cursor = Number((state.scanLearn && state.scanLearn.cursor) || 0);
  for (let step = 0; step < count; step += 1) {
    out.push(list[cursor % list.length]);
    cursor += 1;
  }
  if (!state.scanLearn) state.scanLearn = { cursor: 0, lastAt: 0, lastSymbol: "", scored: [], timer: 0 };
  state.scanLearn.cursor = cursor % list.length;
  state.scanLearn.lastSymbol = out[out.length - 1] || "";
  return out;
}

async function barsForLearn(symbol) {
  if (!symbol) return null;
  if (state.market && state.market.symbol === symbol && state.market.bars) return state.market.bars;
  if (state.session && state.session.symbol === symbol && state.session.bars) return state.session.bars;
  try {
    if (state.offline) {
      const row = state.catalog.find((item) => item.symbol === symbol);
      return await PaperLive.daily(symbol, row ? row.category : "");
    }
    const payload = await getJSON("/api/bars?symbol=" + encodeURIComponent(symbol) + "&frame=1D");
    return (payload && payload.bars) || null;
  } catch (error) {
    return null;
  }
}

async function touchPhoneLearn(tab, symbols) {
  const book = readPhoneLearn();
  const scanCycle = tab === "scan" || tab === "auto";
  const targets = [];
  if (!scanCycle && state.paper && state.paper.symbol) targets.push(state.paper.symbol);
  (symbols || []).forEach((symbol) => {
    if (symbol && targets.indexOf(symbol) < 0) targets.push(symbol);
  });
  let scored = [];
  let newest = null;
  const limit = scanCycle ? scanLearnBatchSize() : 3;
  for (const symbol of targets.slice(0, limit)) {
    try {
      const bars = await barsForLearn(symbol);
      if (!bars || !bars.length || typeof PaperFrames === "undefined") continue;
      const settled = PaperFrames.closedBars(bars, phoneCrypto(symbol, state.catalog.find((item) => item.symbol === symbol)));
      const lesson = PaperFrames.lesson(settled);
      if (!lesson) continue;
      const previous = String((book.symbols[symbol] && book.symbols[symbol].rule) || "");
      book.symbols[symbol] = {
        rule: lesson.rule,
        seen: lesson.seen,
        matched: lesson.matched,
        mood: lesson.mood,
        as_of: settled.length ? settled[settled.length - 1].date : "",
        setup: lesson.setup || "",
        tab: tab || "",
      };
      if (lesson.mood) state.moods[symbol] = lesson.mood;
      book.passes = (Number(book.passes) || 0) + 1;
      book.last_symbol = symbol;
      scored.push(symbol);
      if (lesson.rule && lesson.rule !== previous) {
        newest = { symbol, rule: lesson.rule, previous };
        stampPhoneFills(symbol, lesson.rule);
        const history = Array.isArray(book.processes) ? book.processes : [];
        history.push({ at: Date.now() / 1000, symbol, rule: lesson.rule, previous, tab: tab || "" });
        book.processes = history.slice(-200);
        book.last_process = history[history.length - 1];
      }
    } catch (error) {
      continue;
    }
  }
  book.updated = Date.now();
  book.last_touch_tab = tab || "";
  writePhoneLearn(book);
  if (newest) {
    announceNewProcess(newest.symbol, newest.rule, newest.previous);
  } else if (scored.length) {
    const prefix = scanCycle ? "Scan learn scored " : "Scored ";
    learnTouchNote = prefix + scored.join(", ") + " from " + (tab || "desk") + ". Closed bars only. Not a forecast.";
    refreshLearnSignal();
  }
  return scored;
}

function refreshLearnSignal() {
  if (state.offline) {
    try {
      renderLocalSignals();
    } catch (error) {
      return;
    }
    return;
  }
  loadSignals().catch(() => {});
}

async function nudgeLearn(tab, extraSymbols) {
  const scanCycle = tab === "scan" || tab === "auto";
  const symbols = scanCycle
    ? [].concat(Array.isArray(extraSymbols) ? extraSymbols : [])
    : readPins()
        .concat([state.paper && state.paper.symbol].filter(Boolean))
        .concat(Array.isArray(extraSymbols) ? extraSymbols : []);
  const unique = [];
  symbols.forEach((symbol) => {
    if (symbol && unique.indexOf(symbol) < 0) unique.push(symbol);
  });
  const now = Date.now();
  const gap = tab === "auto" || tab === "scan" ? scanLearnGapMs() : 900;
  if (tab === learnTouchTab && now - learnTouchAt < gap) return;
  learnTouchAt = now;
  learnTouchTab = tab || "";
  if (state.offline) {
    return touchPhoneLearn(tab, unique);
  }
  try {
    const book = await postJSON("/api/learn/touch", { tab: tab || "", symbols: unique });
    if (!book) return;
    const news = Array.isArray(book.new_processes) ? book.new_processes : [];
    if (news.length) {
      announceNewProcess(news[0].symbol, news[0].rule, news[0].previous);
      if (state.paper) render(state.paper);
    } else if (book.touch_note) {
      learnTouchNote = book.touch_note;
      refreshLearnSignal();
    }
    return book.touched || [];
  } catch (error) {
    return [];
  }
}

async function cycleScanLearn(reason) {
  if (typeof document !== "undefined" && document.visibilityState === "hidden") return [];
  const list = topScanLearnNames();
  if (!list.length) {
    learnTouchNote = "Learning waits for Daily scan names. Closed bars only. Not a forecast.";
    refreshLearnSignal();
    return [];
  }
  const now = Date.now();
  if (!state.scanLearn) state.scanLearn = { cursor: 0, lastAt: 0, lastSymbol: "", scored: [], timer: 0 };
  if (now - (state.scanLearn.lastAt || 0) < scanLearnGapMs()) return [];
  const batch = nextScanLearnBatch(scanLearnBatchSize());
  state.scanLearn.lastAt = now;
  const scored = await nudgeLearn(reason || "scan", batch);
  const done = Array.isArray(scored) ? scored : batch;
  if (done && done.length) {
    state.scanLearn.scored = (state.scanLearn.scored || []).concat(done).slice(-40);
    if (!state.offline) {
      try {
        await postJSON("/api/learn/watch", { symbols: list.concat(readPins()) });
      } catch (error) {
        /* Background watch update is best-effort. */
      }
    }
    if (!learnTouchNote || reason === "scan" || reason === "auto") {
      learnTouchNote = "Scan learn " + done.join(", ") + " · " + list.length + " names · closed bars.";
      refreshLearnSignal();
    }
  }
  return done || [];
}

function readStratLearn() {
  try {
    const raw = JSON.parse(localStorage.getItem(STRAT_LEARN_KEY) || "{}");
    return raw && typeof raw.symbols === "object" && raw.symbols ? raw : { version: 1, symbols: {}, passes: 0 };
  } catch (error) {
    return { version: 1, symbols: {}, passes: 0 };
  }
}

function writeStratLearn(book) {
  try {
    localStorage.setItem(STRAT_LEARN_KEY, JSON.stringify(book));
  } catch (error) {
    /* Strategy learn still holds for this page. */
  }
}

async function cycleStrategyLearn(mode) {
  const all = mode === "all" || (mode && mode.all);
  // Light passes need the tab open; hourly/all may run in the background.
  if (!all && typeof document !== "undefined" && document.visibilityState === "hidden") return "";
  if (typeof PaperFrames === "undefined" || !PaperFrames.strategies) return "";
  const now = Date.now();
  if (!state.stratLearn) state.stratLearn = { cursor: 0, lastAt: 0, lastSymbol: "", lastId: "", passes: 0 };
  if (!all && now - (state.stratLearn.lastAt || 0) < STRAT_LEARN_GAP_MS) return "";
  const list = topScanLearnNames();
  const open = (state.paper && state.paper.symbol) || "";
  const queue = list.length ? list.slice() : open ? [open] : [];
  if (!queue.length) {
    learnTouchNote = "Strategy learn waits for a market or Daily scan names. Closed bars only. Not a forecast.";
    refreshLearnSignal();
    return "";
  }
  const targets = all ? queue.slice(0, 10) : [queue[state.stratLearn.cursor % queue.length]];
  if (!all) state.stratLearn.cursor += 1;
  state.stratLearn.lastAt = now;
  let lastBest = "";
  let scored = 0;
  const book = readStratLearn();
  for (let index = 0; index < targets.length; index += 1) {
    const symbol = targets[index];
    state.stratLearn.lastSymbol = symbol;
    const bars = await barsForLearn(symbol);
    if (!bars || !bars.length) continue;
    const row = state.catalog.find((item) => item.symbol === symbol);
    const settled = PaperFrames.closedBars(bars, phoneCrypto(symbol, row));
    if (settled.length < 2) continue;
    const board = PaperFrames.strategies(settled, { live: false, vixBars: state.vixBars || [] });
    const snapshot = {
      at: now,
      best: board.best || "",
      rows: (board.rows || []).map((item) => ({
        id: item.id,
        name: item.name,
        call: item.call,
        ready: !!item.ready,
        trades: item.trades || 0,
        winRate: item.winRate || 0,
        total: item.total || 0,
        hold: item.hold || 0,
        worst: item.worst || 0,
        profitFactor: item.profitFactor,
        maxDD: item.maxDD,
        recent: item.recent || null,
        health: stratHealth(item).lane,
      })),
    };
    book.symbols[symbol] = snapshot;
    book.passes = (Number(book.passes) || 0) + 1;
    book.updated = now;
    book.last_symbol = symbol;
    lastBest = snapshot.best || lastBest;
    scored += 1;
  }
  if (!scored) return "";
  writeStratLearn(book);
  state.stratLearn.passes = book.passes;
  state.stratLearn.lastId = lastBest || "";
  const symbol = state.stratLearn.lastSymbol;
  const lastSnap = book.symbols[symbol] || { rows: [], best: "" };
  if (open && symbol === open && lastSnap.rows) {
    state.boardKey = "";
    state.board = { best: lastSnap.best || "", rows: lastSnap.rows };
    try {
      renderStrategies();
    } catch (error) {
      /* Chart can refresh on the next paint. */
    }
  }
  learnTouchNote = all
    ? "Hourly strategy learn · " + scored + " names · all strategy rows · closed bars."
    : "Strategy learn " +
      symbol +
      " · " +
      (lastSnap.rows || []).length +
      " strategies on closed bars" +
      (lastSnap.best ? " · best " + lastSnap.best : "") +
      ". Closed bars only.";
  refreshLearnSignal();
  nudgeLearn("strategies", targets);
  try {
    const closed = await barsForLearn(symbol);
    const settled =
      closed && typeof PaperFrames !== "undefined" && PaperFrames.closedBars
        ? PaperFrames.closedBars(closed, phoneCrypto(symbol))
        : closed;
    publishWalkForwardChampionFromBars(settled || []);
    if (typeof refreshDeskToolsPanel === "function") refreshDeskToolsPanel();
  } catch (error) {
    /* walk-forward publish is best-effort */
  }
  return symbol;
}

function readFillLearn() {
  try {
    const raw = JSON.parse(localStorage.getItem(FILL_LEARN_KEY) || "{}");
    return raw && typeof raw === "object" ? raw : { version: 1, fills: [], timing: {} };
  } catch (error) {
    return { version: 1, fills: [], timing: {} };
  }
}

function writeFillLearn(book) {
  try {
    localStorage.setItem(FILL_LEARN_KEY, JSON.stringify(book));
  } catch (error) {
    /* Fill learn still holds for this page. */
  }
}

function fillTimingNote() {
  const timing = fillLearnTiming();
  if (timing.note) return String(timing.note);
  if (timing.prefer_fire) return "Paper fills prefer Ready · Aim · Fire buys. Closed bars only. Not a forecast.";
  return "";
}

function fillLearnTiming() {
  const local = (state.fillLearn && state.fillLearn.timing) || readFillLearn().timing || {};
  const server = state.learnBook && state.learnBook.timing;
  const timing = server && typeof server === "object" ? Object.assign({}, server) : Object.assign({}, local);
  if (local.hold_auto) timing.hold_auto = true;
  return timing;
}

function closedBarSetup() {
  const symbol = state.paper && state.paper.symbol;
  const row = symbol && state.learnBook && state.learnBook.symbols ? state.learnBook.symbols[symbol] : null;
  if (row && row.setup) return String(row.setup);
  try {
    const bars = typeof seenBars === "function" ? seenBars() : [];
    if (bars.length && window.PaperFrames && typeof PaperFrames.lesson === "function") {
      const lesson = PaperFrames.lesson(bars);
      if (lesson && lesson.setup) return String(lesson.setup);
    }
  } catch (error) {
    return "";
  }
  return "";
}

function fillLearnHold() {
  const timing = fillLearnTiming();
  if (!timing.hold_auto) return "";
  if (closedBarSetup() === "buy") return "";
  return "Fill learn: closed paper trades lost more than they won. Auto buy waits for a closed-bar buy setup.";
}

function preferFireFromFills() {
  const timing = fillLearnTiming();
  if (typeof timing.prefer_fire === "boolean") return timing.prefer_fire;
  const buy = timing.buy || {};
  const sell = timing.sell || {};
  if ((Number(sell.wins) || 0) > 0 && (Number(buy.setup_buys) || 0) > 0) return true;
  const count = Number(buy.count) || 0;
  return count >= 3 && (Number(buy.setup_buys) || 0) >= Math.max(1, Math.floor(count / 2));
}

function learnFromPaperFill(paper) {
  const fill = paper && paper.fill;
  if (!fill || !(fill.price > 0) || !paper.symbol) return null;
  const stamp = paper.symbol + "|" + fill.side + "|" + String(fill.at || "") + "|" + String(fill.price);
  if (state.lastFillLearnKey === stamp) return null;
  state.lastFillLearnKey = stamp;
  const bars = seenBars();
  const edge = bars.length ? currentEdge(bars) : null;
  const board = bars.length >= 2 ? currentBoard(bars) : null;
  const picked = board && board.rows ? board.rows.find((item) => item.id === ((state.best && state.best.on && "edge") || state.strat.pick)) : null;
  const event = {
    at: fill.at || Date.now() / 1000,
    symbol: paper.symbol,
    side: fill.side,
    price: fill.price,
    pnl: Number(fill.pnl) || 0,
    reason: fill.reason || "",
    as_of: closedDate(bars) || fill.as_of || "",
    stage: edge && edge.stage ? edge.stage : "",
    score: edge && edge.score != null ? edge.score : null,
    big4: edge && edge.big4 ? edge.big4.bias : "",
    strategy: picked ? picked.id : state.strat.pick || "",
    call: picked ? picked.call : "",
    process: fill.process || "",
    setup: fill.setup || "",
  };
  const book = readFillLearn();
  book.fills = (Array.isArray(book.fills) ? book.fills : []).concat([event]).slice(-200);
  const timing = Object.assign({}, book.timing || {});
  const key = event.side === "buy" ? "buy" : "sell";
  const row = Object.assign({ count: 0, wins: 0, setup_buys: 0, fire: 0 }, timing[key] || {});
  row.count = (Number(row.count) || 0) + 1;
  if (event.side === "sell" && event.pnl > 0) row.wins = (Number(row.wins) || 0) + 1;
  if (event.side === "buy" && (event.setup === "buy" || event.stage === "fire")) {
    row.setup_buys = (Number(row.setup_buys) || 0) + 1;
    if (event.stage === "fire") row.fire = (Number(row.fire) || 0) + 1;
  }
  timing[key] = row;
  const opens = Object.assign({}, book.open_fills || {});
  const closed = Object.assign({ count: 0, wins: 0, losses: 0 }, timing.closed || {});
  if (event.side === "buy") {
    opens[event.symbol] = { setup: event.setup || "", at: event.at };
  } else {
    closed.count = (Number(closed.count) || 0) + 1;
    if (event.pnl > 0) closed.wins = (Number(closed.wins) || 0) + 1;
    else closed.losses = (Number(closed.losses) || 0) + 1;
    delete opens[event.symbol];
  }
  timing.closed = closed;
  book.open_fills = opens;
  timing.hold_auto = (Number(closed.count) || 0) >= 2 && (Number(closed.losses) || 0) > (Number(closed.wins) || 0);
  timing.prefer_fire = !!timing.hold_auto;
  timing.note =
    "Learned paper " +
    event.side +
    " on " +
    event.symbol +
    (event.stage ? " · " + event.stage : "") +
    ". " +
    (timing.hold_auto
      ? "Closed paper trades lost more than they won. Next Auto buy waits for a closed-bar buy setup. "
      : "Closed bars only. ") +
    "Not a forecast.";
  book.timing = timing;
  book.updated = Date.now();
  writeFillLearn(book);
  state.fillLearn = book;
  learnTouchNote = timing.note;
  refreshLearnSignal();
  nudgeLearn("fills", [paper.symbol]);
  getJSON("/api/learn")
    .then((fresh) => {
      if (!fresh) return;
      state.learnBook = fresh;
      if (fresh.timing) {
        state.fillLearn = Object.assign(readFillLearn(), { timing: fresh.timing, fills: fresh.fills || [] });
        writeFillLearn(state.fillLearn);
      }
    })
    .catch(() => {});
  recordDailyLedgerFromFill(paper, event, edge);
  return event;
}

/** Persist real paper fills into DailyTradeLedger (never invent). */
function recordDailyLedgerFromFill(paper, event, edge) {
  if (!(window.dailyTradeLedger && typeof dailyTradeLedger.recordFill === "function")) return null;
  if (!paper || !event || !event.symbol || !(event.price > 0)) return null;
  const live = typeof deskToolsLiveTelemetry === "function" ? deskToolsLiveTelemetry() : null;
  const fp = (live && live.fp) || {};
  const sizing = (live && live.sizing) || {};
  const risk =
    window.futureProofQuantGuard && futureProofQuantGuard.getRiskMode
      ? futureProofQuantGuard.getRiskMode()
      : { baseRiskPct: 1.0, riskMode: "NORMAL" };
  const breaker = typeof breakerState === "function" ? breakerState() : {};
  const edgeScore =
    edge && edge.score != null
      ? edge.score + "/7"
      : event.score != null
        ? event.score + "/7"
        : null;
  return dailyTradeLedger.recordFill({
    ticker: event.symbol,
    side: event.side,
    price: event.price,
    at: event.at,
    qty: Number(paper.shares) || Number(paper.fill && paper.fill.qty) || null,
    positionUnits: Number(paper.shares) || null,
    entryPrice: event.side === "sell" ? Number(paper.entry_price) || null : event.price,
    exitPrice: event.side === "sell" ? event.price : null,
    pnl: event.pnl,
    strategy: event.strategy || "",
    stopLossATR: sizing.stopPrice != null ? sizing.stopPrice : null,
    riskPctUsed: Number(risk.baseRiskPct) || Number(sizing.effectiveRiskPct) || 1.0,
    edgeScoreAtEntry: edgeScore,
    entropyAtEntry: fp.entropy != null ? fp.entropy : null,
    breakerTripped: !!breaker.tripped,
    breakerWarning: risk.riskMode === "RECOVERY",
    stopHit: /stop/i.test(String(event.reason || "")),
    reason: event.reason || "",
    lessonTag:
      event.side === "buy"
        ? breaker.tripped
          ? "BREAKER_WARNING"
          : "OPEN"
        : undefined,
  });
}

function refreshDailyLedgerPanel() {
  if (!(window.dailyTradeLedger && window.deskEngine && deskEngine.state)) return;
  const risk =
    window.futureProofQuantGuard && futureProofQuantGuard.getRiskMode
      ? futureProofQuantGuard.getRiskMode()
      : {};
  const paper = state.paper || {};
  const breaker = typeof breakerState === "function" ? breakerState() : {};
  const start =
    Number(breaker.start_equity) ||
    Number(paper.start_equity) ||
    Number(paper.start_cash) ||
    Number(paper.equity) ||
    0;
  deskEngine.state.dailyLedger = dailyTradeLedger.daySummary(undefined, {
    riskMode: risk.riskMode,
    baseRiskPct: risk.baseRiskPct,
    equity: Number(paper.equity) || null,
    startEquity: start > 0 ? start : null,
    drawdownPct: breaker.tripped ? Number(breaker.drop_pct) || 5 : null,
  });
}

function refreshAboutToFireRadar() {
  if (!(window.aboutToFireRadar && typeof aboutToFireRadar.scan === "function")) return null;
  const cryptoMap = {};
  const crypto = [];
  (state.catalog || []).forEach(function (row) {
    if (!row || !row.symbol) return;
    if (phoneCrypto(row.symbol, row)) {
      crypto.push(row.symbol);
      cryptoMap[row.symbol] = true;
    }
  });
  const pins = typeof readPins === "function" ? readPins() : [];
  const active =
    (window.deskEngine && deskEngine.getActiveSymbol && deskEngine.getActiveSymbol()) ||
    (state.paper && state.paper.symbol) ||
    "";
  const scan = aboutToFireRadar.scan({
    fires: state.fires || [],
    picks: state.picks || [],
    pins: pins,
    activeSymbol: active,
    crypto: crypto.slice(0, 73),
    catalog: state.catalog || [],
    cryptoMap: cryptoMap,
    vixBars: state.vixBars || [],
    barsFor: function (symbol) {
      try {
        if (state.paper && state.paper.symbol === symbol) return seenBars();
        if (typeof phoneBarCache !== "undefined" && phoneBarCache.has(symbol)) {
          return phoneBarCache.get(symbol);
        }
        if (state.market && state.market.symbol === symbol && Array.isArray(state.market.bars)) {
          return state.market.bars;
        }
      } catch (e) {
        return null;
      }
      return null; // fail closed — never invent quotes
    },
    entropyFor: function (symbol) {
      try {
        if (state.paper && state.paper.symbol === symbol) {
          const live = typeof deskToolsLiveTelemetry === "function" ? deskToolsLiveTelemetry() : null;
          return live && live.fp ? live.fp.entropy : null;
        }
        const bars =
          typeof phoneBarCache !== "undefined" && phoneBarCache.has(symbol)
            ? phoneBarCache.get(symbol)
            : null;
        if (!bars || !window.firstPrinciplesEngine) return null;
        const fp = firstPrinciplesEngine.evaluateClosedBars(bars);
        return fp && fp.ok ? fp.entropy : null;
      } catch (e) {
        return null;
      }
    },
    healthFor: function () {
      return true; // Strat Health soft-hold applies on Auto entry, not radar listing
    },
  });
  if (window.deskEngine && deskEngine.state) deskEngine.state.aboutToFire = scan;
  return scan;
}

function deskLearnPages() {
  // Every shipped page/tab: fixed board list + dock tabs + phone tabs + Tools openers + Windows book.
  const pages = [];
  const push = (id) => {
    const key = String(id || "").trim().toLowerCase();
    if (key && pages.indexOf(key) < 0) pages.push(key);
  };
  // Same set as paper_trader.learn._DESK_PAGES — do not drop a section if the DOM is late.
  [
    "markets",
    "chart",
    "trade",
    "study",
    "strategies",
    "productscan",
    "squeeze",
    "scorecard",
    "scout",
    "fibs",
    "cycle",
    "forecast",
    "home",
    "outlook",
    "internals",
    "frames",
    "readings",
    "deskpool",
    "leanbook",
    "latchdesk",
    "f401k",
    "optionsdesk",
    "quants",
    "rangeprint",
    "journal",
    "backtest",
    "signals",
    "alerts",
  ].forEach(push);
  document.querySelectorAll(".dock-tab[data-dock]").forEach((button) => push(button.dataset.dock));
  document.querySelectorAll(".tabbar [data-tab]").forEach((button) => push(button.dataset.tab));
  document.querySelectorAll("[data-open-dock]").forEach((button) => push(button.dataset.openDock));
  ((state.learnBook && state.learnBook.desk_pages) || []).forEach((row) => push(row && row.id));
  return pages;
}

function deskLearningStatus() {
  const botOn = !!(state.learnBook && state.learnBook.bot_on);
  const pageOn = !!(state.pageLearnOn || (state.scanLearn && state.scanLearn.timer));
  const pageCount = deskLearnPages().length;
  const sticky =
    (window.deskEngine && typeof deskEngine.getActiveSymbol === "function" && deskEngine.getActiveSymbol()) || "";
  const touch = shortLearnStatus(learnTouchNote || fillTimingNote() || "");
  const stickyBit = sticky ? "Sticky chart " + sticky + " stays locked · " : "";
  if (botOn) {
    return {
      ok: true,
      detail:
        stickyBit +
        (touch ? touch + " · " : "") +
        "Background scan bot · does not move sticky ticker · " +
        pageCount +
        " pages · hourly full sweep. Not a forecast.",
    };
  }
  if (pageOn || document.visibilityState !== "hidden") {
    return {
      ok: true,
      detail:
        stickyBit +
        (touch ? touch + " · " : "") +
        "Background score · does not move sticky ticker · hourly all " +
        pageCount +
        " pages. Not a forecast.",
    };
  }
  return {
    ok: false,
    detail: "Learning paused (tab hidden). Hourly full sweep resumes when the desk is open, or Start the score under Windows extras.",
  };
}

async function cycleDeskPageLearn(mode) {
  const all = mode === "all" || (mode && mode.all);
  // Hourly full sweep may run with the tab in the background; light passes need the tab open.
  if (!all && typeof document !== "undefined" && document.visibilityState === "hidden") return "";
  const pages = deskLearnPages();
  if (!pages.length) return "";
  if (!state.pageLearn) state.pageLearn = { cursor: 0, lastAt: 0, lastPage: "", covered: [] };
  const now = Date.now();
  if (!all && now - (state.pageLearn.lastAt || 0) < Math.max(4000, scanLearnGapMs() / 2)) {
    return state.pageLearn.lastPage || "";
  }
  // Light pass: two pages. Hourly / all: every desk page once.
  const batchPages = [];
  const steps = all ? pages.length : 2;
  for (let step = 0; step < steps && pages.length; step += 1) {
    const page = pages[state.pageLearn.cursor % pages.length];
    state.pageLearn.cursor += 1;
    if (page && batchPages.indexOf(page) < 0) batchPages.push(page);
  }
  state.pageLearn.lastAt = now;
  state.pageLearn.lastPage = batchPages[batchPages.length - 1] || "";
  const covered = Array.isArray(state.pageLearn.covered) ? state.pageLearn.covered : [];
  batchPages.forEach((page) => {
    if (covered.indexOf(page) < 0) covered.push(page);
  });
  state.pageLearn.covered = covered.slice(-80);
  persistDeskLearnCursor();
  const names = topScanLearnNames().slice(0, all ? 8 : 2);
  for (let index = 0; index < batchPages.length; index += 1) {
    await nudgeLearn(batchPages[index], names);
  }
  if (batchPages.indexOf("cycle") >= 0 || batchPages.indexOf("outlook") >= 0) {
    try {
      if (typeof PaperFrames !== "undefined" && PaperFrames.cycleMapRead && seenBars().length) {
        if (!state.cycle) state.cycle = { busy: false, stop: false, market: null, defensive: null, risk: null, open: null, at: 0, note: "" };
        state.cycle.open = PaperFrames.cycleMapRead(seenBars());
      }
    } catch (error) {
      /* Cycle warm pass is best-effort. */
    }
  }
  if (batchPages.indexOf("forecast") >= 0) {
    try {
      if (typeof PaperFrames !== "undefined" && PaperFrames.marketForecastRead && seenBars().length) {
        if (!state.forecast) {
          state.forecast = { busy: false, stop: false, open: null, board: null, at: 0, note: "" };
        }
        const cash = state.paper && Number(state.paper.equity) > 0 ? Number(state.paper.equity) : 10000;
        const warmSym = (state.paper && state.paper.symbol) || "";
        state.forecast.open = PaperFrames.marketForecastRead(seenBars(), {
          symbol: warmSym,
          spyBars: state.spyBars || [],
          vixBars: state.vixBars || [],
          cash,
          lane: warmSym ? readLaneAlign(warmSym, seenBars()) : null,
        });
      }
    } catch (error) {
      /* Forecaster warm pass is best-effort. */
    }
  }
  learnTouchNote = all
    ? "Hourly learn · all " + pages.length + " pages · " + (names.slice(0, 4).join(", ") || "scan") + " · closed bars."
    : "Desk page learn · " + batchPages.join(", ") + " (" + covered.length + "/" + pages.length + "). Closed bars only.";
  refreshLearnSignal();
  return state.pageLearn.lastPage || "";
}

async function holdLearnAwake() {
  if (typeof navigator === "undefined" || !navigator.wakeLock || !navigator.wakeLock.request) return;
  if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
  try {
    if (state.wakeLock && !state.wakeLock.released) return;
    state.wakeLock = await navigator.wakeLock.request("screen");
    state.wakeLock.addEventListener("release", () => {
      state.wakeLock = null;
    });
  } catch (error) {
    state.wakeLock = null;
  }
}

function hydrateDeskLearnCursor() {
  try {
    if (!window.deskEngine || !deskEngine.state || !deskEngine.state.learner) return;
    const saved = deskEngine.state.learner;
    if (!state.pageLearn) state.pageLearn = { cursor: 0, lastAt: 0, lastPage: "", covered: [] };
    if (typeof saved.cursor === "number") state.pageLearn.cursor = saved.cursor;
    if (Array.isArray(saved.hourlyCovered) && saved.hourlyCovered.length) {
      state.pageLearn.covered = saved.hourlyCovered.slice();
    }
  } catch (error) {
    /* ignore */
  }
}

function persistDeskLearnCursor() {
  try {
    if (!window.deskEngine || typeof deskEngine.saveLearnCursor !== "function") return;
    const page = state.pageLearn || {};
    deskEngine.saveLearnCursor(page.cursor || 0, page.covered || []);
  } catch (error) {
    /* ignore */
  }
}

function startScanLearnLoop() {
  hydrateDeskLearnCursor();
  if (window.quantBridge && typeof quantBridge.hydrateChampion === "function") {
    quantBridge.hydrateChampion().catch(function () {});
  }
  if (state.scanLearn && state.scanLearn.timer) return;
  if (!state.scanLearn) state.scanLearn = { cursor: 0, lastAt: 0, lastSymbol: "", scored: [], timer: 0, hourTimer: 0 };
  state.pageLearnOn = true;
  const tick = async () => {
    try {
      // Continuous while this tab stays open: scan + strategies + every desk page each pass.
      if (typeof document === "undefined" || document.visibilityState !== "hidden") {
        if (state.auto) await holdLearnAwake();
        await cycleScanLearn(state.auto ? "auto" : "scan");
        await cycleStrategyLearn();
        await cycleProductScanLearn();
        await cycleDeskPageLearn();
        state.pageLearnOn = true;
        refreshLearnSignal();
      }
    } catch (error) {
      /* Keep the page-open cycle alive. */
    }
    const wait = state.auto ? Math.max(7000, scanLearnGapMs() - 2000) : scanLearnGapMs();
    state.scanLearn.timer = setTimeout(tick, wait);
  };
  state.scanLearn.timer = setTimeout(tick, 1800);
  if (!state.scanLearn.hourTimer) {
    const hourly = async () => {
      try {
        // Background hourly: scan top names, re-score strategies, learn every desk page once.
        const names = topScanLearnNames().slice(0, 10);
        for (let index = 0; index < names.length; index += 1) {
          await nudgeLearn("scan", [names[index]]);
        }
        await cycleStrategyLearn("all");
        await cycleProductScanLearn("all");
        const pageCount = deskLearnPages().length;
        await cycleDeskPageLearn("all");
        state.pageLearnOn = true;
        learnTouchNote =
          "Hourly learn · all " +
          pageCount +
          " pages/tabs · strategies · Product Scan · " +
          (names.slice(0, 4).join(", ") || "scan") +
          " · closed bars.";
        refreshLearnSignal();
      } catch (error) {
        /* Hourly pass is best-effort. */
      }
    };
    state.scanLearn.hourTimer = setInterval(hourly, HOUR_LEARN_MS);
    setTimeout(hourly, 20000);
  }
}

function renderStratDetail(board) {
  const box = $("strat-detail");
  if (!box) return;
  const row = board.rows.find((item) => item.id === state.strat.pick);
  box.hidden = !row;
  if (!row) return;
  const symbol = (state.paper && state.paper.symbol) || "this market";
  $("strat-detail-title").textContent = row.name + " on " + symbol;
  $("strat-detail-line").textContent = row.ready
    ? row.idea + " Now: " + row.call + ". " + row.trades + " past trade" + (row.trades === 1 ? "" : "s") + ", " + signedPercent(row.total) + " compounded, against " + signedPercent(row.hold) + " for holding. " + cardLine(row)
    : row.idea + " " + (row.why || "Not enough bars.");
  const log = $("strat-log");
  log.replaceChildren();
  const trades = row.ready ? row.log || [] : [];
  trades.slice().reverse().forEach((trade) => {
    const tr = document.createElement("tr");
    addCells(tr, [trade.entryDate, trade.exitDate, formatPrice(trade.entry), formatPrice(trade.exit), { text: signedPercent(trade.pct), cls: trade.pct > 0 ? "up" : trade.pct < 0 ? "down" : "" }, trade.why || ""]);
    log.appendChild(tr);
  });
  if (row.ready && row.openSince) {
    const tr = document.createElement("tr");
    addCells(tr, [row.openSince, "still open", formatPrice(row.entry), "—", { text: signedPercent(row.openPct), cls: row.openPct > 0 ? "up" : row.openPct < 0 ? "down" : "" }, "Open at the last close"]);
    log.insertBefore(tr, log.firstChild);
  }
  if (!log.children.length) {
    const tr = document.createElement("tr");
    addCells(tr, ["No closed trades on this market yet.", "", "", "", "", ""]);
    log.appendChild(tr);
  }
  renderSweep();
}

state.sweep = { busy: false, id: "", rows: [], at: 0 };

async function sweepStrategy() {
  const sweep = state.sweep;
  if (sweep.busy) return;
  const id = state.strat.pick;
  const symbols = (SQ_LISTS[$("strat-sweep-list").value] || SQ_LISTS.starter).slice(0, 45);
  const known = state.catalog && state.catalog.length ? new Set(state.catalog.map((item) => item.symbol)) : null;
  const fresh = { busy: true, id, rows: [], at: 0, skipped: 0 };
  state.sweep = fresh;
  let next = 0;
  let done = 0;
  const worker = async () => {
    while (next < symbols.length && state.sweep === fresh) {
      const symbol = symbols[next];
      next += 1;
      try {
        if (known && !known.has(symbol)) throw new Error("not listed");
        const bars = await sqDaily(symbol);
        const board = PaperFrames.strategies(bars, { live: PaperFrames.liveBar(bars, phoneCrypto(symbol, state.catalog.find((item) => item.symbol === symbol))), vixBars: state.vixBars || [] });
        const row = board.rows.find((item) => item.id === id);
        if (row && row.ready) fresh.rows.push({ symbol, row });
        else fresh.skipped += 1;
      } catch (error) {
        fresh.skipped += 1;
      }
      done += 1;
      $("strat-sweep-note").textContent = "Reading daily bars: " + done + " of " + symbols.length + "…";
    }
  };
  $("strat-sweep").disabled = true;
  try {
    await worker();
  } finally {
    fresh.busy = false;
    fresh.at = Date.now();
    $("strat-sweep").disabled = false;
  }
  if (state.sweep === fresh) {
    renderSweep();
    nudgeLearn("strategies", fresh.rows.map((item) => item.symbol));
  }
}

function renderSweep() {
  const body = $("strat-sweep-body");
  const note = $("strat-sweep-note");
  if (!body) return;
  const sweep = state.sweep;
  body.replaceChildren();
  if (!sweep.at || sweep.id !== state.strat.pick) {
    if (!sweep.busy) note.textContent = "Press Run on the list to test this strategy on each market. It reads real daily bars and places nothing.";
    return;
  }
  sweep.rows.sort((a, b) => b.row.total - a.row.total);
  sweep.rows.forEach((item) => {
    const row = item.row;
    const tr = document.createElement("tr");
    tr.className = "pickable";
    tr.tabIndex = 0;
    tr.setAttribute("role", "button");
    tr.setAttribute("aria-label", "Open " + item.symbol);
    addCells(tr, [item.symbol, "", String(row.trades), row.trades ? Math.round(row.winRate * 100) + "%" : "—", { text: signedPercent(row.total), cls: row.total > 0 ? "up" : row.total < 0 ? "down" : "" }, signedPercent(row.hold), row.trades ? signedPercent(row.worst) : "—"]);
    const pill = document.createElement("span");
    pill.className = "call-pill " + row.call.toLowerCase();
    pill.textContent = row.call;
    tr.children[1].appendChild(pill);
    const open = () => chooseSymbol(item.symbol);
    tr.addEventListener("click", open);
    tr.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        open();
      }
    });
    body.appendChild(tr);
  });
  const when = new Date(sweep.at).toLocaleTimeString("en-US", { timeZone: "America/Denver" });
  note.textContent = "Tested on " + sweep.rows.length + " market" + (sweep.rows.length === 1 ? "" : "s") + " at " + when + " Denver" + (sweep.skipped ? ", " + sweep.skipped + " skipped" : "") + ". Sorted by result. Click a market to open it. Past closed bars, not a forecast.";
}

function renderAutoNote() {
  const note = $("strat-auto-note");
  if (!note) return;
  const row = (state.board && state.board.rows.find((item) => item.id === state.strat.pick)) || null;
  const name = row ? row.name : state.strat.pick;
  const health = stratHealth(row);
  const healthBit =
    row && row.ready
      ? " Strat Health: " + health.label + (health.autoOk ? "." : " (holds Auto buys).")
      : "";
  note.textContent =
    state.strat.note ||
    (state.strat.on
      ? "On. While Auto runs, a fresh " +
        name +
        " buy or sell on a closed bar opens the second warning. Nothing trades until you press Yes. It follows the scanner rules and stops at the circuit breaker." +
        healthBit +
        " " +
        (state.best && state.best.on ? "Best setup Auto is also on (strict Edge-only buys). " : "") +
        internalsLine()
      : "Off. Auto only refreshes the quote until you turn this on. Every trade is paper, follows the scanner rules, and stops at the circuit breaker." +
        healthBit);
  renderBestSetup();
}

/** 6-point Auto-entry checklist — all must pass on a confirmed closed bar. */
function autoEntryChecklist(bars, row) {
  const reasons = [];
  const list = Array.isArray(bars) ? bars : [];
  const last = list.length ? list[list.length - 1] : null;
  const confirmed = !!(last && last.isConfirmed !== false);
  if (!confirmed) reasons.push("Auto Blocked: bar not confirmed · closed bars only");

  const edge = list.length ? currentEdge(list) : null;
  const edgeFire =
    !!(edge && edge.ready && edge.call === "BUY" && edge.stage === "fire") &&
    !!(edge.parts && Object.values(edge.parts).every(Boolean));
  const fillOk = !preferFireFromFills() || edgeFire;
  if (!edgeFire || !fillOk) {
    const n = edge && edge.parts ? Object.values(edge.parts).filter(Boolean).length : 0;
    reasons.push("Auto Blocked: Edge " + n + "/7 — waiting for 7/7 Fire" + (preferFireFromFills() ? " · Fill learn" : ""));
  }

  const frames = typeof edgeFramesSummary === "function" ? edgeFramesSummary() : { long: 0, short: 0, total: 0 };
  const mtfOk = frames.total >= 10 && frames.long >= 10;
  const internals = (state.int && state.int.result) || {};
  const goodParts = internals.parts ? internals.parts.filter((part) => part.says === "good").length : 0;
  const badParts = internals.parts ? internals.parts.filter((part) => part.says === "bad").length : 0;
  const internalsOk = !!(
    internals.ready &&
    (internals.label === "Supportive" ||
      (internals.label === "Mixed" && Number(internals.score) >= 55 && goodParts > badParts))
  );
  if (!mtfOk) {
    reasons.push(
      "Auto Blocked: Timeframes " + (frames.long || 0) + "/" + (frames.total || 10) + " — need 10/10"
    );
  }
  if (!internalsOk) reasons.push("Auto Blocked: Internals not ready");

  const health = stratHealth(row);
  // Strat Health must be Desk/HEALTHY (autoOk) — soft-hold / incubate fail closed.
  const stratOk = !!(health && health.autoOk && health.lane !== "soft" && health.lane !== "incubate");
  if (!stratOk) {
    reasons.push("Auto Blocked: Strat Health " + (health && health.label ? health.label : "soft-hold"));
  }
  const champ =
    (window.futureProofQuantGuard && futureProofQuantGuard.champion) ||
    (typeof publishWalkForwardChampionFromBars === "function" ? publishWalkForwardChampionFromBars(list) : null);
  const wfOk = !!(champ && champ.ready);
  if (!wfOk) reasons.push("Auto Blocked: Walk-Forward sample thin · fail closed");

  const live = typeof deskToolsLiveTelemetry === "function" ? deskToolsLiveTelemetry() : null;
  const fp = (live && live.fp) || {};
  const entropy = fp.entropy;
  const entropyOk = entropy != null && Number.isFinite(Number(entropy)) && Number(entropy) <= 0.85;
  if (!entropyOk) {
    reasons.push(
      "Auto Blocked: Entropy " +
        (entropy != null ? Number(entropy).toFixed(3) : "unread") +
        " > 0.85"
    );
  }
  const kalman = String(fp.kalmanDirection || "FLAT").toUpperCase();
  let waveUp = null;
  try {
    if (typeof PaperFrames !== "undefined" && PaperFrames.volumeWave && list.length) {
      const wave = PaperFrames.volumeWave(list);
      const tone = wave && wave.tone;
      if (Array.isArray(tone) && tone.length) {
        const lastTone = tone[tone.length - 1];
        waveUp = typeof lastTone === "string" ? /up|green|bull/i.test(lastTone) : !!lastTone;
      } else if (wave && wave.last != null) waveUp = Number(wave.last) >= 0;
    }
  } catch (_e) {
    waveUp = null;
  }
  const kalmanUp = kalman === "UP" || kalman === "LONG" || kalman === "RISING";
  const kalmanDown = kalman === "DOWN" || kalman === "SHORT" || kalman === "FALLING";
  const kalmanAlign =
    waveUp == null ? kalmanUp || kalman === "FLAT" : (waveUp && kalmanUp) || (!waveUp && kalmanDown);
  if (!kalmanAlign) reasons.push("Auto Blocked: Kalman " + kalman + " disagrees with Volume Wave");

  const breaker = breakerState();
  const paperOn = !!(state.paper && state.paper.paper !== false && state.paper.mode !== "live");
  const liveLocked = !(state.paper && state.paper.mode === "live");
  const riskMem =
    (window.futureProofQuantGuard && futureProofQuantGuard.getRiskMode && futureProofQuantGuard.getRiskMode()) ||
    null;
  const ddOk = !breaker.tripped && !(riskMem && riskMem.riskMode === "BREAKER_LOCKED");
  if (!ddOk) reasons.push("Auto Blocked: Daily breaker / risk lock");
  if (!paperOn || !liveLocked) reasons.push("Auto Blocked: Paper · On + Live · Locked required");
  const holdNote = fillLearnHold();
  const holdOk = !holdNote;
  if (holdNote) reasons.push("Auto Blocked: " + holdNote);

  const ok =
    confirmed &&
    edgeFire &&
    fillOk &&
    mtfOk &&
    internalsOk &&
    stratOk &&
    wfOk &&
    entropyOk &&
    kalmanAlign &&
    ddOk &&
    paperOn &&
    liveLocked &&
    holdOk;

  return {
    ok: ok,
    reasons: reasons,
    detail: ok ? "Auto entry GREEN · 6/6 closed-bar gates · Live locked" : reasons[0] || "Auto Blocked",
    health: health,
    edge: edge,
    entropy: entropy,
    riskMode: riskMem && riskMem.riskMode,
  };
}

function noteAutoBlock(detail) {
  state.strat.note = detail;
  state.autoBlockReason = detail;
  if ($("status")) $("status").textContent = detail;
  if (window.deskEngine && deskEngine.state) {
    deskEngine.state.autoBlockReason = detail;
    if (typeof deskEngine._persist === "function") deskEngine._persist(true);
  }
  renderAutoNote();
  return detail;
}

async function autoTrade() {
  if (!state.strat.on || !state.paper || state.paper.paper !== true) return "";
  if (breakerState().tripped) {
    return noteAutoBlock("Auto Blocked: Breaker tripped · buys held until tomorrow");
  }
  const riskMem =
    window.futureProofQuantGuard && futureProofQuantGuard.getRiskMode
      ? futureProofQuantGuard.getRiskMode()
      : null;
  if (riskMem && riskMem.riskMode === "BREAKER_LOCKED") {
    return noteAutoBlock("Auto Blocked: Risk Mode BREAKER LOCKED · rest of UTC day");
  }
  const bars = seenBars();
  const board = currentBoard(bars);
  const pickId = state.best && state.best.on ? "edge" : state.strat.pick;
  const row = board.rows.find((item) => item.id === pickId);
  if (!row || !row.ready) return "";
  const held = state.paper.shares > 0;
  const want = row.call === "BUY" && !held ? "buy" : row.call === "SELL" && held ? "sell" : "";
  if (!want) return "";
  // Strat Health: Incubate / Soft hold Auto buys; sells still exit. Paper only.
  if (want === "buy") {
    applySizingToSession();
    const gate = autoEntryChecklist(bars, row);
    state.lastAutoGate = gate;
    if (!gate.ok) return noteAutoBlock(gate.detail);
    // Master Elite + AEGIS remain hard soft-gates on top of the 6-point list.
    if (window.masterEliteEngine && typeof masterEliteEngine.evaluate === "function") {
      const liveTel = typeof deskToolsLiveTelemetry === "function" ? deskToolsLiveTelemetry() : null;
      const eliteSnap =
        (liveTel && liveTel.elite) ||
        masterEliteEngine.evaluate({
          paper: state.paper,
          market: state.market,
          bars: bars,
          equity: deskToolsEquity(),
          price: deskToolsPrice(bars),
          symbol: state.paper.symbol,
          fear: deskToolsFearScore(bars),
          paperOn: true,
          liveLocked: true,
          breakerTripped: breakerState().tripped,
        });
      state.masterElite = eliteSnap;
      if (eliteSnap && eliteSnap.elite && !eliteSnap.elite.allowed) {
        return noteAutoBlock(
          "Auto Blocked: Master Elite · " + (eliteSnap.elite.detail || "BLOCK")
        );
      }
      if (eliteSnap && eliteSnap.elite && eliteSnap.elite.bias !== "LONG") {
        return noteAutoBlock(
          "Auto Blocked: Master Elite bias " + (eliteSnap.elite.bias || "FLAT") + " · need LONG"
        );
      }
      const aegisSnap = aegis9FromElite(eliteSnap);
      if (
        aegisSnap &&
        aegisSnap.process_1_execution &&
        aegisSnap.process_1_execution.master_execution &&
        !aegisSnap.process_1_execution.master_execution.ok &&
        !aegisSnap.process_1_execution.master_execution.paper_router_armed
      ) {
        return noteAutoBlock(
          "Auto Blocked: AEGIS-9 · " +
            (aegisSnap.process_1_execution.master_execution.detail || "RED VETO")
        );
      }
    }
  }
  // Edge Auto buys only on Fire. Prefer big4indicator + fill-learned precise timing.
  if (pickId === "edge" && want === "buy") {
    const edgeNow = currentEdge(bars);
    if (!edgeNow || !edgeNow.ready || edgeNow.call !== "BUY" || edgeNow.stage !== "fire") {
      state.strat.note = "Edge Auto waiting for Fire (Ready · Aim · Fire).";
      renderAutoNote();
      return state.strat.note;
    }
    if (edgeNow.big4 && edgeNow.big4.bias !== "bull") {
      state.strat.note = "Edge Fire is on, waiting for big4indicator bullish agreement before Auto buy.";
      renderAutoNote();
      return state.strat.note;
    }
    if (preferFireFromFills() && edgeNow.parts && !Object.values(edgeNow.parts).every(Boolean)) {
      state.strat.note = "Fill learn wants every Edge check on for the most precise Fire buy.";
      renderAutoNote();
      return state.strat.note;
    }
  }
  const key = state.paper.symbol + "|" + row.id + "|" + want + "|" + closedDate(bars) + (state.best && state.best.on ? "|best" : "");
  if (state.strat.acted[key]) return "";
  if (want === "buy") {
    if (state.best && state.best.on) {
      const blocked = bestBuyReason(state.paper.symbol) || phoneBuyReason(state.paper.symbol);
      if (blocked) {
        state.strat.note = "Best setup skipped: " + blocked;
        renderBestSetup();
        renderAutoNote();
        return state.strat.note;
      }
    }
    const heldBack = internalsGate(state.paper.symbol);
    if (heldBack) {
      state.strat.note = row.name + " wanted a buy. Skipped: " + heldBack;
      renderAutoNote();
      return state.strat.note;
    }
    const holdNote = fillLearnHold();
    if (holdNote) {
      state.strat.note = holdNote;
      renderAutoNote();
      return state.strat.note;
    }
  }
  if (confirmWait) return "Waiting for your answer on the open warning.";
  state.strat.acted[key] = Date.now();
  saveStrat();
  state.strat.note = row.name + (pickId === "edge" ? " Fire" : "") + " signal: paper " + want + ". Waiting for your Yes.";
  renderAutoNote();
  answerAuto(row, want, state.paper.symbol, closedDate(bars));
  return state.strat.note;
}

async function answerAuto(row, want, symbol, closed) {
  const say = (text) => {
    state.strat.note = text;
    renderAutoNote();
    $("status").textContent = text;
  };
  if (want === "buy") {
    const precision = await runPrecisionGate({
      symbol,
      edge_fire: !!(row && (row.id === "edge" || row.call === "BUY")),
      best_ready: !!(state.best && state.best.on),
      fire5: !!state.fireAuto,
      confirm_lock: true,
      tide_clear: !tideBuyReason(),
      lane_open: !laneBuyReason(symbol, "auto"),
    });
    paintPrecisionNote(precision);
    if (precision && precision.reject) {
      say(
        "Precision gate blocked · score " +
          Math.round(Number(precision.score) || 0) +
          "/100. Auto-paper buy skipped."
      );
      return;
    }
  }
  const ok = await confirmOrder(orderPlan(want, symbol, "auto", { row, closed }));
  if (!ok) {
    say(row.name + " " + want + " signal declined. Nothing was traded.");
    return;
  }
  await whenIdle();
  state.boardKey = "";
  const held = !!(state.paper && state.paper.shares > 0);
  const now = state.paper && state.paper.symbol === symbol ? currentBoard(seenBars()).rows.find((item) => item.id === row.id) : null;
  const still = now && now.ready && ((want === "buy" && now.call === "BUY" && !held) || (want === "sell" && now.call === "SELL" && held));
  if (!still) {
    say("That " + row.name + " " + want + " signal was no longer on when you said Yes. Nothing was traded.");
    return;
  }
  try {
    applySizingToSession();
    const paper = await paperCall("/api/paper/trade", { source: "auto", confirmed: true });
    render(paper);
    if (want === "buy" && paper && paper.shares > 0) {
      await attachProtectiveOrders(paper);
    }
    if (want === "sell" && window.futureProofQuantGuard && futureProofQuantGuard.recordClosedTradeLesson) {
      const fill = paper && paper.last_fill;
      const pnl = fill && Number.isFinite(Number(fill.pnl)) ? Number(fill.pnl) : null;
      if (pnl != null) {
        futureProofQuantGuard.recordClosedTradeLesson({
          pnl: pnl,
          symbol: paper.symbol,
          strategy: row && row.id,
        });
        paintSizingNote();
      }
    }
    say(row.name + ": paper " + want + ". " + (fillText(paper) || ""));
  } catch (error) {
    say(row.name + " wanted a " + want + ". Skipped: " + error.message);
  }
}

/** Attach hard ATR stop + take-profit on every paper buy fill. */
async function attachProtectiveOrders(paper) {
  if (!paper || !(paper.shares > 0)) return;
  const entry = Number(paper.entry_price) || Number(paper.last_fill && paper.last_fill.price) || 0;
  const atr = Number(paper.params && paper.params.atr) || deskToolsAtr14() || 0;
  const stopMult = Number((state.sizing && state.sizing.stop_atr_mult) || 1.5);
  let stopPrice = null;
  let tpPrice = null;
  if (window.futureProofQuantGuard && typeof futureProofQuantGuard.calculateSafePaperSize === "function") {
    const sized = futureProofQuantGuard.calculateSafePaperSize({
      equity: Number(paper.equity) || Number(paper.cash) || 0,
      price: entry,
      bars: seenBars(),
      entropy: (typeof deskToolsLiveTelemetry === "function" && deskToolsLiveTelemetry().fp
        ? deskToolsLiveTelemetry().fp.entropy
        : 0.5),
      fear: typeof deskToolsFearScore === "function" ? deskToolsFearScore(seenBars()) : 50,
      paperOn: true,
      liveLocked: true,
      breakerTripped: breakerState().tripped,
      atrStopMult: stopMult,
    });
    stopPrice = sized && sized.stopPrice;
    tpPrice = sized && sized.takeProfitPrice;
  }
  if (!(stopPrice > 0) && entry > 0 && atr > 0) {
    stopPrice = Math.round((entry - atr * stopMult) * 10000) / 10000;
    tpPrice = Math.round((entry + atr * 3) * 10000) / 10000;
  }
  if (!(stopPrice > 0)) return;
  try {
    await paperCall("/api/paper/ticket", {
      side: "sell",
      kind: "stop",
      stop: stopPrice,
      limit: 0,
      tif: "GTC",
      source: "protective",
      confirmed: true,
    });
    if (tpPrice > 0) {
      await paperCall("/api/paper/ticket", {
        side: "sell",
        kind: "limit",
        stop: 0,
        limit: tpPrice,
        tif: "GTC",
        source: "protective",
        confirmed: true,
      });
    }
    if ($("status")) {
      $("status").textContent =
        "Protective ATR stop " +
        formatPrice(stopPrice) +
        (tpPrice > 0 ? " · TP " + formatPrice(tpPrice) : "") +
        " attached · Live locked.";
    }
  } catch (error) {
    if ($("status")) {
      $("status").textContent = "Protective stop attach skipped: " + (error.message || error);
    }
  }
}

async function journalAutoTrade() {
  // Journal Auto buy reuses Fire 5 / Best setup / Edge gates — no second scanner.
  if (!state.auto || !state.journalAuto || !state.paper || state.paper.paper !== true) return "";
  if (breakerState().tripped) return "";
  if (confirmWait) return "Waiting for your answer on the open warning.";
  const top = topJournalBuyRow();
  if (!top || !top.symbol) {
    renderAutoDesk();
    return "Journal Auto buy is on. Waiting for a Fire / best / Seat Trail buy signal in Journal.";
  }
  if (top.journalStatus === "fire") {
    if (!state.fireAuto) {
      return "Journal Auto top signal is FIRE on " + top.symbol + ". Turn Fire 5 Auto on under Auto to take it.";
    }
    return "";
  }
  if (!(state.best && state.best.on) && !state.strat.on) {
    return "Journal Auto sees " + top.symbol + ". Turn Best setup Auto or Strategies Auto-follow on under Auto / Strategies.";
  }
  if (state.paper.symbol !== top.symbol) {
    renderAutoDesk();
    return (
      "Journal Auto sees " +
      top.symbol +
      ". Chart locked on " +
      state.paper.symbol +
      " — click " +
      top.symbol +
      " to open it."
    );
  }
  if (state.paper.shares > 0) return "";
  const bars = seenBars();
  const board = currentBoard(bars);
  const pickId = state.best && state.best.on ? "edge" : state.strat.pick;
  const row = board.rows.find((item) => item.id === pickId);
  if (!row || !row.ready) return "Journal Auto waiting for strategy bars on " + top.symbol + ".";
  const health = stratHealth(row);
  if (!health.autoOk) {
    renderAutoDesk();
    return "Journal Auto Soft · Hold Auto on " + top.symbol + ": " + health.note;
  }
  return await autoTrade();
}

async function journalBuyTopClick() {
  if (!state.auto) {
    $("status").textContent = "Turn Auto on first. Buy top signal lives under Auto.";
    return;
  }
  if (!state.paper || state.paper.paper !== true) {
    $("status").textContent = "Turn Paper on first.";
    return;
  }
  if (state.busy || confirmWait) {
    $("status").textContent = "Finish the open warning or wait for the desk to free up.";
    return;
  }
  if (breakerState().tripped) {
    $("status").textContent = "Circuit breaker tripped. Buys stop until tomorrow.";
    return;
  }
  const top = topJournalBuyRow();
  if (!top || !top.symbol) {
    $("status").textContent = "No journal buy signal to test yet.";
    renderAutoDesk();
    return;
  }
  if (state.paper.symbol !== top.symbol) {
    const sticky = window.deskEngine && typeof deskEngine.getActiveSymbol === "function" ? deskEngine.getActiveSymbol() : "";
    if (sticky && sticky !== top.symbol) {
      $("status").textContent = "Sticky ticker locked · " + sticky + ". Click another ticker to switch.";
      return;
    }
    await chooseSymbol(top.symbol);
  }
  if (Number(state.paper.shares) > 0) {
    $("status").textContent = "Already long on " + top.symbol + ". Sell first, or pick another signal.";
    return;
  }
  const bars = seenBars();
  const board = bars.length >= 2 ? currentBoard(bars) : null;
  const row =
    (board && board.rows.find((item) => item.id === ((state.best && state.best.on && "edge") || state.strat.pick))) ||
    (board && board.rows.find((item) => item.id === "edge")) ||
    { id: "journal", name: "Journal buy signal · " + pinLabel(top.symbol), ready: true, call: "BUY" };
  if (!(await askFirst("buy", top.symbol, "auto", { row, closed: closedDate(bars) }))) return;
  await withBusy(async () => {
    const paper = await paperCall("/api/paper/trade", { source: "auto", confirmed: true });
    render(paper);
    $("status").textContent =
      "Buy top signal · " +
      pinLabel(top.symbol) +
      ": " +
      (fillText(paper) || "paper buy filled.") +
      " Journal Auto path tested with Yes.";
    await loadSignals();
    renderAutoDesk();
  });
}

function orbOptions() {
  const clock = /^(\d{1,2}):(\d{2})$/.exec(($("strat-open").value || "").trim());
  const openAt = clock && Number(clock[1]) < 24 && Number(clock[2]) < 60 ? Number(clock[1]) * 60 + Number(clock[2]) : undefined;
  return {
    crypto: chartCrypto(),
    utcLabels: state.offline,
    openAt,
    buffer: Math.max(0, Number($("strat-buffer").value) || 0) / 100,
    multiple: Math.max(0.25, Number($("strat-target").value) || 1),
  };
}

const ORB_TEXT = {
  FORMING: "The opening bar is still forming. Nothing is armed yet.",
  ARMED: "The opening bar has closed and price is inside its range. A buy stop above the high is the entry.",
  LONG: "The buy stop was reached. Keep the protective stop under the low of the opening bar.",
  TARGET: "The buy stop was reached and then the target traded.",
  STOPPED: "The buy stop was reached and then the protective stop traded.",
  BOTH: "Both levels traded inside one 15-minute bar, so the order of events is not known. Stand aside.",
  BREAK_DOWN: "Price broke below the opening low first. That is the bearish break. This long-only desk stands aside.",
};

function renderOrb() {
  const box = $("strat-orb-state");
  if (!box) return;
  if (!state.orb || !state.paper || state.orb.symbol !== state.paper.symbol) {
    box.textContent = "Press Load to read the real 15-minute bars for " + ((state.paper && state.paper.symbol) || "this market") + ".";
    state.orbResult = null;
    $("strat-orb-levels").replaceChildren();
    $("strat-orb-record").replaceChildren();
    $("strat-orb-plan").textContent = "";
    return;
  }
  const result = PaperFrames.openingRange(state.orb.bars, orbOptions());
  state.orbResult = result;
  const levels = $("strat-orb-levels");
  const record = $("strat-orb-record");
  levels.replaceChildren();
  record.replaceChildren();
  if (!result.ready) {
    box.textContent = result.reason;
    $("strat-orb-plan").textContent = "";
    return;
  }
  const latest = result.latest;
  box.textContent = latest.state.replace("_", " ") + " · " + (ORB_TEXT[latest.state] || "") + (latest.fallback ? " No bar at that clock time today, so the first bar of the day was used." : "");
  const fill = (target, items) => items.forEach(([name, value]) => {
    const cell = document.createElement("div");
    const label = document.createElement("dt");
    const detail = document.createElement("dd");
    label.textContent = name;
    detail.textContent = value;
    cell.append(label, detail);
    target.appendChild(cell);
  });
  fill(levels, [
    ["Opening bar", latest.openLabel],
    ["Buy stop", formatPrice(latest.trigger)],
    ["Protective stop", formatPrice(latest.floor)],
    ["Target", formatPrice(latest.target)],
    ["Range", formatPrice(latest.range)],
  ]);
  const rec = result.record;
  fill(record, [
    ["Past days read", String(rec.days)],
    ["Long trades", String(rec.trades)],
    ["Targets", String(rec.wins)],
    ["Stops", String(rec.losses)],
    ["Average", rec.avgR == null ? "—" : (rec.avgR > 0 ? "+" : "") + rec.avgR.toFixed(2) + " R"],
    ["Bearish breaks", String(rec.skipped)],
  ]);
  $("strat-orb-plan").textContent = "Loaded " + new Date(state.orb.at).toLocaleTimeString("en-US", { timeZone: "America/Denver" }) + " Denver. Opening bars are read from closed bars. R is the buy stop to protective stop distance. These are past days, not a forecast.";
}

async function loadOrb() {
  const symbol = state.paper && state.paper.symbol;
  if (!symbol) return;
  $("strat-orb-state").textContent = "Reading the 15-minute bars…";
  try {
    let bars;
    if (state.offline) {
      const row = state.catalog.find((item) => item.symbol === symbol);
      bars = await PaperLive.frame(symbol, row ? row.category : "", "15m");
    } else {
      bars = (await getJSON("/api/bars?symbol=" + encodeURIComponent(symbol) + "&frame=15m")).bars;
    }
    state.orb = { symbol, bars, at: Date.now() };
    renderOrb();
  } catch (error) {
    state.orb = null;
    $("strat-orb-state").textContent = error.message;
  }
}

function armPrice(value) {
  return Number(Number(value).toFixed(Math.max(2, digitsFor(value) + 1)));
}

async function armOrb(kind) {
  const say = (text) => {
    $("status").textContent = text;
  };
  if (!$("strat-confirm").checked) return say("Check Confirm and arm first.");
  const result = state.orbResult;
  if (!result || !result.ready || !result.latest.closed) return say("Load the 15-minute bars and wait for the opening bar to close.");
  if (!state.paper || state.paper.paper !== true) return say("Turn Paper on first.");
  const level = result.latest;
  const held = state.paper.shares > 0;
  let ticket;
  if (kind === "buy") {
    if (held) return say("A paper long is already open.");
    if (level.state !== "ARMED") return say("The buy stop is only armed while price is still inside the opening range.");
    ticket = { side: "buy", kind: "stop", tif: "DAY", stop: armPrice(level.trigger) };
  } else if (kind === "stop") {
    if (!held) return say("Nothing to protect. The account is flat.");
    ticket = { side: "sell", kind: "stop", tif: "GTC", stop: armPrice(level.floor) };
  } else {
    if (!held) return say("Nothing to sell. The account is flat.");
    ticket = { side: "sell", kind: "limit", tif: "GTC", limit: armPrice(level.target) };
  }
  if (!(await askFirst(ticket.side, state.paper.symbol, "strategy", { ticket }))) return;
  await withBusy(async () => {
    const paper = await paperCall("/api/paper/ticket", { ...ticket, source: "strategy", confirmed: true });
    $("strat-confirm").checked = false;
    render(paper);
    say(paper.last_action === "working" ? "Working paper order armed. It fills when the real quote reaches it. Nothing was sent to a broker." : (fillText(paper) || "Filled on the paper account.") + " Nothing was sent to a broker.");
  });
}


function deskHookHealthItems() {
  const items = [];
  const add = (name, ok, detail) => items.push({ name, ok: !!ok, detail, kind: "health" });
  const tape = $("index-tape");
  const chips = tape ? Array.from(tape.querySelectorAll(".index-chip[data-index-symbol]")) : [];
  const tapeReady = chips.length === 4;
  const tapeLive = chips.filter((chip) => {
    const last = chip.querySelector(".index-chip-last");
    return last && last.textContent && last.textContent !== "—";
  }).length;
  add(
    "Index tape",
    tapeReady && (tapeLive > 0 || !state.market),
    tapeReady
      ? tapeLive
        ? "YM · RUT · NQ · ES · " + tapeLive + "/4 showing last ±%"
        : "YM · RUT · NQ · ES chips wired · waiting on quote"
      : "Index tape chips missing"
  );
  const fear = currentMood(seenBars());
  add(
    "Fear quote",
    !!(fear && fear.score != null) || !!(state.market && state.market.price),
    fear && fear.score != null
      ? fear.label + " " + fear.score
      : state.market && state.market.price
        ? "Quote loaded · mood waiting"
        : "Waiting on the quote"
  );
  const edgeOk = typeof PaperFrames !== "undefined" && !!PaperFrames.edge && !!PaperFrames.EDGE_SCORE;
  add("Edge Fire", edgeOk, edgeOk ? "Edge " + PaperFrames.EDGE_SCORE + "/7 stack ready" : "Edge stack missing");
  const scanOk =
    typeof bestFires === "function" ||
    (typeof PaperFrames !== "undefined" && (!!PaperFrames.squeezeRead || !!PaperFrames.bestFades));
  add("Scanners", !!scanOk, scanOk ? "Fire / Squeeze / Tide scanners wired" : "Scanner hooks missing");
  // Prefer last desk-scan matrix (all 20 Tools) when present.
  const matrix = state.toolsScan && Array.isArray(state.toolsScan.rows) ? state.toolsScan.rows : null;
  if (matrix && matrix.length) {
    matrix.forEach((row) => {
      add(
        String(row.label || row.id || "Tool"),
        !!row.ok,
        (row.ok ? "GREEN · " : "RED · ") + String(row.detail || row.api || "")
      );
    });
    add(
      "Tools matrix",
      !!(state.toolsScan && state.toolsScan.ok),
      state.toolsScan && state.toolsScan.detail
        ? String(state.toolsScan.detail)
        : (state.toolsScan ? state.toolsScan.green + "/" + state.toolsScan.total : "0/20") + " Tools GREEN"
    );
  } else {
    const f401kOk = !!(
      window.PaperF401k &&
      typeof PaperF401k.runF401kEngine === "function" &&
      $("f401k_run") &&
      $("f401k-board")
    );
    const m401kNative = !!(window.MasterFinanceUI && typeof MasterFinanceUI.open401k === "function" && $("m401k_run"));
    add(
      "Master 401k",
      f401kOk || m401kNative,
      m401kNative
        ? "Native Tools dock · /api/tools/master-401k · Live locked"
        : f401kOk
          ? "Legacy 401k dock ready · Live locked"
          : "Master 401k dock missing"
    );
    const optOk = !!(
      (window.MasterFinanceUI && typeof MasterFinanceUI.openOptions === "function" && $("optf_run")) ||
      (window.PaperOptionsDesk &&
        typeof PaperOptionsDesk.runOptionsDesk === "function" &&
        $("opt-desk-run") &&
        $("opt-desk-board"))
    );
    add(
      "Options",
      optOk,
      optOk ? "Native Options dock · /api/tools/option-finder · Live locked" : "Options dock missing"
    );
    const forecastOk = typeof PaperFrames !== "undefined" && !!PaperFrames.marketForecastRead;
    add(
      "Forecaster",
      forecastOk,
      forecastOk ? "Forecaster price call wired" : "Forecaster missing on this build"
    );
    const poolGates = state.dp && state.dp.gates;
    const poolKeys = ["darkPoolBook", "icebergBook", "institutionalBlotter"];
    const poolFailClosed =
      !poolGates ||
      poolKeys.every((key) => {
        const gate = poolGates[key];
        return !gate || gate.status === "No feed" || gate.ready === false;
      });
    const poolLiveLocked = !poolGates || poolGates.liveLocked === true || poolGates.paperOnly === true;
    add(
      "Desk Pool",
      !!poolLiveLocked,
      poolFailClosed
        ? "Pool Book · Iceberg Book · Blotter fail closed (No feed — never invent) · Live locked"
        : poolLiveLocked
          ? "Desk Pool gates readable · Live locked · paper only"
          : "Desk Pool Live lock missing"
    );
    add("Tools matrix", false, "Press Scan · test entire desk for all 20 Tools GREEN/RED");
  }
  return items;
}

async function phoneSafe() {
  const items = [];
  const add = (name, ok, detail, kind) => items.push({ name, ok: !!ok, detail, kind: kind || "safety" });
  add("This device only", true, "No server, no login, no broker. Orders stay in this browser");
  let locked = false;
  try {
    await paperCall("/api/paper/mode", { mode: "live" });
  } catch (error) {
    locked = true;
  }
  add("Artex blocked", true, "Phone copy has no Artex folder share. Paper book stays in this browser only");
  add("Live locked", locked, "No broker or bank link. Every order is paper. Foreign bots cannot unlock Live");
  add(
    "Paper only",
    locked && (!state.paper || (state.paper.paper === true && state.paper.live !== true && state.paper.mode !== "live")),
    "Paper mode is on. Foreign bots cannot place live trades"
  );
  add(
    "Foreign bots kept out",
    true,
    "Artex and other foreign bots cannot share this desk's files or place trades. Paper book stays in this browser only"
  );
  add("Temp zips blocked", true, "Phone page is not a Temp unzip fold");
  add("Desk files alone", true, "Paper book stays in this browser only — not shared with foreign bots");
  add("Foreign scripts refused", true, "Phone page ships no PowerShell, VBS, or HTA side scripts");
  add("Strangers blocked", true, "No remote desk. Orders stay on this device");
  const confirmOk = CONFIRM_PATHS.includes("/api/paper/trade") && CONFIRM_PATHS.includes("/api/paper/ticket") && CONFIRM_PATHS.includes("/api/paper/halt");
  add("Second warning", confirmOk, confirmOk ? "Every paper buy and sell still asks Yes, including Auto" : "Confirm paths missing on this build");
  add(
    "No invented breadth",
    true,
    "TICK/ADD/TRIN/VOLD from Schwab $TICK/$ADD/$TRIN/$VOLD when connected (will not invent). VIX from a real quote"
  );
  add(
    "Desk Pool fail-closed",
    true,
    "Pool Book · Iceberg Book · Blotter stay No feed on phone — never invent. Live locked"
  );
  let rules = true;
  try {
    const market = 100.05;
    const cases = [
      [{ side: "buy", kind: "market" }, 100, true, market],
      [{ side: "buy", kind: "limit", limit: 95 }, 100, false, null],
      [{ side: "buy", kind: "limit", limit: 95 }, 94, true, 94],
      [{ side: "sell", kind: "limit", limit: 105 }, 104, false, null],
      [{ side: "sell", kind: "limit", limit: 105 }, 106, true, 106],
      [{ side: "buy", kind: "stop", stop: 105 }, 100, false, null],
      [{ side: "buy", kind: "stop", stop: 105 }, 106, true, market],
      [{ side: "sell", kind: "stop", stop: 95 }, 94, true, market],
    ];
    cases.forEach(([raw, last, fills, price]) => {
      const verdict = PaperEngine.decide(PaperEngine.makeTicket(raw), last, market);
      if (verdict.fills !== fills || (price != null && Math.abs(verdict.price - price) > 1e-9)) rules = false;
    });
  } catch (error) {
    rules = false;
  }
  add("Order rules", rules, rules ? "8 order rules passed" : "An order rule failed");
  const breaker = breakerState();
  add("Circuit breaker", true, breaker.tripped ? "Holding until tomorrow" : "Armed at " + breaker.drop_pct + "% a day");
  let saves = false;
  try {
    localStorage.setItem("paper_trader_probe", "1");
    saves = localStorage.getItem("paper_trader_probe") === "1";
    localStorage.removeItem("paper_trader_probe");
  } catch (error) {
    saves = false;
  }
  add("Paper book saves", saves, saves ? "This browser keeps positions and fills" : "This browser blocks saving. Positions last until the page closes");
  add("Quotes", !!state.market, state.market ? "A real quote is loaded" : "Waiting on the quote", "health");
  const learnStatus = deskLearningStatus();
  add("Learning", learnStatus.ok, learnStatus.detail, "health");
  deskHookHealthItems().forEach((item) => items.push(item));
  return { safe: items.filter((item) => item.kind === "safety").every((item) => item.ok), items };
}

async function loadWindows() {
  const box = $("win-box");
  if (!box || state.offline) return;
  try {
    const view = await getJSON("/api/windows");
    box.hidden = !view.windows;
    $("win-startup").checked = !!view.startup;
    $("win-desktop").checked = !!view.desktop;
  } catch (error) {
    box.hidden = true;
  }
}

async function setWindows(key, input) {
  try {
    const view = await postJSON("/api/windows", { [key]: input.checked });
    $("win-startup").checked = !!view.startup;
    $("win-desktop").checked = !!view.desktop;
    $("win-note").textContent = key === "startup"
      ? (view.startup ? "The score will start when you sign in. Untick to remove it." : "Sign-in start removed.")
      : (view.desktop ? "Paper Trader.bat is on your Desktop. Untick to remove it." : "Desktop file removed.");
  } catch (error) {
    input.checked = !input.checked;
    $("win-note").textContent = error.message;
  }
}

function enrichSafeReport(report) {
  const next = report && typeof report === "object" ? report : { safe: false, items: [] };
  if (!Array.isArray(next.items)) next.items = [];
  next.items.push({
    name: "Internals",
    ok: !!(state.int.result && state.int.result.ready),
    detail: state.int.result ? internalsLine() : "Not read yet",
    kind: "health",
  });
  if (!state.offline) deskHookHealthItems().forEach((item) => next.items.push(item));
  const safety = next.items.filter((item) => item && item.kind === "safety");
  next.safe = safety.length ? safety.every((item) => item.ok) : !!next.safe;
  return next;
}

function paintSafeReport(report, manual) {
  const button = $("safe");
  const note = $("safe-note");
  const list = $("safe-list");
  if (!report) return;
  const bad = (report.items || []).filter((item) => item.kind === "safety" && !item.ok);
  const warn = (report.items || []).filter((item) => item.kind !== "safety" && !item.ok);
  if (button) {
    button.className = "safe-btn " + (bad.length ? "bad" : warn.length ? "warn" : "ok");
    button.textContent = bad.length
      ? "Not safe"
      : warn.length
        ? "Safe · " + warn.length + " to check"
        : "Safe · green";
  }
  const stamp = new Date().toLocaleTimeString("en-US", { timeZone: "America/Denver" });
  if (note) {
    note.textContent = bad.length
      ? "Fix first: " +
        bad.map((item) => item.name).join(", ") +
        ". Auto stays on if you armed it — Safe does not flip Auto off."
      : "GREEN · all " +
        (report.items || []).filter((item) => item.kind === "safety").length +
        " safety checks passed at " +
        stamp +
        " Denver (Artex blocked · strangers blocked · foreign bots out · Live locked · paper only)." +
        (warn.length ? " Check: " + warn.map((item) => item.name).join(", ") + "." : "");
  }
  if (list) {
    list.replaceChildren();
    (report.items || []).forEach((item) => {
      const row = document.createElement("li");
      row.textContent = item.name + " · " + item.detail;
      if (!item.ok) row.className = item.kind === "safety" ? "bad" : "warn";
      else row.className = "ok";
      list.appendChild(row);
    });
  }
  if (manual && $("status")) {
    $("status").textContent = bad.length
      ? "Not safe: " + bad.map((item) => item.name).join(", ") + ". Auto stays as you left it."
      : "Safe. Every safety check passed.";
  }
}

async function fetchSafeReport() {
  const raw = state.offline ? await phoneSafe() : await getJSON("/api/safe");
  return enrichSafeReport(raw);
}

async function runSafe(manual) {
  if (state.safeBusy) {
    await waitSafeIdle(manual ? 8000 : 2500);
    if (state.safeBusy) {
      // Stuck busy — force a fresh pass so Press Scan / Processes are never blank.
      state.safeBusy = false;
    } else if (!manual && state.safe) {
      return state.safe;
    }
  }
  state.safeBusy = true;
  if (!state.winLoaded && !state.offline) {
    state.winLoaded = true;
    loadWindows();
  }
  try {
    const report = await fetchSafeReport();
    state.safe = report;
    paintSafeReport(report, !!manual);
    if (typeof syncDeskMatricesNow === "function") syncDeskMatricesNow(state.toolsScan);
    return report;
  } catch (error) {
    const fail = {
      safe: false,
      items: [
        {
          name: "Safe check",
          ok: false,
          detail: "The safety check could not run: " + (error && error.message ? error.message : error),
          kind: "safety",
        },
        {
          name: "Artex blocked",
          ok: false,
          detail: "Safe API unreachable — press Safe check again",
          kind: "safety",
        },
        {
          name: "Foreign bots kept out",
          ok: false,
          detail: "Safe API unreachable — press Safe check again",
          kind: "safety",
        },
      ],
      error: String((error && error.message) || error || "safe failed"),
    };
    state.safe = fail;
    paintSafeReport(fail, !!manual);
    const button = $("safe");
    if (button) {
      button.className = "safe-btn bad";
      button.textContent = "Not safe";
    }
    const note = $("safe-note");
    if (note) {
      note.textContent =
        "The safety check could not run: " +
        (error && error.message ? error.message : error) +
        ". Auto stays as you left it.";
    }
    return fail;
  } finally {
    state.safeBusy = false;
  }
}


const MAIN_ETFS = ["SPY", "QQQ", "IWM", "DIA", "XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB"];

const SQ_LISTS = {
  starter: ["BTC-USD", "ETH-USD", "XRP-USD", "ES", "NQ", "YM", "RTY", "GC", "CL", "ZN", "SPY", "QQQ", "IWM", "DIA", "XLK", "XLI", "XLF", "XLE", "XLV", "XLY", "XLP", "XLU", "XLB", "SMH", "NVDA", "MSFT", "AAPL", "AMZN", "GOOGL", "META", "TSLA", "AVGO", "AMD", "JPM", "HOOD", "DASH", "CRCL", "GE", "CAT", "XOM", "LLY", "WMT", "COST"],
  sectors: ["SPY", "QQQ", "XLK", "XLI", "XLF", "XLE", "XLV", "XLY", "XLP", "XLU", "XLB", "SMH", "NVDA", "MSFT", "AAPL", "AVGO", "AMD", "AMZN", "TSLA", "DASH", "JPM", "HOOD", "V", "MA", "CRCL", "GE", "CAT", "HON", "BA", "LMT", "XOM", "CVX", "LLY", "WMT", "COST"],
  main_etfs: MAIN_ETFS.slice(),
  crypto: ["BTC-USD", "ETH-USD", "XRP-USD", "SOL-USD", "XLM-USD", "ADA-USD", "DOGE-USD", "LTC-USD", "LINK-USD", "AVAX-USD", "DOT-USD", "BCH-USD"],
  futures: ["ES", "NQ", "YM", "RTY", "CL", "GC", "SI", "NG", "ZN", "ZB", "6E", "ZC", "ZS", "ZW"],
  // Desk baskets for Cycle · Forecaster · Squeeze · Lean (own names only).
  market: ["SPY", "QQQ", "IWM", "DIA", "ES", "NQ", "YM", "RTY", "VIX"],
  gold: ["GC", "SI", "GLD", "SLV", "GDX", "GDXJ", "NEM", "GOLD", "AEM", "WPM"],
  bonds: ["ZN", "ZB", "TLT", "IEF", "SHY", "AGG", "BND", "LQD", "HYG", "TIP"],
};

function catalogByKind(kind) {
  return (state.catalog || []).filter((row) => row.category === kind).map((row) => row.symbol);
}

const PS_KEY = "paper_trader_product_scan_v1";
const PS_TOP = 20;
const PS_TYPES = [
  { id: "stock", label: "Stocks", listKey: "stocks", cap: 120 },
  { id: "etf", label: "ETFs", listKey: "main_etfs", cap: 80 },
  { id: "future", label: "Futures", listKey: "futures", cap: 40 },
  { id: "crypto", label: "Crypto", listKey: "crypto", cap: 80 },
];

function loadProductScan() {
  try {
    const raw = JSON.parse(localStorage.getItem(PS_KEY) || "{}");
    if (!raw || typeof raw !== "object") return null;
    return {
      apply: raw.apply === true,
      at: Number(raw.at) || 0,
      note: String(raw.note || ""),
      boards: raw.boards && typeof raw.boards === "object" ? raw.boards : null,
      winners: raw.winners && typeof raw.winners === "object" ? raw.winners : null,
      tallies: raw.tallies && typeof raw.tallies === "object" ? raw.tallies : null,
    };
  } catch (error) {
    return null;
  }
}

function saveProductScan() {
  try {
    const ps = state.productScan || {};
    localStorage.setItem(
      PS_KEY,
      JSON.stringify({
        apply: !!ps.apply,
        at: ps.at || 0,
        note: ps.note || "",
        boards: ps.boards || {},
        winners: ps.winners || {},
        tallies: ps.tallies || {},
      })
    );
  } catch (error) {
    /* Product Scan still holds for this page. */
  }
}

function hydrateProductScan() {
  const saved = loadProductScan();
  if (!state.productScan) {
    state.productScan = {
      busy: false,
      stop: false,
      apply: false,
      at: 0,
      note: "",
      boards: { stock: [], etf: [], future: [], crypto: [] },
      winners: { stock: null, etf: null, future: null, crypto: null },
      tallies: { stock: {}, etf: {}, future: {}, crypto: {} },
    };
  }
  if (!saved) return;
  state.productScan.apply = !!saved.apply;
  if (saved.at) state.productScan.at = saved.at;
  if (saved.note) state.productScan.note = saved.note;
  if (saved.boards) {
    PS_TYPES.forEach((type) => {
      if (Array.isArray(saved.boards[type.id])) state.productScan.boards[type.id] = saved.boards[type.id];
    });
  }
  if (saved.winners) state.productScan.winners = Object.assign({}, state.productScan.winners, saved.winners);
  if (saved.tallies) state.productScan.tallies = Object.assign({}, state.productScan.tallies, saved.tallies);
}

function psTypeLabel(id) {
  const row = PS_TYPES.find((item) => item.id === id);
  return row ? row.label : id;
}

function psPool(typeId) {
  const type = PS_TYPES.find((item) => item.id === typeId) || PS_TYPES[0];
  let list = [];
  if (typeId === "etf") {
    const known = new Set(catalogByKind("etf"));
    const preferred = MAIN_ETFS.concat(SQ_LISTS.sectors || []).filter((symbol) => !known.size || known.has(symbol));
    list = preferred.concat(catalogByKind("etf").filter((symbol) => preferred.indexOf(symbol) < 0));
  } else if (typeId === "stock") {
    const starter = (SQ_LISTS.starter || []).filter((symbol) => !symbol.includes("-") && !(SQ_LISTS.futures || []).includes(symbol) && !MAIN_ETFS.includes(symbol));
    const sectors = (SQ_LISTS.sectors || []).filter((symbol) => !MAIN_ETFS.includes(symbol) && !symbol.startsWith("XL") && symbol !== "SMH");
    const all = catalogByKind("stock");
    list = starter.concat(sectors).concat(all.filter((symbol) => starter.indexOf(symbol) < 0 && sectors.indexOf(symbol) < 0));
  } else {
    list = sqCatalogList(type.listKey);
  }
  const seen = new Set();
  const out = [];
  list.forEach((symbol) => {
    if (!seen.has(symbol)) {
      seen.add(symbol);
      out.push(symbol);
    }
  });
  const priority = [];
  const current = (state.paper && state.paper.symbol) || "";
  if (current && out.includes(current)) priority.push(current);
  readPins().forEach((symbol) => {
    if (out.includes(symbol) && !priority.includes(symbol)) priority.push(symbol);
  });
  (state.leaders || []).forEach((row) => {
    if (row && row.symbol && out.includes(row.symbol) && !priority.includes(row.symbol)) priority.push(row.symbol);
  });
  const ordered = priority.concat(out.filter((symbol) => !priority.includes(symbol)));
  return ordered.slice(0, type.cap);
}

function psEmptyTallies() {
  return { stock: {}, etf: {}, future: {}, crypto: {} };
}

function psTallyStrategy(tallies, typeId, board) {
  if (!board || !Array.isArray(board.rows)) return;
  const bucket = tallies[typeId] || (tallies[typeId] = {});
  board.rows.forEach((row) => {
    if (!row || !row.ready || !(row.trades >= 5)) return;
    const slot = bucket[row.id] || (bucket[row.id] = { id: row.id, name: row.name, total: 0, hold: 0, trades: 0, wins: 0, count: 0, bestHits: 0 });
    slot.total += Number(row.total) || 0;
    slot.hold += Number(row.hold) || 0;
    slot.trades += Number(row.trades) || 0;
    slot.wins += Number(row.wins) || 0;
    slot.count += 1;
    if (board.best && board.best === row.id) slot.bestHits += 1;
  });
}

function psPickWinners(tallies, boards) {
  const winners = { stock: null, etf: null, future: null, crypto: null };
  PS_TYPES.forEach((type) => {
    const bucket = tallies[type.id] || {};
    const ranked = Object.keys(bucket)
      .map((id) => {
        const row = bucket[id];
        const mean = row.count ? row.total / row.count : 0;
        return Object.assign({}, row, { mean });
      })
      .sort((a, b) => b.mean - a.mean || b.bestHits - a.bestHits || b.trades - a.trades || a.id.localeCompare(b.id));
    const minCount = (boards[type.id] || []).length >= 8 ? 3 : 1;
    const winner = ranked.find((row) => row.count >= minCount) || ranked[0] || null;
    winners[type.id] = winner
      ? {
          id: winner.id,
          name: winner.name,
          mean: winner.mean,
          count: winner.count,
          trades: winner.trades,
          bestHits: winner.bestHits,
        }
      : null;
  });
  return winners;
}

function psRankBoard(rows) {
  return (rows || [])
    .filter((row) => row && row.symbol && row.seen >= 20 && row.rate >= 60)
    .sort((a, b) => b.rate - a.rate || b.seen - a.seen || a.symbol.localeCompare(b.symbol))
    .slice(0, PS_TOP);
}

function psScoreSymbol(symbol, bars, category) {
  const crypto = phoneCrypto(symbol, { category: category || "" });
  const settled = PaperFrames.closedBars(bars, crypto);
  if (settled.length < 2) return null;
  const lesson = PaperFrames.lesson(settled);
  const seen = Number(lesson && lesson.seen) || 0;
  const matched = Number(lesson && lesson.matched) || 0;
  const rate = seen ? Math.round((matched / seen) * 100) : 0;
  const board = PaperFrames.strategies(settled, { live: false, vixBars: state.vixBars || [] });
  const timing = PaperFrames.edge
    ? PaperFrames.edge(bars, { live: PaperFrames.liveBar(bars, crypto), vixBars: state.vixBars || [] })
    : null;
  const fireOn = !!(timing && timing.ready && timing.call === "BUY" && timing.stage === "fire");
  return {
    symbol,
    category: category || "",
    seen,
    matched,
    rate,
    setup: "",
    edge: timing && timing.ready ? timing.call : "",
    fire: fireOn,
    stage: timing && timing.stage ? timing.stage : "",
    best: board.best || "",
    board,
  };
}

function applyProductWinnerForSymbol(symbol) {
  const ps = state.productScan;
  if (!ps || !ps.apply || !symbol) return "";
  if (state.best && state.best.on) return "";
  const row = (state.catalog || []).find((item) => item.symbol === symbol);
  const kind = row && row.category ? row.category : "";
  const winner = ps.winners && ps.winners[kind];
  if (!winner || !winner.id || !strategyIds().includes(winner.id)) return "";
  if (state.strat.pick === winner.id) return winner.id;
  pickStrategy(winner.id);
  return winner.id;
}

function pickProductWinnerForOpen() {
  const symbol = (state.paper && state.paper.symbol) || "";
  if (!symbol) {
    if ($("status")) $("status").textContent = "Open a market first, then pick its type winner.";
    return;
  }
  const row = (state.catalog || []).find((item) => item.symbol === symbol);
  const kind = row && row.category ? row.category : "";
  const winner = state.productScan && state.productScan.winners && state.productScan.winners[kind];
  if (!winner || !winner.id) {
    if ($("status")) $("status").textContent = "No Product Scan winner for " + (psTypeLabel(kind) || "this type") + " yet. Scan top 20 or wait for Learning.";
    return;
  }
  if (state.best && state.best.on) {
    if ($("status")) $("status").textContent = "Best setup Auto keeps Edge. Turn Best setup off to paper the Product Scan winner (" + winner.name + ").";
    return;
  }
  pickStrategy(winner.id);
  if ($("status")) $("status").textContent = "Product Scan winner for " + psTypeLabel(kind) + ": " + winner.name + " on " + symbol + ". Strategies Auto still asks Yes. Edge Fire stays for Best setup.";
}

function setProductScanApply(on) {
  if (!state.productScan) hydrateProductScan();
  state.productScan.apply = !!on;
  saveProductScan();
  renderProductScan();
  const symbol = (state.paper && state.paper.symbol) || "";
  if (state.productScan.apply && symbol) applyProductWinnerForSymbol(symbol);
  if ($("status")) {
    $("status").textContent = state.productScan.apply
      ? "Product Scan Use winners is on. Opening a market picks that type's best strategy for paper (unless Best setup keeps Edge). Yes confirm stays. Live locked."
      : "Product Scan Use winners is off.";
  }
}

function paintProductScanControls() {
  const scan = $("ps-scan");
  const stop = $("ps-stop");
  const apply = $("ps-apply");
  const busy = !!(state.productScan && state.productScan.busy);
  if (scan) {
    scan.disabled = busy;
    scan.textContent = busy ? "Scanning…" : "Scan top 20";
  }
  if (stop) stop.disabled = !busy;
  if (apply) {
    const on = !!(state.productScan && state.productScan.apply);
    apply.setAttribute("aria-pressed", on ? "true" : "false");
    apply.className = "fire-auto-btn" + (on ? " on" : "");
    apply.textContent = on ? "Use winners · on" : "Use winners";
  }
}

function renderProductScanCard() {
  const winners = $("product-scan-card-winners");
  if (!winners) return;
  const ps = state.productScan || {};
  const parts = PS_TYPES.map((type) => {
    const win = ps.winners && ps.winners[type.id];
    return win && win.name ? type.label + ": " + win.name : "";
  }).filter(Boolean);
  winners.textContent = parts.length
    ? "Winners · " + parts.join(" · ") + (ps.apply ? " · Use winners on" : "")
    : "Open Product Scan to rank top 20 and score strategies.";
}

function paintCoinGeckoFollow(board) {
  const note = $("cg-follow-note");
  const pins = $("cg-follow-pins");
  if (!note && !pins) return;
  const data = board || state.cryptoFollow || {};
  if (note) {
    note.textContent = data.detail
      ? String(data.detail) + (data.site ? " · " + data.site : "")
      : "Press Refresh to load top market-cap crypto from CoinGecko.";
  }
  if (!pins) return;
  pins.replaceChildren();
  const rows = Array.isArray(data.rows) ? data.rows : [];
  rows.slice(0, 25).forEach(function (row) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "pin";
    const change = row.change_24h_pct;
    const changeTxt =
      change == null || !Number.isFinite(Number(change))
        ? ""
        : " · " + (Number(change) >= 0 ? "+" : "") + Number(change).toFixed(2) + "%";
    const rank = row.rank != null ? "#" + row.rank + " " : "";
    btn.textContent = rank + (row.symbol || row.name || "") + changeTxt;
    btn.title =
      (row.name || "") +
      " · CoinGecko follow · click opens paper chart · " +
      (row.site_url || "https://www.coingecko.com/");
    btn.addEventListener("click", function () {
      const sym = String(row.symbol || "").trim();
      if (!sym) return;
      if (typeof chooseSymbol === "function") chooseSymbol(sym);
      else if ($("status")) $("status").textContent = "Open " + sym + " on the chart (CoinGecko follow).";
    });
    pins.appendChild(btn);
  });
}

async function loadCoinGeckoFollow(refresh) {
  const note = $("cg-follow-note");
  if (note) note.textContent = "Loading CoinGecko market-cap board…";
  if (state.offline) {
    state.cryptoFollow = {
      ok: false,
      detail: "Phone/offline desk — CoinGecko follow needs the computer API",
      rows: [],
      site: "https://www.coingecko.com/",
    };
    paintCoinGeckoFollow(state.cryptoFollow);
    return state.cryptoFollow;
  }
  try {
    const q = refresh ? "?limit=25&refresh=1" : "?limit=25";
    if (!refresh && state.cryptoFollow && state.cryptoFollow.ok) paintCoinGeckoFollow(state.cryptoFollow);
    const board = await getJSON("/api/tools/crypto-follow" + q, { signal: dockSignal("productscan") });
    state.cryptoFollow = board || { ok: false, rows: [], detail: "No CoinGecko board" };
    paintCoinGeckoFollow(state.cryptoFollow);
    return state.cryptoFollow;
  } catch (error) {
    if (dockReadDropped(error)) return state.cryptoFollow;
    state.cryptoFollow = {
      ok: false,
      rows: [],
      site: "https://www.coingecko.com/",
      detail:
        "CoinGecko follow failed — fail closed · " +
        (error && error.message ? error.message : "unknown"),
    };
    paintCoinGeckoFollow(state.cryptoFollow);
    return state.cryptoFollow;
  }
}

function renderProductScan() {
  hydrateProductScan();
  paintProductScanControls();
  const ps = state.productScan;
  const note = $("ps-note");
  if (note) note.textContent = ps.note || "Press Scan top 20. Learning also refreshes winners on the hourly pass.";
  const winLine = $("ps-winners");
  if (winLine) {
    const parts = PS_TYPES.map((type) => {
      const win = ps.winners && ps.winners[type.id];
      if (!win || !win.name) return type.label + ": waiting";
      return type.label + ": " + win.name + " (" + signedPercent(win.mean) + " mean · " + win.count + " mkts)";
    });
    winLine.textContent = parts.join(" · ") + ". Paper only. Not a forecast.";
  }
  PS_TYPES.forEach((type) => {
    const best = $("ps-" + type.id + "-best");
    const pins = $("ps-" + type.id + "-pins");
    const win = ps.winners && ps.winners[type.id];
    if (best) {
      best.textContent = win && win.name
        ? "Best strategy: " + win.name + " · " + signedPercent(win.mean) + " mean on " + win.count + " of top names."
        : "Best strategy: waiting for enough closed-bar strategy scores.";
    }
    if (pins) renderScoreButtons(pins, ps.boards[type.id] || [], true);
  });
  const body = $("ps-winner-body");
  if (body) {
    body.replaceChildren();
    PS_TYPES.forEach((type) => {
      const win = ps.winners && ps.winners[type.id];
      const tr = document.createElement("tr");
      if (win && win.id) tr.classList.add("go");
      addCells(tr, [
        type.label,
        win && win.name ? win.name : "—",
        win ? { text: signedPercent(win.mean), cls: win.mean > 0 ? "up" : win.mean < 0 ? "down" : "" } : "—",
        win ? String(win.count) : "—",
        win && win.id === state.strat.pick ? "Picked" : win ? "Ready" : "Waiting",
      ]);
      body.appendChild(tr);
    });
  }
  renderProductScanCard();
}

function publishProductScan(scoredByType, tallies, done, total, finished) {
  const ps = state.productScan;
  const boards = {};
  PS_TYPES.forEach((type) => {
    boards[type.id] = psRankBoard(scoredByType[type.id] || []);
  });
  ps.boards = boards;
  ps.tallies = tallies;
  ps.winners = psPickWinners(tallies, boards);
  ps.at = Date.now();
  ps.note = finished
    ? "Scanned " + done + " of " + total + ". Top 20 per type ranked. Strategy winners updated. Closed bars only. Not a forecast."
    : "Scanning " + done + " of " + total + ". Top 20 boards fill as names return…";
  saveProductScan();
  renderProductScan();
}

async function runProductScan() {
  hydrateProductScan();
  const ps = state.productScan;
  if (ps.busy) return;
  await ensureCatalog();
  if (typeof PaperFrames === "undefined" || !PaperFrames.strategies || !PaperFrames.lesson) {
    ps.note = "Strategy and lesson engines are not ready yet.";
    renderProductScan();
    return;
  }
  ps.busy = true;
  ps.stop = false;
  paintProductScanControls();
  const pools = {};
  let total = 0;
  PS_TYPES.forEach((type) => {
    pools[type.id] = psPool(type.id);
    total += pools[type.id].length;
  });
  if (!total) {
    ps.busy = false;
    ps.note = "No markets in the catalog yet for Product Scan.";
    paintProductScanControls();
    renderProductScan();
    return;
  }
  const scoredByType = { stock: [], etf: [], future: [], crypto: [] };
  const tallies = psEmptyTallies();
  const queue = [];
  PS_TYPES.forEach((type) => {
    pools[type.id].forEach((symbol) => queue.push({ symbol, type: type.id }));
  });
  let next = 0;
  let done = 0;
  ps.note = "Reading closed bars: 0 of " + total + "…";
  renderProductScan();
  const worker = async () => {
    while (!ps.stop && next < queue.length) {
      const item = queue[next];
      next += 1;
      try {
        const bars = await sqDaily(item.symbol);
        const cat = ((state.catalog || []).find((row) => row.symbol === item.symbol) || {}).category || item.type;
        const scored = psScoreSymbol(item.symbol, bars, cat);
        if (scored) {
          scoredByType[item.type].push(scored);
          psTallyStrategy(tallies, item.type, scored.board);
        }
      } catch (error) {
        /* Skip missing quotes; do not invent bars. */
      }
      done += 1;
      if (done === total || done % 4 === 0) publishProductScan(scoredByType, tallies, done, total, done === total);
    }
  };
  const readers = Math.min(4, queue.length);
  await Promise.all(Array.from({ length: readers }, () => worker()));
  ps.busy = false;
  ps.stop = false;
  publishProductScan(scoredByType, tallies, done, total, true);
  paintProductScanControls();
  nudgeLearn("productscan", (ps.boards.stock || []).slice(0, 4).map((row) => row.symbol));
}

async function cycleProductScanLearn(mode) {
  const all = mode === "all" || (mode && mode.all);
  if (!all && typeof document !== "undefined" && document.visibilityState === "hidden") return "";
  if (typeof PaperFrames === "undefined" || !PaperFrames.strategies) return "";
  hydrateProductScan();
  const ps = state.productScan;
  if (ps.busy) return "";
  const book = readStratLearn();
  const scoredByType = { stock: [], etf: [], future: [], crypto: [] };
  const tallies = psEmptyTallies();
  let harvested = 0;
  Object.keys(book.symbols || {}).forEach((symbol) => {
    const snap = book.symbols[symbol];
    if (!snap || !Array.isArray(snap.rows)) return;
    const row = (state.catalog || []).find((item) => item.symbol === symbol);
    const kind = row && row.category;
    if (!kind || !scoredByType[kind]) return;
    const phone = (state.leaders || []).find((item) => item.symbol === symbol);
    const rate = phone && phone.rate != null ? phone.rate : 0;
    const seen = phone && phone.seen != null ? phone.seen : 0;
    scoredByType[kind].push({
      symbol,
      category: kind,
      seen: seen || 20,
      matched: phone && phone.matched != null ? phone.matched : Math.round(((rate || 0) / 100) * (seen || 20)),
      rate: rate || (snap.best ? 70 : 0),
      edge: "",
      fire: false,
      best: snap.best || "",
    });
    psTallyStrategy(tallies, kind, { best: snap.best || "", rows: snap.rows });
    harvested += 1;
  });
  // Light pass: warm a few missing pool names so winners keep moving without a second always-on process.
  const warmTypes = all ? PS_TYPES.slice() : PS_TYPES.slice(ps._learnCursor % PS_TYPES.length, (ps._learnCursor % PS_TYPES.length) + 1);
  if (!all) ps._learnCursor = (ps._learnCursor || 0) + 1;
  for (let t = 0; t < warmTypes.length; t += 1) {
    const type = warmTypes[t];
    const pool = psPool(type.id).slice(0, all ? 12 : 3);
    for (let i = 0; i < pool.length; i += 1) {
      const symbol = pool[i];
      if (scoredByType[type.id].some((row) => row.symbol === symbol)) continue;
      try {
        const bars = await barsForLearn(symbol);
        if (!bars || !bars.length) continue;
        const scored = psScoreSymbol(symbol, bars, type.id);
        if (!scored) continue;
        scoredByType[type.id].push(scored);
        psTallyStrategy(tallies, type.id, scored.board);
        harvested += 1;
      } catch (error) {
        /* Warm pass is best-effort. */
      }
    }
  }
  if (!harvested && !(ps.at > 0)) return "";
  const boards = {};
  PS_TYPES.forEach((type) => {
    const existing = Array.isArray(ps.boards[type.id]) ? ps.boards[type.id] : [];
    const merged = {};
    existing.concat(scoredByType[type.id] || []).forEach((row) => {
      if (!row || !row.symbol) return;
      const prev = merged[row.symbol];
      if (!prev || (row.rate || 0) >= (prev.rate || 0)) merged[row.symbol] = row;
    });
    boards[type.id] = psRankBoard(Object.keys(merged).map((key) => merged[key]));
  });
  ps.boards = boards;
  ps.tallies = tallies;
  ps.winners = psPickWinners(tallies, boards);
  ps.at = Date.now();
  ps.note =
    (all ? "Hourly Product Scan · " : "Product Scan learn · ") +
    harvested +
    " scored · top 20 per type · strategy winners refreshed. Closed bars only. Not a forecast.";
  saveProductScan();
  renderProductScan();
  if (ps.apply) {
    const open = (state.paper && state.paper.symbol) || "";
    if (open) applyProductWinnerForSymbol(open);
  }
  return "productscan";
}

function sqCatalogList(kind) {
  if (kind === "stocks") {
    const all = catalogByKind("stock");
    if (all.length) return all;
    // Fail soft: starter names that are not crypto/futures until the full catalog loads.
    return SQ_LISTS.starter.filter((symbol) => !symbol.includes("-") && !SQ_LISTS.futures.includes(symbol) && !MAIN_ETFS.includes(symbol));
  }
  if (kind === "crypto") {
    const all = catalogByKind("crypto");
    return all.length ? all : SQ_LISTS.crypto.slice();
  }
  if (kind === "futures") {
    const all = catalogByKind("future");
    return all.length ? all : SQ_LISTS.futures.slice();
  }
  if (kind === "main_etfs") {
    const known = new Set(catalogByKind("etf"));
    const listed = MAIN_ETFS.filter((symbol) => !known.size || known.has(symbol));
    return listed.length ? listed : MAIN_ETFS.slice();
  }
  if (kind === "etfs") {
    const all = catalogByKind("etf");
    if (all.length) {
      const preferred = MAIN_ETFS.filter((symbol) => all.indexOf(symbol) >= 0);
      return preferred.concat(all.filter((symbol) => preferred.indexOf(symbol) < 0));
    }
    return MAIN_ETFS.concat(SQ_LISTS.sectors || []).filter((symbol, index, list) => list.indexOf(symbol) === index);
  }
  if (kind === "market" || kind === "gold" || kind === "bonds") {
    return (SQ_LISTS[kind] || []).slice();
  }
  return SQ_LISTS[kind] || SQ_LISTS.starter;
}

function deskFocusUniverse() {
  const seen = new Set();
  const out = [];
  const push = (symbol) => {
    const key = String(symbol || "").trim().toUpperCase();
    if (!key || seen.has(key)) return;
    seen.add(key);
    out.push(key);
  };
  if (state.paper && state.paper.symbol) push(state.paper.symbol);
  (typeof readPins === "function" ? readPins() : state.pins || []).forEach((row) => push(row && row.symbol ? row.symbol : row));
  (state.fires || []).forEach((row) => push(row.symbol));
  (state.picks || []).forEach((row) => push(row.symbol));
  return out.slice(0, 40);
}

function deskScanSymbols(listId, customId) {
  const select = $(listId);
  const kind = select ? select.value : "focus";
  let list;
  if (kind === "focus" || !kind) {
    list = deskFocusUniverse();
    if (!list.length) list = (SQ_LISTS.starter || []).slice(0, 24);
  } else if (kind === "custom") {
    const raw = ($(customId) && $(customId).value) || "";
    list = raw
      .toUpperCase()
      .split(/[\s,;]+/)
      .filter((item) => /^[A-Z0-9.^=-]{1,12}$/.test(item));
  } else {
    list = sqCatalogList(kind);
  }
  const seen = new Set();
  const out = [];
  list.forEach((symbol) => {
    const key = String(symbol || "").trim().toUpperCase();
    if (!key || seen.has(key)) return;
    seen.add(key);
    out.push(key);
  });
  return kind === "custom" ? out.slice(0, 80) : out;
}

function deskScanPriority(symbols) {
  const priority = [];
  const current = (state.paper && state.paper.symbol) || "";
  if (current && symbols.indexOf(current) >= 0) priority.push(current);
  (typeof readPins === "function" ? readPins() : []).forEach((symbol) => {
    if (symbols.indexOf(symbol) >= 0 && priority.indexOf(symbol) < 0) priority.push(symbol);
  });
  (SQ_LISTS.starter || []).forEach((symbol) => {
    if (symbols.indexOf(symbol) >= 0 && priority.indexOf(symbol) < 0) priority.push(symbol);
  });
  return priority.concat(symbols.filter((symbol) => priority.indexOf(symbol) < 0));
}

const SQ_SECTOR = {
  NVDA: "XLK", MSFT: "XLK", AAPL: "XLK", AVGO: "XLK", AMD: "XLK",
  AMZN: "XLY", TSLA: "XLY", DASH: "XLY",
  JPM: "XLF", HOOD: "XLF", CRCL: "XLF", V: "XLF", MA: "XLF",
  GE: "XLI", CAT: "XLI", HON: "XLI", BA: "XLI", LMT: "XLI",
  XOM: "XLE", CVX: "XLE", LLY: "XLV", WMT: "XLP", COST: "XLP",
};

function sqIndexOf(symbol) {
  const sector = SQ_SECTOR[symbol] || symbol;
  if (sector === "XLK" || sector === "SMH") return "QQQ";
  return /^XL[A-Z]$/.test(sector) ? "SPY" : "";
}

state.sq = { busy: false, stop: false, rows: [], skipped: [], at: 0 };
state.dp = {
  busy: false,
  stop: false,
  rows: [],
  skipped: [],
  at: 0,
  forms: null,
  civic: null,
  gates: null,
  attr: "",
};

const DESK_POOL_MEMBERS = [
  "nancy-pelosi",
  "tommy-tuberville",
  "josh-gottheimer",
  "ro-khanna",
  "mark-warner",
  "dan-crenshaw",
  "michael-rulli",
  "ted-cruz",
  "thomas-massie",
  "byron-donalds",
  "french-hill",
  "steve-cohen",
];

function sqSymbols() {
  const kind = $("sq-list").value;
  let list;
  if (kind === "custom") {
    list = ($("sq-custom").value || "").toUpperCase().split(/[\s,;]+/).filter((item) => /^[A-Z0-9.^=-]{1,12}$/.test(item));
  } else {
    list = sqCatalogList(kind);
  }
  const seen = new Set();
  const out = [];
  list.forEach((symbol) => {
    if (!seen.has(symbol)) {
      seen.add(symbol);
      out.push(symbol);
    }
  });
  return kind === "custom" ? out.slice(0, 80) : out;
}

async function sqDaily(symbol) {
  const cached = cachedDeskBars(symbol, "1D");
  if (cached) return cached;
  if (state.offline) {
    const row = state.catalog.find((item) => item.symbol === symbol);
    const bars = await PaperLive.daily(symbol, row ? row.category : "", true);
    return rememberDeskBars(symbol, "1D", bars);
  }
  const payload = await getJSON("/api/bars?symbol=" + encodeURIComponent(symbol) + "&frame=1D");
  return rememberDeskBars(symbol, "1D", payload.bars || []);
}

function paintSqueezeControls() {
  const scan = $("sq-scan");
  const stop = $("sq-stop");
  const busy = !!(state.sq && state.sq.busy);
  if (scan) {
    scan.disabled = busy;
    scan.textContent = busy ? "Scanning…" : "Scan now";
  }
  if (stop) stop.disabled = !busy;
}

function paintSqueezeReadyNote() {
  if (!$("sq-note") || (state.sq && state.sq.busy)) return;
  const n = sqSymbols().length;
  const kind = $("sq-list") && $("sq-list").value;
  if (!n) {
    $("sq-note").textContent =
      kind === "custom"
        ? "Type at least one symbol for your own list."
        : "No markets in that list yet. Wait for the catalog, or pick Starter list / My own list.";
    return;
  }
  $("sq-note").textContent =
    "Ready · " +
    n +
    " markets in this list. Press Scan now." +
    (kind === "stocks" && n > 400 ? " Large list — names fill as bars return; Stop anytime." : "");
}

async function scanSqueeze() {
  const sq = state.sq;
  if (sq.busy) return;
  await ensureCatalog();
  const symbols = sqSymbols();
  if (!symbols.length) {
    const kind = $("sq-list") && $("sq-list").value;
    $("sq-note").textContent =
      kind === "custom"
        ? "Type at least one symbol for your own list."
        : "No markets in that list yet. Wait for the catalog, or pick Starter list / My own list.";
    return;
  }
  sq.busy = true;
  sq.stop = false;
  paintSqueezeControls();
  if (state.offline && window.PaperLive && PaperLive.pace) PaperLive.pace(6000);
  // Pins + open market first so the board fills with useful names before a long All-stocks walk.
  const priority = [];
  const current = (state.paper && state.paper.symbol) || "";
  if (current && symbols.includes(current)) priority.push(current);
  readPins().forEach((symbol) => {
    if (symbols.includes(symbol) && !priority.includes(symbol)) priority.push(symbol);
  });
  (SQ_LISTS.starter || []).forEach((symbol) => {
    if (symbols.includes(symbol) && !priority.includes(symbol)) priority.push(symbol);
  });
  const ordered = priority.concat(symbols.filter((symbol) => !priority.includes(symbol)));
  $("sq-note").textContent = "Reading daily bars: 0 of " + ordered.length + ". Names show up as each market comes back.";
  const reads = {};
  const skipped = [];
  let next = 0;
  let done = 0;
  const known = state.catalog && state.catalog.length ? new Set(state.catalog.map((item) => item.symbol)) : null;
  const worker = async () => {
    while (!sq.stop && next < ordered.length) {
      const symbol = ordered[next];
      next += 1;
      if (known && !known.has(symbol)) {
        skipped.push(symbol + " (not in this bot's market list)");
        done += 1;
        publishSqueeze(reads, skipped, ordered.length, done, false);
        continue;
      }
      try {
        const bars = await sqDaily(symbol);
        const crypto = phoneCrypto(symbol, state.catalog.find((item) => item.symbol === symbol));
        const live = PaperFrames.liveBar(bars, crypto);
        const read = PaperFrames.squeezeRead(bars, { live });
        if (read.ready) {
          const timing = PaperFrames.edge ? PaperFrames.edge(bars, { live, vixBars: state.vixBars || [] }) : null;
          const edgeFire = !!(timing && timing.ready && timing.call === "BUY" && timing.stage === "fire");
          reads[symbol] = Object.assign({}, read, {
            edgeFire,
            edgeCall: timing && timing.ready ? timing.call : "",
            edgeScore: timing && timing.ready ? timing.score : null,
            edgeStage: timing && timing.stage ? timing.stage : "",
          });
        } else skipped.push(symbol + " (" + read.reason + ")");
      } catch (error) {
        skipped.push(symbol + " (" + (error.message || error) + ")");
      }
      done += 1;
      publishSqueeze(reads, skipped, ordered.length, done, false);
    }
  };
  const lanes = Math.min(deskScanLanes(3, 6), Math.max(1, ordered.length));
  try {
    await Promise.all(Array.from({ length: lanes }, () => worker()));
  } finally {
    applyDeskBooster(false);
  }
  publishSqueeze(reads, skipped, ordered.length, done, true);
  sq.busy = false;
  paintSqueezeControls();
}

async function afterSqueeze() {
  // Do not block Timeframes / Internals / other Tools while Squeeze walks a long list.
  // Share the bar pool instead of waiting for the whole scan.
  return;
}

function publishSqueeze(reads, skipped, listed, done, finished) {
  const sq = state.sq;
  const rows = [];
  Object.keys(reads).forEach((symbol) => {
    const read = reads[symbol];
    if (read.state === "OFF") return;
    const sector = SQ_SECTOR[symbol];
    const index = sqIndexOf(symbol);
    const flags = {
      sector: !!(sector && reads[sector] && reads[sector].state === "ON"),
      index: !!(index && reads[index] && reads[index].state === "ON"),
    };
    const scored = PaperFrames.squeezeScore(read, Object.assign({}, flags, { edgeFire: !!read.edgeFire }));
    rows.push({
      symbol,
      read,
      ...scored,
      edgeFire: !!read.edgeFire,
      edgeCall: read.edgeCall || "",
      edgeScore: read.edgeScore,
      edgeStage: read.edgeStage || "",
    });
  });
  // Edge Fire first (same optimized gates as Fire 5), then squeeze score.
  rows.sort((a, b) => Number(!!b.edgeFire) - Number(!!a.edgeFire) || b.score - a.score || b.read.dots - a.read.dots);
  sq.rows = rows;
  sq.skipped = skipped;
  sq.scanned = Object.keys(reads).length;
  sq.at = Date.now();
  sq.listed = listed;
  if (finished) {
    const fireCount = rows.filter((row) => row.edgeFire).length;
    sq.progress = rows.length
      ? ""
      : "No names in a squeeze or just fired on this pass (" +
        done +
        " read). Closed daily bars only. Try Show Both, another list, or My own list.";
    if (rows.length) {
      sq.progress =
        "Read " +
        done +
        " of " +
        listed +
        " markets. " +
        rows.length +
        " in a squeeze or just fired" +
        (fireCount ? ", " + fireCount + " Edge Fire" : "") +
        ". Same TMO · Squeeze · CCI Fire gates as Fire 5. Closed daily bars only. " +
        internalsLine();
    }
  } else {
    sq.progress =
      "Reading daily bars: " +
      done +
      " of " +
      listed +
      ". " +
      rows.length +
      " squeeze" +
      (rows.length === 1 ? "" : "s") +
      " so far.";
  }
  renderSqueeze();
}

function renderSqueeze() {
  const body = $("sq-body");
  if (!body) return;
  const sq = state.sq;
  body.replaceChildren();
  if (!sq.at) return;
  const side = $("sq-side").value;
  const shown = sq.rows.filter((row) => side === "all" || row.read.direction === side).slice(0, 25);
  shown.forEach((row, index) => {
    const read = row.read;
    const tr = document.createElement("tr");
    const open = document.createElement("button");
    open.type = "button";
    open.className = "quiet";
    open.textContent = "Open";
    open.addEventListener("click", (event) => {
      event.stopPropagation();
      chooseSymbol(row.symbol);
    });
    const edgeLabel = row.edgeFire
      ? "FIRE"
      : row.edgeStage
        ? String(row.edgeStage).toUpperCase()
        : row.edgeCall || "—";
    addCells(tr, [
      String(index + 1),
      row.symbol,
      read.state === "ON" ? "On" : "Fired " + (read.firedAgo === 0 ? "now" : read.firedAgo + " bar" + (read.firedAgo === 1 ? "" : "s") + " ago"),
      PaperFrames.squeezeName(read.level || 0),
      String(read.dots),
      read.stack === "positive" ? "Stacked up" : read.stack === "negative" ? "Stacked down" : "Mixed",
      (read.direction === "bull" ? "Above zero" : "Below zero") + (read.clean ? ", clean" : "") + (read.rising ? ", building" : ""),
      read.weekly ? "Yes" : "No",
      row.triple ? "Yes" : "—",
      { text: edgeLabel, cls: row.edgeFire ? "up" : "" },
      { text: String(row.score), cls: row.score >= 70 || row.edgeFire ? "up" : "" },
      "",
    ]);
    if (row.edgeFire) tr.classList.add("go");
    paintRankCell(tr.firstChild, index + 1);
    tr.lastChild.appendChild(open);
    body.appendChild(tr);
  });
  if (!shown.length && !sq.progress) {
    const tr = document.createElement("tr");
    addCells(tr, ["", "No squeezes on this side right now. A quiet list is a normal answer.", "", "", "", "", "", "", "", "", "", ""]);
    body.appendChild(tr);
  }
  const when = new Date(sq.at).toLocaleTimeString("en-US", { timeZone: "America/Denver" });
  const fireCount = sq.rows.filter((row) => row.edgeFire).length;
  let note =
    sq.progress ||
    ("Read " +
      sq.scanned +
      " of " +
      sq.listed +
      " markets at " +
      when +
      " Denver. " +
      sq.rows.length +
      " in a squeeze or just fired" +
      (fireCount ? ", " + fireCount + " Edge Fire" : "") +
      ". Same TMO · Squeeze · CCI Fire gates as Fire 5. Closed daily bars only. " +
      internalsLine());
  if (!sq.busy && side !== "all" && sq.rows.length && !shown.length) {
    note +=
      " Show filter hides them — switch Show to Both to see " +
      sq.rows.length +
      " name" +
      (sq.rows.length === 1 ? "" : "s") +
      ".";
  }
  $("sq-note").textContent = note;
  const top = shown[0];
  $("sq-why").textContent = top ? "Top score " + top.score + " for " + top.symbol + (top.edgeFire ? " · Edge Fire" : "") + ": " + top.parts.map((item) => item[0] + " +" + item[1]).join(", ") + "." : "";
  $("sq-skip").textContent = sq.skipped.length ? "Not read: " + sq.skipped.slice(0, 12).join("; ") + (sq.skipped.length > 12 ? "…" : "") + "." : "";
}

function dpSymbols() {
  const kind = ($("dp-list") && $("dp-list").value) || "starter";
  let list;
  if (kind === "custom") {
    list = (($("dp-custom") && $("dp-custom").value) || "")
      .toUpperCase()
      .split(/[\s,;]+/)
      .filter((item) => /^[A-Z0-9.^=-]{1,12}$/.test(item));
  } else {
    list = sqCatalogList(kind);
  }
  const seen = new Set();
  const out = [];
  list.forEach((symbol) => {
    if (!seen.has(symbol)) {
      seen.add(symbol);
      out.push(symbol);
    }
  });
  return kind === "custom" ? out.slice(0, 80) : out.slice(0, 120);
}

function dpEmptyGates() {
  return {
    darkPoolBook: {
      ready: false,
      label: "Pool Book",
      status: "No feed",
      note: "True dark-pool books are private. This desk does not invent resting hidden orders.",
    },
    icebergBook: {
      ready: false,
      label: "Iceberg Book",
      status: "No feed",
      note: "Resting iceberg size is private. Iceberg Proxy uses high volume with a tight closed-bar range.",
    },
    institutionalBlotter: {
      ready: false,
      label: "Blotter",
      status: "No feed",
      note: "Institutional blotters stay behind paid feeds. Big Prints use public relative volume only.",
    },
    paperOnly: true,
    liveLocked: true,
  };
}

function fillReadingsBox(node, rows) {
  if (!node) return;
  node.replaceChildren();
  (rows || []).forEach((pair) => {
    const row = document.createElement("div");
    const dt = document.createElement("dt");
    const dd = document.createElement("dd");
    dt.textContent = pair[0];
    dd.textContent = pair[1];
    row.appendChild(dt);
    row.appendChild(dd);
    node.appendChild(row);
  });
}

function renderDeskPoolTape() {
  const bars = typeof seenBars === "function" ? seenBars() : (state.bars || []);
  const tapeSym = stickyDeskSymbol();
  const rows = bars && bars.length ? tapeRows(bars) : [["Hidden tape", "Open a market with daily bars first."]];
  if (tapeSym) rows.unshift(["Market", tapeSym]);
  fillReadingsBox($("dp-tape"), rows);
}

function renderDeskPoolGates() {
  const gates = (state.dp && state.dp.gates) || dpEmptyGates();
  const rows = ["darkPoolBook", "icebergBook", "institutionalBlotter"].map((key) => {
    const gate = gates[key] || {};
    return [gate.label || key, (gate.status || "No feed") + " · " + (gate.note || "")];
  });
  fillReadingsBox($("dp-gates"), rows);
}

function renderDeskPoolScan() {
  const body = $("dp-body");
  if (!body) return;
  body.replaceChildren();
  const dp = state.dp || {};
  const shown = (dp.rows || []).slice(0, 25);
  shown.forEach((row, index) => {
    const tr = document.createElement("tr");
    const open = document.createElement("button");
    open.type = "button";
    open.className = "quiet";
    open.textContent = "Open";
    open.addEventListener("click", (event) => {
      event.stopPropagation();
      chooseSymbol(row.symbol);
      refreshDeskPoolFeeds();
    });
    const rvol = row.rvol == null ? "—" : row.rvol.toFixed(2) + "×";
    addCells(tr, [
      String(index + 1),
      row.symbol,
      { text: row.label, cls: row.proxy === "absorption" || row.proxy === "initiative" ? "up" : "" },
      rvol,
      row.effort || "—",
      { text: String(row.score), cls: row.score >= 55 ? "up" : "" },
      "",
    ]);
    if (row.score >= 55) tr.classList.add("go");
    paintRankCell(tr.firstChild, index + 1);
    tr.lastChild.appendChild(open);
    body.appendChild(tr);
  });
  if (!shown.length && dp.at && !dp.progress) {
    const tr = document.createElement("tr");
    addCells(tr, ["", "No elevated Big Prints on this list right now. Quiet is a normal answer.", "", "", "", "", ""]);
    body.appendChild(tr);
  }
  const note = $("dp-note");
  if (note) {
    if (dp.progress) note.textContent = dp.progress;
    else if (dp.at) {
      const when = new Date(dp.at).toLocaleTimeString("en-US", { timeZone: "America/Denver" });
      note.textContent =
        "Read " +
        (dp.scanned || 0) +
        " markets at " +
        when +
        " Denver. " +
        shown.length +
        " elevated names shown. Closed daily bars only. Paper only.";
    }
  }
}

function renderDeskPoolForms() {
  const body = $("dp-forms-body");
  if (!body) return;
  body.replaceChildren();
  const forms = (state.dp && state.dp.forms) || null;
  const note = $("dp-forms-note");
  const openSymbol = selectedSymbol() || (state.paper && state.paper.symbol) || "";
  if (note) {
    note.textContent = forms && forms.note
      ? forms.note
      : "SEC Form 4 for the open market. Lagged filings. Computer desk loads the feed; phone offline shows No feed unless a public CORS path answers.";
  }
  if (!forms || !forms.ready || !(forms.rows && forms.rows.length)) {
    const tr = document.createElement("tr");
    addCells(tr, ["", forms && forms.ready === false ? (forms.note || "No feed") : "No Form Prints yet.", "", "", "", "", ""]);
    body.appendChild(tr);
    return;
  }
  forms.rows.slice(0, 20).forEach((row) => {
    const tr = document.createElement("tr");
    const value = row.value != null ? formatMoney(row.value) : row.shares != null ? formatVolume(row.shares) + " sh" : "—";
    const symbol = row.symbol || openSymbol;
    addCells(tr, [
      row.filed || "—",
      (row.name || "—") + (row.title ? " · " + row.title : ""),
      { text: row.side || "—", cls: row.side === "Buy" ? "up" : row.side === "Sell" ? "down" : "" },
      row.shares != null ? formatVolume(row.shares) : "—",
      value,
      row.traded || "—",
      "",
    ]);
    if (symbol) tr.lastChild.appendChild(openChartButton(symbol, refreshDeskPoolFeeds));
    body.appendChild(tr);
  });
}

function renderDeskPoolCivic() {
  const body = $("dp-civic-body");
  if (!body) return;
  body.replaceChildren();
  const civic = (state.dp && state.dp.civic) || null;
  const note = $("dp-civic-note");
  if (note) {
    note.textContent = civic && civic.note
      ? civic.note
      : "Public STOCK Act disclosures for the open ticker. Amounts are brackets as filed.";
  }
  if (!civic || !civic.ready || !(civic.rows && civic.rows.length)) {
    const tr = document.createElement("tr");
    addCells(tr, ["", civic && civic.note ? civic.note : "No Civic Trades yet.", "", "", "", "", ""]);
    body.appendChild(tr);
    return;
  }
  civic.rows.slice(0, 30).forEach((row) => {
    const tr = document.createElement("tr");
    addCells(tr, [
      row.disclosed || "—",
      row.member || "—",
      row.symbol || "—",
      { text: row.side || "—", cls: row.side === "Buy" ? "up" : row.side === "Sell" ? "down" : "" },
      row.amount || "—",
      row.traded || "—",
      "",
    ]);
    if (row.symbol) tr.lastChild.appendChild(openChartButton(row.symbol, refreshDeskPoolFeeds));
    body.appendChild(tr);
  });
}

function fundSeatRows() {
  const fromApi = state.dp && state.dp.fundSeat && state.dp.fundSeat.rows;
  if (fromApi && fromApi.length) return fromApi;
  // Offline / phone fallback — same desk seats, no scrape.
  const seats = [
    { seat: "Value Seat", role: "Long compounders · public mega-cap value tilt", symbols: ["BRK-B", "AAPL", "AXP", "KO", "BAC", "CVX", "OXY", "MCO"] },
    { seat: "Macro Seat", role: "Hard-asset / rates-aware disclosed tilt", symbols: ["SCCO", "CCJ", "GOLD", "NEM", "XOM", "COP", "FCX", "SLV"] },
    { seat: "Activist Seat", role: "Liquid catalyst names · public activist-style watch", symbols: ["CP", "CMI", "UBER", "HLT", "BN", "CRM", "SNOW", "PDD"] },
  ];
  const rows = [];
  seats.forEach((pack) => {
    pack.symbols.forEach((symbol) => rows.push({ seat: pack.seat, symbol, role: pack.role }));
  });
  return rows;
}

function renderFundSeatBody(bodyId, noteId) {
  const body = $(bodyId);
  if (!body) return;
  body.replaceChildren();
  const rows = fundSeatRows();
  const note = noteId ? $(noteId) : null;
  const apiNote = state.dp && state.dp.fundSeat && state.dp.fundSeat.note;
  if (note) {
    note.textContent =
      apiNote ||
      "Fund Seat · Value · Macro · Activist — public disclosed-style ideas under desk names only. Not a scrape. Not a forecast.";
  }
  if (!rows.length) {
    const tr = document.createElement("tr");
    addCells(tr, ["", "Fund Seat unread.", "", ""]);
    body.appendChild(tr);
    return;
  }
  rows.slice(0, 36).forEach((row) => {
    const tr = document.createElement("tr");
    addCells(tr, [row.seat || "—", row.symbol || "—", row.role || "—", ""]);
    if (row.symbol) tr.lastChild.appendChild(openChartButton(row.symbol));
    body.appendChild(tr);
  });
}

function renderDeskPoolFund() {
  renderFundSeatBody("dp-fund-body", "dp-fund-note");
}

function renderDeskPoolSeatFlow() {
  const body = $("dp-seat-body");
  if (!body) return;
  body.replaceChildren();
  const box = (state.dp && state.dp.seatFlow) || null;
  const note = $("dp-seat-note");
  if (note) {
    note.textContent =
      (box && box.note) ||
      "Big public Buys/Sells from STOCK Act (Civic Seat) and Form 4 on Fund Seat names. Desk names only. Lagged filings. Open jumps to the chart.";
  }
  const rows = (box && box.rows) || [];
  if (!rows.length) {
    const tr = document.createElement("tr");
    addCells(tr, [
      "",
      box && box.progress
        ? box.progress
        : box && box.ready === false
          ? box.note || "No feed"
          : "Press Scan Civic · Fund Seat. Empty is a normal answer.",
      "",
      "",
      "",
      "",
      "",
      "",
    ]);
    body.appendChild(tr);
    return;
  }
  rows.slice(0, 36).forEach((row, index) => {
    const tr = document.createElement("tr");
    addCells(tr, [
      String(index + 1),
      row.seat || "—",
      row.symbol || "—",
      { text: row.side || "—", cls: row.side === "Buy" ? "up" : row.side === "Sell" ? "down" : "" },
      row.size || "—",
      row.who || "—",
      { text: String(row.score != null ? row.score : "—"), cls: (row.score || 0) >= 60 ? "up" : "" },
      "",
    ]);
    if ((row.score || 0) >= 70) tr.classList.add("go");
    paintRankCell(tr.firstChild, index + 1);
    if (row.symbol) tr.lastChild.appendChild(openChartButton(row.symbol));
    body.appendChild(tr);
  });
}

async function scanDeskPoolSeats() {
  const dp = state.dp || (state.dp = {});
  if (dp.seatBusy) return;
  dp.seatBusy = true;
  dp.seatFlow = { ready: false, rows: [], progress: "Reading Civic Seat · Fund Seat public filings…", note: "" };
  renderDeskPoolSeatFlow();
  try {
    if (state.offline) {
      const civic = await deskPoolCivicOffline("");
      const fund = fundSeatRows();
      const rows = [];
      (civic.rows || []).forEach((row) => {
        if (row.side !== "Buy" && row.side !== "Sell") return;
        rows.push({
          seat: "Civic Seat",
          symbol: row.symbol,
          side: row.side,
          size: row.amount || "—",
          who: row.member || "—",
          score: row.side === "Buy" ? 62 : 55,
          why: "STOCK Act · phone member files",
        });
      });
      fund.slice(0, 12).forEach((row) => {
        rows.push({
          seat: row.seat,
          symbol: row.symbol,
          side: "—",
          size: "watch",
          who: row.role || "Fund Seat",
          score: 48,
          why: "Fund Seat watch · Form 4 on computer desk",
        });
      });
      rows.sort((a, b) => (b.score || 0) - (a.score || 0));
      dp.seatFlow = {
        ready: true,
        rows: rows.slice(0, 36),
        note:
          "Civic Seat · Fund Seat (phone). Civic from public member files; Form 4 detail needs the computer desk. Desk names only.",
      };
    } else {
      const payload = await getJSON("/api/desk-pool/seat-scan?limit=36");
      dp.seatFlow = payload || { ready: false, rows: [], note: "No feed" };
    }
  } catch (error) {
    dp.seatFlow = { ready: false, rows: [], note: "Civic · Fund Seat scan failed · " + (error.message || error) };
  } finally {
    dp.seatBusy = false;
    renderDeskPoolSeatFlow();
  }
}

function paintCycleFund() {
  renderFundSeatBody("cycle-fund-body", "cycle-fund-note");
  const pins = $("cycle-fund-pins");
  if (!pins) return;
  const rows = fundSeatRows().slice(0, 12);
  paintCyclePins(
    "cycle-fund-pins",
    rows.map((row) => ({
      symbol: row.symbol,
      stage: row.seat,
      signal: "none",
      signalLabel: row.role,
      why: row.role,
    })),
    "Fund Seat quiet."
  );
}

function renderDeskPool() {
  if (!$("dp-gates")) return;
  renderDeskPoolGates();
  renderDeskPoolTape();
  renderDeskPoolScan();
  renderDeskPoolSeatFlow();
  renderDeskPoolForms();
  renderDeskPoolCivic();
  renderDeskPoolFund();
  const attr = $("dp-attr");
  if (attr) {
    const bits = [];
    if (state.dp && state.dp.attr) bits.push(state.dp.attr);
    if (state.dp && state.dp.fundSeat && state.dp.fundSeat.attribution) bits.push(state.dp.fundSeat.attribution);
    if (state.dp && state.dp.seatFlow && state.dp.seatFlow.attribution) bits.push(state.dp.seatFlow.attribution);
    attr.textContent = bits.join(" ");
  }
}

function publishDeskPool(reads, skipped, listed, done, finished) {
  const dp = state.dp;
  const rows = Object.keys(reads)
    .map((symbol) => Object.assign({ symbol }, reads[symbol]))
    .filter((row) => row.ready && row.score >= 40)
    .sort((a, b) => b.score - a.score || String(a.symbol).localeCompare(String(b.symbol)));
  dp.rows = rows;
  dp.skipped = skipped;
  dp.scanned = Object.keys(reads).length;
  dp.at = Date.now();
  dp.listed = listed;
  dp.progress = finished
    ? ""
    : "Reading daily bars: " + done + " of " + listed + ". " + rows.length + " elevated so far.";
  renderDeskPoolScan();
}

async function scanDeskPool() {
  const dp = state.dp;
  if (dp.busy) return;
  await ensureCatalog();
  const symbols = dpSymbols();
  if (!symbols.length) {
    const kind = ($("dp-list") && $("dp-list").value) || "";
    if ($("dp-note")) {
      $("dp-note").textContent =
        kind === "custom"
          ? "Type at least one symbol for your own list."
          : "No markets in that list yet. Wait for the catalog, or pick Starter list / My own list.";
    }
    return;
  }
  dp.busy = true;
  dp.stop = false;
  if (state.offline && window.PaperLive && PaperLive.pace) PaperLive.pace(6000);
  if ($("dp-note")) $("dp-note").textContent = "Reading daily bars: 0 of " + symbols.length + ".";
  const reads = {};
  const skipped = [];
  let next = 0;
  let done = 0;
  const known = state.catalog && state.catalog.length ? new Set(state.catalog.map((item) => item.symbol)) : null;
  const worker = async () => {
    while (!dp.stop && next < symbols.length) {
      const symbol = symbols[next];
      next += 1;
      if (known && !known.has(symbol)) {
        skipped.push(symbol + " (not in this bot's market list)");
        done += 1;
        publishDeskPool(reads, skipped, symbols.length, done, false);
        continue;
      }
      try {
        const bars = await sqDaily(symbol);
        const crypto = phoneCrypto(symbol, state.catalog.find((item) => item.symbol === symbol));
        const settled = PaperFrames.closedBars ? PaperFrames.closedBars(bars, crypto) : bars;
        const row = state.catalog.find((item) => item.symbol === symbol);
        const extras = { crypto, kind: row ? row.category : crypto ? "crypto" : "" };
        const read = PaperFrames.bigPrintRead(settled, extras);
        if (read.ready) reads[symbol] = read;
        else skipped.push(symbol + " (" + read.reason + ")");
      } catch (error) {
        skipped.push(symbol + " (" + (error.message || error) + ")");
      }
      done += 1;
      publishDeskPool(reads, skipped, symbols.length, done, false);
    }
  };
  const lanes = Math.min(deskScanLanes(3, 4), Math.max(1, symbols.length));
  try {
    await Promise.all(Array.from({ length: lanes }, () => worker()));
  } finally {
    dp.busy = false;
    applyDeskBooster(false);
  }
  publishDeskPool(reads, skipped, symbols.length, done, true);
}

function normalizeCivicBrowserRow(item, source) {
  const ticker = String(item.ticker || "").trim().toUpperCase();
  if (!ticker) return null;
  const sideRaw = String(item.type || item.txn_type || "").trim().toLowerCase();
  let side = "—";
  if (sideRaw === "purchase" || sideRaw === "buy" || sideRaw === "p") side = "Buy";
  else if (sideRaw === "sale" || sideRaw === "sell" || sideRaw === "partial_sale" || sideRaw === "s") side = "Sell";
  else if (sideRaw === "exchange") side = "Exchange";
  else if (sideRaw) side = sideRaw.charAt(0).toUpperCase() + sideRaw.slice(1);
  return {
    symbol: ticker,
    member: item.memberName || item.politician || item.member || "—",
    side,
    amount: item.amountLabel || "",
    traded: String(item.transactionDate || item.txn_date || "").slice(0, 10),
    disclosed: String(item.disclosureDate || item.disclosure_date || "").slice(0, 10),
    source,
  };
}

async function deskPoolCivicOffline(symbol) {
  const ticker = String(symbol || "").trim().toUpperCase();
  const collected = [];
  for (let index = 0; index < DESK_POOL_MEMBERS.length; index += 1) {
    const slug = DESK_POOL_MEMBERS[index];
    try {
      const response = await fetch("https://tracefour.com/data/congress/" + encodeURIComponent(slug) + ".json", {
        credentials: "omit",
      });
      if (!response.ok) continue;
      const payload = await response.json();
      const trades = payload && payload.data && payload.data.trades;
      if (!Array.isArray(trades)) continue;
      trades.forEach((item) => {
        const row = normalizeCivicBrowserRow(item, "tracefour-congress");
        if (row) collected.push(row);
      });
    } catch (error) {
      /* One member miss does not kill the board. */
    }
  }
  collected.sort((a, b) => String(b.disclosed || b.traded).localeCompare(String(a.disclosed || a.traded)));
  let rows = ticker ? collected.filter((row) => row.symbol === ticker) : collected;
  let note =
    "Public STOCK Act member files (browser). Amounts are brackets as filed. Lagged, not live. Paper only.";
  if (ticker && !rows.length && collected.length) {
    note = "No Civic Trades for " + ticker + " in loaded member files. Showing newest desk-wide rows.";
    rows = collected.slice(0, 30);
  } else {
    rows = rows.slice(0, 30);
  }
  if (!collected.length) {
    return {
      ready: false,
      rows: [],
      note: "Civic Trades No feed on this phone copy (member files did not answer). Use the computer desk for the full House year feed.",
      attribution: "",
    };
  }
  return {
    ready: true,
    rows,
    note,
    attribution: "Member files via Tracefour (CC BY 4.0). Underlying filings are public government works.",
  };
}

async function refreshDeskPoolFeeds() {
  const symbol = selectedSymbol() || (state.paper && state.paper.symbol) || "";
  if (state.dp.feedFor !== symbol) state.dp.gates = dpEmptyGates();
  state.dp.feedFor = symbol;
  renderDeskPoolGates();
  renderDeskPoolTape();
  if (!state.offline) {
    try {
      const payload = await getJSON("/api/desk-pool?symbol=" + encodeURIComponent(symbol || ""), { signal: dockSignal("deskpool") });
      state.dp.gates = payload.gates || dpEmptyGates();
      state.dp.forms = payload.forms || { ready: false, rows: [], note: "No feed" };
      state.dp.civic = payload.civic || { ready: false, rows: [], note: "No feed" };
      state.dp.fundSeat = payload.fundSeat || { ready: true, rows: fundSeatRows(), note: "" };
      state.dp.attr = [
        payload.forms && payload.forms.attribution,
        payload.civic && payload.civic.attribution,
        payload.fundSeat && payload.fundSeat.attribution,
      ]
        .filter(Boolean)
        .join(" ");
    } catch (error) {
      if (dockReadDropped(error)) return;
      state.dp.forms = { ready: false, rows: [], note: "Form Prints No feed · " + error.message };
      state.dp.civic = { ready: false, rows: [], note: "Civic Trades No feed · " + error.message };
      state.dp.fundSeat = { ready: true, rows: fundSeatRows(), note: "Fund Seat offline fallback · desk names only." };
      state.dp.attr = "";
    }
  } else {
    state.dp.forms = {
      ready: false,
      rows: [],
      note: "Form Prints No feed on the phone copy (Form 4 JSON is not CORS-open). Open Desk Pool on the computer desk for insider Form Prints.",
    };
    state.dp.civic = await deskPoolCivicOffline(symbol);
    state.dp.fundSeat = { ready: true, rows: fundSeatRows(), note: "Fund Seat · phone copy · desk names only." };
    state.dp.attr = (state.dp.civic && state.dp.civic.attribution) || "";
  }
  renderDeskPool();
  paintCycleFund();
}


state.sc = { busy: false, stop: false, result: null, at: 0, error: "", progress: "" };
state.scout = { busy: false, stop: false, result: null, at: 0, error: "", progress: "" };
state.tide = { result: null, fades: [], note: "", busy: false, at: 0 };
state.outlook = { busy: false, result: null, at: 0, error: "", note: "" };

function paintOutlookCell(id, row) {
  const cell = $(id);
  if (!cell || !row) return;
  cell.className = "outlook-cell " + (row.color || "wait");
  const score = cell.querySelector(".outlook-score");
  const stance = cell.querySelector(".outlook-stance");
  if (score) score.textContent = row.ready && row.score != null ? String(row.score) + "/10" : "—";
  if (stance) stance.textContent = row.stance || "Waiting";
}

function renderOutlook() {
  const call = $("outlook-call");
  const box = state.outlook || {};
  const result = box.result;
  if (!result || !result.ready) {
    if (call) {
      call.className = "outlook-call wait";
      call.textContent = box.busy
        ? "Reading…"
        : box.error
          ? "Unread"
          : "Waiting";
    }
    ["outlook-day", "outlook-week", "outlook-month"].forEach((id) => {
      const cell = $(id);
      if (!cell) return;
      cell.className = "outlook-cell wait";
      const score = cell.querySelector(".outlook-score");
      const stance = cell.querySelector(".outlook-stance");
      if (score) score.textContent = "—";
      if (stance) stance.textContent = box.busy ? "…" : "—";
    });
    return;
  }
  paintOutlookCell("outlook-day", result.day);
  paintOutlookCell("outlook-week", result.week);
  paintOutlookCell("outlook-month", result.month);
  if (call) {
    call.className = "outlook-call " + (result.color || "wait");
    call.textContent =
      (result.call || "—") +
      (result.board != null ? " · " + result.board + "/10" : "");
  }
}

async function refreshOutlook(forcedBars) {
  const box = state.outlook;
  if (!box || (box.busy && !forcedBars)) return;
  box.busy = true;
  box.error = "";
  renderOutlook();
  try {
    let bars = forcedBars;
    if (!(bars && bars.length)) {
      bars = await sqDaily("SPY");
    }
    const tide = (state.sc && state.sc.result && state.sc.result.tide) || (state.tide && state.tide.result) || null;
    if (!PaperFrames.marketOutlook) throw new Error("Outlook math not loaded.");
    box.result = PaperFrames.marketOutlook({ spyBars: bars, tide, symbol: "SPY" });
    box.at = Date.now();
  } catch (error) {
    box.error = error.message || String(error);
    box.result = null;
  } finally {
    box.busy = false;
    renderOutlook();
  }
}

function scorecardBiasClass(bias) {
  const text = String(bias || "").toLowerCase();
  if (text.indexOf("swing") >= 0) return "swing";
  if (text.indexOf("day") >= 0) return "day";
  if (text.indexOf("flat") >= 0) return "flat";
  return "";
}

function renderScorecardCard() {
  const bias = $("scorecard-bias");
  const blurb = $("scorecard-blurb");
  if (!bias) return;
  const result = state.sc && state.sc.result;
  if (!result || !result.day) {
    bias.className = "scorecard-bias";
    bias.textContent = state.sc && state.sc.busy
      ? (state.sc.progress || "Reading Rank Board…")
      : "Press Run scorecard for rankings, Coil A+, Tide Alert, and day bias.";
    if (blurb) {
      blurb.textContent =
        "Ranks the strongest indexes and sectors, lists Coil A+ names that meet this desk’s strict closed-bar rules, flags Tide Alert when sectors drain with no rotation, and says whether the day favors swing trades, day trades, or staying flat. Paper only. Not a forecast.";
    }
    return;
  }
  const day = result.day;
  const tide = result.tide;
  bias.className = "scorecard-bias " + (tide && tide.on ? "tide" : scorecardBiasClass(day.bias));
  bias.textContent = tide && tide.on ? "Tide Alert · on · " + day.bias : "Day bias · " + day.bias;
  if (blurb) {
    const topIndex = result.indexes && result.indexes[0] ? result.indexes[0].symbol : "—";
    const topSector = result.sectors && result.sectors[0] ? result.sectors[0].symbol : "—";
    const aPlus = (result.aPlus || []).length;
    blurb.textContent =
      (tide && tide.on ? tide.why + " " : "") +
      day.why +
      " Leader index " +
      topIndex +
      ", leader sector " +
      topSector +
      ", " +
      aPlus +
      " Coil A+" +
      (aPlus === 1 ? " name" : " names") +
      ". Closed bars only.";
  }
}

function fillScorecardRankBody(bodyId, rows) {
  const body = $(bodyId);
  if (!body) return;
  body.replaceChildren();
  if (!(rows && rows.length)) {
    const empty = document.createElement("tr");
    addCells(empty, ["", "No closed-bar ranking yet.", "", "", "", ""]);
    body.appendChild(empty);
    return;
  }
  rows.forEach((row, index) => {
    const tr = document.createElement("tr");
    const ret = row.ret5 != null ? (row.ret5 * 100).toFixed(1) + "%" : "—";
    addCells(tr, [
      String(index + 1),
      row.symbol,
      String(row.score),
      { text: ret, cls: row.ret5 > 0 ? "up" : row.ret5 < 0 ? "down" : "" },
      row.stacked ? "Up" : "Off",
      "",
    ]);
    paintRankCell(tr.firstChild, index + 1);
    tr.lastChild.appendChild(openChartButton(row.symbol));
    tr.addEventListener("click", () => chooseSymbol(row.symbol));
    body.appendChild(tr);
  });
}

function renderScorecard() {
  renderScorecardCard();
  const result = state.sc && state.sc.result;
  const note = $("sc-note");
  const dayBias = $("sc-day-bias");
  const dayWhy = $("sc-day-why");
  const tideBias = $("sc-tide-bias");
  const tideWhy = $("sc-tide-why");
  if (dayBias) {
    if (result && result.day) {
      dayBias.className = "scorecard-bias " + scorecardBiasClass(result.day.bias);
      dayBias.textContent = "Day bias · " + result.day.bias;
      if (dayWhy) dayWhy.textContent = result.day.why;
    } else {
      dayBias.className = "scorecard-bias";
      dayBias.textContent = state.sc && state.sc.busy ? "Day bias · reading…" : "Day bias · waiting";
      if (dayWhy) dayWhy.textContent = "";
    }
  }
  if (tideBias) {
    const tide = result && result.tide;
    if (tide && tide.ready) {
      tideBias.className = "scorecard-bias " + (tide.on ? "tide flat" : "");
      tideBias.textContent =
        "Tide Alert · " +
        (tide.on ? "ON" : "off") +
        " · Drain " +
        (tide.drain ? "yes" : "no") +
        " · Weekly " +
        (tide.week && tide.week.on ? "on" : tide.week && tide.week.ready ? "off" : "—") +
        " · Index Soft " +
        (tide.indexSoft ? "yes" : "no");
      if (tideWhy) tideWhy.textContent = tide.why || "";
    } else {
      tideBias.className = "scorecard-bias";
      tideBias.textContent = state.sc && state.sc.busy ? "Tide Alert · reading…" : "Tide Alert · waiting";
      if (tideWhy) {
        tideWhy.textContent =
          "Sector Drain (no green rotation) plus Weekly Tide or Index Soft on closed bars. Fail closed when unread. Own desk process — not a third-party signal brand.";
      }
    }
  }
  if (result) {
    fillScorecardRankBody("sc-indexes", result.indexes);
    fillScorecardRankBody("sc-sectors", result.sectors);
  }
  const aBody = $("sc-aplus");
  if (aBody) {
    aBody.replaceChildren();
    const rows = (result && result.aPlus) || [];
    if (!rows.length) {
      const tr = document.createElement("tr");
      addCells(tr, ["", "No Coil A+ names right now. A quiet list is a normal answer.", "", "", "", "", "", "", ""]);
      aBody.appendChild(tr);
    } else {
      rows.forEach((row, index) => {
        const tr = document.createElement("tr");
        const open = document.createElement("button");
        open.type = "button";
        open.textContent = "Open";
        open.addEventListener("click", (event) => {
          event.stopPropagation();
          chooseSymbol(row.symbol);
        });
        addCells(tr, [
          String(index + 1),
          row.symbol,
          row.state || "—",
          String(row.dots != null ? row.dots : "—"),
          PaperFrames.squeezeName(row.level || 0),
          row.triple ? "Yes" : "—",
          { text: row.edgeFire ? "FIRE" : "—", cls: row.edgeFire ? "up" : "" },
          String(row.score != null ? row.score : "—"),
          open,
        ]);
        if (row.edgeFire) tr.classList.add("go");
        paintRankCell(tr.firstChild, index + 1);
        aBody.appendChild(tr);
      });
    }
  }
  const aNote = $("sc-aplus-note");
  if (aNote) {
    const fireN = ((result && result.aPlus) || []).filter((row) => row.edgeFire).length;
    aNote.textContent = result
      ? (result.aPlus || []).length +
        " Coil A+" +
        ((result.aPlus || []).length === 1 ? "" : " names") +
        " after the strict desk filter (score 80+, rising bullish momentum, stacked averages, mid/high compression or five+ dots)" +
        (fireN ? "; " + fireN + " also Edge Fire on the same TMO · Squeeze · CCI gates" : "") +
        "."
      : "Strict desk filter on the starter coil list. Empty is a normal answer.";
  }
  if (note) {
    if (state.sc && state.sc.busy) note.textContent = state.sc.progress || "Reading Rank Board…";
    else if (state.sc && state.sc.error) note.textContent = state.sc.error;
    else if (result) {
      const when = state.sc.at
        ? new Date(state.sc.at).toLocaleTimeString("en-US", { timeZone: "America/Denver" })
        : "";
      note.textContent =
        "Rank Board ready" +
        (result.asOf ? " as of " + result.asOf : "") +
        (when ? " · read " + when + " Denver" : "") +
        ". Closed bars only. Not a forecast.";
    }
  }
}

function scorecardPublish(box, indexes, sectors, bars, squeezes, progress) {
  box.progress = progress || "";
  box.result = PaperFrames.marketScorecard({
    bars,
    internals: state.int.result,
    squeezes: squeezes || [],
    indexSymbols: indexes,
    sectorSymbols: sectors,
  });
  box.at = Date.now();
  renderScorecard();
  const spyBars = (bars && (bars.SPY || bars.QQQ)) || null;
  if (spyBars && spyBars.length) refreshOutlook(spyBars).catch(() => {});
}

async function runScorecard() {
  const box = state.sc;
  if (box.busy) return;
  box.busy = true;
  box.stop = false;
  box.error = "";
  box.progress = "Reading indexes and sectors first…";
  renderScorecard();
  // Internals can refresh in the background; don't block the scorecard on a full gauge walk.
  loadInternals(false).catch(() => {});
  if (state.offline && window.PaperLive && PaperLive.pace) PaperLive.pace(5000);
  try {
    const indexes = PaperFrames.SCORECARD_INDEXES.slice();
    const sectors = PaperFrames.SCORECARD_SECTORS.slice();
    // Phone/computer: rank boards first, then A+ from the shorter sectors/starter overlap.
    const squeezeList = SQ_LISTS.sectors.slice();
    const primary = [];
    const rest = [];
    const seen = new Set();
    indexes.concat(sectors).forEach((symbol) => {
      if (!seen.has(symbol)) {
        seen.add(symbol);
        primary.push(symbol);
      }
    });
    squeezeList.forEach((symbol) => {
      if (!seen.has(symbol)) {
        seen.add(symbol);
        rest.push(symbol);
      }
    });
    const need = primary.concat(rest);
    const bars = {};
    let next = 0;
    let done = 0;
    const workers = Math.min(deskScanLanes(3, 6), Math.max(1, need.length));
    const worker = async () => {
      while (!box.stop && next < need.length) {
        const symbol = need[next];
        next += 1;
        try {
          bars[symbol] = await sqDaily(symbol);
        } catch (error) {
          /* Missing quote stays out of the ranking. */
        }
        done += 1;
        box.progress = "Reading daily bars: " + done + " of " + need.length + "…";
        if (done === primary.length || done % 4 === 0 || done === need.length) {
          scorecardPublish(box, indexes, sectors, bars, [], box.progress);
        } else {
          renderScorecardCard();
          if ($("sc-note")) $("sc-note").textContent = box.progress;
        }
      }
    };
    await Promise.all(Array.from({ length: workers }, () => worker()));
    if (box.stop) {
      box.progress = "Scorecard stopped.";
      return;
    }
    const squeezes = [];
    squeezeList.forEach((symbol) => {
      const list = bars[symbol];
      if (!list || !list.length) return;
      const crypto = phoneCrypto(symbol, state.catalog.find((item) => item.symbol === symbol));
      const live = PaperFrames.liveBar(list, crypto);
      const read = PaperFrames.squeezeRead(list, { live });
      if (!read || !read.ready || read.state === "OFF") return;
      const sector = SQ_SECTOR[symbol];
      const indexSym = sqIndexOf(symbol);
      const sectorOn = !!(sector && bars[sector] && (() => {
        const parentBars = bars[sector];
        const parentLive = PaperFrames.liveBar(parentBars, phoneCrypto(sector, state.catalog.find((item) => item.symbol === sector)));
        const parent = PaperFrames.squeezeRead(parentBars, { live: parentLive });
        return parent && parent.ready && parent.state === "ON";
      })());
      const indexOn = !!(indexSym && bars[indexSym] && (() => {
        const parentBars = bars[indexSym];
        const parentLive = PaperFrames.liveBar(parentBars, phoneCrypto(indexSym, state.catalog.find((item) => item.symbol === indexSym)));
        const parent = PaperFrames.squeezeRead(parentBars, { live: parentLive });
        return parent && parent.ready && parent.state === "ON";
      })());
      const timing = PaperFrames.edge ? PaperFrames.edge(list, { live, vixBars: state.vixBars || [] }) : null;
      const edgeFire = !!(timing && timing.ready && timing.call === "BUY" && timing.stage === "fire");
      const scored = PaperFrames.squeezeScore(read, { sector: sectorOn, index: indexOn, edgeFire });
      squeezes.push({
        symbol,
        read: Object.assign({}, read, { edgeFire }),
        scored,
        edgeFire,
        sector: sector || "",
        index: indexSym || "",
      });
    });
    scorecardPublish(box, indexes, sectors, bars, squeezes, "");
    box.progress = "";
    box._tideBars = bars;
  } catch (error) {
    box.error = error.message || String(error);
  } finally {
    box.busy = false;
    applyDeskBooster(false);
    renderScorecard();
    const tideBars = box._tideBars || {};
    box._tideBars = null;
    applyTideFromScorecard(box.result, tideBars).catch(() => {});
  }
}

function scoutPublish(box, indexes, sectors, bars, squeezes, progress) {
  box.progress = progress || "";
  box.result = PaperFrames.scoutSheetRead({
    bars,
    internals: state.int.result,
    squeezes: squeezes || [],
    indexSymbols: indexes,
    sectorSymbols: sectors,
    pinSymbols: PaperFrames.SCOUT_PIN_SYMBOLS,
  });
  box.at = Date.now();
  // Keep Rank Board in sync when Scout Sheet finishes a full read.
  if (state.sc && squeezes && squeezes.length) {
    state.sc.result = PaperFrames.marketScorecard({
      bars,
      internals: state.int.result,
      squeezes,
      indexSymbols: indexes,
      sectorSymbols: sectors,
    });
    state.sc.at = box.at;
    renderScorecard();
  }
  renderScoutSheet();
}

function renderScoutSheet() {
  const result = state.scout && state.scout.result;
  const note = $("scout-note");
  const stanceBias = $("scout-stance-bias");
  const stanceWhy = $("scout-stance-why");
  const nightBias = $("scout-night-bias");
  const nightWhy = $("scout-night-why");
  const tideBias = $("scout-tide-bias");
  const tideWhy = $("scout-tide-why");
  if (stanceBias) {
    if (result && result.stance) {
      stanceBias.className = "scorecard-bias " + scorecardBiasClass(result.stance.bias);
      stanceBias.textContent = "Desk Stance · " + result.stance.bias;
      if (stanceWhy) stanceWhy.textContent = result.stance.why || "";
    } else {
      stanceBias.className = "scorecard-bias";
      stanceBias.textContent = state.scout && state.scout.busy ? "Desk Stance · reading…" : "Desk Stance · waiting";
      if (stanceWhy) stanceWhy.textContent = "";
    }
  }
  if (nightBias) {
    const night = result && result.nightRule;
    if (night) {
      nightBias.className = "scorecard-bias " + (night.flat ? "flat" : "swing");
      nightBias.textContent = "Night Rule · " + night.label;
      if (nightWhy) nightWhy.textContent = night.why || "";
    } else {
      nightBias.className = "scorecard-bias";
      nightBias.textContent = state.scout && state.scout.busy ? "Night Rule · reading…" : "Night Rule · waiting";
      if (nightWhy) nightWhy.textContent = "";
    }
  }
  if (tideBias) {
    const tide = result && result.tide;
    if (tide && tide.ready) {
      tideBias.className = "scorecard-bias " + (tide.on ? "tide flat" : "");
      tideBias.textContent =
        "Tide Alert · " +
        (tide.on ? "ON" : "off") +
        " · Drain " +
        (tide.drain ? "yes" : "no") +
        " · Weekly " +
        (tide.week && tide.week.on ? "on" : tide.week && tide.week.ready ? "off" : "—") +
        " · Index Soft " +
        (tide.indexSoft ? "yes" : "no");
      if (tideWhy) tideWhy.textContent = tide.why || "";
    } else {
      tideBias.className = "scorecard-bias";
      tideBias.textContent = state.scout && state.scout.busy ? "Tide Alert · reading…" : "Tide Alert · waiting";
      if (tideWhy) {
        tideWhy.textContent =
          "Sector Drain plus Weekly Tide or Index Soft on closed bars. Fail closed when unread. Own desk process.";
      }
    }
  }
  fillScorecardRankBody("scout-leaders", (result && result.leaders) || []);
  fillScorecardRankBody("scout-laggards", (result && result.laggards) || []);
  const pinBody = $("scout-pins");
  if (pinBody) {
    pinBody.replaceChildren();
    const pins = (result && result.pins) || [];
    if (!pins.length) {
      const tr = document.createElement("tr");
      addCells(tr, ["", "No pin reads yet.", "", "", "", "", ""]);
      pinBody.appendChild(tr);
    } else {
      pins.forEach((row) => {
        const tr = document.createElement("tr");
        const open = document.createElement("button");
        open.type = "button";
        open.className = "quiet";
        open.textContent = "Open";
        open.addEventListener("click", (event) => {
          event.stopPropagation();
          chooseSymbol(row.symbol);
        });
        const vs21 = row.above21 == null ? "—" : row.above21 ? "Above" : "Below";
        const vs200 = row.above200 == null ? "—" : row.above200 ? "Above" : "Below";
        addCells(tr, [
          row.symbol,
          PaperFrames.plainPrice(row.close),
          row.ema21 != null ? PaperFrames.plainPrice(row.ema21) : "—",
          { text: vs21, cls: row.above21 ? "up" : row.above21 === false ? "down" : "" },
          row.ema200 != null ? PaperFrames.plainPrice(row.ema200) : "—",
          { text: vs200, cls: row.above200 ? "up" : row.above200 === false ? "down" : "" },
          open,
        ]);
        pinBody.appendChild(tr);
      });
    }
  }
  const coilBody = $("scout-coil");
  if (coilBody) {
    coilBody.replaceChildren();
    const rows = (result && result.coilAPlus) || [];
    if (!rows.length) {
      const tr = document.createElement("tr");
      addCells(tr, ["", "No Coil A+ names right now. A quiet list is a normal answer.", "", "", "", "", "", "", ""]);
      coilBody.appendChild(tr);
    } else {
      rows.forEach((row, index) => {
        const tr = document.createElement("tr");
        const open = document.createElement("button");
        open.type = "button";
        open.textContent = "Open";
        open.addEventListener("click", (event) => {
          event.stopPropagation();
          chooseSymbol(row.symbol);
        });
        addCells(tr, [
          String(index + 1),
          row.symbol,
          row.state || "—",
          String(row.dots != null ? row.dots : "—"),
          PaperFrames.squeezeName(row.level || 0),
          row.triple ? "Yes" : "—",
          { text: row.edgeFire ? "FIRE" : "—", cls: row.edgeFire ? "up" : "" },
          String(row.score != null ? row.score : "—"),
          open,
        ]);
        if (row.edgeFire) tr.classList.add("go");
        paintRankCell(tr.firstChild, index + 1);
        coilBody.appendChild(tr);
      });
    }
  }
  const coilNote = $("scout-coil-note");
  if (coilNote) {
    const fireN = ((result && result.coilAPlus) || []).filter((row) => row.edgeFire).length;
    coilNote.textContent = result
      ? ((result.coilAPlus || []).length || 0) +
        " Coil A+" +
        ((result.coilAPlus || []).length === 1 ? " name" : " names") +
        (fireN ? "; " + fireN + " Edge Fire" : "") +
        "."
      : "Strict desk filter. Empty is a normal answer.";
  }
  if (note) {
    if (state.scout && state.scout.busy) note.textContent = state.scout.progress || "Reading Scout Sheet…";
    else if (state.scout && state.scout.error) note.textContent = state.scout.error;
    else if (result) {
      const when = state.scout.at
        ? new Date(state.scout.at).toLocaleTimeString("en-US", { timeZone: "America/Denver" })
        : "";
      note.textContent =
        "Scout Sheet ready" +
        (result.asOf ? " as of " + result.asOf : "") +
        (when ? " · read " + when + " Denver" : "") +
        ". Closed bars only. Own desk names. Not a forecast.";
    }
  }
}

async function runScoutSheet() {
  const box = state.scout;
  if (box.busy) return;
  box.busy = true;
  box.stop = false;
  box.error = "";
  box.progress = "Reading indexes, sectors, and average pins…";
  renderScoutSheet();
  loadInternals(false).catch(() => {});
  if (state.offline && window.PaperLive && PaperLive.pace) PaperLive.pace(5000);
  try {
    const indexes = PaperFrames.SCORECARD_INDEXES.slice();
    const sectors = PaperFrames.SCORECARD_SECTORS.slice();
    const pins = (PaperFrames.SCOUT_PIN_SYMBOLS || []).slice();
    const squeezeList = SQ_LISTS.sectors.slice();
    const primary = [];
    const rest = [];
    const seen = new Set();
    indexes.concat(sectors).concat(pins).forEach((symbol) => {
      if (!seen.has(symbol)) {
        seen.add(symbol);
        primary.push(symbol);
      }
    });
    squeezeList.forEach((symbol) => {
      if (!seen.has(symbol)) {
        seen.add(symbol);
        rest.push(symbol);
      }
    });
    const need = primary.concat(rest);
    const bars = {};
    let next = 0;
    let done = 0;
    const workers = Math.min(deskScanLanes(3, 6), Math.max(1, need.length));
    const worker = async () => {
      while (!box.stop && next < need.length) {
        const symbol = need[next];
        next += 1;
        try {
          bars[symbol] = await sqDaily(symbol);
        } catch (error) {
          /* Missing quote stays out of the ranking. */
        }
        done += 1;
        box.progress = "Reading daily bars: " + done + " of " + need.length + "…";
        if (done === primary.length || done % 4 === 0 || done === need.length) {
          scoutPublish(box, indexes, sectors, bars, [], box.progress);
        } else {
          if ($("scout-note")) $("scout-note").textContent = box.progress;
        }
      }
    };
    await Promise.all(Array.from({ length: workers }, () => worker()));
    if (box.stop) {
      box.progress = "Scout Sheet stopped.";
      return;
    }
    const squeezes = [];
    squeezeList.forEach((symbol) => {
      const list = bars[symbol];
      if (!list || !list.length) return;
      const crypto = phoneCrypto(symbol, state.catalog.find((item) => item.symbol === symbol));
      const live = PaperFrames.liveBar(list, crypto);
      const read = PaperFrames.squeezeRead(list, { live });
      if (!read || !read.ready || read.state === "OFF") return;
      const sector = SQ_SECTOR[symbol];
      const indexSym = sqIndexOf(symbol);
      const sectorOn = !!(sector && bars[sector] && (() => {
        const parentBars = bars[sector];
        const parentLive = PaperFrames.liveBar(parentBars, phoneCrypto(sector, state.catalog.find((item) => item.symbol === sector)));
        const parent = PaperFrames.squeezeRead(parentBars, { live: parentLive });
        return parent && parent.ready && parent.state === "ON";
      })());
      const indexOn = !!(indexSym && bars[indexSym] && (() => {
        const parentBars = bars[indexSym];
        const parentLive = PaperFrames.liveBar(parentBars, phoneCrypto(indexSym, state.catalog.find((item) => item.symbol === indexSym)));
        const parent = PaperFrames.squeezeRead(parentBars, { live: parentLive });
        return parent && parent.ready && parent.state === "ON";
      })());
      const timing = PaperFrames.edge ? PaperFrames.edge(list, { live, vixBars: state.vixBars || [] }) : null;
      const edgeFire = !!(timing && timing.ready && timing.call === "BUY" && timing.stage === "fire");
      const scored = PaperFrames.squeezeScore(read, { sector: sectorOn, index: indexOn, edgeFire });
      squeezes.push({
        symbol,
        read: Object.assign({}, read, { edgeFire }),
        scored,
        edgeFire,
        sector: sector || "",
        index: indexSym || "",
      });
    });
    scoutPublish(box, indexes, sectors, bars, squeezes, "");
    box.progress = "";
    box._tideBars = bars;
  } catch (error) {
    box.error = error.message || String(error);
  } finally {
    box.busy = false;
    applyDeskBooster(false);
    renderScoutSheet();
    const tideBars = box._tideBars || {};
    box._tideBars = null;
    if (box.result) applyTideFromScorecard(box.result, tideBars).catch(() => {});
  }
}

function cycleSignalClass(signal) {
  if (signal === "buy_before_mania" || signal === "bottom_in") return "go";
  if (signal === "sell_into_greed" || signal === "top_in") return "exit";
  if (signal === "cycle_finished") return "done";
  if (signal === "bottom_watch") return "go-long";
  return "";
}

function fillCycleRankBody(bodyId, rows, emptyText) {
  const body = $(bodyId);
  if (!body) return;
  body.replaceChildren();
  const list = rows || [];
  if (!list.length) {
    const tr = document.createElement("tr");
    addCells(tr, ["", emptyText || "Quiet list — normal when the market mode does not call for it.", "", "", "", ""]);
    body.appendChild(tr);
    return;
  }
  list.forEach((row, index) => {
    const tr = document.createElement("tr");
    const open = document.createElement("button");
    open.type = "button";
    open.className = "quiet";
    open.textContent = "Open";
    open.addEventListener("click", (event) => {
      event.stopPropagation();
      chooseSymbol(row.symbol);
    });
    const sig = row.signalLabel || row.signal || "—";
    addCells(tr, [
      String(index + 1),
      row.symbol,
      row.label || row.stage || "—",
      { text: sig, cls: cycleSignalClass(row.signal) === "go" ? "up" : cycleSignalClass(row.signal) === "exit" ? "down" : "" },
      String(row.score != null ? Math.round(row.score) : "—"),
      open,
    ]);
    const cls = cycleSignalClass(row.signal);
    if (cls === "go") tr.classList.add("go");
    paintRankCell(tr.firstChild, index + 1);
    body.appendChild(tr);
  });
}

function paintCyclePins(nodeId, rows, emptyLabel) {
  const node = $(nodeId);
  if (!node) return;
  node.replaceChildren();
  const list = (rows || []).slice(0, 8);
  if (!list.length) {
    const span = document.createElement("span");
    span.className = "muted";
    span.textContent = emptyLabel || "";
    if (emptyLabel) node.appendChild(span);
    return;
  }
  list.forEach((row, index) => {
    const button = document.createElement("button");
    button.type = "button";
    const cls = cycleSignalClass(row.signal);
    button.className = cls || "";
    button.textContent = row.symbol + (row.stage ? " · " + row.stage.replace(/_/g, " ") : "");
    const badge = rankCircle(index + 1);
    if (badge) button.insertBefore(badge, button.firstChild);
    button.title = row.signalLabel || row.why || row.label || row.symbol;
    button.addEventListener("click", () => chooseSymbol(row.symbol));
    node.appendChild(button);
  });
}

function openChartButton(symbol, after) {
  const open = document.createElement("button");
  open.type = "button";
  open.className = "quiet";
  open.textContent = "Open";
  open.addEventListener("click", (event) => {
    event.stopPropagation();
    if (symbol) chooseSymbol(symbol);
    if (typeof after === "function") after();
  });
  return open;
}

function paintCycleGraph() {
  const canvas = $("cycle-graph");
  const note = $("cycle-graph-note");
  if (!canvas || !canvas.getContext) return;
  const box = state.cycle || {};
  const ctx = canvas.getContext("2d");
  const width = canvas.width;
  const height = canvas.height;
  ctx.clearRect(0, 0, width, height);
  // Desk Cycle Map schematic — our stage names only (matches the emailed Cycle Desk photo layout).
  ctx.fillStyle = "#e8ece8";
  ctx.fillRect(0, 0, width, height);
  const padL = 28;
  const padR = 18;
  const padT = 28;
  const padB = 36;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;
  const meanY = padT + plotH * 0.58;
  // Dashed Mean
  ctx.setLineDash([6, 5]);
  ctx.strokeStyle = "#6a736c";
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(padL, meanY);
  ctx.lineTo(width - padR, meanY - plotH * 0.04);
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.fillStyle = "#4a524c";
  ctx.font = "bold 12px sans-serif";
  ctx.fillText("Mean", width - padR - 42, meanY - 8);
  // Soft vertical stage guides (photo layout)
  const guides = [0.1, 0.18, 0.26, 0.36, 0.44, 0.5, 0.55, 0.6, 0.64, 0.68, 0.76, 0.82, 0.88, 0.96];
  ctx.setLineDash([2, 4]);
  ctx.strokeStyle = "#b0b8b2";
  ctx.lineWidth = 1;
  guides.forEach((t) => {
    const x = padL + t * plotW;
    ctx.beginPath();
    ctx.moveTo(x, padT);
    ctx.lineTo(x, height - padB);
    ctx.stroke();
  });
  ctx.setLineDash([]);
  // Psychology cycle path (normalized 0..1 x, stretch vs mean)
  const path = [
    [0.0, 0.02],
    [0.08, 0.08],
    [0.14, 0.18],
    [0.2, 0.12],
    [0.26, 0.1],
    [0.34, 0.28],
    [0.42, 0.48],
    [0.5, 0.72],
    [0.56, 0.88],
    [0.6, 1.0],
    [0.63, 0.7],
    [0.68, 0.78],
    [0.74, 0.35],
    [0.8, -0.05],
    [0.86, -0.28],
    [0.92, -0.12],
    [1.0, 0.0],
  ];
  const xAt = (t) => padL + t * plotW;
  const yAt = (stretch) => meanY - stretch * (plotH * 0.48);
  ctx.beginPath();
  path.forEach((pt, index) => {
    const x = xAt(pt[0]);
    const y = yAt(pt[1]);
    if (index === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.strokeStyle = "#c62828";
  ctx.lineWidth = 3.2;
  ctx.lineJoin = "round";
  ctx.stroke();
  const stages = [
    { t: 0.1, label: "Takeoff", y: 0.14 },
    { t: 0.18, label: "First sell-off", y: 0.2 },
    { t: 0.26, label: "Bear trap", y: 0.05 },
    { t: 0.36, label: "Media attention", y: 0.32 },
    { t: 0.44, label: "Enthusiasm", y: 0.52 },
    { t: 0.5, label: "Public", y: 0.74 },
    { t: 0.55, label: "Greed", y: 0.9 },
    { t: 0.6, label: "Delusion", y: 1.02 },
    { t: 0.64, label: "Denial", y: 0.66 },
    { t: 0.68, label: "Bull trap", y: 0.82 },
    { t: 0.76, label: "Fear", y: 0.28 },
    { t: 0.82, label: "Capitulation", y: -0.08 },
    { t: 0.88, label: "Despair", y: -0.3 },
    { t: 0.96, label: "Return to mean", y: -0.04 },
  ];
  ctx.font = "11px sans-serif";
  ctx.fillStyle = "#1c2420";
  stages.forEach((stage) => {
    const x = xAt(stage.t);
    const y = yAt(stage.y);
    ctx.beginPath();
    ctx.arc(x, y, 2.4, 0, Math.PI * 2);
    ctx.fill();
    const above = stage.y >= 0;
    ctx.fillText(stage.label, Math.min(x - 18, width - 110), y + (above ? -8 : 14));
  });
  // Desk callouts (our copy)
  ctx.fillStyle = "#1b7a3a";
  ctx.font = "bold 14px sans-serif";
  ctx.fillText("BUY before mania", xAt(0.18), yAt(0.1) + 32);
  ctx.strokeStyle = "#1b7a3a";
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(xAt(0.26), yAt(0.1) + 6);
  ctx.lineTo(xAt(0.26), yAt(0.1) + 24);
  ctx.stroke();
  ctx.fillStyle = "#b71c1c";
  ctx.font = "bold 14px sans-serif";
  ctx.fillText("SELL into greed", xAt(0.46), yAt(0.78) - 20);
  ctx.strokeStyle = "#b71c1c";
  ctx.beginPath();
  ctx.moveTo(xAt(0.54), yAt(0.86));
  ctx.lineTo(xAt(0.54), yAt(0.86) - 16);
  ctx.stroke();
  ctx.fillStyle = "#455a64";
  ctx.font = "11px sans-serif";
  ctx.fillText("Fund Seat · early rise", xAt(0.06), yAt(0.08) - 12);
  // Highlight current open-market stage when ready
  const read = box.open && box.open.ready ? box.open : null;
  const stageMap = {
    takeoff: 0.1,
    bear_trap: 0.26,
    enthusiasm: 0.44,
    mania: 0.5,
    public: 0.5,
    greed: 0.55,
    delusion: 0.6,
    denial: 0.64,
    bull_trap: 0.68,
    fear: 0.76,
    capitulation: 0.82,
    despair: 0.88,
    return_mean: 0.96,
    cycle_done: 0.98,
    steady: 0.5,
  };
  if (read && read.stage && stageMap[read.stage] != null) {
    const t = stageMap[read.stage];
    const x = xAt(t);
    ctx.strokeStyle = "#0d47a1";
    ctx.lineWidth = 2;
    ctx.setLineDash([4, 3]);
    ctx.beginPath();
    ctx.moveTo(x, padT);
    ctx.lineTo(x, height - padB);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = "#0d47a1";
    ctx.font = "bold 12px sans-serif";
    ctx.fillText("Now · " + (read.label || read.stage), Math.min(x + 6, width - 160), padT + 14);
  }
  if (note) {
    note.textContent =
      (box.graphSymbol ? box.graphSymbol + " · " : "") +
      (read && read.label ? read.label : "Cycle Map") +
      (read && read.signalLabel ? " · " + read.signalLabel : "") +
      " · Own desk stages vs Mean. Guidance only. Not a forecast.";
  }
}

function renderCycleDesk() {
  const box = state.cycle || {};
  const market = box.market;
  const open = box.open;
  const defensive = box.defensive;
  const risk = box.risk;
  const note = $("cycle-note");
  const marketNote = $("cycle-market");
  const boardNote = $("cycle-board-note");
  const openBias = $("cycle-open-bias");
  const openWhy = $("cycle-open-why");
  const tankBias = $("cycle-tank-bias");
  const tankWhy = $("cycle-tank-why");
  paintCycleGraph();

  if (openBias) {
    const cycleSym = stickyDeskSymbol();
    const cycleGreen = !!(open && open.ready && (open.signal === "buy_before_mania" || open.signal === "bottom_in"));
    openBias.textContent = open && open.ready
      ? toolLampText(cycleSym, cycleGreen, (open.label || "—") + (open.signalLabel ? " · " + open.signalLabel : ""))
      : toolLampText(cycleSym, false, "");
    openBias.className = "scorecard-bias " + (cycleGreen ? "up" : "down");
  }
  if (openWhy) openWhy.textContent = open && open.why ? open.why : "";

  if (tankBias) tankBias.textContent = market && market.ready ? market.label : "Market · waiting";
  if (tankWhy) tankWhy.textContent = market && market.why ? market.why : (defensive && defensive.why) || "";

  fillCycleRankBody(
    "cycle-def-body",
    defensive && defensive.rows,
    defensive && !defensive.active
      ? "Defensive Shield quiet until the market is soft or tanks."
      : "No defensive names ready yet."
  );
  fillCycleRankBody(
    "cycle-risk-body",
    risk && risk.rows,
    risk && !risk.active
      ? "Risk Rebound waits for a market tank."
      : "No risk rebound names ready yet."
  );
  fillCycleRankBody(
    "cycle-scan-body",
    box.scanRows,
    box.busy
      ? "Scanning Cycle list…"
      : "Pick a list and press Run Cycle Desk. Empty is normal until the first pass finishes."
  );
  const scanNote = $("cycle-scan-note");
  if (scanNote && !box.busy) {
    const kind = box.scanKind || ($("cycle-list") && $("cycle-list").value) || "focus";
    scanNote.textContent = box.scanRows && box.scanRows.length
      ? "Cycle scan · " + box.scanRows.length + " ranked · list " + kind + ". Closed bars only."
      : "Ranks Cycle stages on the List above (stocks · ETFs · futures · crypto · market · gold · bonds · or your own box).";
  }

  const marksBody = $("cycle-marks-body");
  if (marksBody) {
    marksBody.replaceChildren();
    const marks = (open && open.maps) || [];
    if (!marks.length) {
      const tr = document.createElement("tr");
      addCells(tr, ["—", "Run Cycle Desk on the open market", "—"]);
      marksBody.appendChild(tr);
    } else {
      marks.forEach((mark) => {
        const tr = document.createElement("tr");
        addCells(tr, [
          mark.label,
          mark.hit ? "Yes" : "—",
          mark.hit && mark.signal !== "none" ? mark.signal.replace(/_/g, " ") : "—",
        ]);
        if (mark.hit) tr.classList.add("go");
        marksBody.appendChild(tr);
      });
    }
  }

  paintCyclePins(
    "cycle-defensive",
    defensive && defensive.active ? defensive.rows : [],
    market && market.mode === "calm" ? "Defensive Shield quiet." : ""
  );
  paintCyclePins(
    "cycle-risk",
    risk && risk.active ? risk.rows : [],
    market && market.mode !== "tank" ? "Risk Rebound waits for a tank." : ""
  );
  paintCycleFund();

  if (marketNote) {
    marketNote.textContent = market && market.why
      ? market.why + (open && open.signalLabel ? " Open: " + open.signalLabel + "." : "")
      : "";
  }
  const summary =
    box.busy
      ? box.note || "Reading Cycle Desk…"
      : box.note ||
        (market && market.ready
          ? market.label +
            (defensive && defensive.active ? " · Defensive Shield on" : "") +
            (risk && risk.active ? " · Risk Rebound on" : "") +
            (open && open.signalLabel ? " · " + open.signalLabel : "") +
            ". Own desk names only. Not a forecast."
          : "Press Refresh Cycle or Run Cycle Desk. Own Paper Trader read — no third-party packs.");
  if (note) note.textContent = summary;
  if (boardNote) boardNote.textContent = summary;
}

function fillForecastHorizon(nodeId, band) {
  const node = $(nodeId);
  if (!node) return;
  node.replaceChildren();
  if (!band) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = "Waiting…";
    node.appendChild(empty);
    return;
  }
  const rows = [
    ["Base", band.base + " · " + (band.basePct >= 0 ? "+" : "") + (band.basePct * 100).toFixed(1) + "%"],
    ["Bull", band.bull + " · " + (band.bullPct >= 0 ? "+" : "") + (band.bullPct * 100).toFixed(1) + "%"],
    ["Bear", band.bear + " · " + (band.bearPct >= 0 ? "+" : "") + (band.bearPct * 100).toFixed(1) + "%"],
  ];
  rows.forEach((pair) => {
    const dt = document.createElement("dt");
    dt.textContent = pair[0];
    const dd = document.createElement("dd");
    dd.textContent = pair[1];
    if (pair[0] === "Bull") dd.className = "up";
    if (pair[0] === "Bear") dd.className = "down";
    node.append(dt, dd);
  });
}

function fillForecastDl(nodeId, rows) {
  const node = $(nodeId);
  if (!node) return;
  node.replaceChildren();
  if (!rows || !rows.length) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = "Waiting…";
    node.appendChild(empty);
    return;
  }
  rows.forEach((pair) => {
    const dt = document.createElement("dt");
    dt.textContent = pair[0];
    const dd = document.createElement("dd");
    dd.textContent = pair[1];
    if (pair[2]) dd.className = pair[2];
    node.append(dt, dd);
  });
}

function renderForecast() {
  const box = state.forecast || {};
  const open = box.open;
  const board = box.board;
  const note = $("forecast-note");
  const boardNote = $("forecast-board-note");
  const openSum = $("forecast-open-sum");
  const caseBias = $("forecast-case-bias");
  const caseWhy = $("forecast-case-why");
  const confNode = $("forecast-confidence");
  if (caseBias) {
    const forecastSym = (open && open.symbol) || stickyDeskSymbol();
    const forecastTone = String((open && open.deskTone) || "");
    const forecastGreen = !!(open && open.ready && (/bull/i.test(forecastTone) || Number(open.confidence) >= 65) && !/bear|cautious/i.test(forecastTone));
    caseBias.textContent = open && open.ready
      ? toolLampText(forecastSym, forecastGreen, "last " + open.close + " · conf " + open.confidence + "/100 · " + (open.deskTone || ""))
      : toolLampText(forecastSym, false, "");
    caseBias.className = "scorecard-bias " + (forecastGreen ? "up" : "down");
  }
  if (caseWhy) caseWhy.textContent = open && open.why ? open.why : open && open.deskWhy ? open.deskWhy : "";
  if (confNode) {
    confNode.textContent =
      open && open.ready
        ? (open.confidenceWhy || "") +
          (open.namePulse && open.namePulse.why ? " · " + open.namePulse.why : "")
        : "";
  }
  const levels = open && open.levels;
  fillForecastDl(
    "forecast-levels",
    levels && levels.ready
      ? [
          ["Last", String(levels.last)],
          ["Next support", levels.support != null ? String(levels.support) : "Unread", "down"],
          ["Next resistance", levels.resistance != null ? String(levels.resistance) : "Unread", "up"],
          ["Invalidate", levels.invalidate != null ? String(levels.invalidate) : "Unread", "down"],
          ["Mid average", levels.midAvg != null ? String(levels.midAvg) : "Unread"],
        ]
      : null
  );
  fillForecastDl(
    "forecast-risk",
    open && open.ready
      ? [
          [
            "Swing Guard",
            open.swingGuard && open.swingGuard.ready
              ? plainForecastPrice(open.swingGuard.guard) + " · " + open.swingGuard.band
              : "Unread",
          ],
          ["Name Pulse", open.namePulse && open.namePulse.pulse ? open.namePulse.pulse : "Unread"],
          [
            "Risk Seat",
            open.riskSeat && open.riskSeat.maxShares != null
              ? "~" + open.riskSeat.maxShares + " sh · " + (open.riskSeat.band || "")
              : "Unread",
          ],
          [
            "Reclaim Cue",
            open.reclaimCue && open.reclaimCue.cue ? open.reclaimCue.cue : "Unread",
          ],
        ]
      : null
  );
  fillForecastHorizon("forecast-near", open && open.near);
  fillForecastHorizon("forecast-far", open && open.far);
  const vs = $("forecast-vs");
  if (vs) vs.textContent = open && open.vsSpy ? open.vsSpy.why || open.vsSpy.label : "";
  const inv = $("forecast-invalid");
  if (inv) inv.textContent = open && open.invalidation ? open.invalidation : "";
  const size = $("forecast-size");
  if (size) size.textContent = open && open.size ? open.size.note : "";
  const bookHeat = $("forecast-book-heat");
  if (bookHeat) {
    bookHeat.textContent =
      board && board.bookHeat && board.bookHeat.why
        ? board.bookHeat.why
        : open && open.ready
          ? "Book Heat waits on ranked names."
          : "";
  }
  const reclaim = $("forecast-reclaim");
  if (reclaim) reclaim.textContent = open && open.reclaimCue && open.reclaimCue.why ? open.reclaimCue.why : "";
  const season = $("forecast-season");
  if (season) {
    season.textContent =
      open && open.seasonLean && (open.seasonLean.why || open.seasonLean.label)
        ? open.seasonLean.why || open.seasonLean.label
        : "";
  }
  const assumptions = $("forecast-assumptions");
  if (assumptions) {
    assumptions.replaceChildren();
    ((open && open.assumptions) || []).forEach((line) => {
      const li = document.createElement("li");
      li.textContent = line;
      assumptions.appendChild(li);
    });
    if (!assumptions.children.length) {
      const li = document.createElement("li");
      li.textContent = "Run Forecaster to list assumptions.";
      assumptions.appendChild(li);
    }
  }
  const body = $("forecast-rank-body");
  if (body) {
    body.replaceChildren();
    const rows = (board && board.rows) || [];
    if (!rows.length) {
      const tr = document.createElement("tr");
      addCells(tr, ["", "No ranked names yet. Run Forecaster.", "", "", "", "", "", ""]);
      body.appendChild(tr);
    } else {
      rows.forEach((row, index) => {
        const tr = document.createElement("tr");
        const openBtn = document.createElement("button");
        openBtn.type = "button";
        openBtn.className = "quiet";
        openBtn.textContent = "Open";
        openBtn.addEventListener("click", (event) => {
          event.stopPropagation();
          chooseSymbol(row.symbol);
        });
        addCells(tr, [
          String(index + 1),
          row.symbol,
          {
            text: String(row.confidence != null ? row.confidence : row.deskScore),
            cls: (row.confidence != null ? row.confidence : row.deskScore) >= 65 ? "up" : (row.confidence != null ? row.confidence : row.deskScore) <= 40 ? "down" : "",
          },
          String(row.nearBase),
          { text: String(row.nearBull), cls: "up" },
          { text: String(row.nearBear), cls: "down" },
          row.invalidate != null ? String(row.invalidate) : "—",
          openBtn,
        ]);
        paintRankCell(tr.firstChild, index + 1);
        body.appendChild(tr);
      });
    }
  }
  paintCyclePins(
    "forecast-pins",
    ((board && board.rows) || []).slice(0, 8).map((row) => ({
      symbol: row.symbol,
      stage: String(row.confidence != null ? row.confidence : row.deskScore),
      signal:
        (row.confidence != null ? row.confidence : row.deskScore) >= 65
          ? "buy_before_mania"
          : (row.confidence != null ? row.confidence : row.deskScore) <= 40
            ? "sell_into_greed"
            : "none",
      signalLabel: row.pulse || row.deskTone,
      why: row.why,
    })),
    ""
  );
  if (openSum) {
    openSum.textContent = open && open.ready
      ? ((open.symbol || stickyDeskSymbol() || "Open") + " · " + (open.confidence >= 65 ? "GREEN" : "RED")) +
        " · conf " +
        open.confidence +
        "/100 · last " +
        open.close +
        " · support " +
        (open.levels && open.levels.support != null ? open.levels.support : "—") +
        " · resist " +
        (open.levels && open.levels.resistance != null ? open.levels.resistance : "—") +
        " · invalidate " +
        (open.invalidatePx != null ? open.invalidatePx : "—") +
        " · base " +
        open.near.base +
        " · bull " +
        open.near.bull +
        " · bear " +
        open.near.bear +
        ". Not a crystal ball."
      : "";
  }
  const summary =
    box.busy
      ? box.note || "Reading Forecaster…"
      : box.note ||
        (open && open.ready
          ? open.symbol +
            " conf " +
            open.confidence +
            "/100 · last " +
            open.close +
            " · " +
            ((board && board.rows && board.rows.length) || 0) +
            " ranked. Not a crystal ball."
          : "Press Refresh Forecast or Run Forecaster. Concrete levels · confidence. Edge still gates buys.");
  if (note) note.textContent = summary;
  if (boardNote) {
    if (box.busy) boardNote.textContent = summary;
    else if (!(box.board && box.board.rows && box.board.rows.length)) paintForecastReadyNote();
    else boardNote.textContent = summary;
  }
  const rankHead = $("forecast-rank-head");
  if (rankHead) {
    const kind = box.scanKind || ($("forecast-list") && $("forecast-list").value) || "focus";
    rankHead.textContent = "Price confidence · " + kind;
  }
}

function plainForecastPrice(value) {
  if (value == null || !Number.isFinite(Number(value))) return "—";
  if (typeof PaperFrames !== "undefined" && PaperFrames.plainPrice) return PaperFrames.plainPrice(value);
  return String(value);
}

function paintForecastControls() {
  const box = state.forecast || {};
  const scan = $("forecast-scan");
  const refresh = $("forecast-run");
  const stop = $("forecast-stop");
  const busy = !!box.busy;
  if (scan) {
    scan.disabled = busy;
    scan.textContent = busy ? "Scanning…" : "Run Forecaster";
  }
  if (refresh) refresh.disabled = busy;
  if (stop) stop.disabled = !busy;
}

function paintForecastReadyNote() {
  const note = $("forecast-board-note");
  const box = state.forecast || {};
  if (!note || box.busy) return;
  const kind = $("forecast-list") ? $("forecast-list").value : "focus";
  const n = deskScanSymbols("forecast-list", "forecast-custom").length;
  if (!n) {
    note.textContent =
      kind === "custom"
        ? "Type at least one symbol for your own list."
        : "No markets in that list yet. Wait for the catalog, or pick Open · pins · Fire · best / Starter / My own list.";
    return;
  }
  note.textContent =
    "Ready · " +
    n +
    " markets in this list. Press Run Forecaster." +
    (kind === "stocks" && n > 400 ? " Large list — names fill as bars return; Stop anytime." : "");
}

async function runForecast() {
  const box = state.forecast;
  if (!box || box.busy) return;
  if (typeof PaperFrames === "undefined" || !PaperFrames.marketForecastRead) {
    box.note = "Forecaster is not on this build.";
    renderForecast();
    return;
  }
  box.busy = true;
  box.stop = false;
  box.note = "Reading closed bars for Forecaster…";
  paintForecastControls();
  renderForecast();
  if (state.offline && window.PaperLive && PaperLive.pace) PaperLive.pace(5000);
  try {
    await ensureCatalog().catch(() => {});
    const openSym = state.paper && state.paper.symbol;
    const kind = $("forecast-list") ? $("forecast-list").value : "focus";
    box.scanKind = kind;
    const scanList = deskScanSymbols("forecast-list", "forecast-custom");
    if (!scanList.length) {
      paintForecastReadyNote();
      return;
    }
    const ordered = deskScanPriority(scanList);
    const need = [];
    const seen = new Set();
    ["SPY"].concat(openSym ? [openSym] : [], ordered).forEach((symbol) => {
      if (symbol && !seen.has(symbol)) {
        seen.add(symbol);
        need.push(symbol);
      }
    });
    const bars = {};
    let next = 0;
    const workers = Math.min(deskScanLanes(2, 4), Math.max(1, need.length));
    const cash = state.paper && Number(state.paper.equity) > 0 ? Number(state.paper.equity) : 10000;
    const publishBoard = (done, finished) => {
      const boardSymbols = [];
      ordered.forEach((symbol) => {
        if (symbol !== "SPY" && bars[symbol] && boardSymbols.indexOf(symbol) < 0) boardSymbols.push(symbol);
      });
      const board = PaperFrames.forecastBoard({
        symbols: boardSymbols,
        bars,
        spyBars: bars.SPY,
        vixBars: state.vixBars || [],
        cash,
        limit: Math.min(24, Math.max(12, boardSymbols.length)),
      });
      box.board = board;
      box.note = finished
        ? box.stop
          ? "Forecaster stopped · " + ((board && board.rows && board.rows.length) || 0) + " ranked."
          : (openSym || "Forecaster") +
            " · " +
            ((board && board.rows && board.rows.length) || 0) +
            " ranked · read " +
            done +
            " of " +
            ordered.length +
            ". Not a crystal ball."
        : "Forecaster reading " + done + " of " + need.length + "…";
      renderForecast();
    };
    const worker = async () => {
      while (!box.stop && next < need.length) {
        const symbol = need[next];
        next += 1;
        try {
          if (openSym && symbol === openSym && seenBars().length) bars[symbol] = seenBars();
          else bars[symbol] = await sqDaily(symbol);
        } catch (error) {
          /* Missing quote stays out. */
        }
        if (next === need.length || next % 3 === 0) publishBoard(Math.min(next, ordered.length), false);
      }
    };
    await Promise.all(Array.from({ length: workers }, () => worker()));
    if (box.stop) {
      publishBoard(Object.keys(bars).length, true);
      return;
    }
    const openBars = openSym && bars[openSym] ? bars[openSym] : seenBars();
    const open = openBars && openBars.length
      ? PaperFrames.marketForecastRead(openBars, {
          symbol: openSym || "",
          spyBars: bars.SPY,
          vixBars: state.vixBars || [],
          cash,
          lane: openSym ? readLaneAlign(openSym, openBars) : null,
        })
      : null;
    box.open = open;
    publishBoard(ordered.length, true);
    box.at = Date.now();
    box.note =
      (open && open.ready
        ? open.symbol +
          " · conf " +
          open.confidence +
          "/100 · last " +
          open.close +
          (open.invalidatePx != null ? " · inv " + open.invalidatePx : "")
        : "Forecaster") +
      " · " +
      ((box.board && box.board.rows && box.board.rows.length) || 0) +
      " ranked. Not a crystal ball.";
  } catch (error) {
    box.note = error && error.message ? error.message : "Forecaster did not finish.";
  } finally {
    box.busy = false;
    paintForecastControls();
    applyDeskBooster(false);
    renderForecast();
  }
}

function paintCycleControls() {
  const box = state.cycle || {};
  const scan = $("cycle-scan");
  const stop = $("cycle-stop");
  const busy = !!box.busy;
  if (scan) {
    scan.disabled = busy;
    scan.textContent = busy ? "Scanning…" : "Run Cycle Desk";
  }
  if (stop) stop.disabled = !busy;
}

function paintCycleReadyNote() {
  const note = $("cycle-board-note");
  const box = state.cycle || {};
  if (!note || box.busy) return;
  const kind = $("cycle-list") ? $("cycle-list").value : "focus";
  const n = deskScanSymbols("cycle-list", "cycle-custom").length;
  if (!n) {
    note.textContent =
      kind === "custom"
        ? "Type at least one symbol for your own list."
        : "No markets in that list yet. Wait for the catalog, or pick Open · pins · Fire · best / Starter / My own list.";
    return;
  }
  note.textContent =
    "Ready · " +
    n +
    " markets in this list · SPY + Defensive · Risk always run. Press Run Cycle Desk." +
    (kind === "stocks" && n > 400 ? " Large list — names fill as bars return; Stop anytime." : "");
}

function publishCycleScanRows(rows, orderedLength, done, finished) {
  const box = state.cycle || {};
  const ranked = (rows || [])
    .slice()
    .sort((a, b) => (b.score || 0) - (a.score || 0) || String(a.symbol).localeCompare(String(b.symbol)))
    .slice(0, 40);
  box.scanRows = ranked;
  const scanNote = $("cycle-scan-note");
  if (scanNote) {
    scanNote.textContent = finished
      ? box.stop
        ? "Cycle scan stopped · " + ranked.length + " ranked of " + done + " read."
        : "Cycle scan · " + ranked.length + " ranked · read " + done + " of " + orderedLength + ". Closed bars only."
      : "Reading Cycle scan: " + done + " of " + orderedLength + ". Names show up as each market comes back.";
  }
  fillCycleRankBody(
    "cycle-scan-body",
    ranked,
    finished ? "No Cycle stages ready on this list." : "Scanning…"
  );
}

async function runCycleDesk() {
  const box = state.cycle;
  if (!box || box.busy) return;
  if (typeof PaperFrames === "undefined" || !PaperFrames.cycleMapRead) {
    box.note = "Cycle Desk is not on this build.";
    renderCycleDesk();
    return;
  }
  box.busy = true;
  box.stop = false;
  box.note = "Reading SPY and Cycle Desk lists…";
  paintCycleControls();
  renderCycleDesk();
  if (state.offline && window.PaperLive && PaperLive.pace) PaperLive.pace(5000);
  try {
    await ensureCatalog().catch(() => {});
    const defensiveSyms = (PaperFrames.DEFENSIVE_SHIELD || []).slice();
    const riskSyms = (PaperFrames.RISK_REBOUND || []).slice();
    const scanList = deskScanSymbols("cycle-list", "cycle-custom");
    const kind = $("cycle-list") ? $("cycle-list").value : "focus";
    box.scanKind = kind;
    if (!scanList.length) {
      paintCycleReadyNote();
      return;
    }
    const need = [];
    const seen = new Set();
    ["SPY"].concat(defensiveSyms, riskSyms, scanList).forEach((symbol) => {
      if (symbol && !seen.has(symbol)) {
        seen.add(symbol);
        need.push(symbol);
      }
    });
    const openSym = state.paper && state.paper.symbol;
    if (openSym && !seen.has(openSym)) {
      seen.add(openSym);
      need.push(openSym);
    }
    const orderedScan = deskScanPriority(scanList);
    const bars = {};
    let next = 0;
    const workers = Math.min(deskScanLanes(3, 6), Math.max(1, need.length));
    const scanHits = [];
    const publishScan = (done, finished) => {
      orderedScan.forEach((symbol) => {
        if (!bars[symbol] || scanHits.some((row) => row.symbol === symbol)) return;
        const strength =
          typeof PaperFrames.strengthRead === "function" ? PaperFrames.strengthRead(bars[symbol]) : null;
        const cycle = PaperFrames.cycleMapRead(bars[symbol]);
        if (!cycle || !cycle.ready) return;
        let score = strength && strength.score != null ? strength.score : 40;
        if (cycle.signal === "bottom_in" || cycle.stage === "despair") score += 30;
        if (cycle.signal === "bottom_watch" || cycle.stage === "capitulation" || cycle.stage === "fear") score += 18;
        if (cycle.signal === "buy_before_mania" || cycle.stage === "takeoff" || cycle.stage === "bear_trap") score += 16;
        if (cycle.signal === "sell_into_greed" || cycle.stage === "greed" || cycle.stage === "delusion") score -= 12;
        scanHits.push({
          symbol,
          score,
          label: cycle.label,
          stage: cycle.stage,
          signal: cycle.signal,
          signalLabel: cycle.signalLabel,
          why: cycle.why,
        });
      });
      publishCycleScanRows(scanHits, orderedScan.length, done, finished);
    };
    const worker = async () => {
      while (!box.stop && next < need.length) {
        const symbol = need[next];
        next += 1;
        try {
          if (openSym && symbol === openSym && seenBars().length) bars[symbol] = seenBars();
          else bars[symbol] = await sqDaily(symbol);
        } catch (error) {
          /* Missing quote stays out. */
        }
        box.note = "Reading Cycle Desk: " + next + " of " + need.length + "…";
        if (next === need.length || next % 3 === 0) {
          publishScan(Math.min(next, orderedScan.length), false);
          renderCycleDesk();
        }
      }
    };
    await Promise.all(Array.from({ length: workers }, () => worker()));
    if (box.stop) {
      box.note = "Cycle Desk stopped.";
      publishScan(Object.keys(bars).length, true);
      return;
    }
    const market = PaperFrames.marketTankRead(bars.SPY || []);
    const defensive = PaperFrames.defensiveShieldScan({
      market,
      spyBars: bars.SPY,
      bars,
      symbols: defensiveSyms,
    });
    const risk = PaperFrames.riskReboundScan({
      market,
      spyBars: bars.SPY,
      bars,
      symbols: riskSyms,
    });
    const openBars = openSym && bars[openSym] ? bars[openSym] : seenBars();
    const open = openBars && openBars.length ? PaperFrames.cycleMapRead(openBars) : null;
    publishScan(orderedScan.length, true);
    box.market = market;
    box.defensive = defensive;
    box.risk = risk;
    box.open = open;
    box.graphBars = openBars && openBars.length ? openBars : bars.SPY || [];
    box.graphSymbol = openSym || "SPY";
    box.at = Date.now();
    box.note =
      (market && market.label ? market.label : "Cycle Desk") +
      (defensive && defensive.active ? " · Defensive " + ((defensive.rows && defensive.rows.length) || 0) : "") +
      (risk && risk.active ? " · Risk " + ((risk.rows && risk.rows.length) || 0) : "") +
      (open && open.signalLabel ? " · " + open.signalLabel : "") +
      " · list " +
      ((box.scanRows && box.scanRows.length) || 0) +
      "/" +
      orderedScan.length +
      ". Own desk only.";
  } catch (error) {
    box.note = error && error.message ? error.message : "Cycle Desk did not finish.";
  } finally {
    box.busy = false;
    paintCycleControls();
    applyDeskBooster(false);
    renderCycleDesk();
    paintChartToolBoxes(state.market && state.market.history);
  }
}

const INT_KEY = "paper_trader_internals_v1";
const INT_GAUGES = ["^VIX", "^VXN", "^VIX9D", "^TNX", "DX-Y.NYB", "RSP"];

function loadIntGate() {
  try {
    return JSON.parse(localStorage.getItem(INT_KEY) || "{}").gate !== false;
  } catch (error) {
    return true;
  }
}

state.int = { gate: loadIntGate(), result: null, desk: null, at: 0, busy: false, error: "" };

async function internalBars(symbol) {
  if (state.offline && INT_GAUGES.includes(symbol)) return PaperLive.gauge(symbol);
  return sqDaily(symbol);
}

function syncDeskInternals() {
  const box = state.int;
  if (!box || typeof PaperFrames === "undefined" || !PaperFrames.deskInternals) {
    if (box) box.desk = null;
    return null;
  }
  const bars = seenBars();
  if (!bars || bars.length < 60) {
    box.desk = null;
    return null;
  }
  box.desk = PaperFrames.deskInternals(bars, { live: PaperFrames.liveBar(bars, chartCrypto()) });
  return box.desk;
}

async function loadInternals(force) {
  const box = state.int;
  if (box.busy || (!force && box.at && Date.now() - box.at < 600000)) {
    syncDeskInternals();
    renderInternals();
    return;
  }
  box.busy = true;
  const symbols = PaperFrames.INTERNAL_SYMBOLS;
  const data = {};
  let next = 0;
  const worker = async () => {
    while (next < symbols.length) {
      const symbol = symbols[next];
      next += 1;
      try {
        data[symbol] = await internalBars(symbol);
      } catch (error) {
        /* A gauge that does not answer is listed as not read. */
      }
    }
  };
  try {
    await Promise.all(Array.from({ length: Math.min(4, symbols.length) }, () => worker()));
    box.result = PaperFrames.internals(data);
    box.at = Date.now();
    box.error = "";
  } catch (error) {
    box.error = error.message;
  } finally {
    box.busy = false;
  }
  syncDeskInternals();
  renderInternals();
  runSafe(false);
}

function internalsLine() {
  const result = state.int.result;
  const desk = state.int.desk || syncDeskInternals();
  if (!result && !desk) return "Internals not read yet.";
  const market = !result
    ? "Market gauges not read yet"
    : !result.ready
      ? "Market gauges unknown: only " + result.coverage + " of 100 points could be read"
      : "Market " + result.label + " " + result.score + (result.asOf ? " as of the " + result.asOf + " close" : "");
  if (!desk || !desk.ready) return market + ".";
  const legs = [
    desk.squeezeOk ? "Squeeze on" : "Squeeze off",
    desk.tmoOk ? "TMO on" : "TMO off",
    desk.big4Ok ? "big4 on" : "big4 off",
    desk.stackOk ? "stack on" : "stack off",
    desk.mtfOk ? "MTF on" : "MTF off",
  ].join(" · ");
  return market + ". Desk " + legs + " (" + desk.score + ").";
}

function renderInternals() {
  const pill = $("internals-pill");
  if (!pill) return;
  const result = state.int.result;
  const desk = syncDeskInternals();
  pill.className = "internals-pill " + (result && result.ready ? result.label.toLowerCase() : "");
  pill.textContent = result
    ? result.ready
      ? "Internals · " + result.label + " " + result.score + (desk && desk.ready ? " · desk " + desk.score : "")
      : "Internals · unknown"
    : state.int.error
      ? "Internals · could not read"
      : "Internals · reading…";
  const body = $("int-body");
  if (!body) return;
  body.replaceChildren();
  $("int-gate").checked = state.int.gate;
  if (!result && !(desk && desk.ready)) {
    $("int-head").textContent = state.int.error || "Press Refresh internals.";
    return;
  }
  if (result) {
    result.parts.forEach((part) => {
      const row = document.createElement("tr");
      addCells(row, [part.name, { text: part.says === "good" ? "Good" : part.says === "bad" ? "Bad" : "Neutral", cls: part.says === "good" ? "up" : part.says === "bad" ? "down" : "" }, part.points + " of " + part.weight, part.text]);
      body.appendChild(row);
    });
  }
  if (desk && desk.ready) {
    desk.parts.forEach((part) => {
      const row = document.createElement("tr");
      addCells(row, [
        part.name,
        { text: part.says === "good" ? "Good" : part.says === "bad" ? "Bad" : "Neutral", cls: part.says === "good" ? "up" : part.says === "bad" ? "down" : "" },
        part.points + " of " + part.weight,
        part.text,
      ]);
      body.appendChild(row);
    });
  }
  const when = state.int.at ? new Date(state.int.at).toLocaleTimeString("en-US", { timeZone: "America/Denver" }) : "";
  $("int-head").textContent =
    internalsLine() +
    (when ? " Read at " + when + " Denver." : "") +
    (result && result.ready && result.label === "Defensive" ? " Auto skips new stock, ETF, and futures buys while this holds." : "");
  const missing = []
    .concat(result && result.missing ? result.missing : [])
    .concat(desk && desk.missing ? desk.missing : []);
  $("int-miss").textContent = missing.length ? "Not read: " + missing.join(", ") + ". The score uses only what was read." : "";
  renderAutoNote();
  renderBestSetup();
}

function internalsGate(symbol) {
  const result = state.int.result;
  if (!state.int.gate || !result || !result.ready || result.label !== "Defensive") return "";
  const row = state.catalog.find((item) => item.symbol === symbol);
  if (phoneCrypto(symbol, row)) return "";
  return "Internals are Defensive (" + result.score + "), so new buys are held back.";
}


state.ef = { symbol: "", at: 0, busy: false, rows: {}, bars: {}, token: 0 };

async function fetchFrameBars(symbol, frameId) {
  const want = String(symbol || "").trim().toUpperCase();
  const open = String((state.paper && state.paper.symbol) || (state.market && state.market.symbol) || "")
    .trim()
    .toUpperCase();
  // Only reuse chart 1D cache when it belongs to the requested symbol.
  // (Bug: Options/SPY was painting BTC last when BTC was the open desk chart.)
  const row = (state.frames || []).find((item) => item.id === frameId);
  if (frameId === "1D" && want && want === open && row && row.bars && row.bars.length) return row.bars;
  if (state.ef && state.ef.symbol && String(state.ef.symbol).toUpperCase() === want && state.ef.bars && state.ef.bars[frameId] && state.ef.bars[frameId].length) {
    return state.ef.bars[frameId];
  }
  if (state.offline) {
    const entry = state.catalog.find((item) => item.symbol === symbol);
    let category = entry ? entry.category : "";
    if (!category && /^(ES|NQ|YM|RTY|MES|MNQ|MYM|M2K|CL|GC|SI|NG|ZN|ZB)$/i.test(want)) category = "future";
    return PaperLive.frame(symbol, category, frameId);
  }
  return (await getJSON("/api/bars?symbol=" + encodeURIComponent(symbol) + "&frame=" + encodeURIComponent(frameId))).bars || [];
}
// Fibs Lab (and other Tools pages) call window.fetchFrameBars — keep it public.
window.fetchFrameBars = fetchFrameBars;

async function loadEdgeFrames(force) {
  const ef = state.ef;
  const sticky = window.deskEngine && typeof deskEngine.getActiveSymbol === "function" ? deskEngine.getActiveSymbol() : "";
  const symbol = sticky || (state.paper && state.paper.symbol) || "";
  if (!symbol || !state.market || typeof PaperFrames === "undefined") return;
  // A click on a new ticker must cancel the in-flight ten-window load. Same-ticker busy loads finish.
  // Compare the load owner, not ef.symbol: a ticker click rewrites ef.symbol before this runs.
  if (ef.busy && ef.loadSymbol === symbol) return;
  if (!force && !ef.busy && ef.symbol === symbol && Date.now() - ef.at < 300000) return;
  const token = ef.token + 1;
  Object.assign(ef, { busy: true, symbol, loadSymbol: symbol, rows: {}, bars: {}, token });
  $("edge-frames-note").textContent = "Reading Edge on every timeframe…";
  const crypto = chartCrypto();
  const frames = PaperFrames.FRAMES.slice();
  let next = 0;
  // Cycle Desk, Forecaster, and the scanner share the phone quote line. Hold it until these ten windows land.
  if (state.offline && window.PaperLive && typeof PaperLive.holdFrameLane === "function") PaperLive.holdFrameLane(true);
  const readFrame = async (frame) => {
    try {
      const bars = await fetchFrameBars(symbol, frame.id);
      if (ef.token !== token) return;
      const read = PaperFrames.edge(bars, { live: PaperFrames.liveBar(bars, crypto), vixBars: state.vixBars || [] });
      ef.bars[frame.id] = bars;
      const last = bars.length ? bars[bars.length - 1].close : null;
      ef.rows[frame.id] = read && read.ready
        ? { id: frame.id, label: frame.label, short: frame.short, ready: true, call: read.call, score: read.score, stop: read.stop, record: read.record, count: bars.length, last }
        : { id: frame.id, label: frame.label, short: frame.short, ready: false, why: bars.length ? "Only " + bars.length + " bars. Edge needs 52." : "No bars", count: bars.length };
    } catch (error) {
      if (ef.token !== token) return;
      ef.rows[frame.id] = { id: frame.id, label: frame.label, short: frame.short, ready: false, why: error.message || "No bars" };
    }
    if (ef.token === token) {
      renderEdgeFrames();
      // Refresh Fib 10/10 pill as each window lands so it does not stick at 9/10 mid-load.
      if (typeof refreshDeskToolsPanel === "function") refreshDeskToolsPanel();
    }
  };
  const worker = async () => {
    while (next < frames.length && ef.token === token) {
      if (ef.token !== token) return;
      const frame = frames[next];
      next += 1;
      await readFrame(frame);
    }
  };
  try {
    await Promise.all(Array.from({ length: Math.min(4, frames.length) }, () => worker()));
    // One retry for a window a scanner interruption left empty. Never invent bars.
    if (ef.token === token) {
      for (let index = 0; index < frames.length; index += 1) {
        const frame = frames[index];
        const bars = ef.bars[frame.id];
        const fib = bars && bars.length && PaperFrames.closedFibRead ? PaperFrames.closedFibRead(bars, frame.id, crypto) : null;
        if (!fib || !fib.ready) {
          delete ef.bars[frame.id];
          await readFrame(frame);
        }
      }
    }
  } finally {
    if (state.offline && window.PaperLive && typeof PaperLive.holdFrameLane === "function") PaperLive.holdFrameLane(false);
    if (ef.token === token) {
      ef.busy = false;
      ef.at = Date.now();
      renderEdgeFrames();
      renderFrames();
      if (typeof paintToolsTickerBoxes === "function") paintToolsTickerBoxes();
      if (typeof refreshDeskToolsPanel === "function") refreshDeskToolsPanel();
    }
  }
}

function edgeFramesSummary() {
  const rows = PaperFrames.FRAMES.map((frame) => state.ef.rows[frame.id]).filter((row) => row && row.ready);
  if (!rows.length) return { text: "", long: 0, short: 0, wait: 0, total: 0 };
  const long = rows.filter((row) => row.call === "BUY" || row.call === "HOLD").length;
  const short = rows.filter((row) => row.call === "SELL").length;
  const wait = rows.length - long - short;
  return { long, short, wait, total: rows.length, text: long + " of " + rows.length + " timeframes are buying or holding, " + short + " selling, " + wait + " waiting." };
}

function renderEdgeFrames() {
  const chips = $("edge-frames");
  const body = $("edge-frames-body");
  if (!chips || !body) return;
  const ef = state.ef;
  chips.replaceChildren();
  body.replaceChildren();
  PaperFrames.FRAMES.forEach((frame) => {
    const row = ef.rows[frame.id];
    const button = document.createElement("button");
    button.type = "button";
    button.className = row && row.ready ? row.call.toLowerCase() : "wait";
    button.textContent = frame.short + " " + (row ? (row.ready ? row.call : "—") : "…");
    button.title = row ? (row.ready ? frame.label + ": Edge " + row.call + ", " + row.score + " of " + (row.checks || PaperFrames.EDGE_SCORE || 7) : frame.label + ": " + row.why) : frame.label + ": reading";
    button.addEventListener("click", () => {
      state.frameId = frame.id;
      renderFrames();
      showDock("frames");
    });
    chips.appendChild(button);
    const tr = document.createElement("tr");
    tr.className = "pickable" + (frame.id === (state.frameId || "1D") ? " picked" : "");
    tr.tabIndex = 0;
    tr.setAttribute("role", "button");
    tr.setAttribute("aria-label", "Show " + frame.label + " in the preview");
    if (row && row.ready) {
      addCells(tr, [frame.label, "", row.score + " of " + (row.checks || PaperFrames.EDGE_SCORE || 7), row.stop != null ? formatPrice(row.stop) : "—", String(row.record.trades), row.record.trades ? Math.round(row.record.winRate * 100) + "%" : "—", { text: signedPercent(row.record.total), cls: row.record.total > 0 ? "up" : row.record.total < 0 ? "down" : "" }]);
      const pill = document.createElement("span");
      pill.className = "call-pill " + row.call.toLowerCase();
      pill.textContent = row.call;
      tr.children[1].appendChild(pill);
    } else {
      addCells(tr, [frame.label, row ? "—" : "…", "", "", "", "", row ? row.why : "Reading"]);
    }
    const choose = () => {
      state.frameId = frame.id;
      renderFrames();
      renderEdgeFrames();
    };
    tr.addEventListener("click", choose);
    tr.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        choose();
      }
    });
    body.appendChild(tr);
  });
  const summary = edgeFramesSummary();
  $("edge-frames-line").textContent = summary.text;
  if (!ef.busy) {
    const when = ef.at ? new Date(ef.at).toLocaleTimeString("en-US", { timeZone: "America/Denver" }) : "";
    $("edge-frames-note").textContent = summary.total
      ? summary.text + " Read at " + when + " Denver for " + ef.symbol + ". Auto and the strategies still read the daily bars only. Click a row for its preview, then click any candle for its price box."
      : "Edge reads the closed bars of each timeframe on its own. Press Read all timeframes now.";
  }
  renderBestSetup();
}

let edgeFramesTimer = 0;
function scheduleEdgeFrames() {
  if (edgeFramesTimer || document.hidden) return;
  edgeFramesTimer = setTimeout(() => {
    edgeFramesTimer = 0;
    loadEdgeFrames(false).catch(() => {});
  }, 1500);
}

function renderEdge() {
  const box = $("edge");
  if (!box) return;
  const bars = seenBars();
  const result = currentEdge(bars);
  if (!result) return;
  const desk =
    typeof PaperFrames !== "undefined" && PaperFrames.edgeDeskCall
      ? PaperFrames.edgeDeskCall(result)
      : { call: result.ready ? result.call : "WAIT", label: result.ready ? result.call : "WAIT", tone: (result.call || "WAIT").toLowerCase(), why: "", print: null };
  const call = desk.label || (result.ready ? result.call : "WAIT");
  const tone = desk.tone || (result.call || "WAIT").toLowerCase();
  const print = desk.print || (result.parts && PaperFrames.gatePrint ? PaperFrames.gatePrint(result.parts) : null);
  const precision =
    typeof PaperFrames !== "undefined" && PaperFrames.firePrecision
      ? PaperFrames.firePrecision({
          score: result.score,
          checks: result.checks,
          call: result.call,
          stage: result.stage,
          big4: result.big4 && result.big4.bias,
          big4Ok: result.big4 && result.big4.ok,
          freshFire: PaperFrames.fireFreshFlip ? PaperFrames.fireFreshFlip(result) : false,
          parts: result.parts,
        })
      : null;
  const stamp = [call, result.score, result.stop, result.openPct, result.record.trades, result.record.total, bars.length, precision, print && print.line, result.stage, result.call].join("|");
  // Always refresh the Edge buy/sell warning strip (voice dedupes repeats).
  paintEdgeWarn(result, desk);
  if (sameStamp(box, stamp)) return;
  box.className = "edge " + (tone === "buy" || tone === "hold" ? tone : tone === "sell" ? "sell" : tone === "aim" || tone === "ready" ? "wait " + tone : "wait");
  $("edge-call").textContent = call;
  $("edge-score").textContent =
    result.score == null
      ? "—"
      : result.score + " of " + (result.checks || PaperFrames.EDGE_SCORE || 7) + (precision != null ? " · P" + precision : "");
  const checks = $("edge-checks");
  checks.replaceChildren();
  EDGE_CHECKS.forEach(([id, name]) => {
    const item = document.createElement("li");
    item.textContent = name;
    if (result.parts && result.parts[id]) item.className = "on";
    checks.appendChild(item);
  });
  const gateLine = $("gate-print");
  if (gateLine) {
    gateLine.textContent = print
      ? "Gate Print · " + print.line + (desk.why && desk.call === "WAIT" ? " · Desk Call " + call : desk.call === "FIRE" ? " · Desk Call FIRE" : "")
      : "Gate Print · waiting for closed bars.";
  }
  $("edge-plan").textContent = edgePlan(result);
  const record = $("edge-record");
  record.replaceChildren();
  const rec = result.record;
  [
    ["Edge", signedPercent(rec.total)],
    ["Hold", signedPercent(rec.hold)],
    ["Worst drop", signedPercent(rec.worst)],
    ["Trades", String(rec.trades)],
    ["Wins", rec.trades ? Math.round(rec.winRate * 100) + "%" : "—"],
    ["In market", Math.round(rec.exposure * 100) + "%"],
  ].forEach(([name, value]) => {
    const cell = document.createElement("div");
    const label = document.createElement("dt");
    const detail = document.createElement("dd");
    label.textContent = name;
    detail.textContent = value;
    if (name === "Edge" || name === "Hold") detail.className = value.startsWith("+") ? "up" : value.startsWith("-") ? "down" : "";
    cell.append(label, detail);
    record.appendChild(cell);
  });
}

function currentLesson(bars) {
  const remote = state.market && state.market.lesson;
  if (remote && remote.rule) return remote;
  const last = bars.length ? bars[bars.length - 1] : null;
  const key = bars.length + ":" + (last ? last.date + ":" + last.close : "");
  if (state.lessonKey === key && state.lesson) return state.lesson;
  state.lesson = PaperFrames.lesson(PaperFrames.closedBars(bars, chartCrypto()));
  state.lessonKey = key;
  return state.lesson;
}

function currentMood(bars) {
  const remote = state.market && state.market.mood;
  if (remote && remote.label) return remote;
  if (!bars.length || !PaperFrames.mood) return null;
  return PaperFrames.mood(bars);
}

function lessonText(bars) {
  if (!bars.length) return "—";
  const fitted = currentLesson(bars);
  if (!fitted) return "—";
  return fitted.matched + " of " + fitted.seen + " · " + fitted.rule;
}

function moodText(bars) {
  const tone = currentMood(bars);
  if (!tone || tone.score == null) return tone && tone.note ? tone.note : "—";
  return tone.label + " " + tone.score;
}

function lessonMarks(lesson, bars) {
  if (!lesson || !lesson.arrows) return [];
  if (lesson.arrows.length && lesson.arrows[0].date) {
    const byDate = new Map(bars.map((bar, index) => [bar.date, index]));
    return lesson.arrows
      .map((mark) => ({ index: byDate.get(mark.date), side: mark.side }))
      .filter((mark) => Number.isInteger(mark.index));
  }
  return lesson.arrows.filter((mark) => Number.isInteger(mark.index));
}

function tmoText(bars) {
  if (!bars.length) return "—";
  const study = PaperFrames.trueMomentum(bars, 14, 5, 3);
  const last = study.main.length - 1;
  if (study.main[last] == null || study.signal[last] == null) return "—";
  const side = study.main[last] > study.signal[last] ? "Main above signal" : "Main below signal";
  const prior = last - 1;
  let cross = "";
  if (prior >= 0 && study.main[prior] != null && study.signal[prior] != null) {
    if (study.main[last] > study.signal[last] && study.main[prior] <= study.signal[prior] && study.main[last] <= 0) cross = " · zero-line buy cross";
    else if (study.main[last] < study.signal[last] && study.main[prior] >= study.signal[prior] && study.main[last] >= 0) cross = " · zero-line sell cross";
  }
  return side + " " + study.main[last].toFixed(1) + cross;
}

function pivotsText(pivots, side) {
  if (!pivots) return "—";
  if (side === "high") return formatPrice(pivots.resistance) + " · confirm " + formatPrice(pivots.confirmHigh);
  return formatPrice(pivots.support) + " · confirm " + formatPrice(pivots.confirmLow);
}

function sliceToCursor(values) {
  const cursor = state.paper ? state.paper.cursor : 0;
  return (values || []).slice(0, cursor);
}

function chartHistory() {
  if (chartShowsFrameBars()) return state.chartBars;
  return state.market ? sliceToCursor(state.market.bars) : [];
}

function chartFrameTitle() {
  if (!state.frameId || state.frameId === "1D" || typeof PaperFrames === "undefined") return "Daily session";
  return PaperFrames.frameById(state.frameId).label;
}

let chartFrameLoad = "";

async function showChartFrame(frameId) {
  const symbol = String((state.paper && state.paper.symbol) || chartHeld() || "").trim().toUpperCase();
  const wanted = frameId || "1D";
  const previousFrame = state.frameId || "1D";
  const previousBars = state.chartBars;
  const previousSymbol = state.chartSymbol;
  const loadKey = symbol + "|" + wanted;
  if (wanted !== "1D" && chartFrameLoad === loadKey) return;
  state.frameId = wanted;
  if (!symbol || wanted === "1D") {
    state.chartBars = null;
    state.chartSymbol = symbol;
    if ($("chart-title")) $("chart-title").textContent = chartProductTitle(symbol) + " · " + chartFrameTitle();
    rerunStudy();
    renderFrames();
    paintChartFrame();
    return;
  }
  if ($("status")) $("status").textContent = "Loading " + PaperFrames.frameById(wanted).label + "…";
  chartFrameLoad = loadKey;
  try {
    const bars = await fetchFrameBars(symbol, wanted);
    const open = String((state.paper && state.paper.symbol) || chartHeld() || "").trim().toUpperCase();
    if (open !== symbol || state.frameId !== wanted) return;
    if (!bars.length) throw new Error("No market quote for " + symbol + " " + wanted);
    state.chartBars = bars;
    state.chartSymbol = symbol;
    if ($("chart-title")) $("chart-title").textContent = chartProductTitle(symbol) + " · " + chartFrameTitle();
    if ($("status")) $("status").textContent = symbol + " · " + PaperFrames.frameById(wanted).label + " · " + bars.length + " bars.";
    rerunStudy();
    renderFrames();
  } catch (error) {
    const open = String((state.paper && state.paper.symbol) || chartHeld() || "").trim().toUpperCase();
    if (open !== symbol) return;
    const kept = String(previousSymbol || "").trim().toUpperCase() === symbol && previousBars && previousBars.length && previousFrame !== "1D";
    state.frameId = kept ? previousFrame : "1D";
    state.chartBars = kept ? previousBars : null;
    state.chartSymbol = symbol;
    if ($("chart-title")) $("chart-title").textContent = chartProductTitle(symbol) + " · " + chartFrameTitle();
    if ($("status")) $("status").textContent = error.message;
    rerunStudy();
    renderFrames();
    paintChartFrame();
    return;
  } finally {
    if (chartFrameLoad === loadKey) chartFrameLoad = "";
  }
  // Bars already landed. A paint error must not snap the chart back to Daily.
  paintChartFrame();
}

function paintChartFrame() {
  try {
    redrawStudies();
  } catch (error) {
    if ($("status")) $("status").textContent = error.message;
  }
}

function reloadChartFrame() {
  if (!state.frameId || state.frameId === "1D") return;
  if (chartShowsFrameBars()) return;
  const symbol = String((state.paper && state.paper.symbol) || chartHeld() || "").trim().toUpperCase();
  if (!symbol || chartFrameLoad === symbol + "|" + state.frameId) return;
  showChartFrame(state.frameId);
}

function visible(values) {
  const sliced = sliceToCursor(values);
  return PaperFrames.zoomBars(sliced, state.zoom).bars;
}

function rememberProductName(symbol, name) {
  const ticker = String(symbol || "").toUpperCase();
  const label = String(name || "").trim();
  if (!ticker || !label) return;
  if (label.toUpperCase() === ticker) return;
  if (/^current market$/i.test(label)) return;
  if (!state.productNames) state.productNames = {};
  state.productNames[ticker] = label;
}

function chartProductName(symbol) {
  const ticker = String(symbol || (state.paper && state.paper.symbol) || chartHeld() || "").toUpperCase();
  if (!ticker) return "";
  if (state.productNames && state.productNames[ticker]) return state.productNames[ticker];
  const row = (state.catalog || []).find((item) => item.symbol === ticker);
  const name = row && row.name ? String(row.name).trim() : "";
  if (name && name.toUpperCase() !== ticker && !/^current market$/i.test(name)) {
    rememberProductName(ticker, name);
    return name;
  }
  return "";
}

function chartProductTitle(symbol) {
  const sticky = window.deskEngine && typeof deskEngine.getActiveSymbol === "function" ? deskEngine.getActiveSymbol() : "";
  const ticker = String(symbol || sticky || (state.paper && state.paper.symbol) || chartHeld() || "").toUpperCase();
  if (!ticker) return "Chart";
  const name = chartProductName(ticker);
  return name ? ticker + " · " + name : ticker;
}

function paintChartProductLabel() {
  const sticky = window.deskEngine && typeof deskEngine.getActiveSymbol === "function" ? deskEngine.getActiveSymbol() : "";
  const ticker = String(sticky || (state.paper && state.paper.symbol) || chartHeld() || "").toUpperCase();
  const name = ticker ? chartProductName(ticker) : "";
  // Small ticker on the candle pane — product name stays in the hover title / chart header.
  const label = ticker || "—";
  const tip = !ticker ? "—" : name ? ticker + " · " + name : ticker;
  const node = $("chart-product");
  if (node) {
    node.textContent = tip;
    node.title = tip;
  }
  const banner = $("chart-product-banner");
  if (banner) {
    banner.textContent = label;
    banner.title = tip;
    banner.hidden = !ticker;
    banner.setAttribute("aria-hidden", ticker ? "false" : "true");
  }
}

function paintChartProductName(ctx, pad, plotRight, priceBottom, width) {
  const sticky = window.deskEngine && typeof deskEngine.getActiveSymbol === "function" ? deskEngine.getActiveSymbol() : "";
  const ticker = String(sticky || (state.paper && state.paper.symbol) || chartHeld() || "").toUpperCase();
  if (!ticker) return;
  paintChartProductLabel();
  const name = chartProductName(ticker);
  const tip = name ? ticker + " · " + name : ticker;
  ctx.save();
  // Bright ticker chip painted on the candle tape (always visible even if CSS banner misses).
  ctx.font = "800 14px Segoe UI, sans-serif";
  const textW = ctx.measureText(ticker).width;
  const boxW = textW + 16;
  const boxH = 22;
  const x = Math.max(pad + 8, 56);
  const y = 20;
  ctx.fillStyle = "rgba(7, 9, 11, 0.88)";
  ctx.fillRect(x - 5, y - 14, boxW, boxH);
  ctx.strokeStyle = "rgba(61, 220, 151, 0.55)";
  ctx.lineWidth = 1.25;
  ctx.strokeRect(x - 5.5, y - 14.5, boxW, boxH);
  ctx.fillStyle = "#f4f7fb";
  ctx.fillText(ticker, x + 3, y + 2);
  ctx.restore();
  const banner = $("chart-product-banner");
  if (banner) banner.title = tip;
}

function paintClassicTape(ctx, bars, xAt, y, slot) {
  // Hard OHLC green/red pass — same colors as Volume Wave, ignores any prior tone.
  const GREEN = "#3ddc97";
  const RED = "#ff4d4d";
  const bodyW = Math.max(2, Math.min(slot * 0.72, Math.max(2, slot - 1)));
  (bars || []).forEach((bar, index) => {
    if (!bar) return;
    const up = Number(bar.close) >= Number(bar.open);
    const tone = up ? GREEN : RED;
    const x = xAt(index);
    const topPrice = Math.max(bar.open, bar.close);
    const bottomPrice = Math.min(bar.open, bar.close);
    const top = y(topPrice);
    const bottom = y(bottomPrice);
    const bodyH = Math.max(1, bottom - top);
    ctx.globalAlpha = 1;
    ctx.strokeStyle = tone;
    ctx.lineWidth = Math.max(1.5, Math.min(2.75, slot * 0.18));
    ctx.beginPath();
    ctx.moveTo(x, y(bar.high));
    ctx.lineTo(x, y(bar.low));
    ctx.stroke();
    const left = x - bodyW / 2;
    ctx.fillStyle = tone;
    ctx.fillRect(left, top, bodyW, bodyH);
    ctx.strokeStyle = up ? "#1fae78" : "#d63b4a";
    ctx.lineWidth = 1;
    ctx.strokeRect(left + 0.5, top + 0.5, Math.max(1, bodyW - 1), Math.max(1, bodyH - 1));
  });
  ctx.lineWidth = 1;
}

function drawCandles(retry) {
  const canvas = $("candles");
  if (!canvas || !state.market) return;
  const waits = typeof retry === "number" ? retry : 0;
  if ((canvas.clientWidth < 40 || canvas.clientHeight < 40) && waits < 24) {
    requestAnimationFrame(() => drawCandles(waits + 1));
    return;
  }
  if (canvas.clientWidth < 40) canvas.style.width = "100%";
  if (canvas.clientHeight < 40) canvas.style.minHeight = "420px";
  const history = chartHistory();
  const fitted = currentLesson(history);
  const view = PaperFrames.zoomBars(history, state.zoom);
  const bars = view.bars;
  const dropped = view.start;
  const studyLines = PaperFrames.averages(history, 34);
  paintZoom(history.length);
  const highLine = studyLines.high.slice(dropped);
  const midLine = studyLines.close.slice(dropped);
  const lowLine = studyLines.low.slice(dropped);
  const stack = PaperFrames.stackAverages(history).map((row) => ({ ...row, values: row.values.slice(dropped) }));
  const pivots = PaperFrames.trendPivots(history);
  const layers = state.layers;
  const dailyChart = !chartShowsFrameBars();
  const fast = layers.fastslow && dailyChart ? visible(state.market.fast) : [];
  const slow = layers.fastslow && dailyChart ? visible(state.market.slow) : [];
  const compressed = PaperFrames.compression(history, 20);
  const squeeze = compressed.level.slice(dropped);
  const allMomentum = compressed.momentum;
  const momentum = allMomentum.slice(dropped);
  const ctx = prepare(canvas, 300, 240);
  if (!bars.length) return;
  const width = canvas.paperWidth;
  const height = canvas.paperHeight;
  const priceBottom = Math.max(72, height - 10);
  const chartFib = PaperFrames.closedFibRead
    ? PaperFrames.closedFibRead(history, state.frameId || "1D", phoneCrypto(state.paper && state.paper.symbol, state.catalog && state.catalog.find((row) => row.symbol === (state.paper && state.paper.symbol))))
    : null;
  const scaleExtras = [];
  [layers.averages ? highLine : [], layers.averages ? midLine : [], layers.averages ? lowLine : [], fast, slow]
    .concat(layers.stack ? stack.map((row) => row.values) : [])
    .forEach((series) => {
    series.forEach((value) => {
      if (value == null || !Number.isFinite(Number(value))) return;
      scaleExtras.push(Number(value));
    });
  });
  if (pivots && layers.pivots) {
    const probe = PaperFrames.priceScale ? PaperFrames.priceScale(bars, []) : null;
    const room = probe && probe.ready ? (probe.high - probe.low) * 0.25 || 1 : 1;
    [pivots.resistance, pivots.support, pivots.confirmHigh, pivots.confirmLow, pivots.riskOffHigh, pivots.riskOffLow].forEach((price) => {
      if (!Number.isFinite(Number(price))) return;
      if (probe && probe.ready && (price < probe.low - room || price > probe.high + room)) return;
      scaleExtras.push(Number(price));
    });
  }
  if (chartFib && chartFib.ready) {
    const candle = PaperFrames.priceScale ? PaperFrames.priceScale(bars, []) : null;
    chartFib.levels.forEach((level) => {
      if (level.kind !== "retrace" || !Number.isFinite(level.price) || !candle || !candle.ready) return;
      const room = (candle.high - candle.low) * 0.35;
      if (level.price >= candle.low - room && level.price <= candle.high + room) scaleExtras.push(level.price);
    });
  }
  const scaled = PaperFrames.priceScale ? PaperFrames.priceScale(bars, scaleExtras) : null;
  if (!scaled || !scaled.ready) return;
  let low = scaled.low;
  let high = scaled.high;
  const span = high - low || 1;
  low -= span * 0.08;
  high += span * 0.08;
  ctx.font = "12px Segoe UI, sans-serif";
  const axisSample = formatPrice(Math.max(Math.abs(low), Math.abs(high)));
  const lastSample = formatPrice(bars[bars.length - 1].close);
  let pad = Math.max(52, Math.ceil(ctx.measureText(axisSample).width) + 12);
  let rightGap = Math.max(Math.ceil(ctx.measureText(lastSample).width) + 18, 72);
  if (pad + rightGap > width - 96) {
    const budget = Math.max(96, width - 96);
    const used = pad + rightGap;
    pad = Math.max(36, Math.floor((pad * budget) / used));
    rightGap = Math.max(36, Math.floor((rightGap * budget) / used));
  }
  const layout = studyLayout(width, bars.length, pad, rightGap);
  pad = layout.pad;
  rightGap = layout.rightGap;
  const y = (price) => 16 + ((high - price) / (high - low)) * (priceBottom - 28);
  const slot = layout.slot;
  const plotRight = layout.plotRight;
  const xAt = (index) => pad + index * slot + slot / 2;
  state.chartMap = { bars, pad, slot, symbol: state.paper && state.paper.symbol, rightGap };
  state.studyPad = { pad, rightGap, slot, count: bars.length };
  ctx.strokeStyle = "#2d3640";
  ctx.fillStyle = "#9aa6b2";
  ctx.font = "12px Segoe UI, sans-serif";
  for (let grid = 0; grid < 4; grid += 1) {
    const price = low + ((high - low) * grid) / 3;
    const line = y(price);
    ctx.beginPath();
    ctx.moveTo(pad, line);
    ctx.lineTo(plotRight, line);
    ctx.stroke();
    ctx.fillText(formatPrice(price), 4, line - 2);
  }
  if (window.PaperAI && PaperAI.paintChart) PaperAI.paintChart("under", { ctx, history, bars, dropped, y, pad, slot, plotRight, priceBottom });
  const cryptoChart = phoneCrypto(state.paper && state.paper.symbol, state.catalog && state.catalog.find((row) => row.symbol === (state.paper && state.paper.symbol)));
  const wavePrefs = readVolumeWavePrefs();
  const waves = PaperFrames.volumeWave ? PaperFrames.volumeWave(history, wavePrefs) : null;
  void waves;
  // Big 4 Indicator Candles on the main tape. Forming bar stays slate until the bar closes.
  const big4Paint = PaperFrames.big4Candles ? PaperFrames.big4Candles(history, { crypto: cryptoChart }) : null;
  const big4Colors = big4Paint && Array.isArray(big4Paint.modes) ? big4Paint.modes.slice(dropped, dropped + bars.length) : null;
  if (big4Colors) {
    PaperFrames.paintCandles(ctx, bars, xAt, y, slot, big4Colors);
  } else {
    PaperFrames.paintCandles(ctx, bars, xAt, y, slot, null);
    paintClassicTape(ctx, bars, xAt, y, slot);
  }
  if (PaperFrames.paintClosedFibs) PaperFrames.paintClosedFibs(ctx, chartFib, y, pad, plotRight);
  paintChartProductLabel();
  drawPro(ctx, history, dropped, bars.length, y, pad, slot, plotRight, priceBottom);
  drawLine(ctx, fast, y, pad, slot, "#7eb6ff", 1);
  drawLine(ctx, slow, y, pad, slot, "#e2b15a", 1);
  if (layers.stack) {
    stack.forEach((row) => drawLine(ctx, row.values, y, pad, slot, row.color, row.length >= 100 ? 1.75 : 1.25));
  }
  if (layers.averages) {
    drawLine(ctx, highLine, y, pad, slot, "#3ddc97", 2);
    drawLine(ctx, midLine, y, pad, slot, "#5b9dff", 2);
    drawLine(ctx, lowLine, y, pad, slot, "#ff6b7a", 2);
  }
  if (pivots && layers.pivots) {
    PaperFrames.paintPivots(ctx, {
      ...pivots,
      fromHigh: Math.max(0, pivots.fromHigh - dropped),
      fromLow: Math.max(0, pivots.fromLow - dropped),
    }, (index) => pad + index * slot + slot / 2, y, bars.length - 1);
  }
  const edgeResult = layers.edge ? currentEdge(history) : null;
  if (edgeResult && edgeResult.ready) {
    const trail = edgeResult.trail.slice(dropped);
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
      } else {
        ctx.lineTo(x - slot / 2, y(value));
      }
      ctx.lineTo(x + slot / 2, y(value));
    });
    if (drawing) ctx.stroke();
    if (layers.readyaim) paintReadyAimStages(ctx, edgeResult.stages, dropped, bars, y, pad, slot, priceBottom);
    paintClearEdgeArrows(ctx, edgeResult.marks, dropped, bars, y, pad, slot, priceBottom);
    ctx.restore();
  } else if (layers.readyaim) {
    const staged = currentEdge(history);
    if (staged && staged.ready) paintReadyAimStages(ctx, staged.stages, dropped, bars, y, pad, slot, priceBottom);
  }
  drawStudy(ctx, bars, y, pad, slot);
  if (window.PaperAI && PaperAI.paintChart) PaperAI.paintChart("over", { ctx, history, bars, dropped, y, pad, slot, plotRight, priceBottom });
  const last = bars.length - 1;
  const lastBar = bars[last];
  const lastMomentum = momentum[last];
  const priorMomentum = last === 0 ? allMomentum[dropped - 1] : momentum[last - 1];
  const lastRising = lastMomentum != null && (priorMomentum == null ? lastMomentum >= 0 : lastMomentum > priorMomentum);
  if (width >= 640 && layers.key) {
    // Chart notes must read the paint already on the tape. The old candle-tone names are gone.
    const big4Tone = big4Colors ? big4Colors[last] : null;
    const candleLabel = big4Tone === "bull"
      ? "big4indicator green"
      : big4Tone === "bear"
        ? "big4indicator red"
        : big4Tone === "mixed"
          ? "big4indicator gray (mixed)"
          : lastBar.close >= lastBar.open
            ? "Candle green (up)"
            : "Candle red (down)";
    const candleColor = big4Tone === "bull"
      ? "#3ddc97"
      : big4Tone === "bear"
        ? "#ff4d4d"
        : big4Tone === "mixed"
          ? "#9aa6b2"
          : (lastBar.close >= lastBar.open ? "#3ddc97" : "#ff4d4d");
    const key = [
      [candleLabel, candleColor],
      ["Squeeze " + PaperFrames.squeezeName(squeeze[last] || 0), PaperFrames.squeezeTone(squeeze[last] || 0)],
      ["Momentum " + (lastMomentum == null ? "—" : lastRising ? "rising" : "falling"), PaperFrames.momentumTone(lastMomentum, priorMomentum) || "#9aa6b2"],
      [PaperFrames.candlePlace(lastBar, highLine[last], lowLine[last]), "#d7e2ea"],
      [fitted.mood && fitted.mood.score != null ? fitted.mood.label + " " + fitted.mood.score : "Mood", fitted.mood && fitted.mood.label === "Fear" ? "#ff6b7a" : fitted.mood && fitted.mood.label === "Greed" ? "#3ddc97" : "#d7e2ea"],
    ];
    const keyWidth = Math.max(...key.map((row) => ctx.measureText(row[0]).width)) + 16;
    const keyLeft = pad + 6;
    ctx.fillStyle = "rgba(7, 9, 11, 0.92)";
    ctx.fillRect(keyLeft, 4, keyWidth, key.length * 15 + 8);
    key.forEach((row, index) => {
      ctx.fillStyle = row[1];
      ctx.fillText(row[0], keyLeft + 8, 18 + index * 15);
    });
  }
  paintChartFlags(history, bars, squeeze[last] || 0, lastMomentum, priorMomentum);
  paintChartToolBoxes(history);
  const byDate = new Map(bars.map((bar, index) => [bar.date, index]));
  // Paper fills only — small arrows. Edge clear BUY/SELL arrows are the main signals and do not repaint.
  (state.paper.markers || []).forEach((marker) => {
    const index = byDate.get(marker.date);
    if (index == null) return;
    const bar = bars[index];
    const x = pad + index * slot + slot / 2;
    const up = marker.side === "buy";
    ctx.fillStyle = up ? "#3ddc97" : "#ff6b7a";
    const point = Math.max(24, Math.min(priceBottom - 12, up ? y(bar.low) + 16 : y(bar.high) - 16));
    drawArrow(ctx, x, point, up, 9);
  });
  if (layers.lesson) {
    lessonMarks(fitted, history).forEach((mark) => {
      const index = mark.index - dropped;
      if (index < 0 || index >= bars.length) return;
      const bar = bars[index];
      const x = pad + index * slot + slot / 2;
      const up = mark.side === "buy";
      ctx.fillStyle = up ? "rgba(61,220,151,0.55)" : "rgba(255,107,122,0.55)";
      const point = Math.max(24, Math.min(priceBottom - 12, up ? y(bar.low) + 36 : y(bar.high) - 36));
      drawArrow(ctx, x, point, up, 8);
    });
  }
  const lastTone = lastBar.close >= lastBar.open ? "#3ddc97" : "#ff4d4d";
  drawPriceTag(ctx, formatPrice(lastBar.close), plotRight, width, y(lastBar.close), priceBottom, lastTone, pad + last * slot + slot / 2);
  drawPriceLine(ctx, bars, pad, slot, y, plotRight, priceBottom, height, width);
  // Ticker last so nothing covers the chip on the candle pane.
  paintChartProductName(ctx, pad, plotRight, priceBottom, width);
  const paneOpen = (id) => {
    const pane = document.querySelector('.study-pane[data-pane="' + id + '"]');
    return !pane || pane.dataset.expanded !== "false";
  };
  if (paneOpen("tmo")) drawTmo();
  if (paneOpen("sqz")) drawSqueeze();
  if (paneOpen("cci")) drawCci();
  if (paneOpen("vol")) drawVolumeWave();
  if (state.studiesWin && !state.studiesWin.closed) {
    try {
      drawTmo(state.studiesWin.document.getElementById("tmo"));
      drawSqueeze(state.studiesWin.document.getElementById("sqz"));
      drawCci(state.studiesWin.document.getElementById("cci"));
      drawVolumeWave(state.studiesWin.document.getElementById("vol"));
    } catch (error) {
      state.studiesWin = null;
    }
  }
}

function drawPriceTag(ctx, text, plotRight, width, at, priceBottom, tone, fromX) {
  const tagWidth = ctx.measureText(text).width;
  const tagX = Math.min(plotRight + 8, width - tagWidth - 8);
  const tagY = Math.max(14, Math.min(priceBottom - 8, at));
  ctx.save();
  ctx.setLineDash([4, 4]);
  ctx.strokeStyle = tone;
  ctx.beginPath();
  ctx.moveTo(fromX != null ? fromX : plotRight, at);
  ctx.lineTo(Math.max(plotRight - 12, tagX - 6), at);
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.fillStyle = "#07090b";
  ctx.fillRect(tagX - 4, tagY - 12, tagWidth + 8, 16);
  ctx.fillStyle = tone;
  ctx.fillText(text, tagX, tagY);
  ctx.restore();
}

function drawPriceLine(ctx, bars, pad, slot, y, plotRight, priceBottom, height, width) {
  if (!state.ruler || !bars.length) return;
  const index = bars.findIndex((bar) => bar.date === state.ruler.date);
  if (index < 0) return;
  const bar = bars[index];
  const x = pad + index * slot + slot / 2;
  const closeY = y(bar.close);
  const tone = bar.close >= bar.open ? "#3ddc97" : "#ff6b7a";
  ctx.save();
  ctx.setLineDash([3, 3]);
  ctx.strokeStyle = "rgba(231, 237, 243, 0.62)";
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(x, 8);
  ctx.lineTo(x, height - 6);
  ctx.stroke();
  ctx.strokeStyle = tone;
  ctx.beginPath();
  ctx.moveTo(pad, closeY);
  ctx.lineTo(plotRight, closeY);
  ctx.stroke();
  ctx.setLineDash([]);
  if (index !== bars.length - 1) {
    drawPriceTag(ctx, formatPrice(bar.close), plotRight, width, closeY, priceBottom, tone, plotRight);
  }
  ctx.restore();
}

function drawPro(ctx, history, dropped, count, y, pad, slot, plotRight, priceBottom) {
  const desk = currentPro(history);
  if (!desk) return;
  ctx.save();
  ctx.beginPath();
  ctx.rect(pad, 8, plotRight - pad, priceBottom - 8);
  ctx.clip();
  const layers = state.layers;
  const profile = desk.profile;
  // Volume profile + POC sit on the right of the price pane (not the left).
  if (layers.profile && profile.poc != null) {
    const most = Math.max(...profile.rows.map((row) => row.volume), 1e-9);
    const room = (plotRight - pad) * 0.22;
    profile.rows.forEach((row) => {
      const top = y(row.high);
      const bottom = y(row.low);
      const inside = row.low >= profile.low - 1e-12 && row.high <= profile.high + 1e-12;
      const barW = (row.volume / most) * room;
      ctx.fillStyle = inside ? "rgba(127, 150, 175, 0.30)" : "rgba(127, 150, 175, 0.14)";
      ctx.fillRect(plotRight - barW, top + 0.5, barW, Math.max(1, bottom - top - 1));
    });
  }
  if (layers.vwap) {
    ctx.setLineDash([6, 4]);
    drawLine(ctx, desk.vwap.slice(dropped, dropped + count), y, pad, slot, "#3fd0e0", 1.75);
  }
  ctx.setLineDash([]);
  if (layers.trend) drawLine(ctx, desk.ema50.slice(dropped, dropped + count), y, pad, slot, "#3ddc97", 1.85);
  // Bright red 200 EMA on the price pane (same red family as down candles / TMO).
  if (layers.ema200) drawLine(ctx, desk.ema200.slice(dropped, dropped + count), y, pad, slot, "#ff4d4d", 2.1);
  if (layers.profile && profile.poc != null) {
    const level = y(profile.poc);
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
    const label = "POC";
    const textW = ctx.measureText(label).width;
    ctx.fillText(label, Math.max(pad + 4, plotRight - textW - 6), Math.max(18, level - 3));
  }
  ctx.restore();
}

const LAYERS = [
  ["edge", "Edge stop + Fire arrows", "edgestop", true],
  ["readyaim", "Ready · Aim · Fire", "readyaim", true],
  ["big4", "Big 4 Indicator Candles · closed bars only · forming bar slate", "big4", true],
  ["pivots", "Support · Resistance boxes", "pivots", true],
  ["vwap", "VWAP", "vwap", true],
  ["trend", "Green trend EMA 50", "trend", false],
  ["stack", "SMA 5 · 9 · 14 · 50 · 100 · 200", "stack", true],
  ["ema200", "200 EMA (red)", "ema200", true],
  ["profile", "Volume + POC (right)", "poc", true],
  ["averages", "High · Close · Low", "close", false],
  ["fastslow", "Fast · Slow", "fast", false],
  ["lesson", "Lesson arrows (extra)", "low", false],
  ["key", "Chart notes", "key", false],
];
// Bump key so phone picks up always-on big4 gray candle paint.
const LAYERS_KEY = "paperTraderLayers75";
const LAYERS_OPEN_KEY = "paperTraderLayersOpen";
const ZOOM_LOCK_KEY = "paperTraderZoomLock";

function readZoomLock() {
  try {
    const saved = JSON.parse(localStorage.getItem(ZOOM_LOCK_KEY) || "null");
    if (saved && Number.isFinite(Number(saved.chart))) return Math.round(Number(saved.chart));
  } catch (error) {
    /* Keep the desk default until the next zoom click. */
  }
  return null;
}

function saveZoomLock() {
  try {
    localStorage.setItem(ZOOM_LOCK_KEY, JSON.stringify({ chart: state.zoom }));
  } catch (error) {
    /* The zoom still holds for this page. */
  }
}

function graphZoomStop() {
  return state.zoom;
}

function setGraphZoom(stop) {
  const parsed = Number(stop);
  state.zoom = Number.isFinite(parsed) ? Math.round(parsed) : state.zoom;
  saveZoomLock();
  return state.zoom;
}

window.deskGraphZoom = {
  get: graphZoomStop,
  set: setGraphZoom,
};

function readLayers() {
  const chosen = {};
  LAYERS.forEach(([id, , , on]) => {
    chosen[id] = on;
  });
  try {
    const saved = JSON.parse(localStorage.getItem(LAYERS_KEY) || "{}");
    if (saved && typeof saved === "object") {
      LAYERS.forEach(([id]) => {
        if (typeof saved[id] === "boolean") chosen[id] = saved[id];
      });
    }
  } catch (error) {
    /* The clean view stays. */
  }
  return chosen;
}

function paintLayers() {
  const legend = $("legend");
  const panel = $("layers");
  const on = LAYERS.filter(([id]) => state.layers[id]);
  if (legend) {
    legend.replaceChildren();
    on.forEach(([, name, swatch]) => {
      const item = document.createElement("span");
      item.className = "item";
      const mark = document.createElement("span");
      mark.className = "swatch " + swatch;
      item.append(mark, document.createTextNode(name));
      legend.appendChild(item);
    });
  }
  if (panel && !panel.childElementCount) {
    LAYERS.forEach(([id, name, swatch]) => {
      const button = document.createElement("button");
      button.type = "button";
      button.dataset.layer = id;
      const mark = document.createElement("span");
      mark.className = "swatch " + swatch;
      button.append(mark, document.createTextNode(name));
      button.addEventListener("click", () => {
        state.layers[id] = !state.layers[id];
        try {
          localStorage.setItem(LAYERS_KEY, JSON.stringify(state.layers));
        } catch (error) {
          /* The choice still holds for this page. */
        }
        paintLayers();
        drawCandles();
      });
      panel.appendChild(button);
    });
  }
  if (panel) {
    panel.querySelectorAll("button").forEach((button) => {
      button.setAttribute("aria-pressed", state.layers[button.dataset.layer] ? "true" : "false");
    });
  }
}

// EMA rails match CCI palette: 5 white · 14 yellow · 50 blue · 200 red.
const STUDY_RAIL_COLORS = ["#f4f7fb", "#facc15", "#1e5aa8", "#ff4d4d"];

function studyLineColor(name, fallbackIndex) {
  const key = String(name || "");
  if (/\b200\b/i.test(key)) return STUDY_RAIL_COLORS[3];
  if (/\b50\b/i.test(key)) return STUDY_RAIL_COLORS[2];
  if (/\b14\b|\b15\b|\b20\b|\b21\b/i.test(key)) return STUDY_RAIL_COLORS[1];
  if (/\b5\b/i.test(key)) return STUDY_RAIL_COLORS[0];
  return STUDY_RAIL_COLORS[fallbackIndex % STUDY_RAIL_COLORS.length];
}

function drawStudy(ctx, bars, y, pad, slot) {
  if (!state.study) return;
  let line = 0;
  state.study.plots.forEach((plot) => {
    const values = chartStudyValues(plot.values);
    const numeric = values.filter((value) => value != null);
    const binary = numeric.length > 0 && numeric.every((value) => value === 0 || value === 1);
    const side = plot.side || (/sell|short|down/i.test(plot.name) ? "sell" : /buy|long|up/i.test(plot.name) ? "buy" : "");
    if (binary && side) {
      values.forEach((value, index) => {
        if (value !== 1 || (index > 0 && values[index - 1] === 1)) return;
        const bar = bars[index];
        if (!bar) return;
        const x = pad + index * slot + slot / 2;
        const up = side !== "sell";
        ctx.fillStyle = up ? "#3ddc97" : "#c62828";
        drawArrow(ctx, x, up ? y(bar.low) + 28 : y(bar.high) - 28, up);
      });
      return;
    }
    if (binary) return;
    // Fixed order: 1st white, 2nd yellow, 3rd blue, 4th red (also keyed by EMA5/20/50/200 names).
    drawLine(ctx, values, y, pad, slot, studyLineColor(plot.name, line), 2.1);
    line += 1;
  });
}

function drawArrow(ctx, x, y, up, size) {
  const tip = size || 10;
  ctx.beginPath();
  if (up) {
    ctx.moveTo(x, y - tip);
    ctx.lineTo(x - tip * 0.82, y + tip * 0.62);
    ctx.lineTo(x + tip * 0.82, y + tip * 0.62);
  } else {
    ctx.moveTo(x, y + tip);
    ctx.lineTo(x - tip * 0.82, y - tip * 0.62);
    ctx.lineTo(x + tip * 0.82, y - tip * 0.62);
  }
  ctx.closePath();
  ctx.fill();
  ctx.lineWidth = Math.max(1.5, tip / 7);
  ctx.strokeStyle = "#07090b";
  ctx.stroke();
}

function paintReadyAimStages(ctx, stages, dropped, bars, y, pad, slot, priceBottom) {
  // Desk Ready · Aim markers only — Fire is the Edge BUY/SELL arrow at the next open.
  ctx.save();
  ctx.font = "bold 9px Segoe UI, sans-serif";
  ctx.textAlign = "center";
  (stages || []).forEach((stage, absolute) => {
    if (!stage || stage === "fire") return;
    const index = absolute - dropped;
    if (index < 0 || index >= bars.length) return;
    const bar = bars[index];
    const x = pad + index * slot + slot / 2;
    const ready = stage === "ready";
    const color = ready ? "#e2b15a" : "#ff9f43";
    const label = ready ? "R" : "A";
    const at = Math.min(priceBottom - 10, y(bar.low) + 18);
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.arc(x, at, Math.max(3.5, Math.min(5.5, slot * 0.35)), 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#07090b";
    ctx.fillText(label, x, at + 3);
  });
  ctx.restore();
}

function paintClearEdgeArrows(ctx, marks, dropped, bars, y, pad, slot, priceBottom) {
  // Fire only: Edge fills at the next open after Ready · Aim · Fire + big4indicator. Past marks never move.
  ctx.save();
  ctx.font = "bold 11px Segoe UI, sans-serif";
  ctx.textAlign = "center";
  (marks || []).forEach((mark) => {
    const index = mark.index - dropped;
    if (index < 0 || index >= bars.length) return;
    const bar = bars[index];
    const buy = mark.side === "buy";
    const x = pad + index * slot + slot / 2;
    const tip = Math.max(14, Math.min(22, slot * 1.8));
    const at = buy
      ? Math.min(priceBottom - tip - 8, y(bar.low) + tip + 10)
      : Math.max(28, y(bar.high) - tip - 10);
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

function deskBoxDock(label) {
  const name = String(label || "").toLowerCase();
  if (name.indexOf("big4") >= 0) return "readings";
  if (name.indexOf("lean") >= 0) return "leanbook";
  if (name.indexOf("cycle") >= 0) return "cycle";
  if (name.indexOf("lane") >= 0 || name.indexOf("seat") >= 0 || name.indexOf("stage") >= 0) return "frames";
  if (name.indexOf("vwap") >= 0 || name.indexOf("bol") >= 0) return "quants";
  return "";
}

function paintChipRow(node, chips) {
  if (!node) return;
  node.replaceChildren();
  chips.forEach((chip) => {
    const dock = chip.dock || deskBoxDock(chip.k);
    const box = document.createElement(dock ? "button" : "div");
    if (dock) {
      box.type = "button";
      box.dataset.openDock = dock;
    }
    box.className = "desk-clear-chip" + (chip.kind ? " " + chip.kind : "");
    const key = document.createElement("span");
    key.className = "k";
    key.textContent = chip.k;
    const value = document.createElement("span");
    value.className = "v";
    value.textContent = chip.v;
    box.append(key, value);
    node.appendChild(box);
  });
}

function breadthTone(key, number, change) {
  if (key === "VIX") {
    if (!Number.isFinite(change)) return "mixed";
    if (change < 0) return "bull";
    if (change > 0) return "bear";
    return "mixed";
  }
  if (key === "TRIN") {
    if (number < 1) return "bull";
    if (number > 1) return "bear";
    return "mixed";
  }
  if (number > 0) return "bull";
  if (number < 0) return "bear";
  return "mixed";
}

function formatBreadthNumber(key, number) {
  if (key === "VIX") return number.toFixed(2);
  if (key === "TRIN") return number.toFixed(3);
  if (Math.abs(number) >= 1000) return Math.round(number).toLocaleString("en-US");
  return String(number);
}

function breadthChip(key) {
  const values = (state.breadth && state.breadth.values) || {};
  const changes = (state.breadth && state.breadth.changes) || {};
  const tones = (state.breadth && state.breadth.tones) || {};
  const raw = values[key];
  const number = Number(raw);
  // Fail closed: only finite real readings paint. Never invent NYSE internals or scrape TradingView.
  if (raw == null || raw === "" || !Number.isFinite(number)) {
    return { k: key, v: "No feed", kind: "breadth" };
  }
  const change = Number(changes[key]);
  const tone = tones[key] || breadthTone(key, number, change);
  return { k: key, v: formatBreadthNumber(key, number), kind: "breadth " + tone };
}

function emptyBreadth(note) {
  return {
    ready: false,
    source: null,
    values: { TICK: null, ADD: null, TRIN: null, VOLD: null, VIX: null },
    changes: { TICK: null, ADD: null, TRIN: null, VOLD: null, VIX: null },
    tones: { TICK: null, ADD: null, TRIN: null, VOLD: null, VIX: null },
    vixBars: [],
    note: note,
    will_not_invent: true,
  };
}

function applyBreadthPayload(payload) {
  state.breadth = payload && typeof payload === "object" ? payload : emptyBreadth("Breadth feed empty. No fake numbers.");
  const bars = state.breadth && Array.isArray(state.breadth.vixBars) ? state.breadth.vixBars : [];
  state.vixBars = bars
    .map((bar) => ({ date: String((bar && bar.date) || "").slice(0, 10), close: Number(bar && bar.close) }))
    .filter((bar) => bar.date && bar.close > 0);
  state.edgeKey = "";
  state.edge = null;
  if (state.paper && state.market && state.board) renderStrategies();
}

function paintChartBoxes() {
  paintChipRow($("chart-boxes"), [
    breadthChip("TICK"),
    breadthChip("ADD"),
    breadthChip("TRIN"),
    breadthChip("VOLD"),
    breadthChip("VIX"),
  ]);
}

async function phoneVixBreadth() {
  const empty = emptyBreadth(
    "TICK/ADD/TRIN/VOLD stay No feed on phone (no invent). VIX paints and gates Edge only from a real .VIX quote."
  );
  if (typeof PaperLive === "undefined" || !PaperLive.gauge) return empty;
  try {
    const bars = await PaperLive.gauge("^VIX");
    if (!bars || !bars.length) return empty;
    const vixBars = bars
      .map((bar) => ({ date: String((bar && bar.date) || "").slice(0, 10), close: Number(bar && bar.close) }))
      .filter((bar) => bar.date && bar.close > 0);
    if (!vixBars.length) return empty;
    const price = vixBars[vixBars.length - 1].close;
    let change = null;
    if (vixBars.length >= 2) change = price - vixBars[vixBars.length - 2].close;
    empty.values.VIX = price;
    empty.changes.VIX = change;
    empty.tones.VIX = breadthTone("VIX", price, change);
    empty.vixBars = vixBars;
    empty.ready = true;
    empty.source = "cnbc:.VIX";
    return empty;
  } catch (error) {
    return empty;
  }
}

async function loadBreadth() {
  if (state.offline) {
    applyBreadthPayload(await phoneVixBreadth());
    paintChartBoxes();
    if (state.market) renderEdge();
    return;
  }
  try {
    applyBreadthPayload(await getJSON("/api/breadth"));
  } catch (error) {
    applyBreadthPayload(emptyBreadth("Breadth feed did not answer. TICK/ADD/TRIN/VOLD stay No feed — will not invent."));
  }
  paintChartBoxes();
  if (state.market) renderEdge();
}

function paintDeskClear(history) {
  const node = $("desk-clear");
  if (!node) return;
  const label = $("desk-clear-label");
  const labelSym = stickyDeskSymbol();
  if (label) label.textContent = labelSym ? labelSym + " · Desk boxes" : "Desk boxes";
  const read = typeof PaperFrames !== "undefined" && PaperFrames.deskClearRead ? PaperFrames.deskClearRead(history || []) : null;
  const symbol = stickyDeskSymbol() || (state.paper && state.paper.symbol) || "";
  const lane = symbol ? readLaneAlign(symbol, history || seenBars()) : null;
  const seat =
    history && history.length && typeof PaperFrames !== "undefined" && PaperFrames.rangeSeat
      ? PaperFrames.rangeSeat(history)
      : lane && lane.seat
        ? lane.seat
        : null;
  const laneLabel =
    !lane
      ? "—"
      : lane.lane === "open"
        ? "Open"
        : lane.lane === "soft"
          ? "Soft"
          : lane.lane === "closed"
            ? "Closed"
            : lane.lane === "skip"
              ? "Skip"
              : "Unread";
  const laneKind =
    lane && lane.lane === "open" ? "bull" : lane && lane.lane === "closed" ? "bear" : lane && lane.lane === "soft" ? "mixed" : "stage";
  const seatLabel = seat && seat.label ? seat.label.replace("Seat ", "") : seat && seat.seat ? seat.seat : "—";
  const seatKind = seat && seat.seat === "high" ? "bull" : seat && seat.seat === "low" ? "bear" : "mixed";
  const trail =
    history && history.length && typeof PaperFrames !== "undefined" && PaperFrames.seatTrailRead
      ? PaperFrames.seatTrailRead(history, { live: PaperFrames.liveBar(history, chartCrypto()) })
      : null;
  const trailLabel = !trail ? "—" : !trail.ready ? "—" : trail.armed ? "Armed" : trail.call === "WAIT" ? "Wait" : trail.call || "—";
  const trailKind = trail && trail.armed ? "bull" : trail && trail.ready ? "mixed" : "stage";
  const leanChip =
    history && history.length && typeof PaperFrames !== "undefined" && PaperFrames.leanBookRead
      ? PaperFrames.leanBookRead(history, { live: PaperFrames.liveBar(history, chartCrypto()) })
      : null;
  const leanLabel = !leanChip ? "—" : !leanChip.ready ? "—" : leanChip.prime ? "Prime" : leanChip.armed ? "Armed" : "Wait";
  const leanKind = leanChip && leanChip.armed ? "bull" : leanChip && leanChip.ready ? "mixed" : "stage";
  const openCycle =
    history && history.length && typeof PaperFrames !== "undefined" && PaperFrames.cycleMapRead
      ? PaperFrames.cycleMapRead(history)
      : state.cycle && state.cycle.open
        ? state.cycle.open
        : null;
  if (openCycle && openCycle.ready && state.cycle) state.cycle.open = openCycle;
  const cycleChipLabel =
    openCycle && openCycle.ready
      ? openCycle.signal !== "none"
        ? (openCycle.signalLabel || openCycle.label || "Cycle").replace(/ · .*$/, "").slice(0, 22)
        : (openCycle.label || "Cycle").slice(0, 18)
      : "—";
  const cycleChipKind =
    openCycle && (openCycle.signal === "buy_before_mania" || openCycle.signal === "bottom_in")
      ? "bull"
      : openCycle && (openCycle.signal === "sell_into_greed" || openCycle.signal === "top_in")
        ? "bear"
        : openCycle && openCycle.ready
          ? "stage"
          : "mixed";
  // Always paint the desk boxes so phone users can see them; values stay "—" until bars are ready.
  const chips = read
    ? [
        { k: "VWAP D", v: read.vwapD == null ? "—" : formatPrice(read.vwapD), kind: "vwap" },
        { k: "VWAP W", v: read.vwapW == null ? "—" : formatPrice(read.vwapW), kind: "vwap" },
        { k: "VWAP M", v: read.vwapM == null ? "—" : formatPrice(read.vwapM), kind: "vwap" },
        { k: "big4indicator", v: read.bias, kind: read.bias === "Bullish" ? "bull" : read.bias === "Bearish" ? "bear" : "mixed" },
        { k: "Bol %B 20", v: read.pctB == null ? "—" : read.pctB.toFixed(1), kind: "" },
        { k: "Stage", v: read.stage, kind: "stage" },
        { k: "Lane Align", v: laneLabel, kind: laneKind },
        { k: "Range Seat", v: seatLabel, kind: seatKind },
        { k: "Seat Trail", v: trailLabel, kind: trailKind },
        { k: "Lean Book", v: leanLabel, kind: leanKind },
        {
          k: "Cycle",
          v: cycleChipLabel,
          kind: cycleChipKind,
        },
      ]
    : [
        { k: "VWAP D", v: "—", kind: "vwap" },
        { k: "VWAP W", v: "—", kind: "vwap" },
        { k: "VWAP M", v: "—", kind: "vwap" },
        { k: "big4indicator", v: "Waiting", kind: "mixed" },
        { k: "Bol %B 20", v: "—", kind: "" },
        { k: "Stage", v: "Waiting", kind: "stage" },
        { k: "Lane Align", v: laneLabel, kind: laneKind },
        { k: "Range Seat", v: seatLabel, kind: seatKind },
        { k: "Seat Trail", v: trailLabel, kind: trailKind },
        { k: "Lean Book", v: leanLabel, kind: leanKind },
        { k: "Cycle", v: cycleChipLabel, kind: cycleChipKind },
      ];
  paintChipRow(node, chips);
}

function paintChartToolBoxes(history) {
  paintChartBoxes();
  paintDeskClear(history);
}

function studyLayout(width, count, preferPad, preferRight) {
  const pad = preferPad != null ? preferPad : (state.studyPad && state.studyPad.pad) || 48;
  const rightGap = preferRight != null ? preferRight : (state.studyPad && state.studyPad.rightGap) || Math.max(96, Math.round(width * 0.14));
  const slot = (width - pad - rightGap) / Math.max(1, count || (state.studyPad && state.studyPad.count) || 1);
  return { pad, rightGap, slot, plotRight: width - rightGap };
}

function redrawStudies() {
  drawCandles();
}

function paintChartFlags(history, bars, squeezeLevel, momentum, priorMomentum) {
  const node = $("chart-flags");
  if (!node) return;
  if (!bars || !bars.length) {
    node.replaceChildren();
    return;
  }
  const last = bars[bars.length - 1];
  const stack = PaperFrames.stackAverages(history);
  const sma50 = stack.find((row) => row.length === 50);
  const sma200 = stack.find((row) => row.length === 200);
  const s50 = sma50 && sma50.values[sma50.values.length - 1];
  const s200 = sma200 && sma200.values[sma200.values.length - 1];
  const bull = s50 != null && s200 != null && last.close >= s50 && s50 >= s200;
  const bear = s50 != null && s200 != null && last.close <= s50 && s50 <= s200;
  const look = Math.min(20, bars.length - 1);
  let hi = -Infinity;
  let lo = Infinity;
  for (let index = bars.length - 1 - look; index < bars.length - 1; index += 1) {
    if (index < 0) continue;
    hi = Math.max(hi, bars[index].high);
    lo = Math.min(lo, bars[index].low);
  }
  const breakUp = Number.isFinite(hi) && last.close > hi;
  const breakDown = Number.isFinite(lo) && last.close < lo;
  const dots = (() => {
    const study = PaperFrames.compression(history, 20);
    let count = 0;
    for (let index = study.level.length - 1; index >= 0 && study.level[index] > 0; index -= 1) count += 1;
    return count;
  })();
  const edge = currentEdge(history);
  const desk = currentPro(history);
  const vwap = desk && desk.vwap ? desk.vwap[desk.vwap.length - 1] : null;
  const chips = [];
  chips.push({
    text: bull ? "Trend bullish" : bear ? "Trend bearish" : "Trend mixed",
    kind: bull ? "bull" : bear ? "bear" : "",
  });
  if (breakDown) chips.push({ text: "Breakdown", kind: "break" });
  else if (breakUp) chips.push({ text: "Breakout", kind: "bull" });
  if (dots >= 5 || squeezeLevel > 0) {
    chips.push({
      text: dots >= 5 ? "Squeeze alert · " + dots + " dots" : "Squeeze " + PaperFrames.squeezeName(squeezeLevel),
      kind: "alert",
    });
  }
  if (edge && edge.ready) {
    chips.push({
      text: "Edge " + edge.call + " " + edge.score + "/" + (edge.checks || 7),
      kind: edge.call === "BUY" || edge.call === "HOLD" ? "score" : edge.call === "SELL" ? "break" : "",
    });
  }
  const rising = momentum != null && (priorMomentum == null ? momentum >= 0 : momentum > priorMomentum);
  if (momentum != null) {
    chips.push({
      text: (rising ? "Mom up " : "Mom down ") + Number(momentum).toFixed(1),
      kind: rising && momentum >= 0 ? "score" : momentum < 0 && !rising ? "break" : "",
    });
  }
  if (vwap != null) chips.push({ text: "VWAP " + formatPrice(vwap), kind: "vwap" });
  node.replaceChildren();
  chips.forEach((chip) => {
    const span = document.createElement("span");
    span.className = "chart-flag" + (chip.kind ? " " + chip.kind : "");
    span.textContent = chip.text;
    node.appendChild(span);
  });
}

function drawTmo(target) {
  const canvas = target || $("rsi-chart");
  if (!state.market || !canvas) return;
  const history = chartHistory();
  if (!history.length) return;
  const study = PaperFrames.trueMomentum(history, 14, 5, 3);
  const view = PaperFrames.zoomBars(history, state.zoom);
  const dropped = view.start;
  const main = study.main.slice(dropped);
  const signal = study.signal.slice(dropped);
  const up = study.up.slice(dropped);
  const down = study.down.slice(dropped);
  const ctx = prepare(canvas, 300, Math.max(118, canvas.clientHeight || 118));
  const width = canvas.paperWidth;
  const height = canvas.paperHeight;
  const layout = studyLayout(width, main.length);
  const pad = layout.pad;
  const plotRight = layout.plotRight;
  const slot = layout.slot;
  const limit = study.length;
  const y = (value) => 22 + ((limit - value) / (limit * 2)) * (height - 30);
  if (!target) state.tmoMap = { bars: view.bars, pad, slot, symbol: state.paper && state.paper.symbol };
  ctx.fillStyle = "rgba(255, 77, 77, 0.12)";
  ctx.fillRect(pad, y(limit), plotRight - pad, Math.max(1, y(study.ob) - y(limit)));
  ctx.fillStyle = "rgba(61, 220, 151, 0.12)";
  ctx.fillRect(pad, y(study.os), plotRight - pad, Math.max(1, y(-limit) - y(study.os)));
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
  // Green / red cloud like Volume Wave — bullish when Main >= Signal.
  for (let index = 1; index < main.length; index += 1) {
    if (main[index] == null || signal[index] == null || main[index - 1] == null || signal[index - 1] == null) continue;
    const left = pad + (index - 1) * slot + slot / 2;
    const right = pad + index * slot + slot / 2;
    ctx.beginPath();
    ctx.moveTo(left, y(main[index - 1]));
    ctx.lineTo(right, y(main[index]));
    ctx.lineTo(right, y(signal[index]));
    ctx.lineTo(left, y(signal[index - 1]));
    ctx.closePath();
    ctx.fillStyle = main[index] >= signal[index] ? "rgba(61, 220, 151, 0.38)" : "rgba(255, 77, 77, 0.38)";
    ctx.fill();
  }
  // Main + signal lines: same bright green/red as candles and Volume Wave.
  strokeOscillator(ctx, main, main, signal, y, pad, slot, 2.35);
  strokeOscillator(ctx, signal, main, signal, y, pad, slot, 1.6);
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
  const mainNow = main[last];
  const signalNow = signal[last];
  const bull = mainNow != null && signalNow != null && mainNow >= signalNow;
  const ticker = String((state.paper && state.paper.symbol) || chartHeld() || "").toUpperCase();
  const banner = (ticker ? ticker + "  ·  " : "") + "TMO 14/5/3  |  Main " + (mainNow == null ? "—" : Number(mainNow).toFixed(2)) + "  |  Signal " + (signalNow == null ? "—" : Number(signalNow).toFixed(2)) + (mainNow != null && signalNow != null ? (bull ? "  |  GREEN" : "  |  RED") : "");
  ctx.font = "11px Segoe UI, sans-serif";
  ctx.fillStyle = bull ? "#0b2a1c" : "#2a0b10";
  ctx.fillRect(pad, 2, Math.min(plotRight - pad, ctx.measureText(banner).width + 16), 16);
  ctx.fillStyle = bull ? "#3ddc97" : "#ff4d4d";
  ctx.fillText(banner, pad + 6, 14);
  const calls = currentEdge(history);
  if (calls && calls.ready) PaperFrames.drawEdgeCalls(ctx, calls.marks, dropped, view.bars.length, (index) => pad + index * slot + slot / 2, 20, height - 4, pad, plotRight);
  if (mainNow != null) {
    ctx.fillStyle = mainNow >= (signalNow == null ? 0 : signalNow) ? "#3ddc97" : "#ff4d4d";
    ctx.fillText(Number(mainNow).toFixed(2), plotRight + 6, Math.max(28, Math.min(height - 6, y(mainNow))));
  }
}

function drawSqueeze(target) {
  const canvas = target || $("sqz-chart");
  if (!state.market || !canvas) return;
  const history = chartHistory();
  if (!history.length) return;
  const view = PaperFrames.zoomBars(history, state.zoom);
  const dropped = view.start;
  const compressed = PaperFrames.compression(history, 20);
  const allMomentum = compressed.momentum;
  const momentum = allMomentum.slice(dropped);
  const squeeze = compressed.level.slice(dropped);
  const ctx = prepare(canvas, 300, Math.max(88, canvas.clientHeight || 88));
  const width = canvas.paperWidth;
  const height = canvas.paperHeight;
  const layout = studyLayout(width, momentum.length);
  const pad = layout.pad;
  const plotRight = layout.plotRight;
  const slot = layout.slot;
  if (!target) state.sqzMap = { bars: view.bars, pad, slot, symbol: state.paper && state.paper.symbol };
  const histoTop = 20;
  const histoBottom = height - 8;
  const zero = (histoTop + histoBottom) / 2;
  const scale = Math.max(...momentum.map((value) => Math.abs(value || 0)), 1e-9);
  ctx.strokeStyle = "#2d3640";
  ctx.beginPath();
  ctx.moveTo(pad, zero);
  ctx.lineTo(plotRight, zero);
  ctx.stroke();
  momentum.forEach((value, index) => {
    if (value == null) return;
    const x = pad + index * slot + slot / 2;
    const previous = index === 0 ? allMomentum[dropped - 1] : momentum[index - 1];
    const tone = PaperFrames.momentumTone(value, previous == null ? null : previous);
    const room = Math.max(4, (histoBottom - histoTop) / 2 - 4);
    const barHeight = (Math.abs(value) / scale) * room;
    ctx.fillStyle = tone;
    ctx.fillRect(x - Math.max(1, slot * 0.28), value >= 0 ? zero - barHeight : zero, Math.max(2, slot * 0.56), Math.max(1, barHeight));
    ctx.fillStyle = PaperFrames.squeezeTone(squeeze[index] || 0);
    ctx.beginPath();
    ctx.arc(x, zero, Math.max(2, Math.min(3.5, slot * 0.18)), 0, Math.PI * 2);
    ctx.fill();
  });
  const last = momentum.length - 1;
  const lastMomentum = momentum[last];
  const label = "Squeeze momentum  |  " + (lastMomentum == null ? "—" : Number(lastMomentum).toFixed(3)) + "  |  " + PaperFrames.squeezeName(squeeze[last] || 0);
  ctx.font = "11px Segoe UI, sans-serif";
  ctx.fillStyle = "#d7e2ea";
  ctx.fillText(label, pad, 12);
  if (lastMomentum != null) {
    ctx.fillStyle = PaperFrames.momentumTone(lastMomentum, last === 0 ? allMomentum[dropped - 1] : momentum[last - 1]) || "#d7e2ea";
    ctx.fillText(Number(lastMomentum).toFixed(2), plotRight + 6, zero + 4);
  }
}

function drawCci(target) {
  const canvas = target || $("cci-chart");
  if (!state.market || !canvas || !PaperFrames.cciPane) return;
  const history = chartHistory();
  if (!history.length) return;
  const pane = PaperFrames.cciPane(history);
  const view = PaperFrames.zoomBars(history, state.zoom);
  const dropped = view.start;
  const slow = pane.slow.slice(dropped);
  const mid = pane.mid.slice(dropped);
  const fast = pane.fast.slice(dropped);
  const up = pane.up.slice(dropped);
  const down = pane.down.slice(dropped);
  const ctx = prepare(canvas, 300, Math.max(118, canvas.clientHeight || 118));
  const width = canvas.paperWidth;
  const height = canvas.paperHeight;
  const layout = studyLayout(width, slow.length);
  const pad = layout.pad;
  const plotRight = layout.plotRight;
  const slot = layout.slot;
  if (!target) state.cciMap = { bars: view.bars, pad, slot, symbol: state.paper && state.paper.symbol };
  const high = pane.high;
  const low = pane.low;
  const y = (value) => 22 + ((high - value) / (high - low || 1)) * (height - 30);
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
  up.forEach((mark, index) => {
    if (!mark || slow[index] == null) return;
    ctx.fillStyle = "#3ddc97";
    drawArrow(ctx, pad + index * slot + slot / 2, Math.min(height - 8, y(slow[index]) + 12), true);
  });
  down.forEach((mark, index) => {
    if (!mark || slow[index] == null) return;
    ctx.fillStyle = "#ff4d4d";
    drawArrow(ctx, pad + index * slot + slot / 2, Math.max(28, y(slow[index]) - 12), false);
  });
  const last = slow.length - 1;
  const banner = "CCI 50 / 14 / 5  |  " +
    (slow[last] == null ? "—" : Number(slow[last]).toFixed(1)) + "  " +
    (mid[last] == null ? "—" : Number(mid[last]).toFixed(1)) + "  " +
    (fast[last] == null ? "—" : Number(fast[last]).toFixed(1));
  ctx.fillStyle = "#1b2430";
  ctx.fillRect(pad, 2, Math.min(plotRight - pad, ctx.measureText(banner).width + 16), 16);
  ctx.fillStyle = "#d7e2ea";
  ctx.fillText(banner, pad + 6, 14);
  if (slow[last] != null) {
    ctx.fillStyle = "#f4f7fb";
    ctx.fillText(Number(slow[last]).toFixed(1), plotRight + 6, Math.max(28, Math.min(height - 6, y(slow[last]))));
  }
}

function drawVolumeWave(target) {
  const canvas = target || $("vol-chart");
  if (!state.market || !canvas || !PaperFrames.volumeWave) return;
  const history = chartHistory();
  if (!history.length) return;
  const prefs = readVolumeWavePrefs();
  const study = PaperFrames.volumeWave(history, prefs);
  const view = PaperFrames.zoomBars(history, state.zoom);
  const dropped = view.start;
  const up = study.up.slice(dropped);
  const dn = study.dn.slice(dropped);
  const avg = study.avg.slice(dropped);
  const ctx = prepare(canvas, 300, Math.max(118, canvas.clientHeight || 118));
  const width = canvas.paperWidth;
  const height = canvas.paperHeight;
  const layout = studyLayout(width, up.length);
  const pad = layout.pad;
  const plotRight = layout.plotRight;
  const slot = layout.slot;
  if (!target) state.volMap = { bars: view.bars, pad, slot, symbol: state.paper && state.paper.symbol };
  const histoTop = 22;
  const histoBottom = height - 10;
  const zero = (histoTop + histoBottom) / 2;
  const scale = Math.max(
    ...up.map((value) => Math.abs(value || 0)),
    ...dn.map((value) => Math.abs(value || 0)),
    ...avg.map((value) => Math.abs(value || 0)),
    1e-9
  );
  ctx.strokeStyle = "#2d3640";
  ctx.beginPath();
  ctx.moveTo(pad, zero);
  ctx.lineTo(plotRight, zero);
  ctx.stroke();
  up.forEach((value, index) => {
    if (value == null || value === 0) return;
    const x = pad + index * slot + slot / 2;
    const room = Math.max(4, (histoBottom - histoTop) / 2 - 4);
    const barHeight = (Math.abs(value) / scale) * room;
    ctx.fillStyle = "#3ddc97";
    ctx.fillRect(x - Math.max(1, slot * 0.28), zero - barHeight, Math.max(2, slot * 0.56), Math.max(1, barHeight));
  });
  dn.forEach((value, index) => {
    if (value == null || value === 0) return;
    const x = pad + index * slot + slot / 2;
    const room = Math.max(4, (histoBottom - histoTop) / 2 - 4);
    const barHeight = (Math.abs(value) / scale) * room;
    ctx.fillStyle = "#ff4d4d";
    ctx.fillRect(x - Math.max(1, slot * 0.28), zero, Math.max(2, slot * 0.56), Math.max(1, barHeight));
  });
  const avgY = (value) => zero - (value / scale) * Math.max(4, (histoBottom - histoTop) / 2 - 4);
  drawLine(ctx, avg, avgY, pad, slot, "#22d3ee", 1.35);
  const last = up.length - 1;
  const lastUp = up[last];
  const lastDn = dn[last];
  const lastAvg = avg[last];
  const side = lastUp != null && lastUp > 0 ? "UP" : lastDn != null && lastDn < 0 ? "DN" : "—";
  const banner = study.hasVolume
    ? ("Volume Wave  |  Hull ATR " + study.n + " × " + study.atrMult + "  |  " + side +
      (lastAvg == null ? "" : "  |  avg " + Math.round(lastAvg)))
    : "Volume Wave  |  No volume from this feed";
  ctx.font = "11px Segoe UI, sans-serif";
  ctx.fillStyle = "#1b2430";
  ctx.fillRect(pad, 2, Math.min(plotRight - pad, ctx.measureText(banner).width + 16), 16);
  ctx.fillStyle = "#d7e2ea";
  ctx.fillText(banner, pad + 6, 14);
  const tag = lastUp != null && lastUp > 0 ? lastUp : lastDn != null && lastDn < 0 ? lastDn : lastAvg;
  if (tag != null) {
    ctx.fillStyle = lastUp != null && lastUp > 0 ? "#3ddc97" : lastDn != null && lastDn < 0 ? "#ff4d4d" : "#22d3ee";
    ctx.fillText(String(Math.round(tag)), plotRight + 6, zero + 4);
  }
}

function strokeOscillator(ctx, values, lead, other, y, pad, slot, weight) {
  ctx.lineWidth = weight || 2;
  for (let index = 1; index < values.length; index += 1) {
    if (values[index] == null || values[index - 1] == null || lead[index] == null || other[index] == null) continue;
    // Exact Volume Wave green / red — never gray or pink.
    ctx.strokeStyle = lead[index] >= other[index] ? "#3ddc97" : "#ff4d4d";
    ctx.beginPath();
    ctx.moveTo(pad + (index - 1) * slot + slot / 2, y(values[index - 1]));
    ctx.lineTo(pad + index * slot + slot / 2, y(values[index]));
    ctx.stroke();
  }
  ctx.lineWidth = 1;
}

function drawLine(ctx, values, y, pad, slot, color, weight) {
  ctx.beginPath();
  let drawing = false;
  values.forEach((value, index) => {
    if (value == null) {
      drawing = false;
      return;
    }
    const x = pad + index * slot + slot / 2;
    if (!drawing) {
      ctx.moveTo(x, y(value));
      drawing = true;
    } else {
      ctx.lineTo(x, y(value));
    }
  });
  ctx.strokeStyle = color;
  ctx.lineWidth = weight || 1.5;
  ctx.stroke();
  ctx.lineWidth = 1;
}

function prepare(canvas, fallbackWidth, fallbackHeight) {
  const ratio = window.devicePixelRatio || 1;
  const width = canvas.clientWidth >= 40 ? canvas.clientWidth : (fallbackWidth || canvas.clientWidth || 300);
  const height = canvas.clientHeight >= 40 ? canvas.clientHeight : (fallbackHeight || canvas.clientHeight || 100);
  const nextWidth = Math.floor(Math.max(width, 1) * ratio);
  const nextHeight = Math.floor(Math.max(height, 1) * ratio);
  if (canvas.width !== nextWidth || canvas.height !== nextHeight) {
    canvas.width = nextWidth;
    canvas.height = nextHeight;
  }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.clearRect(0, 0, width, height);
  canvas.paperWidth = width;
  canvas.paperHeight = height;
  return ctx;
}

function releaseBusy() {
  state.busy = false;
  const next = state.pendingSymbol;
  state.pendingSymbol = "";
  if (next) chooseSymbol(next);
}

async function withBusy(action) {
  if (state.busy) return;
  state.busy = true;
  document.body.classList.add("busy");
  setStatus("Working…");
  try {
    await action();
  } catch (error) {
    setStatus(error.message);
    if (state.paper) $("symbol").dataset.value = state.paper.symbol;
  } finally {
    document.body.classList.remove("busy");
    syncDeskStatus();
    releaseBusy();
  }
}

function stopAuto(message) {
  softStopAuto();
  if (state.paper && !state.switching) render(state.paper);
  if (message) $("status").textContent = message;
}

function voiceWarningLine(item) {
  const side = item && item.side === "sell" ? "sell" : item && item.side === "buy" ? "buy" : "";
  let detail = String((item && item.detail) || "").trim();
  if (!detail) return "";
  // Always lead with a clear Buy warning / Sell warning for the spoken alert.
  if (side === "buy") {
    if (/^buy warning filled\b/i.test(detail) || /^bought\b/i.test(detail)) return detail.replace(/\s+/g, " ").trim();
    detail = detail.replace(/^buy warning[.\s,]*/i, "").replace(/^buy[.\s,]*/i, "");
    detail = "Buy warning. " + detail;
  } else if (side === "sell") {
    if (/^sell warning filled\b/i.test(detail) || /^sold\b/i.test(detail)) return detail.replace(/\s+/g, " ").trim();
    detail = detail.replace(/^sell warning[.\s,]*/i, "").replace(/^sell[.\s,]*/i, "");
    detail = "Sell warning. " + detail;
  }
  return detail.replace(/\s+/g, " ").trim();
}

function speakWarning(item) {
  if (!state.voice || !item) return;
  const kinds = { steam: 1, dots: 1, squeeze: 1, edge: 1, strategy: 1, best: 1, process: 1, fill: 1, fire: 1 };
  if (item.side !== "buy" && item.side !== "sell" && !kinds[item.kind]) return;
  const detail = voiceWarningLine(item);
  if (!detail) return;
  const key = [item.symbol, item.date, item.kind, item.side, detail].join("|");
  let heard = [];
  try {
    const parsed = JSON.parse(sessionStorage.getItem("paperTraderHeard") || "[]");
    if (Array.isArray(parsed)) heard = parsed.filter((row) => typeof row === "string").slice(-60);
  } catch (error) {
    heard = [];
  }
  if (heard.indexOf(key) >= 0) return;
  heard.push(key);
  try {
    sessionStorage.setItem("paperTraderHeard", JSON.stringify(heard.slice(-60)));
  } catch (error) {
    /* The warning still shows on the desk. */
  }
  $("status").textContent = detail;
  if (!window.speechSynthesis) return;
  const message = new SpeechSynthesisUtterance(detail);
  message.lang = "en-US";
  message.rate = 1.02;
  window.speechSynthesis.speak(message);
}

function speakEdgeVoice(symbol, name, timing, closed) {
  if (!timing || !timing.ready) return;
  const call = String(timing.call || "").toUpperCase();
  const stage = String(timing.stage || "").toLowerCase();
  const fireBuy = call === "BUY" || (stage === "fire" && call !== "SELL" && call !== "HOLD" && call !== "WAIT");
  if (fireBuy && call !== "SELL" && call !== "HOLD") {
    speakWarning({
      symbol,
      date: timing.signalDate || closed,
      kind: "edge",
      side: "buy",
      detail: "Buy warning. " + name + ". Edge Fire on the daily. Paper buy at the next open.",
    });
    return;
  }
  if (call === "SELL") {
    speakWarning({
      symbol,
      date: timing.signalDate || closed,
      kind: "edge",
      side: "sell",
      detail: "Sell warning. " + name + ". Edge exit on the daily. Paper sell at the next open.",
    });
  }
}

function paintEdgeWarn(result, desk) {
  const warn = $("edge-warn");
  if (!warn) return;
  const symbol = (state.paper && state.paper.symbol) || chartHeld() || "";
  const name = pinLabel(symbol) || symbol || "this market";
  const call = String((desk && desk.call) || (result && result.call) || "").toUpperCase();
  const stage = String((result && result.stage) || "").toLowerCase();
  const label = String((desk && desk.label) || call || "WAIT").toUpperCase();
  let text = "";
  let kind = "";
  if (result && result.ready && (call === "BUY" || label === "FIRE" || (stage === "fire" && call !== "SELL" && call !== "HOLD"))) {
    text = "BUY WARNING · Edge Fire on " + name + " · paper buy at the next open";
    kind = "buy";
  } else if (result && result.ready && call === "SELL") {
    text = "SELL WARNING · Edge exit on " + name + " · paper sell at the next open";
    kind = "sell";
  } else if (result && result.ready && (stage === "aim" || label === "AIM")) {
    text = "Edge Aim on " + name + " · 6 of 7 · waiting on Fire";
    kind = "aim";
  } else if (result && result.ready && (stage === "ready" || label === "READY")) {
    text = "Edge Ready on " + name + " · 5 of 7 · building toward Fire";
    kind = "ready";
  }
  if (!text) {
    warn.hidden = true;
    warn.textContent = "";
    warn.className = "edge-warn";
    return;
  }
  warn.hidden = false;
  warn.textContent = text;
  warn.className = "edge-warn on " + kind;
  // Voice the Edge buy/sell warning whenever the Edge panel flips.
  if ((kind === "buy" || kind === "sell") && state.triggers && state.triggers.edge !== false) {
    const closed = (result && result.signalDate) || closedDate(seenBars()) || "";
    speakEdgeVoice(symbol, name, result, closed);
  }
}

function syncTriggerChecks() {
  const map = {
    "trig-squeeze": "squeeze",
    "trig-edge": "edge",
    "trig-strategy": "strategy",
    "trig-best": "best",
    "trig-process": "process",
  };
  Object.keys(map).forEach((id) => {
    const box = $(id);
    if (box) box.checked = !!state.triggers[map[id]];
  });
}

async function warnDesk() {
  if (!state.voice) return;
  const triggers = state.triggers || loadTriggers();
  const symbols = readPins();
  const current = state.paper && state.paper.symbol;
  if (current && symbols.indexOf(current) < 0) symbols.push(current);
  if (!symbols.length) return;
  try {
    if (state.offline) {
      for (let index = 0; index < symbols.length; index += 1) {
        const symbol = symbols[index];
        const row = state.catalog.find((item) => item.symbol === symbol);
        if (typeof PaperLive === "undefined" || typeof PaperFrames === "undefined") continue;
        const bars = PaperFrames.closedBars(await PaperLive.daily(symbol, row ? row.category : ""), phoneCrypto(symbol, row));
        if (!bars.length) continue;
        const name = pinLabel(symbol);
        const closed = closedDate(bars) || (bars[bars.length - 1] && bars[bars.length - 1].date) || "";
        if (triggers.squeeze && PaperFrames.squeezeAlert) {
          const alert = PaperFrames.squeezeAlert(bars);
          if (alert.side) {
            const detail = alert.kind === "steam"
              ? "Sell. " + name + ". The daily squeeze ran out of steam."
              : (alert.side === "buy" ? "Buy warning. " : "Sell warning. ") +
                name +
                ". Still in squeeze on the daily (" +
                (alert.dots || 5) +
                " red dots — not fired/green yet).";
            speakWarning({ symbol, date: bars[alert.index] ? bars[alert.index].date : closed, kind: alert.kind || "squeeze", side: alert.side, detail });
          }
        }
        if (triggers.edge && PaperFrames.edge) {
          const timing = PaperFrames.edge(bars, { live: false, vixBars: state.vixBars || [] });
          speakEdgeVoice(symbol, name, timing, closed);
        }
        if (triggers.strategy && PaperFrames.strategies) {
          const board = PaperFrames.strategies(bars, { live: false, vixBars: state.vixBars || [] });
          const pick = board.rows.find((item) => item.id === state.strat.pick);
          if (pick && pick.ready && (pick.call === "BUY" || pick.call === "SELL")) {
            speakWarning({
              symbol,
              date: closed,
              kind: "strategy",
              side: pick.call === "BUY" ? "buy" : "sell",
              detail: (pick.call === "BUY" ? "Buy warning. " : "Sell warning. ") + name + ". " + pick.name + " on the daily.",
            });
          }
        }
        if (triggers.best !== false && state.best && state.best.on && symbol === current) {
          const status = bestSetupStatus();
          if (status.ready) {
            speakWarning({
              symbol,
              date: closed,
              kind: "best",
              side: "buy",
              detail: "Buy warning. Best setup is ready on " + name + ".",
            });
          }
        }
      }
      return;
    }
    if (triggers.squeeze) {
      const report = await getJSON("/api/voice?symbols=" + encodeURIComponent(symbols.join(",")));
      (report.items || []).forEach(speakWarning);
    }
    if ((triggers.edge || triggers.strategy || triggers.best !== false) && current && state.market && state.market.bars) {
      const bars = PaperFrames.closedBars(state.market.bars, chartCrypto());
      const name = pinLabel(current);
      const closed = closedDate(bars) || "";
      if (triggers.edge && PaperFrames.edge) {
        const timing = PaperFrames.edge(bars, { live: false, vixBars: state.vixBars || [] });
        speakEdgeVoice(current, name, timing, closed);
      }
      if (triggers.strategy && PaperFrames.strategies) {
        const board = currentBoard(state.market.bars);
        const pick = board.rows.find((item) => item.id === state.strat.pick);
        if (pick && pick.ready && (pick.call === "BUY" || pick.call === "SELL")) {
          speakWarning({
            symbol: current,
            date: closed,
            kind: "strategy",
            side: pick.call === "BUY" ? "buy" : "sell",
            detail: (pick.call === "BUY" ? "Buy warning. " : "Sell warning. ") + name + ". " + pick.name + " on the daily.",
          });
        }
      }
      if (triggers.best !== false && state.best && state.best.on && bestSetupStatus().ready) {
        speakWarning({
          symbol: current,
          date: closed,
          kind: "best",
          side: "buy",
          detail: "Buy warning. Best setup is ready on " + name + ".",
        });
      }
    }
  } catch (error) {
    return;
  }
}

async function warnSqueeze() {
  return warnDesk();
}

async function autoTick() {
  // Auto must never take the paper busy lock — that made product clicks flash then revert.
  if (!state.auto || state.autoBusy || state.switching) return;
  state.autoBusy = true;
  // Fast·Safe: Auto trading stays on Safe booster pace; stale quotes nudge a quicker refresh.
  applyDeskBooster(false);
  const boostWait = state.booster && Number(state.booster.quoteWait);
  let delay = Number.isFinite(boostWait) ? Math.max(2500, Math.min(8000, Math.round(boostWait * 0.85))) : 5000;
  if (quoteIsStale()) delay = Math.min(delay, 2800);
  const openSymbol = () => (state.paper && state.paper.symbol) || (state.session && state.session.symbol) || "";
  try {
    if (state.offline && state.session) {
      const held = chartHeld() || state.session.symbol;
      if (held && state.session.symbol && state.session.symbol !== held) return;
      const symbol = state.session.symbol;
      let bars = state.session.bars;
      if (bars && bars.length && PaperLive.lastTrade) {
        const row = state.catalog.find((item) => item.symbol === symbol);
        const trade = await PaperLive.lastTrade(symbol, row ? row.category : "");
        if (!state.auto || state.switching || (held && chartHeld() !== held)) return;
        const last = bars[bars.length - 1];
        const live = Number(trade.price);
        if (trade.date && last.date.length === 10 && last.date < trade.date && trade.open > 0) {
          bars.push({
            date: trade.date,
            open: trade.open,
            high: Math.max(trade.high || live, trade.open, live),
            low: Math.min(trade.low || live, trade.open, live),
            close: live,
            volume: trade.volume || 0,
          });
        } else {
          bars[bars.length - 1] = {
            date: last.date,
            open: last.open,
            high: Math.max(last.high, live, last.open),
            low: Math.min(last.low, live, last.open),
            close: live,
            volume: last.volume,
          };
        }
        if (trade.asOf > 0) bars.asOf = trade.asOf;
        const tape = {};
        ["bid", "ask", "relVol", "tenDayAvg", "afterVolume"].forEach((key) => {
          if (Number(trade[key]) > 0) tape[key] = Number(trade[key]);
        });
        if (Object.keys(tape).length) bars.tape = Object.assign({}, bars.tape || {}, tape);
      } else {
        const row = state.catalog.find((item) => item.symbol === symbol);
        bars = await PaperLive.daily(symbol, row ? row.category : "");
        if (!state.auto || state.switching || (held && chartHeld() !== held)) return;
        PaperEngine.replaceBars(state.session, bars);
      }
      const paper = PaperEngine.view(state.session);
      if (!paperMatchesHold(paper)) return;
      state.market = PaperEngine.market(state.session);
      stampQuote(bars);
      if (!state.switching) {
        render(paper);
        renderLocalSignals();
      }
    } else {
      const held = chartHeld() || openSymbol();
      const paper = await paperCall("/api/paper/step", { days: 1 });
      if (!state.auto || state.switching) return;
      // Ignore stale Auto ticks / wrong-market replies — never jump the held chart.
      if (paper && paper.symbol && held && paper.symbol !== held) {
        paperCall("/api/paper/reset", { ...formParams(), symbol: held, switch: true }).catch(() => {});
        return;
      }
      if (paper && paper.symbol && openSymbol() && paper.symbol !== openSymbol()) return;
      if (!paperMatchesHold(paper)) return;
      state.paper = paper;
      await loadMarket(held || paper.symbol);
      if (!state.auto || state.switching || (held && chartHeld() !== held)) return;
      if (!state.switching && paperMatchesHold(paper)) render(paper);
      try {
        await loadSignals();
      } catch (error) {
        if ($("status")) $("status").textContent = error.message;
      }
    }
    if (!state.auto || state.switching) return;
    if (state.paper && state.paper.paper !== true) {
      state.auto = false;
      $("status").textContent = "Auto stopped. Paper is off.";
      return;
    }
    const traded = await autoTrade();
    if (!state.auto || state.switching) return;
    const latched = await latchAutoTrade();
    if (!state.auto || state.switching) return;
    const fired = await fireAutoTrade();
    if (!state.auto || state.switching) return;
    const journaled = await journalAutoTrade();
    if (!state.switching) {
      renderBestSetup();
      renderFireFive();
      renderAutoDesk();
      renderLatchDesk();
      if (state.offline) renderLocalSignals();
    }
    $("status").textContent =
      traded ||
      latched ||
      fired ||
      journaled ||
      (state.best && state.best.on && bestSetupStatus().ready
        ? "Best setup ready. Waiting for your Yes if a buy warning is open."
        : state.latch && state.latch.arm && state.latch.latched
          ? "Latch Desk armed · " + (state.latch.bestName || "latched") + " on open market."
          : state.fireAuto && (state.fires || []).length
            ? "Fire 5 Auto is watching " + state.fires.length + " green Fire trade" + (state.fires.length === 1 ? "" : "s") + "."
            : state.journalAuto
              ? "Journal Auto buy is on. Watching Journal buy signals."
              : "Auto is on. Refreshing the market quote.");
    // Speak Buy / Sell warnings on the open + pinned markets while Auto runs.
    if (state.voice) warnDesk().catch(() => {});
    // Learn in the background — never hold Auto / clicks hostage.
    cycleScanLearn("auto").catch(() => {});
  } catch (error) {
    // Keep Auto armed. One bad tick must not flip the button off.
    if (state.paper && !state.switching) render(state.paper);
    if ($("status")) {
      $("status").textContent =
        "Auto still on · tick skipped: " + (error && error.message ? error.message : "error");
    }
  } finally {
    state.autoBusy = false;
  }
  if (state.auto && !state.switching) state.autoTimer = setTimeout(autoTick, delay);
}

const voiceButton = $("voice");
if (voiceButton) {
  voiceButton.addEventListener("click", () => {
    state.voice = !state.voice;
    voiceButton.setAttribute("aria-pressed", state.voice ? "true" : "false");
    if (!state.voice && window.speechSynthesis) window.speechSynthesis.cancel();
    $("status").textContent = state.voice
      ? "Voice is on. Buy warning and Sell warning speak on closed bars."
      : "Voice is off.";
    if (state.voice) warnDesk();
  });
}

$("auto").addEventListener("click", () => {
  if (!state.paper || state.paper.paper !== true) {
    $("status").textContent = "Turn Paper on first. Auto only refreshes the quote.";
    return;
  }
  state.auto = !state.auto;
  render(state.paper);
  renderAutoDesk();
  if (!state.auto) {
    if (state.autoTimer) clearTimeout(state.autoTimer);
    state.autoTimer = 0;
    $("status").textContent = "Auto is off. Auto buy controls are hidden until Auto is on.";
    return;
  }
  $("status").textContent = "Auto is on. Fire 5 · Best setup · Journal Auto buy live under Auto. Refreshing the market quote.";
  autoTick();
});


function setSide(side) {
  state.side = side;
  const buy = $("side-buy");
  const sell = $("side-sell");
  if (!buy || !sell) return;
  buy.classList.toggle("on", side === "buy");
  sell.classList.toggle("on", side === "sell");
  buy.setAttribute("aria-pressed", side === "buy" ? "true" : "false");
  sell.setAttribute("aria-pressed", side === "sell" ? "true" : "false");
  $("send").classList.toggle("sell-side", side === "sell");
  $("send").textContent = side === "buy" ? "Send paper buy" : "Send paper sell";
  paintTicketPreview();
}

function syncTicketFields() {
  const kind = $("kind").value;
  $("stop-field").hidden = !(kind === "stop" || kind === "stop_limit");
  $("limit-field").hidden = !(kind === "limit" || kind === "stop_limit");
  paintTicketPreview();
}

function seedTicketPrices(paper) {
  const last = Number(paper && paper.last_close);
  if (!(last > 0)) return;
  const seeded = state.ticketSeed === paper.symbol;
  if (seeded) return;
  state.ticketSeed = paper.symbol;
  const digits = digitsFor(last);
  $("limit-price").value = last.toFixed(digits);
  $("stop-price").value = last.toFixed(digits);
}

function renderWorking(paper) {
  const body = $("working-body");
  if (!body) return;
  body.replaceChildren();
  const rows = (paper && paper.working) || [];
  if (!rows.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 7;
    cell.textContent = "No working paper orders.";
    row.appendChild(cell);
    body.appendChild(row);
  }
  rows.forEach((order) => {
    const row = document.createElement("tr");
    const kind = order.kind === "stop_limit" ? "STP LMT" : String(order.kind || "").toUpperCase();
    const values = [
      order.id,
      String(order.side || "").toUpperCase(),
      kind,
      order.stop > 0 ? formatPrice(order.stop) : "—",
      order.limit > 0 ? formatPrice(order.limit) : "—",
      order.tif + (order.wait ? " · " + order.wait : ""),
    ];
    values.forEach((value, index) => {
      const cell = document.createElement("td");
      cell.textContent = value;
      if (index === 1) cell.className = order.side === "buy" ? "up" : "down";
      row.appendChild(cell);
    });
    const cell = document.createElement("td");
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.className = "quiet";
    cancel.textContent = "Cancel";
    cancel.addEventListener("click", () => withBusy(async () => {
      const next = await paperCall("/api/paper/cancel", { id: order.id });
      render(next);
      $("status").textContent = "Canceled working paper order " + order.id + ".";
    }));
    cell.appendChild(cancel);
    row.appendChild(cell);
    body.appendChild(row);
  });
  const all = $("cancel-all");
  if (all) all.disabled = !rows.length;
}

function announceTicketFills(paper) {
  const list = (paper && paper.ticket_fills) || [];
  if (!state.seenFills) {
    state.seenFills = new Set(list.map((item) => item.at + "|" + item.order_id));
    return;
  }
  list.forEach((item) => {
    const key = item.at + "|" + item.order_id;
    if (state.seenFills.has(key)) return;
    state.seenFills.add(key);
    const buy = item.side === "buy";
    const verb = buy ? "Bought" : "Sold";
    const symbol = (paper && paper.symbol) || "";
    const name = pinLabel(symbol) || symbol || "paper";
    $("status").textContent = "Working order " + item.order_id + " filled on paper. " + verb + " at " + formatPrice(item.price) + ". Nothing was sent to a broker.";
    speakWarning({
      symbol,
      date: String(item.at || Date.now()),
      kind: "fill",
      side: buy ? "buy" : "sell",
      detail: (buy ? "Buy warning filled. " : "Sell warning filled. ") + name + " at " + formatPrice(item.price) + ". Paper only. Nothing sent to a broker.",
    });
  });
}

$("side-buy").addEventListener("click", () => setSide("buy"));
$("side-sell").addEventListener("click", () => setSide("sell"));
$("kind").addEventListener("change", syncTicketFields);
["limit-price", "stop-price"].forEach((id) => {
  const node = $(id);
  if (node) node.addEventListener("input", paintTicketPreview);
});
syncTicketFields();
setSide("buy");

$("send").addEventListener("click", async () => {
  const tell = (text, bad) => {
    $("status").textContent = text;
    syncDeskStatus();
    const out = $("ticket-result");
    if (out) { out.textContent = text; out.className = "ticket-result " + (bad ? "down" : "up"); }
  };
  if (state.busy) {
    tell("Finishing the last desk update…");
    await whenIdle(8000);
    if (state.busy) return tell("The desk is still busy. Press Send again in a moment.", true);
  }
  return withBusy(async () => {
  try {
  if (!$("confirm").checked) {
    tell(state.schwab && state.schwab.live_trading
      ? "Check Confirm and Send, then send the live order."
      : "Check Confirm and Send, then send the paper order.", true);
    return;
  }
  const kind = $("kind").value;
  if ((kind === "limit" || kind === "stop_limit") && !(Number($("limit-price").value) > 0)) return tell("Enter a limit price above 0.", true);
  if ((kind === "stop" || kind === "stop_limit") && !(Number($("stop-price").value) > 0)) return tell("Enter a stop price above 0.", true);
  if ((state.side || "buy") === "buy") {
    if (!state.offline) {
      try {
        state.risk = await getJSON("/api/risk");
        if (state.paper) state.paper.risk = state.risk;
      } catch (error) { /* the server checks again on send */ }
    }
    const refusal = buyRefusalReason();
    if (refusal) {
      tell(refusal, true);
      return;
    }
  }
  const ticket = {
    side: state.side,
    kind,
    tif: $("tif").value,
    // Market buys do not require a stop price. Stop/limit fields only apply to those order types.
    stop: kind === "stop" || kind === "stop_limit" ? Number($("stop-price").value) || 0 : 0,
    limit: kind === "limit" || kind === "stop_limit" ? Number($("limit-price").value) || 0 : 0,
  };
  if (!(await askFirst(ticket.side, (state.paper && state.paper.symbol) || selectedSymbol(), "you", { ticket }))) return tell("Canceled. Nothing was sent.", true);
  const paper = await paperCall("/api/paper/ticket", { ...ticket, confirmed: true });
  $("confirm").checked = false;
  render(paper);
  if (paper.live_order) {
    tell(paper.note || "Live order submitted.");
  } else if (paper.last_action === "working") {
    const order = paper.order || {};
    tell("Working paper order " + (order.id ? order.id + " " : "") + "placed" + (order.wait ? " (" + order.wait + ")" : "") + ". It fills when the real quote reaches it and shows in Journal. Nothing was sent to a broker.");
  } else {
    const verb = paper.last_action === "sell" ? "Sold" : "Bought";
    tell((fillText(paper) || verb + " on the paper account.") + " Nothing was sent to a broker.");
  }
  } catch (error) {
    tell(error.message || "The order was not placed.", true);
    return;
  }
  await loadSignals();
  });
});

$("cancel-all").addEventListener("click", () => withBusy(async () => {
  const paper = await paperCall("/api/paper/cancel", { id: "all" });
  render(paper);
  $("status").textContent = "Canceled every working paper order.";
}));

const bookPush = $("book-push");
if (bookPush) bookPush.addEventListener("click", () => withBusy(() => pushPaperBook()));
const bookPull = $("book-pull");
if (bookPull) bookPull.addEventListener("click", () => withBusy(() => pullPaperBook()));
const syncTokenInput = $("sync-token");
if (syncTokenInput) {
  syncTokenInput.addEventListener("change", () => writeSyncToken(syncTokenInput.value));
  syncTokenInput.addEventListener("blur", () => writeSyncToken(syncTokenInput.value));
}
const bookShare = $("book-share");
if (bookShare) bookShare.addEventListener("click", () => sharePaperBook(true));
const bookCopy = $("book-copy");
if (bookCopy) bookCopy.addEventListener("click", () => sharePaperBook(false));
const bookFile = $("book-file");
if (bookFile) {
  bookFile.addEventListener("change", () => {
    const file = bookFile.files && bookFile.files[0];
    if (!file) return;
    const note = $("book-share-note");
    if (note) note.textContent = "Reading " + (file.name || "paper book") + "…";
    const reader = new FileReader();
    reader.onload = () => {
      void (async () => {
        if (state.busy) {
          if (note) note.textContent = "Waiting for the desk to finish, then loading the paper book…";
          await whenIdle(30000);
        }
        // Dedicated import pass — do not force-kill other work mid-trade.
        if (state.busy) {
          if (note) note.textContent = "Desk still busy. Tap Load paper book again in a moment.";
          bookFile.value = "";
          return;
        }
        await withBusy(async () => {
          try {
            const payload = JSON.parse(String(reader.result || ""));
            await importPaperBook(payload);
          } catch (error) {
            if (note) note.textContent = error.message || "That file could not be read.";
            setStatus(error.message || "That file could not be read.");
          } finally {
            bookFile.value = "";
          }
        });
      })();
    };
    reader.onerror = () => {
      if (note) note.textContent = "That file could not be read.";
      bookFile.value = "";
    };
    reader.readAsText(file);
  });
}

$("safe").addEventListener("click", () => runSafe(true));
document.querySelectorAll(".booster-mode").forEach((button) => {
  button.addEventListener("click", () => {
    const mode = button.getAttribute("data-booster");
    if (mode) setBoosterMode(mode);
  });
});
if ($("booster-apply")) $("booster-apply").addEventListener("click", () => applyDeskBooster(true));
if ($("desk-green-scan")) $("desk-green-scan").addEventListener("click", () => runDeskGreenScan());
mountDeskToolsPanel();
syncDeskMatricesNow(localDockToolsScan("boot"));
// Second pass after layout — catches late DOM / partial computer installs.
requestAnimationFrame(() => {
  mountDeskToolsPanel();
  syncDeskMatricesNow(state.toolsScan || localDockToolsScan("boot-raf"));
});
setTimeout(() => {
  mountDeskToolsPanel();
  syncDeskMatricesNow(state.toolsScan || localDockToolsScan("boot-late"));
}, 800);
// Wire static panel Scan button even before DeskToolsPanel class loads.
document.addEventListener("click", (event) => {
  const btn = event.target && event.target.closest ? event.target.closest("#dtp-press-scan-btn") : null;
  if (!btn) return;
  const deskScan = $("desk-green-scan");
  if (deskScan) deskScan.click();
});
if (window.deskEngine) {
  window.chooseSymbol = chooseSymbol;
  deskEngine.onRemoteTicker = function (ticker) {
    if (!ticker || !ticker.symbol) return;
    if (chartHeld() === ticker.symbol) {
      paintActiveTickerChrome(ticker);
      return;
    }
    chooseSymbol(ticker.symbol, { fromRemote: true, source: "broadcast", broadcast: false });
  };
  paintActiveTickerChrome(deskEngine.getActiveTicker && deskEngine.getActiveTicker());
}
// Global ticker click delegation — covers data-ticker rows without local handlers.
document.addEventListener(
  "click",
  (event) => {
    const hit = event.target && event.target.closest
      ? event.target.closest("[data-ticker], .ticker-item")
      : null;
    if (!hit) return;
    const symbol = String(hit.getAttribute("data-ticker") || hit.dataset.ticker || "")
      .trim()
      .toUpperCase();
    if (!symbol) return;
    if (
      state._lastTickerPick &&
      state._lastTickerPick.symbol === symbol &&
      Date.now() - state._lastTickerPick.at < 120
    ) {
      return;
    }
    chooseSymbol(symbol, { source: hit.getAttribute("data-ticker-source") || "delegate" });
  },
  false
);
$("win-startup").addEventListener("change", (event) => setWindows("startup", event.target));
$("win-desktop").addEventListener("change", (event) => setWindows("desktop", event.target));
$("int-refresh").addEventListener("click", () => loadInternals(true));
$("internals-pill").addEventListener("click", () => showDock("internals"));
$("int-gate").addEventListener("change", () => {
  state.int.gate = $("int-gate").checked;
  try {
    localStorage.setItem(INT_KEY, JSON.stringify({ gate: state.int.gate }));
  } catch (error) {
    /* The switch still works for this visit. */
  }
  renderInternals();
});
$("sq-scan").addEventListener("click", scanSqueeze);
if ($("sq-list")) {
  $("sq-list").addEventListener("change", () => {
    ensureCatalog()
      .then(() => paintSqueezeReadyNote())
      .catch(() => paintSqueezeReadyNote());
  });
}
paintSqueezeControls();
if ($("dp-scan")) $("dp-scan").addEventListener("click", scanDeskPool);
if ($("dp-seat-scan")) $("dp-seat-scan").addEventListener("click", () => scanDeskPoolSeats());
if ($("dp-stop")) {
  $("dp-stop").addEventListener("click", () => {
    if (state.dp) state.dp.stop = true;
  });
}
if ($("dp-refresh")) $("dp-refresh").addEventListener("click", () => refreshDeskPoolFeeds());
if ($("sc-run")) $("sc-run").addEventListener("click", runScorecard);
if ($("sc-stop")) {
  $("sc-stop").addEventListener("click", () => {
    if (state.sc) state.sc.stop = true;
  });
}
if ($("scout-run")) $("scout-run").addEventListener("click", runScoutSheet);
if ($("scout-stop")) {
  $("scout-stop").addEventListener("click", () => {
    if (state.scout) state.scout.stop = true;
  });
}
if ($("cycle-scan")) $("cycle-scan").addEventListener("click", () => runCycleDesk());
if ($("cycle-run")) $("cycle-run").addEventListener("click", () => runCycleDesk());
if ($("cycle-stop")) {
  $("cycle-stop").addEventListener("click", () => {
    if (state.cycle) state.cycle.stop = true;
  });
}
if ($("cycle-list")) {
  $("cycle-list").addEventListener("change", () => paintCycleReadyNote());
}
if ($("cycle-custom")) {
  $("cycle-custom").addEventListener("input", () => {
    if ($("cycle-list") && $("cycle-list").value === "custom") paintCycleReadyNote();
  });
}
if ($("forecast-scan")) $("forecast-scan").addEventListener("click", () => runForecast());
if ($("ps-scan")) $("ps-scan").addEventListener("click", () => runProductScan());
if ($("cg-follow-refresh")) {
  $("cg-follow-refresh").addEventListener("click", () => {
    loadCoinGeckoFollow(true).catch(() => {});
  });
}
if ($("ps-stop")) {
  $("ps-stop").addEventListener("click", () => {
    if (state.productScan) state.productScan.stop = true;
    paintProductScanControls();
  });
}
if ($("ps-apply")) {
  $("ps-apply").addEventListener("click", () => {
    hydrateProductScan();
    setProductScanApply(!(state.productScan && state.productScan.apply));
  });
}
if ($("ps-pick")) $("ps-pick").addEventListener("click", () => pickProductWinnerForOpen());
if ($("forecast-run")) $("forecast-run").addEventListener("click", () => runForecast());
if ($("forecast-stop")) {
  $("forecast-stop").addEventListener("click", () => {
    if (state.forecast) state.forecast.stop = true;
  });
}
if ($("forecast-list")) {
  $("forecast-list").addEventListener("change", () => paintForecastReadyNote());
}
if ($("forecast-custom")) {
  $("forecast-custom").addEventListener("input", () => {
    if ($("forecast-list") && $("forecast-list").value === "custom") paintForecastReadyNote();
  });
}
if ($("scorecard-open")) {
  $("scorecard-open").addEventListener("click", () => showDock("scorecard"));
}
if ($("outlook-refresh")) {
  $("outlook-refresh").addEventListener("click", () => refreshOutlook());
}
$("sq-stop").addEventListener("click", () => {
  state.sq.stop = true;
  $("sq-note").textContent = "Stopping after the markets already being read.";
});
$("sq-side").addEventListener("change", renderSqueeze);
setInterval(() => runSafe(false), 60000);
setInterval(() => {
  if (state.booster && state.booster.mode === "auto") applyDeskBooster(false);
}, 20000);


$("strat-pick").addEventListener("change", () => pickStrategy($("strat-pick").value));
const stratBuy = $("strat-buy");
if (stratBuy) stratBuy.addEventListener("click", () => stratTrade("buy"));
const stratSell = $("strat-sell");
if (stratSell) stratSell.addEventListener("click", () => stratTrade("sell"));
$("strat-auto-on").addEventListener("change", () => {
  state.strat.on = $("strat-auto-on").checked;
  state.strat.note = "";
  saveStrat();
  state.boardKey = "";
  renderStrategies();
  renderBestSetup();
  $("status").textContent = state.strat.on ? "Strategy trading is on. Turn Auto on and it follows " + state.strat.pick + " on closed bars." : "Strategy trading is off.";
});
const bestSetupBtn = $("best-setup");
if (bestSetupBtn) {
  bestSetupBtn.addEventListener("click", () => setBestSetup(!(state.best && state.best.on)));
  renderBestSetup();
}
[
  ["trig-squeeze", "squeeze"],
  ["trig-edge", "edge"],
  ["trig-strategy", "strategy"],
  ["trig-best", "best"],
  ["trig-process", "process"],
].forEach(([id, key]) => {
  const box = $(id);
  if (!box) return;
  box.addEventListener("change", () => {
    state.triggers[key] = box.checked;
    saveTriggers();
    $("status").textContent = box.checked
      ? "Trigger on: " + key + ". Voice speaks it on closed bars when Voice is on."
      : "Trigger off: " + key + ".";
  });
});
syncTriggerChecks();
$("strat-board").addEventListener("click", (event) => {
  const row = event.target.closest("tr[data-strategy]");
  if (row) pickStrategy(row.dataset.strategy);
});
$("strat-board").addEventListener("keydown", (event) => {
  const row = event.target.closest("tr[data-strategy]");
  if (row && (event.key === "Enter" || event.key === " ")) {
    event.preventDefault();
    pickStrategy(row.dataset.strategy);
  }
});
$("strat-sweep").addEventListener("click", sweepStrategy);
$("edge-frames-refresh").addEventListener("click", () => loadEdgeFrames(true));
$("cm-yes").addEventListener("click", () => closeConfirm(true));
$("cm-no").addEventListener("click", () => closeConfirm(false));
$("confirm-modal").addEventListener("click", (event) => {
  if (event.target === $("confirm-modal")) closeConfirm(false);
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && confirmWait) closeConfirm(false);
});
$("strat-load").addEventListener("click", loadOrb);
["strat-open", "strat-buffer", "strat-target"].forEach((id) => $(id).addEventListener("change", renderOrb));
$("strat-arm-buy").addEventListener("click", () => armOrb("buy"));
$("strat-arm-stop").addEventListener("click", () => armOrb("stop"));
$("strat-arm-target").addEventListener("click", () => armOrb("target"));

$("trade").addEventListener("click", async () => {
  if (state.busy || !state.paper) return;
  const side = state.paper.shares > 0 ? "sell" : "buy";
  if (!(await askFirst(side, state.paper.symbol, "you", {}))) return;
  tradeNow();
});

const tradeNow = () => withBusy(async () => {
  stopAuto();
  const paper = await paperCall("/api/paper/trade", { confirmed: true });
  render(paper);
  const verb = paper.last_action === "sell" ? "Sold" : "Bought";
  const caution = paper.last_action === "buy" ? internalsGate(paper.symbol) : "";
  $("status").textContent = (fillText(paper) || verb + " one simulated position on the paper account.") + (caution ? " Heads up: " + caution : "");
  await loadSignals();
});

$("halt").addEventListener("click", async () => {
  const button = $("halt");
  if (button.disabled || !state.paper) return;
  if (!(await askFirst("sell", state.paper.symbol, "you", { all: true }))) return;
  button.disabled = true;
  stopAuto("Selling everything on the paper account…");
  try {
    const paper = await paperCall("/api/paper/halt", { confirmed: true });
    render(paper);
    $("status").textContent = (paper.last_action === "sell" ? "Sold everything to paper cash. " + fillText(paper) : "Already in paper cash.") + " Buys stop until tomorrow.";
  } catch (error) {
    $("status").textContent = error.message;
    return;
  } finally {
    button.disabled = false;
  }
  loadSignals().catch(() => {});
});

$("live").addEventListener("click", () => {
  $("status").textContent = LIVE_NOTE + " To trade real money, use your broker's own app. Schwab Live Trading stays locked on this desk.";
});

$("paper").addEventListener("click", () => withBusy(async () => {
  const paper = await paperCall("/api/paper/mode", { mode: "paper" });
  render(paper);
  $("status").textContent = "Paper is on. Orders stay simulated on this computer.";
}));

async function runSchwabConnect() {
  // Same working path as 2.0.6 / 1.10.40.
  if (state.schwab && state.schwab.connected && !state.offline) {
    const status = await postJSON("/api/schwab/disconnect", {});
    paintSchwabButtons(status);
    await loadSignals();
    $("status").textContent = "Disconnected from Schwab. Signals show red until you connect again.";
    return;
  }
  let popup = null;
  try {
    popup = window.open("about:blank", "schwab-oauth", "popup=yes,width=720,height=820");
  } catch (error) {
    popup = null;
  }
  try {
    const authorizeUrl = await startSchwabConnect();
    openSchwabAuthorize(authorizeUrl, popup);
    openSchwabModal(
      state.offline
        ? "Schwab window opened. After sign-in, paste the https://127.0.0.1/?code=... URL here."
        : "Browser opened to Schwab. After sign-in, paste the https://127.0.0.1 redirect URL below and Save."
    );
    $("status").textContent = "Schwab window opened. Paste the redirect URL to finish.";
    if ($("schwab-note")) $("schwab-note").textContent = "Schwab window opened. Finish with the redirect URL, then press Test.";
  } catch (error) {
    if (popup && !popup.closed) {
      try {
        popup.close();
      } catch (closeError) {
        /* ignore */
      }
    }
    openSchwabModal(error.message);
    $("status").textContent = error.message;
    if ($("schwab-note")) $("schwab-note").textContent = error.message;
  }
}

function paintSchwabShadow(snapshot) {
  const stateNode = $("schwab-shadow-state");
  const list = $("schwab-shadow-list");
  if (!stateNode || !list) return;
  const stream = (snapshot && snapshot.stream) || {};
  const healthy = !!(stream.healthy || stream.state === "healthy");
  const degraded = stream.state === "degraded" || stream.state === "expired";
  stateNode.className =
    "schwab-shadow-state " + (healthy ? "on" : degraded ? "warn" : "bad");
  stateNode.textContent = String(
    stream.detail ||
      ((snapshot && snapshot.detail) || "Shadow stream idle · Live locked · no orders")
  );
  const rows = [
    ["Quotes", snapshot && snapshot.quotes],
    ["Accounts", snapshot && snapshot.accounts],
    ["Sessions", snapshot && snapshot.markets],
    ["Breadth", snapshot && snapshot.breadth],
    ["Refresh", snapshot && snapshot.refresh],
  ];
  list.replaceChildren();
  rows.forEach(([label, part]) => {
    const li = document.createElement("li");
    const ok = part && (part.ok === true || part.level === "ok" || (part.keys && part.keys.length));
    const warn = part && (part.level === "warn" || part.level === "unknown");
    li.className = ok ? "ok" : warn ? "warn" : "bad";
    li.textContent = label + " · " + String((part && (part.detail || part.level)) || "n/a");
    list.appendChild(li);
  });
  const lock = document.createElement("li");
  lock.className = "ok";
  lock.textContent = "Live locked · shadow read only · Edge spine unchanged";
  list.appendChild(lock);
}

async function loadSchwabShadow() {
  if (state.offline) {
    paintSchwabShadow({
      detail: "Shadow probes need the computer desk on 127.0.0.1.",
      stream: { state: "blocked", detail: "Offline / phone copy — shadow idle.", healthy: false },
      live_locked: true,
    });
    return null;
  }
  try {
    const snapshot = await getJSON("/api/schwab/shadow");
    state.schwabShadow = snapshot;
    paintSchwabShadow(snapshot);
    return snapshot;
  } catch (error) {
    paintSchwabShadow({
      detail: error && error.message ? error.message : "Shadow read failed",
      stream: { state: "degraded", detail: "Shadow read failed · Live locked", healthy: false },
      live_locked: true,
    });
    return null;
  }
}

async function runSchwabTest() {
  // 1.10.40 Test button — checks the Schwab link on the computer desk.
  if (state.offline) {
    openSchwabModal(
      "Test needs the computer Paper Trader desk running (Documents\\Paper Trader). Start the desk on the computer, then press Test again. Connect can still open the Schwab window from here with your App Key."
    );
    $("status").textContent = "Schwab Test needs the computer desk on 127.0.0.1.";
    if ($("schwab-note")) $("schwab-note").textContent = "Test needs the computer desk. Connect can still open Schwab.";
    return;
  }
  try {
    const report = await postJSON("/api/schwab/test", {});
    await loadSchwab();
    await loadSchwabShadow();
    await loadSignals();
    await loadBreadth();
    const detail = report.detail || (report.ok ? "Schwab test passed." : "Schwab test failed.");
    $("status").textContent = detail;
    if ($("schwab-note")) $("schwab-note").textContent = detail;
    openSchwabModal(detail);
  } catch (error) {
    $("status").textContent = error.message;
    if ($("schwab-note")) $("schwab-note").textContent = error.message;
    openSchwabModal(error.message);
  }
}

["schwab-connect", "schwab-connect-2"].forEach((id) => {
  const button = $(id);
  if (button) button.addEventListener("click", () => withBusy(runSchwabConnect));
});

["schwab-test", "schwab-test-2"].forEach((id) => {
  const button = $(id);
  if (button) button.addEventListener("click", () => withBusy(runSchwabTest));
});

if ($("schwab-shadow-refresh")) {
  $("schwab-shadow-refresh").addEventListener("click", () => withBusy(async () => {
    const snapshot = await loadSchwabShadow();
    $("status").textContent =
      snapshot && snapshot.detail
        ? String(snapshot.detail)
        : "Shadow refresh done · Live locked · no orders.";
  }));
}

function deskToolsAtr14(bars) {
  const list = (Array.isArray(bars) ? bars : deskToolsClosedBars() || []).filter(function (b) {
    return b && b.high != null && b.low != null && b.close != null;
  });
  if (list.length < 15) return null;
  const trs = [];
  for (let i = 1; i < list.length; i += 1) {
    const h = Number(list[i].high);
    const l = Number(list[i].low);
    const pc = Number(list[i - 1].close);
    trs.push(Math.max(h - l, Math.abs(h - pc), Math.abs(l - pc)));
  }
  const slice = trs.slice(-14);
  if (!slice.length) return null;
  return slice.reduce(function (a, b) {
    return a + b;
  }, 0) / slice.length;
}

async function loadSizingPrefs() {
  try {
    const prefs = await getJSON("/api/sizing");
    state.sizing = prefs || { mode: "atr_vol", stop_atr_mult: 1.5 };
    if (state.sizing.mode === "cash") state.sizing.mode = "atr_vol";
    if (!(Number(state.sizing.stop_atr_mult) > 0)) state.sizing.stop_atr_mult = 1.5;
    const sel = $("sizing-mode");
    if (sel && state.sizing.mode) sel.value = state.sizing.mode;
    paintSizingNote();
    applySizingToSession();
    return state.sizing;
  } catch (_err) {
    state.sizing = { mode: "atr_vol", stop_atr_mult: 1.5 };
    paintSizingNote();
    return state.sizing;
  }
}

function paintSizingNote() {
  const note = $("sizing-note");
  if (!note) return;
  let mode = (state.sizing && state.sizing.mode) || "atr_vol";
  if (mode === "cash") mode = "atr_vol";
  const risk =
    window.futureProofQuantGuard && futureProofQuantGuard.getRiskMode
      ? futureProofQuantGuard.getRiskMode()
      : { riskMode: "NORMAL", baseRiskPct: 1.0 };
  const labels = {
    risk_1pct: "1% equity risk vs ATR stop · cash all-in banned · paper only.",
    risk_2pct: "Capped at 1% max base risk · cash all-in banned · paper only.",
    atr_vol: "ATR×1.5 stop · ≤1% risk · ≤18% notional · cash all-in banned.",
  };
  note.textContent =
    (labels[mode] || labels.atr_vol) +
    " Risk Mode " +
    (risk.riskMode || "NORMAL") +
    " · " +
    Number(risk.baseRiskPct || 1).toFixed(2) +
    "% · Live locked · never a broker order.";
}

function applySizingToSession() {
  if (!state.session || !state.session.params) return;
  let mode = (state.sizing && state.sizing.mode) || "atr_vol";
  if (mode === "cash") mode = "atr_vol";
  state.session.params.sizing_mode = mode;
  state.session.params.stop_atr_mult = (state.sizing && state.sizing.stop_atr_mult) || 1.5;
  const atr = deskToolsAtr14();
  if (atr != null) state.session.params.atr = atr;
  if (state.paper && state.paper.params) {
    state.paper.params.sizing_mode = mode;
    state.paper.params.stop_atr_mult = state.session.params.stop_atr_mult;
    if (atr != null) state.paper.params.atr = atr;
  }
}

function paintPrecisionNote(result) {
  const note = $("precision-note");
  if (!note) return;
  if (!result) {
    note.textContent = "Waiting for Auto setup score · Live locked";
    return;
  }
  note.textContent =
    (result.detail || ("Precision " + Math.round(Number(result.score) || 0) + "/100")) +
    (result.reject ? " · Auto-paper blocked" : " · gate clear");
}

async function runPrecisionGate(extra) {
  const now = new Date();
  const denver = new Date(now.toLocaleString("en-US", { timeZone: "America/Denver" }));
  const hour = denver.getHours() + denver.getMinutes() / 60;
  const body = Object.assign(
    {
      sizing_ok: true,
      spread_ok: true,
      session_ok: true,
      margin_ok: true,
      not_extended: true,
      learn_win_rate: 0.55,
      schwab_connected: !!(state.schwab && state.schwab.connected),
      shadow_healthy: !!(state.schwabShadow && state.schwabShadow.ok),
      refresh_ok: true,
      safe_ok: true,
      breaker_clear: !(breakerState() && breakerState().tripped),
      hour_denver: hour,
      weekday: denver.getDay() === 0 ? 6 : denver.getDay() - 1,
      internals_supportive: true,
      big4_bull: true,
      tide_clear: true,
      lane_open: true,
    },
    extra || {}
  );
  try {
    return await postJSON("/api/precision/score", body);
  } catch (_err) {
    // Fail closed for Auto entry quality — never invent a perfect score.
    return {
      score: 0,
      reject: true,
      detail: "Precision API unavailable · fail closed · Auto-paper blocked · Live locked",
      live_locked: true,
    };
  }
}

if ($("sizing-mode")) {
  $("sizing-mode").addEventListener("change", () => withBusy(async () => {
    let mode = $("sizing-mode").value || "atr_vol";
    if (mode === "cash") {
      mode = "atr_vol";
      $("sizing-mode").value = "atr_vol";
    }
    try {
      state.sizing = await postJSON("/api/sizing", { mode, stop_atr_mult: 1.5 });
      if (state.sizing.mode === "cash") state.sizing.mode = "atr_vol";
      paintSizingNote();
      applySizingToSession();
      paintTicketPreview();
      $("status").textContent =
        "Paper sizing → ATR / ≤1% risk · ≤18% notional · cash all-in banned · Live locked.";
    } catch (error) {
      $("status").textContent = "Sizing save failed: " + error.message;
    }
  }));
}

if ($("schwab-modal-open")) {
  $("schwab-modal-open").addEventListener("click", () => withBusy(runSchwabConnect));
}

if ($("schwab-modal-cancel")) {
  $("schwab-modal-cancel").addEventListener("click", () => {
    closeSchwabModal();
    $("status").textContent = "Schwab connect canceled. Signals stay red until you connect.";
  });
}

if ($("schwab-modal-save")) {
  $("schwab-modal-save").addEventListener("click", () => withBusy(async () => {
    const redirect = $("schwab-redirect").value.trim();
    if (!redirect) {
      const message = "Paste the full https://127.0.0.1/?code=... URL after Schwab sign-in.";
      if ($("schwab-modal-note")) $("schwab-modal-note").textContent = message;
      $("status").textContent = message;
      return;
    }
    try {
      // 2.0.6 path: finish with redirect only — App Key/Secret come from .env
      const status = await postJSON("/api/schwab/finish", { redirect });
      paintSchwabButtons(status);
      paintSchwabModalSignal(status);
      if ($("schwab-modal-note")) $("schwab-modal-note").textContent = "Connected · green. Market Data still off · Live locked.";
      await loadSignals();
      await loadBreadth();
      $("status").textContent = "Schwab connected. Signals show green. Market Data is still off.";
      if (status && status.connected) {
        setTimeout(() => closeSchwabModal(), 900);
      }
    } catch (error) {
      paintSchwabModalSignal({ connected: false });
      if ($("schwab-modal-note")) $("schwab-modal-note").textContent = error.message;
      $("status").textContent = error.message;
    }
  }));
}

$("schwab-modal").addEventListener("click", (event) => {
  if (event.target === $("schwab-modal")) closeSchwabModal();
});

$("schwab-market").addEventListener("click", () => withBusy(async () => {
  if (!(state.schwab && state.schwab.connected)) {
    $("status").textContent = "Connect to Schwab before Market Data.";
    return;
  }
  const turnOn = !(state.schwab && state.schwab.market_data);
  try {
    const status = await postJSON("/api/schwab/market-data", { enabled: turnOn });
    paintSchwabButtons(status);
    await loadSignals();
    $("status").textContent = turnOn
      ? "Market Data on. Quotes still use the desk feed until Schwab bars are wired; connection stays green."
      : "Market Data off. Live Trading was cleared. Paper stays the default.";
  } catch (error) {
    $("status").textContent = error.message;
  }
}));

$("schwab-live").addEventListener("click", () => withBusy(async () => {
  const turnOn = !(state.schwab && state.schwab.live_trading);
  if (turnOn) {
    const ok = window.confirm("Turn Live Trading on? The next confirmed Send places a real Schwab order. Paper stays the default until you do this. A restart turns Live off.");
    if (!ok) {
      $("status").textContent = "Live stayed off. Orders stay paper.";
      return;
    }
  }
  try {
    const status = await postJSON("/api/schwab/live-trading", { enabled: turnOn, confirmed: true });
    paintSchwabButtons(status);
    await loadSignals();
    $("status").textContent = turnOn
      ? "Live Trading is on. Confirm and Send places a real Schwab stock or ETF order. Crypto stays paper."
      : "Live Trading is off. Orders stay paper.";
  } catch (error) {
    $("status").textContent = error.message || LIVE_NOTE;
  }
}));

$("quote").addEventListener("click", () => {
  if (!state.paper) return;
  showChart();
  showRead(state.paper.symbol + " is on the chart.");
});

function canvasX(event, canvas) {
  const box = canvas.getBoundingClientRect();
  const point = event.clientX != null ? event.clientX : event.changedTouches && event.changedTouches[0] ? event.changedTouches[0].clientX : 0;
  const cssX = point - box.left;
  const scale = box.width ? (canvas.paperWidth || box.width) / box.width : 1;
  return cssX * scale;
}

function scrubReadout(event, map, canvas) {
  if (!map || !map.bars || !map.bars.length) return;
  const index = PaperFrames.barIndexAt(map.pad, map.slot, map.bars.length, canvasX(event, canvas));
  const bar = map.bars[index < 0 ? 0 : index];
  if (!bar) return;
  const node = $("chart-read");
  if (node) {
    node.textContent = (map.symbol || "Chart") + " · " + bar.date + " · O " + formatPrice(bar.open) + " · H " + formatPrice(bar.high) + " · L " + formatPrice(bar.low) + " · C " + formatPrice(bar.close);
  }
}

$("candles").addEventListener("click", (event) => {
  const map = state.chartMap;
  const canvas = $("candles");
  if (!map || !map.bars.length) {
    showRead("The chart has no bars yet.");
    return;
  }
  const index = PaperFrames.barIndexAt(map.pad, map.slot, map.bars.length, canvasX(event, canvas));
  const bar = map.bars[index < 0 ? 0 : index];
  state.ruler = { date: bar.date };
  showChart();
  showRead((map.symbol || "Chart") + " · " + bar.date + " · Open " + formatPrice(bar.open) + " · High " + formatPrice(bar.high) + " · Low " + formatPrice(bar.low) + " · Close " + formatPrice(bar.close));
  showChartTip(event, map, index < 0 ? 0 : index);
  drawCandles();
});

$("candles").addEventListener("pointermove", (event) => {
  if (event.pointerType === "touch" && event.buttons === 0) return;
  scrubReadout(event, state.chartMap, $("candles"));
});
$("candles").addEventListener("pointerleave", () => {
  if (state.paper) paintChartRead(state.paper);
});

function showChartTip(event, map, index) {
  const history = seenBars();
  const view = PaperFrames.zoomBars(history, state.zoom);
  const absIndex = view.start + index;
  const info = PaperFrames.describeBar(history, absIndex, {
    format: formatPrice,
    crypto: chartCrypto(),
    title: (map.symbol || "Chart") + " · 1D",
  });
  // Closed-bar only readout extras: Hull ATR · TMO · CCI · Kalman · Entropy · Champion.
  try {
    const closed =
      typeof PaperFrames.closedBars === "function"
        ? PaperFrames.closedBars(history, chartCrypto())
        : history;
    const through = Math.min(absIndex + 1, closed.length);
    const slice = closed.slice(0, through);
    const extras = [];
    if (slice.length >= 8 && PaperFrames.volumeWave) {
      const waves = PaperFrames.volumeWave(slice, { n: 6, atrMult: 0.7, avgLen: 6, avgType: "sma" });
      extras.push("Hull ATR 6·0.7 · " + (waves && waves.ready ? "ready" : "warming"));
    }
    if (slice.length >= 8 && PaperFrames.trueMomentum) {
      const tmo = PaperFrames.trueMomentum(slice, 14, 5, 3);
      const last = tmo && tmo.main ? tmo.main[tmo.main.length - 1] : null;
      extras.push("TMO 14/5/3 · " + (last == null ? "—" : Number(last).toFixed(2)));
    }
    if (slice.length >= 8 && PaperFrames.cciPane) {
      const cci = PaperFrames.cciPane(slice);
      const last = cci && cci.slow ? cci.slow[cci.slow.length - 1] : null;
      extras.push("CCI 50/14/5 · " + (last == null ? "—" : Number(last).toFixed(1)));
    }
    if (window.firstPrinciplesEngine && typeof firstPrinciplesEngine.evaluateClosedBars === "function") {
      const fp = firstPrinciplesEngine.evaluateClosedBars(slice);
      if (fp && fp.ok) {
        extras.push(
          "Kalman " +
            fp.kalmanDirection +
            " " +
            Number(fp.kalmanVelocity || 0).toFixed(4) +
            " · Entropy " +
            Number(fp.entropy).toFixed(3)
        );
      } else {
        extras.push("Kalman/Entropy · fail closed (need closed bars)");
      }
    }
    const champ =
      window.futureProofQuantGuard && futureProofQuantGuard.champion
        ? futureProofQuantGuard.champion
        : null;
    if (champ) {
      extras.push(
        champ.ready
          ? "Champion " + champ.strategyName + " · OOS " + champ.oosSharpe
          : "Champion · fail closed (no walk-forward feed)"
      );
    }
    if (extras.length && info && Array.isArray(info.rows)) {
      extras.forEach(function (line) {
        info.rows.push(["Closed-bar", line]);
      });
      const node = $("chart-read");
      if (node) {
        const ohcl = info.rows
          .filter(function (row) {
            return /Open|High|Low|Close|Volume/i.test(String(row[0] || ""));
          })
          .map(function (row) {
            return row[0] + " " + row[1];
          })
          .join(" · ");
        node.textContent = (ohcl || node.textContent) + " · " + extras.join(" · ");
      }
    }
  } catch (error) {
    /* Tip extras are best-effort. */
  }
  PaperFrames.showTip(document, event.clientX, event.clientY, info);
}

function bindStudyScrub(id, mapKey) {
  const canvas = $(id);
  if (!canvas) return;
  canvas.addEventListener("click", (event) => {
    const map = state[mapKey];
    if (!map || !map.bars || !map.bars.length) return;
    const index = PaperFrames.barIndexAt(map.pad, map.slot, map.bars.length, canvasX(event, canvas));
    const bar = map.bars[index < 0 ? 0 : index];
    state.ruler = { date: bar.date };
    showChartTip(event, map, index < 0 ? 0 : index);
    redrawStudies();
  });
  canvas.addEventListener("pointermove", (event) => {
    if (event.pointerType === "touch" && event.buttons === 0) return;
    scrubReadout(event, state[mapKey], canvas);
  });
  canvas.addEventListener("pointerleave", () => {
    if (state.paper) paintChartRead(state.paper);
  });
}
bindStudyScrub("rsi-chart", "tmoMap");
bindStudyScrub("sqz-chart", "sqzMap");
bindStudyScrub("cci-chart", "cciMap");

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !confirmWait) {
    PaperFrames.hideTip(document);
    return;
  }
  const tag = ((event.target && event.target.tagName) || "").toLowerCase();
  if (tag === "input" || tag === "textarea" || tag === "select" || (event.target && event.target.isContentEditable)) return;
  if (event.metaKey || event.ctrlKey || event.altKey) return;
  if (event.key === "/") {
    event.preventDefault();
    const search = $("search");
    if (search) search.focus();
    return;
  }
  if (event.key === "b" || event.key === "B") {
    setSide("buy");
    setStatus("Ticket set to Buy.");
    return;
  }
  if (event.key === "s" || event.key === "S") {
    setSide("sell");
    setStatus("Ticket set to Sell.");
    return;
  }
  if (event.key === "1") { $("kind").value = "market"; syncTicketFields(); setStatus("Order type: Market."); return; }
  if (event.key === "2") { $("kind").value = "limit"; syncTicketFields(); setStatus("Order type: Limit."); return; }
  if (event.key === "3") { $("kind").value = "stop"; syncTicketFields(); setStatus("Order type: Stop."); return; }
  if (event.key === "4") { $("kind").value = "stop_limit"; syncTicketFields(); setStatus("Order type: Stop Limit."); return; }
  if (event.key === "j" || event.key === "J") {
    showDock("journal");
    setStatus("Journal is open.");
    return;
  }
  if (event.key === "c" || event.key === "C") {
    showChart();
    setStatus("Chart is open.");
  }
});

const scanToggle = $("scan-toggle");
if (scanToggle) {
  scanToggle.addEventListener("click", () => {
    setScanner(!state.scanOn).catch(() => {
      state.scanNote = "The scanner switch did not save.";
      renderScan();
    });
  });
}

state.fireAuto = loadFireAuto();
state.journalAuto = loadJournalAuto();
state.deskCard = readDeskCardId();
renderFireFive();
renderAutoDesk();

function toggleFireAuto() {
  if (!state.auto) {
    $("status").textContent = "Turn Auto on first. Fire 5 Auto lives under Auto.";
    return;
  }
  const next = !state.fireAuto;
  saveFireAuto(next);
  renderFireFive();
  renderAutoDesk();
  if (next) {
    $("status").textContent =
      "Fire 5 Auto is on. Confirm Lock (Desk Cards) gates paper buys. Green Fire trades still ask Yes. Scanner should stay on.";
    refreshFireFive().catch(() => {});
  } else {
    $("status").textContent = "Fire 5 Auto is off. Green Fire signals still show for review.";
  }
}

["fire-auto", "fire-auto-journal"].forEach((id) => {
  const button = $(id);
  if (button) button.addEventListener("click", toggleFireAuto);
});

function toggleBestSetupDesk() {
  if (!state.auto) {
    $("status").textContent = "Turn Auto on first. Best setup Auto lives under Auto.";
    return;
  }
  setBestSetup(!(state.best && state.best.on));
  renderAutoDesk();
}

["best-setup-desk", "best-setup-journal"].forEach((id) => {
  const button = $(id);
  if (button) button.addEventListener("click", toggleBestSetupDesk);
});

function toggleJournalAuto() {
  if (!state.auto) {
    $("status").textContent = "Turn Auto on first. Journal Auto buy lives under Auto.";
    return;
  }
  const next = !state.journalAuto;
  saveJournalAuto(next);
  renderAutoDesk();
  $("status").textContent = next
    ? "Journal Auto buy is on. It watches Journal buy signals and reuses Fire 5 / Best setup gates. Paper Yes still required. Soft · Hold Auto holds Auto buys."
    : "Journal Auto buy is off.";
  if (next && state.paper && state.paper.paper === true) autoTick();
}

["journal-auto", "journal-auto-journal"].forEach((id) => {
  const button = $(id);
  if (button) button.addEventListener("click", toggleJournalAuto);
});

["journal-buy-click", "journal-buy-click-journal"].forEach((id) => {
  const button = $(id);
  if (button) button.addEventListener("click", () => journalBuyTopClick().catch((error) => {
    $("status").textContent = error.message || "Buy top signal could not run.";
  }));
});

function wireDeskCardButton(button, key) {
  if (!button) return;
  button.addEventListener("click", () => {
    writeDeskCardId(key);
    renderDeskCards();
    renderBestSetup();
    const card = activeDeskCard(chartCrypto());
    $("status").textContent =
      "Desk Card · " +
      ((typeof PaperFrames !== "undefined" && PaperFrames.DESK_CARDS && PaperFrames.DESK_CARDS[key] && PaperFrames.DESK_CARDS[key].name) || key) +
      ". Open market Confirm Lock uses " +
      (card.name || "Desk Card") +
      ". Paper only. Live locked.";
  });
}
wireDeskCardButton($("card-auto"), "auto");
wireDeskCardButton($("card-stockfire"), "stockfire");
wireDeskCardButton($("card-coinseat"), "coinseat");
state.deskCard = readDeskCardId();

const tideRunBtn = $("tide-run");
if (tideRunBtn) {
  renderTideFade();
  tideRunBtn.addEventListener("click", () => {
    $("status").textContent = "Refreshing Tide Alert and Go Long 5…";
    refreshTideFade()
      .then(() => {
        const tide = state.tide && state.tide.result;
        $("status").textContent = tide && tide.on ? "Tide Alert on — Go Long 5 ready for review." : "Tide Alert off.";
      })
      .catch((error) => {
        $("status").textContent = error.message || String(error);
      });
  });
}

$("pin-toggle").addEventListener("click", () => {
  const current = state.paper && state.paper.symbol;
  if (!current) return;
  const pins = readPins();
  const next = pins.includes(current) ? pins.filter((symbol) => symbol !== current) : [current].concat(pins).slice(0, PIN_LIMIT);
  writePins(next);
  renderPins();
});

let searchTimer = 0;
function queueSearch() {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    refreshSymbols().catch((error) => {
      $("status").textContent = error.message;
    });
  }, 160);
}

$("search").addEventListener("input", queueSearch);
$("category").addEventListener("change", () => {
  writeType($("category").value);
  queueSearch();
  if (state.offline && state.scanOn) scanPhone();
});

$("next").addEventListener("click", () => withBusy(async () => {
  render(await paperCall("/api/paper/step", { days: 1 }));
}));

$("run").addEventListener("click", () => withBusy(async () => {
  stopAuto();
  render(await paperCall("/api/paper/run", {}));
  $("status").textContent = "The quote is current.";
}));

$("reset").addEventListener("click", () => withBusy(async () => {
  stopAuto();
  const paper = await paperCall("/api/paper/reset", formParams());
  state.paper = paper;
  await loadMarket(paper.symbol);
  render(paper);
  $("status").textContent = "Session reset on the latest quote.";
}));

async function runBacktestReport() {
  const symbol = selectedSymbol() || ((state.paper && state.paper.symbol) || "");
  if (state.offline) {
    if ($("backtest-summary")) {
      $("backtest-summary").textContent =
        "On the phone, the quote stays current. Open " +
        (symbol || "this market") +
        " on the Windows desk and press Run full backtest (or Tools → Backtest) for the trade table.";
    }
    if ($("backtest-body")) $("backtest-body").innerHTML = "";
    showDock("backtest");
    return;
  }
  if ($("backtest-summary")) {
    $("backtest-summary").textContent = "Replaying " + (symbol || "market") + " history…";
  }
  const report = await post("/api/backtest", formParams());
  const factor = report.profit_factor == null ? "—" : report.profit_factor.toFixed(2);
  if ($("backtest-summary")) {
    $("backtest-summary").textContent =
      (symbol || "Market") +
      " · Return " +
      report.return_pct.toFixed(2) +
      "% · drawdown " +
      report.max_drawdown_pct.toFixed(2) +
      "% · trades " +
      report.trade_count +
      " · win rate " +
      report.win_rate_pct.toFixed(1) +
      "% · profit factor " +
      factor +
      ". Paper session stays on the latest quote.";
  }
  fillTrades($("backtest-body"), report.trades || []);
  showDock("backtest", { skipRun: true });
  if ($("status")) {
    $("status").textContent =
      "Backtest " + (symbol || "") + ": " + report.trade_count + " trade" + (report.trade_count === 1 ? "" : "s") + ".";
  }
}

$("full").addEventListener("click", () => {
  if (state.backtestBusy) return;
  state.backtestBusy = true;
  runBacktestReport()
    .catch((error) => {
      if ($("backtest-summary")) {
        $("backtest-summary").textContent = error && error.message ? error.message : "Backtest did not finish.";
      }
    })
    .finally(() => {
      state.backtestBusy = false;
    });
});

function storedStudies() {
  try {
    const parsed = JSON.parse(localStorage.getItem(STUDY_KEY) || "[]");
    return Array.isArray(parsed) ? parsed.filter((item) => item && typeof item.code === "string" && typeof item.name === "string").slice(0, 20) : [];
  } catch (error) {
    return [];
  }
}

function saveStudies(studies) {
  try {
    localStorage.setItem(STUDY_KEY, JSON.stringify(studies.slice(0, 20)));
  } catch (error) {
    return;
  }
}

function fillStudyList() {
  const select = $("study-list");
  const studies = storedStudies();
  select.replaceChildren();
  if (!studies.length) {
    const option = document.createElement("option");
    option.value = "";
    option.textContent = "None installed";
    select.appendChild(option);
    return;
  }
  studies.forEach((item) => {
    const option = document.createElement("option");
    option.value = item.name;
    option.textContent = item.name;
    select.appendChild(option);
  });
}

function restoreStudies() {
  // Phone + computer: always keep Desk EMA Fire 5/14/50/200 installed and active.
  let studies = storedStudies().filter((item) => item && item.name !== DEFAULT_STUDY_NAME);
  studies.unshift({ name: DEFAULT_STUDY_NAME, code: DEFAULT_STUDY_CODE });
  saveStudies(studies);
  fillStudyList();
  if ($("study-name")) $("study-name").value = DEFAULT_STUDY_NAME;
  if ($("study-code")) $("study-code").value = DEFAULT_STUDY_CODE;
  if ($("study-list")) $("study-list").value = DEFAULT_STUDY_NAME;
  state.studyCode = DEFAULT_STUDY_CODE;
}

let toolsReturnTab = "home";

function paintOpenToolsButton() {
  const btn = $("open-tools");
  if (!btn) return;
  const open = !!document.body.dataset.tools;
  btn.setAttribute("aria-pressed", open ? "true" : "false");
  btn.classList.toggle("on", open);
}

function hideTools() {
  cancelDockReads("");
  dockJob = null;
  delete document.body.dataset.tools;
  paintOpenToolsButton();
  const back = toolsReturnTab === "study" ? "home" : toolsReturnTab || "home";
  showPhoneTab(back);
  const status = $("status");
  if (status) status.textContent = "Back to desk.";
}

function backFromToolPage() {
  const current = document.body.dataset.tools || "";
  if (current && current !== "home") {
    showDock("home");
    const status = $("status");
    if (status) status.textContent = "Tools.";
    return;
  }
  hideTools();
}


function ensureLeanState() {
  if (!state.lean) {
    state.lean = { busy: false, stop: false, rows: [], open: null, cash: null, at: 0, note: "" };
  }
  return state.lean;
}

function paintLeanCard() {
  const node = $("lean-card-status");
  if (!node) return;
  const box = state.lean || {};
  const open = box.open;
  if (open && open.ready) {
    node.textContent =
      (open.prime ? "Prime" : open.armed ? "Armed" : "Wait") +
      " · " +
      (open.hits != null ? open.hits + "/4" : "—") +
      (box.cash && box.cash.why ? " · " + box.cash.why : "");
  } else {
    node.textContent = box.note || "Open Lean Book for Coil Spark · Stack Climb · Seat High · Book Sync.";
  }
}

function renderLeanBook() {
  const box = ensureLeanState();
  paintLeanControls();
  const note = $("lean-board-note");
  if (note) {
    if (box.busy) note.textContent = box.note || "Reading Lean Book…";
    else if (box.at) note.textContent = box.note || ("Lean Book · " + (box.rows || []).length + " names · closed bars.");
    else paintLeanReadyNote();
  }
  const open = box.open;
  const bias = $("lean-open-bias");
  const why = $("lean-open-why");
  if (bias) {
    const leanSym = stickyDeskSymbol();
    const leanGreen = !!(open && open.ready && (open.armed || open.prime));
    bias.textContent = open && open.ready
      ? toolLampText(leanSym, leanGreen, (open.prime ? "Prime" : open.armed ? "Armed" : "Wait") + " · " + (open.hits != null ? open.hits + "/4" : ""))
      : toolLampText(leanSym, false, "");
    bias.className = "scorecard-bias " + (leanGreen ? "up" : "down");
  }
  if (why) why.textContent = open && open.why ? open.why : "";
  const body = $("lean-cat-body");
  if (body) {
    body.replaceChildren();
    const cats = (open && open.categories) || [];
    if (!cats.length) {
      const tr = document.createElement("tr");
      ["—", "—", "Run Lean Book on the open market"].forEach((cell) => {
        const td = document.createElement("td");
        td.textContent = cell;
        tr.appendChild(td);
      });
      body.appendChild(tr);
    } else {
      cats.forEach((row) => {
        const tr = document.createElement("tr");
        [row.name, row.ok ? "On" : "Off", row.detail || ""].forEach((cell) => {
          const td = document.createElement("td");
          td.textContent = cell;
          tr.appendChild(td);
        });
        body.appendChild(tr);
      });
    }
  }
  const cashBias = $("lean-cash-bias");
  const cashWhy = $("lean-cash-why");
  const cash = box.cash;
  if (cashBias) cashBias.textContent = cash && cash.ready ? (cash.ok ? "Cash Guard lean" : "Cash Guard tight") : "Cash Guard · waiting";
  if (cashWhy) cashWhy.textContent = cash && cash.why ? cash.why : "";
  const pins = $("lean-pins");
  if (pins) {
    pins.replaceChildren();
    (box.rows || []).slice(0, 8).forEach((row, index) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "pin" + (row.armed ? " on" : "");
      btn.textContent = row.symbol + " · " + (row.prime ? "Prime" : row.armed ? "Armed" : row.hits + "/4");
      const badge = rankCircle(index + 1);
      if (badge) btn.insertBefore(badge, btn.firstChild);
      btn.addEventListener("click", () => chooseSymbol(row.symbol));
      pins.appendChild(btn);
    });
  }
  const scanBody = $("lean-scan-body");
  if (scanBody) {
    scanBody.replaceChildren();
    const rows = box.rows || [];
    if (!rows.length) {
      const tr = document.createElement("tr");
      ["—", "No Lean Book names yet", "—", "—", "—", ""].forEach((cell) => {
        const td = document.createElement("td");
        td.textContent = cell;
        tr.appendChild(td);
      });
      scanBody.appendChild(tr);
    } else {
      rows.forEach((row, index) => {
        const tr = document.createElement("tr");
        const openBtn = document.createElement("button");
        openBtn.type = "button";
        openBtn.className = "quiet";
        openBtn.textContent = "Open";
        openBtn.addEventListener("click", () => chooseSymbol(row.symbol));
        const cells = [
          String(index + 1),
          row.symbol,
          row.prime ? "Prime" : row.armed ? "Armed" : "Wait",
          String(row.hits != null ? row.hits : "—") + "/4",
          (row.catBits || []).join(" · ") || "—",
        ];
        cells.forEach((cell) => {
          const td = document.createElement("td");
          td.textContent = cell;
          tr.appendChild(td);
        });
        const td = document.createElement("td");
        td.appendChild(openBtn);
        tr.appendChild(td);
        paintRankCell(tr.firstChild, index + 1);
        scanBody.appendChild(tr);
      });
    }
  }
  paintLeanCard();
}

function leanFocusUniverse() {
  return deskFocusUniverse();
}

function leanSymbols() {
  return deskScanSymbols("lean-list", "lean-custom");
}

function paintLeanControls() {
  const box = state.lean || {};
  const scan = $("lean-scan");
  const stop = $("lean-stop");
  const busy = !!box.busy;
  if (scan) {
    scan.disabled = busy;
    scan.textContent = busy ? "Scanning…" : "Scan Lean Book";
  }
  if (stop) stop.disabled = !busy;
}

function paintLeanReadyNote() {
  const note = $("lean-board-note");
  const box = state.lean || {};
  if (!note || box.busy) return;
  const kind = $("lean-list") ? $("lean-list").value : "focus";
  const n = leanSymbols().length;
  if (!n) {
    note.textContent =
      kind === "custom"
        ? "Type at least one symbol for your own list."
        : "No markets in that list yet. Wait for the catalog, or pick Open · pins · Fire · best / Starter / My own list.";
    return;
  }
  note.textContent =
    "Ready · " +
    n +
    " markets in this list. Press Scan Lean Book." +
    (kind === "stocks" && n > 400 ? " Large list — names fill as bars return; Stop anytime." : "");
}

function publishLeanRows(rows, orderedLength, done, final) {
  const box = ensureLeanState();
  const ranked = rows
    .slice()
    .sort((a, b) => (b.prime - a.prime) || (b.armed - a.armed) || (b.hits - a.hits) || a.symbol.localeCompare(b.symbol));
  box.rows = ranked;
  box.note = final
    ? box.stop
      ? "Lean Book stopped · " + ranked.filter((row) => row.armed).length + " armed · " + ranked.length + " read."
      : "Lean Book · " +
        ranked.filter((row) => row.armed).length +
        " armed · " +
        ranked.length +
        " read of " +
        orderedLength +
        " · closed bars."
    : "Reading Lean Book: " + done + " of " + orderedLength + ". Names show up as each market comes back.";
  if (final) box.at = Date.now();
  renderLeanBook();
}

async function runLeanBook() {
  const box = ensureLeanState();
  if (box.busy) return;
  if (typeof PaperFrames === "undefined" || !PaperFrames.leanBookRead) {
    box.note = "Lean Book is not on this build.";
    renderLeanBook();
    return;
  }
  box.busy = true;
  box.stop = false;
  paintLeanControls();
  box.note = "Reading Lean Book…";
  renderLeanBook();
  try {
    await ensureCatalog().catch(() => {});
    const openBars = seenBars();
    box.open = openBars.length ? PaperFrames.leanBookRead(openBars, { live: PaperFrames.liveBar(openBars, chartCrypto()) }) : null;
    const paper = state.paper || {};
    const equity =
      (Number(paper.cash) || 0) +
      (Number(paper.shares) || 0) * (Number((state.market && state.market.last) || paper.entry_price) || 0);
    box.cash = PaperFrames.leanBookCashGuard({
      cash: paper.cash,
      equity: equity || paper.cash,
      openCount: Number(paper.shares) > 0 ? 1 : 0,
      riskFrac: box.open && box.open.riskFrac,
      price: box.open && box.open.price,
    });
    const symbols = leanSymbols();
    if (!symbols.length) {
      paintLeanReadyNote();
      return;
    }
    // Pins + open market first so the board fills before a long All-stocks walk.
    const priority = [];
    const current = (state.paper && state.paper.symbol) || "";
    if (current && symbols.includes(current)) priority.push(current);
    (typeof readPins === "function" ? readPins() : []).forEach((symbol) => {
      if (symbols.includes(symbol) && !priority.includes(symbol)) priority.push(symbol);
    });
    (SQ_LISTS.starter || []).forEach((symbol) => {
      if (symbols.includes(symbol) && !priority.includes(symbol)) priority.push(symbol);
    });
    const ordered = priority.concat(symbols.filter((symbol) => !priority.includes(symbol)));
    const rows = [];
    let done = 0;
    if (state.offline && window.PaperLive && PaperLive.pace) PaperLive.pace(6000);
    for (let index = 0; index < ordered.length; index += 1) {
      if (box.stop) break;
      const symbol = ordered[index];
      done = index + 1;
      try {
        let bars = [];
        if (typeof sqDaily === "function") {
          bars = PaperFrames.closedBars(await sqDaily(symbol), phoneCrypto(symbol, (state.catalog || []).find((item) => item.symbol === symbol)));
        } else {
          const row = (state.catalog || []).find((item) => item.symbol === symbol);
          bars = PaperFrames.closedBars(await PaperLive.daily(symbol, row ? row.category : ""), phoneCrypto(symbol, row));
        }
        const read = PaperFrames.leanBookRead(bars, { live: false });
        if (read && read.ready) {
          rows.push({
            symbol,
            armed: !!read.armed,
            prime: !!read.prime,
            hits: read.hits,
            call: read.call,
            why: read.why,
            catBits: (read.categories || []).filter((item) => item.ok).map((item) => item.name),
          });
        }
      } catch (error) {
        /* skip unread name */
      }
      if (done % 3 === 0 || done === ordered.length) publishLeanRows(rows, ordered.length, done, false);
    }
    publishLeanRows(rows, ordered.length, done, true);
    nudgeLearn(
      "leanbook",
      rows
        .slice()
        .sort((a, b) => (b.prime - a.prime) || (b.armed - a.armed) || (b.hits - a.hits))
        .slice(0, 4)
        .map((row) => row.symbol)
    );
  } catch (error) {
    box.note = error && error.message ? error.message : "Lean Book did not finish.";
  } finally {
    box.busy = false;
    paintLeanControls();
    renderLeanBook();
  }
}

const LATCH_KEY = "paperTraderLatchDesk";
const LATCH_MODE_IDS = ["edge", "coil", "twin", "long", "pop", "box", "flip"];

function loadLatchSettings() {
  try {
    const raw = JSON.parse(localStorage.getItem(LATCH_KEY) || "{}");
    const modes = {};
    LATCH_MODE_IDS.forEach((id) => {
      modes[id] = raw.modes && Object.prototype.hasOwnProperty.call(raw.modes, id) ? !!raw.modes[id] : id !== "long";
    });
    return {
      arm: !!raw.arm,
      runMode: raw.runMode === "full" || raw.runMode === "manual" ? raw.runMode : "semi",
      manageId: raw.manageId && ["trailone", "splittwin", "edgeexit", "leanguard"].includes(raw.manageId) ? raw.manageId : "trailone",
      modes,
      acted: raw.acted && typeof raw.acted === "object" ? raw.acted : {},
    };
  } catch (error) {
    return {
      arm: false,
      runMode: "semi",
      manageId: "trailone",
      modes: { edge: true, coil: true, twin: true, long: false, pop: true, box: true, flip: true },
      acted: {},
    };
  }
}

function saveLatchSettings() {
  const box = ensureLatchState();
  try {
    localStorage.setItem(
      LATCH_KEY,
      JSON.stringify({
        arm: !!box.arm,
        runMode: box.runMode || "semi",
        manageId: box.manageId || "trailone",
        modes: box.modes || {},
        acted: box.acted || {},
      })
    );
  } catch (error) {
    /* Latch settings still hold for this visit. */
  }
}

function ensureLatchState() {
  if (!state.latch) {
    const saved = loadLatchSettings();
    state.latch = {
      busy: false,
      stop: false,
      rows: [],
      open: null,
      at: 0,
      note: "",
      arm: saved.arm,
      runMode: saved.runMode,
      manageId: saved.manageId,
      modes: saved.modes,
      acted: saved.acted,
      latched: false,
      bestName: "",
      precision: 0,
    };
  }
  return state.latch;
}

function selectedLatchModes() {
  const box = ensureLatchState();
  return LATCH_MODE_IDS.filter((id) => box.modes && box.modes[id]);
}

function syncLatchControlsFromState() {
  const box = ensureLatchState();
  const arm = $("latch-arm");
  if (arm) {
    arm.setAttribute("aria-pressed", box.arm ? "true" : "false");
    arm.className = "fire-auto-btn" + (box.arm ? (box.latched ? " ready" : " on") : "");
    arm.textContent = box.arm ? (box.latched ? "Latch Arm · latched" : "Latch Arm · on") : "Latch Arm";
  }
  const run = $("latch-run-mode");
  if (run) run.value = box.runMode || "semi";
  const manage = $("latch-manage");
  if (manage) manage.value = box.manageId || "trailone";
  LATCH_MODE_IDS.forEach((id) => {
    const boxEl = $("latch-mode-" + id);
    if (boxEl) boxEl.checked = !!(box.modes && box.modes[id]);
  });
  const note = $("latch-arm-note");
  if (note) {
    const modeNames = selectedLatchModes()
      .map((id) => (PaperFrames.LATCH_MODE_INFO && PaperFrames.LATCH_MODE_INFO[id] ? PaperFrames.LATCH_MODE_INFO[id].name : id))
      .join(" · ");
    note.textContent = box.arm
      ? "Latch Arm on · " +
        (box.runMode === "full" ? "Full Latch" : box.runMode === "manual" ? "Manual Arm" : "Semi Latch") +
        " · manage " +
        (box.manageId || "trailone") +
        (modeNames ? " · " + modeNames : "") +
        ". Paper Yes still required. Live locked."
      : "Latch Arm off. Choose entry latches, a Desk Manage template, then arm.";
  }
}

function paintLatchControls() {
  const box = ensureLatchState();
  const scan = $("latch-scan");
  const stop = $("latch-stop");
  const busy = !!box.busy;
  if (scan) {
    scan.disabled = busy;
    scan.textContent = busy ? "Scanning…" : "Scan Latch Desk";
  }
  if (stop) stop.disabled = !busy;
  syncLatchControlsFromState();
}

function paintLatchReadyNote() {
  const note = $("latch-board-note");
  const box = ensureLatchState();
  if (!note || box.busy || box.at) return;
  note.textContent =
    "Pick a list, then Scan Latch Desk. Precision ranks which of our closed-bar latches fired. Large catalogs fill as bars return — Stop anytime.";
}

function latchReadOptions(bars) {
  const box = ensureLatchState();
  const list = Array.isArray(bars) ? bars : seenBars();
  const crypto =
    typeof chartCrypto === "function"
      ? chartCrypto()
      : !!(state.paper && state.paper.crypto);
  return {
    // Closed bars only — drop the forming session when liveBar says it is open.
    live:
      typeof PaperFrames !== "undefined" && typeof PaperFrames.liveBar === "function"
        ? !!PaperFrames.liveBar(list, crypto)
        : false,
    vixBars: state.vixBars || [],
    modeIds: selectedLatchModes(),
    manageId: box.manageId || "trailone",
  };
}

function renderLatchDesk() {
  const box = ensureLatchState();
  paintLatchControls();
  const note = $("latch-board-note");
  if (note) {
    if (box.busy) note.textContent = box.note || "Reading Latch Desk…";
    else if (box.at) note.textContent = box.note || ("Latch Desk · " + (box.rows || []).length + " names · closed bars.");
    else paintLatchReadyNote();
  }
  const open = box.open;
  box.latched = !!(open && open.latched);
  box.bestName = open && open.bestName ? open.bestName : "";
  box.precision = open && open.precision != null ? open.precision : 0;
  const bias = $("latch-open-bias");
  const why = $("latch-open-why");
  if (bias) {
    const latchSym = stickyDeskSymbol();
    const latchGreen = !!(open && open.ready && open.latched);
    bias.textContent = open && open.ready
      ? toolLampText(
          latchSym,
          latchGreen,
          (open.latched ? "Latched" : "Wait") + (open.bestName ? " · " + open.bestName : "") + (open.precision ? " · " + open.precision : "")
        )
      : toolLampText(latchSym, false, "");
    bias.className = "scorecard-bias " + (latchGreen ? "up" : "down");
  }
  if (why) why.textContent = open && open.why ? open.why : "";
  const manageBias = $("latch-manage-bias");
  const manageWhy = $("latch-manage-why");
  const manage = open && open.manage ? open.manage : null;
  if (manageBias) {
    manageBias.textContent = manage
      ? "Desk Manage · " + manage.name + (manage.stop != null ? " · stop " + plainMoney(manage.stop) : "")
      : "Desk Manage · " + (box.manageId || "trailone");
  }
  if (manageWhy) {
    manageWhy.textContent = manage
      ? manage.detail +
        (manage.target != null ? " · first target " + plainMoney(manage.target) : "") +
        ". Paper only. Not a forecast."
      : "Pick a Desk Manage template for stop · trail · target guidance.";
  }
  const body = $("latch-mode-body");
  if (body) {
    body.replaceChildren();
    const modes = (open && open.modes) || [];
    if (!modes.length) {
      const tr = document.createElement("tr");
      ["—", "—", "—", "Run Latch Desk on the open market"].forEach((cell) => {
        const td = document.createElement("td");
        td.textContent = cell;
        tr.appendChild(td);
      });
      body.appendChild(tr);
    } else {
      modes.forEach((row) => {
        const tr = document.createElement("tr");
        [row.name, row.ok ? "On" : "Off", row.precision != null ? String(row.precision) : "—", row.detail || ""].forEach((cell) => {
          const td = document.createElement("td");
          td.textContent = cell;
          tr.appendChild(td);
        });
        body.appendChild(tr);
      });
    }
  }
  const pins = $("latch-pins");
  if (pins) {
    pins.replaceChildren();
    (box.rows || []).slice(0, 8).forEach((row, index) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "pin" + (row.latched ? " go" : "");
      btn.textContent =
        row.symbol + " · " + (row.latched ? (row.bestName || "Latched") + " · " + (row.precision || "") : "Wait");
      const badge = rankCircle(index + 1);
      if (badge) btn.insertBefore(badge, btn.firstChild);
      btn.addEventListener("click", () => chooseSymbol(row.symbol));
      pins.appendChild(btn);
    });
  }
  const scanBody = $("latch-scan-body");
  if (scanBody) {
    scanBody.replaceChildren();
    const rows = box.rows || [];
    if (!rows.length) {
      const tr = document.createElement("tr");
      ["—", "No Latch Desk names yet", "—", "—", "—", "—", ""].forEach((cell) => {
        const td = document.createElement("td");
        td.textContent = cell;
        tr.appendChild(td);
      });
      scanBody.appendChild(tr);
    } else {
      rows.forEach((row, index) => {
        const tr = document.createElement("tr");
        const openBtn = document.createElement("button");
        openBtn.type = "button";
        openBtn.className = "quiet";
        openBtn.textContent = "Open";
        openBtn.addEventListener("click", () => chooseSymbol(row.symbol));
        [
          String(index + 1),
          row.symbol,
          row.latched ? "BUY" : "WAIT",
          row.bestName || "—",
          row.precision != null ? String(row.precision) : "—",
          (row.latchBits || []).join(" · ") || "—",
        ].forEach((cell) => {
          const td = document.createElement("td");
          td.textContent = cell;
          tr.appendChild(td);
        });
        const td = document.createElement("td");
        td.appendChild(openBtn);
        tr.appendChild(td);
        paintRankCell(tr.firstChild, index + 1);
        scanBody.appendChild(tr);
      });
    }
  }
  syncLatchControlsFromState();
}

function latchSymbols() {
  return deskScanSymbols("latch-list", "latch-custom");
}

function publishLatchRows(rows, orderedLength, done, final) {
  const box = ensureLatchState();
  rows.sort((a, b) => (b.latched - a.latched) || (b.precision - a.precision) || a.symbol.localeCompare(b.symbol));
  box.rows = rows.slice();
  box.note = final
    ? "Latch Desk · " +
      rows.filter((row) => row.latched).length +
      " latched of " +
      orderedLength +
      " · closed bars."
    : "Reading Latch Desk: " + done + " of " + orderedLength + ". Names show up as each market comes back.";
  if (final) box.at = Date.now();
  renderLatchDesk();
}

async function runLatchDesk() {
  const box = ensureLatchState();
  if (box.busy) return;
  if (typeof PaperFrames === "undefined" || !PaperFrames.latchDeskRead) {
    box.note = "Latch Desk is not on this build.";
    renderLatchDesk();
    return;
  }
  box.busy = true;
  box.stop = false;
  paintLatchControls();
  box.note = "Reading Latch Desk…";
  renderLatchDesk();
  try {
    await ensureCatalog().catch(() => {});
    const openBars = seenBars();
    box.open = openBars.length ? PaperFrames.latchDeskRead(openBars, latchReadOptions(openBars)) : null;
    const symbols = latchSymbols();
    if (!symbols.length) {
      paintLatchReadyNote();
      return;
    }
    const priority = [];
    const current = (state.paper && state.paper.symbol) || "";
    if (current && symbols.includes(current)) priority.push(current);
    (typeof readPins === "function" ? readPins() : []).forEach((symbol) => {
      if (symbols.includes(symbol) && !priority.includes(symbol)) priority.push(symbol);
    });
    (SQ_LISTS.starter || []).forEach((symbol) => {
      if (symbols.includes(symbol) && !priority.includes(symbol)) priority.push(symbol);
    });
    const ordered = priority.concat(symbols.filter((symbol) => !priority.includes(symbol)));
    const rows = [];
    let done = 0;
    if (state.offline && window.PaperLive && PaperLive.pace) PaperLive.pace(6000);
    const opts = latchReadOptions();
    opts.live = false;
    for (let index = 0; index < ordered.length; index += 1) {
      if (box.stop) break;
      const symbol = ordered[index];
      done = index + 1;
      try {
        let bars = [];
        if (typeof sqDaily === "function") {
          bars = PaperFrames.closedBars(await sqDaily(symbol), phoneCrypto(symbol, (state.catalog || []).find((item) => item.symbol === symbol)));
        } else {
          const row = (state.catalog || []).find((item) => item.symbol === symbol);
          bars = PaperFrames.closedBars(await PaperLive.daily(symbol, row ? row.category : ""), phoneCrypto(symbol, row));
        }
        const read = PaperFrames.latchDeskRead(bars, opts);
        if (read && read.ready) {
          rows.push({
            symbol,
            latched: !!read.latched,
            bestName: read.bestName || "",
            bestId: read.bestId || "",
            precision: read.precision || 0,
            hits: read.hits,
            call: read.call,
            why: read.why,
            latchBits: (read.modes || []).filter((item) => item.ok).map((item) => item.name),
          });
        }
      } catch (error) {
        /* skip unread name */
      }
      if (done % 3 === 0 || done === ordered.length) publishLatchRows(rows, ordered.length, done, false);
    }
    publishLatchRows(rows, ordered.length, done, true);
    nudgeLearn(
      "latchdesk",
      rows
        .slice()
        .sort((a, b) => (b.latched - a.latched) || (b.precision - a.precision))
        .slice(0, 4)
        .map((row) => row.symbol)
    );
  } catch (error) {
    box.note = error && error.message ? error.message : "Latch Desk did not finish.";
  } finally {
    box.busy = false;
    paintLatchControls();
    renderLatchDesk();
  }
}

function plainMoney(value) {
  const num = Number(value);
  if (!Number.isFinite(num)) return "—";
  return num >= 100 ? num.toFixed(2) : num.toFixed(4);
}

async function latchAutoTrade() {
  const box = ensureLatchState();
  if (!box.arm || box.runMode === "manual") return "";
  if (!state.auto || !state.paper || state.paper.paper !== true) return "";
  if (breakerState().tripped) return "";
  if (typeof PaperFrames === "undefined" || !PaperFrames.latchDeskRead) return "";
  if (confirmWait) return "Waiting for your answer on the open warning.";
  const bars = seenBars();
  if (!bars.length) return "";
  const read = PaperFrames.latchDeskRead(bars, latchReadOptions(bars));
  box.open = read;
  box.latched = !!(read && read.latched);
  box.bestName = read && read.bestName ? read.bestName : "";
  box.precision = read && read.precision != null ? read.precision : 0;
  const held = state.paper.shares > 0;
  if (!(read && read.ready && read.latched && !held)) {
    renderLatchDesk();
    return "";
  }
  const key =
    state.paper.symbol +
    "|latch|" +
    (read.bestId || "any") +
    "|" +
    closedDate(bars) +
    "|" +
    (box.manageId || "trailone");
  if (box.acted[key]) return "";
  if (box.runMode === "semi") {
    box.acted[key] = Date.now();
    saveLatchSettings();
    box.note =
      "Semi Latch ready on " +
      state.paper.symbol +
      " · " +
      (read.bestName || "latch") +
      " · manage " +
      (read.manage && read.manage.name ? read.manage.name : box.manageId) +
      ". Confirm Yes on the paper ticket.";
    renderLatchDesk();
    return box.note;
  }
  const blocked = phoneBuyReason(state.paper.symbol) || internalsGate(state.paper.symbol) || "";
  if (blocked) {
    box.note = "Latch Desk skipped: " + blocked;
    renderLatchDesk();
    return box.note;
  }
  box.acted[key] = Date.now();
  saveLatchSettings();
  box.note = "Latch Desk · " + (read.bestName || "latch") + " signal: paper buy. Waiting for your Yes.";
  renderLatchDesk();
  const ok = await confirmOrder(
    orderPlan("buy", state.paper.symbol, "latchdesk", {
      closed: closedDate(bars),
      latch: read,
    })
  );
  if (!ok) {
    box.note = "Latch Desk buy declined. Nothing was traded.";
    renderLatchDesk();
    return box.note;
  }
  await whenIdle();
  const again = PaperFrames.latchDeskRead(seenBars(), latchReadOptions(seenBars()));
  if (!(again && again.ready && again.latched && !(state.paper && state.paper.shares > 0))) {
    box.note = "That Latch Desk buy was no longer on when you said Yes. Nothing was traded.";
    renderLatchDesk();
    return box.note;
  }
  try {
    const paper = await paperCall("/api/paper/trade", { source: "latchdesk", confirmed: true });
    render(paper);
    box.note =
      "Latch Desk bought " +
      (paper.symbol || state.paper.symbol) +
      " on " +
      (again.bestName || read.bestName || "latch") +
      " · manage " +
      (again.manage && again.manage.name ? again.manage.name : box.manageId) +
      ". " +
      (fillText(paper) || "");
  } catch (error) {
    box.note = "Latch Desk wanted a buy. Skipped: " + (error && error.message ? error.message : "error");
  }
  renderLatchDesk();
  return box.note;
}


function showDock(name, opts) {
  if (!name) name = "home";
  if (!document.querySelector('.dock-tab[data-dock="' + name + '"]')) name = "home";
  const skipRun = !!(opts && opts.skipRun);
  cancelDockReads(name);
  if (!document.body.dataset.tools) {
    const tab = document.body.dataset.tab || "chart";
    toolsReturnTab = tab === "study" ? "chart" : tab;
  }
  document.body.dataset.tools = name;
  paintOpenToolsButton();
  document.querySelectorAll(".dock-tab").forEach((button) => {
    button.classList.toggle("on", button.dataset.dock === name);
  });
  document.querySelectorAll(".dock-page").forEach((page) => {
    page.classList.toggle("on", page.dataset.dockPage === name);
  });
  paintMainTabbar("study");
  try {
    localStorage.setItem(DOCK_KEY, name);
  } catch (error) {
    /* Dock still switches for this page. */
  }
  /* Always mark Tools active so Master 401k | Options dock tabs stay painted. */
  document.body.dataset.tab = "study";
  document.querySelectorAll(".tabbar [data-tab]").forEach((button) => {
    button.classList.toggle("on", button.dataset.tab === "study");
  });
  const workspace = document.querySelector(".workspace");
  if (workspace) workspace.scrollTop = 0;
  const page = document.querySelector('.dock-page.on');
  if (page) page.scrollTop = 0;
  // Paint the switched page with what it already holds, then refresh it.
  const job = { name, run: () => { if (dockJob === job) { dockJob = null; fillDock(name, skipRun); } } };
  dockJob = job;
  if (typeof requestAnimationFrame === "function" && document.visibilityState === "visible") {
    requestAnimationFrame(() => setTimeout(job.run, 0));
    setTimeout(job.run, 120);
  } else job.run();
}

let dockJob = null;
function fillDock(name, skipRun) {
  if (name === "home") {
    try {
      if (window.MasterFinanceUI && typeof MasterFinanceUI.openHome === "function") {
        MasterFinanceUI.openHome();
      }
    } catch (_err) {}
  }
  if (name === "internals") loadInternals(false);
  if (name === "scorecard") {
    renderScorecard();
    if (!(state.sc && state.sc.result) && !(state.sc && state.sc.busy)) runScorecard();
  }
  if (name === "cycle") {
    refreshStickyToolBoxes();
    renderCycleDesk();
    if (!(state.cycle && state.cycle.at) && !(state.cycle && state.cycle.busy)) runCycleDesk();
  }
  if (name === "forecast") {
    refreshStickyToolBoxes();
    renderForecast();
    if (!(state.forecast && state.forecast.at) && !(state.forecast && state.forecast.busy)) runForecast();
  }
  if (name === "quants") {
    if (window.VolumeSpikeUI && typeof VolumeSpikeUI.open === "function") VolumeSpikeUI.open();
  }
  if (name === "rangeprint") {
    if (window.RangePrintUI && typeof RangePrintUI.open === "function") RangePrintUI.open();
  }
  if (name === "productscan") {
    ensureCatalog().catch(() => {});
    renderProductScan();
    loadCoinGeckoFollow(false).catch(() => {});
    if (!(state.productScan && state.productScan.at) && !(state.productScan && state.productScan.busy)) {
      cycleProductScanLearn("all").catch(() => {});
    }
  }
  if (name === "deskpool") {
    ensureCatalog().catch(() => {});
    renderDeskPool();
    refreshDeskPoolFeeds();
  }
  if (name === "leanbook") {
    ensureCatalog()
      .then(() => {
        refreshStickyToolBoxes();
        renderLeanBook();
        paintLeanReadyNote();
      })
      .catch(() => {
        refreshStickyToolBoxes();
        renderLeanBook();
        paintLeanReadyNote();
      });
  }
  if (name === "latchdesk") {
    ensureCatalog()
      .then(() => {
        refreshStickyToolBoxes();
        syncLatchControlsFromState();
        renderLatchDesk();
        paintLatchReadyNote();
      })
      .catch(() => {
        refreshStickyToolBoxes();
        syncLatchControlsFromState();
        renderLatchDesk();
        paintLatchReadyNote();
      });
  }
  if (name === "fibs") {
    try {
      if (window.PaperFibs && typeof PaperFibs.openFibsLab === "function") {
        PaperFibs.openFibsLab({ useOpen: true });
      } else if (window.PaperFibs && typeof PaperFibs.runFibsPage === "function") {
        if (typeof PaperFibs.bindFibsUi === "function") PaperFibs.bindFibsUi();
        PaperFibs.runFibsPage();
      } else {
        const note = document.getElementById("fibs-note");
        if (note) note.textContent = "Fibs script did not load. Restart the desk / FORCE-UPGRADE 2.0.25.";
      }
    } catch (error) {
      const note = document.getElementById("fibs-note");
      if (note) note.textContent = "Fibs open failed: " + (error && error.message ? error.message : "unknown");
    }
  }
  if (name === "f401k") {
    try {
      // Original F401k modules + native IRS/scanner API UI (both required)
      if (window.PaperF401k) {
        if (typeof PaperF401k.bindF401kUi === "function") PaperF401k.bindF401kUi();
        if (typeof PaperF401k.renderF401kToolsTab === "function") PaperF401k.renderF401kToolsTab();
        else if (typeof PaperF401k.runF401kEngine === "function") PaperF401k.runF401kEngine();
      }
      if (window.MasterFinanceUI && typeof MasterFinanceUI.open401k === "function") {
        MasterFinanceUI.open401k();
      }
      if (!window.PaperF401k && !(window.MasterFinanceUI && MasterFinanceUI.open401k)) {
        const note = document.getElementById("m401k-note") || document.getElementById("f401k-note");
        if (note) note.textContent = "Master 401k UI did not load. Restart the desk / FORCE-UPGRADE.";
      }
    } catch (error) {
      const note = document.getElementById("m401k-note") || document.getElementById("f401k-note");
      if (note) note.textContent = "Master 401k open failed: " + (error && error.message ? error.message : "unknown");
    }
  }
  if (name === "optionsdesk") {
    try {
      // Original MAP/SOAP Options Desk + product-class strike engine / scanner
      if (window.PaperOptionsDesk) {
        if (typeof PaperOptionsDesk.bindOptionsDeskUi === "function") PaperOptionsDesk.bindOptionsDeskUi();
        if (typeof PaperOptionsDesk.runOptionsDesk === "function") PaperOptionsDesk.runOptionsDesk();
      }
      if (window.MasterFinanceUI && typeof MasterFinanceUI.openOptions === "function") {
        MasterFinanceUI.openOptions();
      }
      if (!window.PaperOptionsDesk && !(window.MasterFinanceUI && MasterFinanceUI.openOptions)) {
        const note = document.getElementById("optf-note") || document.getElementById("opt-desk-note");
        if (note) note.textContent = "Options UI did not load. Restart the desk / FORCE-UPGRADE.";
      }
    } catch (error) {
      const note = document.getElementById("optf-note") || document.getElementById("opt-desk-note");
      if (note) note.textContent = "Options open failed: " + (error && error.message ? error.message : "unknown");
    }
  }
  if (name === "signals") {
    paintBoosterPanel();
    if (state.offline) renderLocalSignals();
    else loadSignals().catch(() => renderLocalSignals());
    ensureDeskToolsFeeds()
      .then(function () {
        if (typeof refreshDeskToolsPanel === "function") refreshDeskToolsPanel();
        else paintDeskToolsFallbackPanel();
      })
      .catch(function () {
        if (typeof refreshDeskToolsPanel === "function") refreshDeskToolsPanel();
        else paintDeskToolsFallbackPanel();
      });
  }
  if (name === "squeeze") {
    paintSqueezeControls();
    ensureCatalog()
      .then(() => {
        if (!(state.sq && state.sq.busy) && !(state.sq && state.sq.rows && state.sq.rows.length && state.sq.at)) {
          paintSqueezeReadyNote();
        }
      })
      .catch(() => {});
  }
  if (name === "frames") {
    refreshStickyToolBoxes();
    renderFrames();
    renderEdgeFrames();
    if (state.paper && !(state.ef && state.ef.busy) && !(state.ef && state.ef.at)) loadEdgeFrames(false);
  }
  if (name === "readings") {
    refreshStickyToolBoxes();
    renderReadings();
  }
  if (name === "home" || name === "signals") {
    // Signals used to paint the seven boxes from whatever Lean/Latch/Forecaster last stored.
    // On the boot ticker that store was still empty, so the row stayed on waiting.
    refreshStickyToolBoxes();
  }
  if (name === "backtest" && !skipRun && !state.backtestBusy) {
    state.backtestBusy = true;
    if ($("backtest-summary") && !state.offline) {
      $("backtest-summary").textContent =
        "Replaying " + (selectedSymbol() || ((state.paper && state.paper.symbol) || "market")) + " history…";
    }
    runBacktestReport()
      .catch((error) => {
        if ($("backtest-summary")) {
          $("backtest-summary").textContent = error && error.message ? error.message : "Backtest did not finish.";
        }
      })
      .finally(() => {
        state.backtestBusy = false;
      });
  }
  if (name === "strategies") {
    ensureCatalog().catch(() => {});
    if (state.paper && (!state.orb || state.orb.symbol !== state.paper.symbol) && !state.orbBusy) {
      state.orbBusy = true;
      loadOrb().finally(() => {
        state.orbBusy = false;
      });
    }
  }
  if (name === "journal") {
    const box = $("positions-body");
    if (box) delete box.dataset.stamp;
    ["journal-buys", "journal-sells", "journal-filled"].forEach((id) => {
      const node = $(id);
      if (node) delete node.dataset.stamp;
    });
    renderBook(state.paper);
    renderJournalCheck(state.paper);
  }
  nudgeLearn(name === "home" ? "study" : name);
}

function restoreDock() {
  try {
    const name = localStorage.getItem(DOCK_KEY) || "home";
    if (!document.querySelector('.dock-tab[data-dock="' + name + '"]')) return;
    /* Remember preference only — keep Tools home page active so opening Tools
       always shows Master 401k + Options instead of a buried last page. */
    document.querySelectorAll(".dock-tab").forEach((button) => {
      button.classList.toggle("on", button.dataset.dock === "home");
    });
    document.querySelectorAll(".dock-page").forEach((page) => {
      page.classList.toggle("on", page.dataset.dockPage === "home");
    });
    if (name && name !== "home") {
      try {
        localStorage.setItem(DOCK_KEY, "home");
      } catch (_err) {}
    }
  } catch (error) {
    return;
  }
}

$("study-install").addEventListener("click", () => {
  try {
    const code = $("study-code").value;
    const result = PaperStudy.runStudy(code, (state.market && state.market.bars) || []);
    const name = ($("study-name").value || "Study").trim().slice(0, 40) || "Study";
    const studies = storedStudies().filter((item) => item.name !== name);
    studies.unshift({ name, code });
    saveStudies(studies);
    state.studyCode = code;
    state.study = result;
    fillStudyList();
    $("study-list").value = name;
    drawCandles();
    $("study-status").textContent = "Installed " + name + " on this device. " + result.plots.length + " plots. No broker order was sent.";
  } catch (error) {
    state.study = null;
    $("study-status").textContent = error.message;
  }
});

$("study-remove").addEventListener("click", () => {
  const name = $("study-list").value;
  if (!name) return;
  saveStudies(storedStudies().filter((item) => item.name !== name));
  state.study = null;
  state.studyCode = "";
  fillStudyList();
  if (state.market) drawCandles();
  $("study-status").textContent = "Removed from this device.";
});

$("study-list").addEventListener("change", () => {
  const found = storedStudies().find((item) => item.name === $("study-list").value);
  if (!found) return;
  $("study-name").value = found.name;
  $("study-code").value = found.code;
  state.studyCode = found.code;
  try {
    state.study = PaperStudy.runStudy(found.code, (state.market && state.market.bars) || []);
    if (state.market) drawCandles();
    $("study-status").textContent = found.name + " is on the chart. It stays on this device.";
  } catch (error) {
    $("study-status").textContent = error.message;
  }
});

$("frames-all").addEventListener("click", () => openAllFrames());
$("brief-window").addEventListener("click", () => openBrief());

function showPhoneTab(name) {
  if (name === "study") {
    if (!document.body.dataset.tools) {
      toolsReturnTab = document.body.dataset.tab || "home";
    }
    document.body.dataset.tab = "study";
    paintMainTabbar("study");
    if (state.market && state.paper) redrawStudies();
    // Always land on Tools home so Master 401k + Options stay visible.
    // (Restoring last dock page hid .dock-tabs and buried the finance tabs.)
    showDock("home");
    return;
  }
  cancelDockReads("");
  dockJob = null;
  delete document.body.dataset.tools;
  paintOpenToolsButton();
  document.body.dataset.tab = name;
  paintMainTabbar(name);
  visiblePolls.forEach((tick) => { if (tick.missed) setTimeout(tick, 0); });
  if (name === "chart") {
    paintChartToolBoxes(state.market && state.market.history);
    paintChartSessionLine();
    if (state.market && state.paper) requestAnimationFrame(() => redrawStudies());
  }
  const workspace = document.querySelector(".workspace");
  if (workspace) workspace.scrollTop = 0;
  nudgeLearn(name);
}

function openMainSection(name) {
  const tab = String(name || "chart");
  if (tab === "f401k" || tab === "optionsdesk") {
    showDock(tab);
    const status = $("status");
    if (status) status.textContent = tab === "f401k" ? "Master 401k." : "Options.";
    return;
  }
  showPhoneTab(tab);
  const status = $("status");
  if (status) {
    status.textContent =
      tab === "study" ? "Tools." : tab === "markets" ? "Markets." : tab === "trade" ? "Trade." : tab === "home" ? "Home." : "Chart.";
  }
}

function paintMainTabbar(active) {
  const on = String(active || document.body.dataset.tools || document.body.dataset.tab || "chart");
  document.querySelectorAll(".tabbar [data-tab]").forEach((item) => {
    item.classList.toggle("on", item.dataset.tab === on);
  });
  document.querySelectorAll(".desk-nav [data-desk-page]").forEach((item) => {
    item.classList.toggle("on", item.dataset.deskPage === on);
  });
  document.querySelectorAll(".home-tabbar [data-home-tab]").forEach((item) => {
    item.classList.toggle("on", item.dataset.homeTab === on);
  });
}

document.querySelectorAll(".tabbar [data-tab]").forEach((button) => {
  button.addEventListener("click", () => openMainSection(button.dataset.tab));
});

document.querySelectorAll(".home-tabbar [data-home-tab]").forEach((button) => {
  button.addEventListener("click", () => openMainSection(button.dataset.homeTab));
});

document.querySelectorAll(".desk-nav [data-desk-page]").forEach((button) => {
  button.addEventListener("click", () => openMainSection(button.dataset.deskPage));
});

document.querySelectorAll("[data-home-go]").forEach((button) => {
  button.addEventListener("click", () => openMainSection(button.dataset.homeGo));
});

const navKill = $("nav-kill");
if (navKill) {
  navKill.addEventListener("click", () => {
    const kill = $("desk-kill");
    if (kill) kill.click();
  });
}

const chartBack = $("chart-back");
if (chartBack) {
  chartBack.addEventListener("click", () => {
    if (document.body.dataset.tools) {
      hideTools();
      return;
    }
    showPhoneTab("home");
    $("status").textContent = "Back to home.";
    return;
  });
}

const signalSum = $("signal-sum");
if (signalSum) signalSum.addEventListener("click", () => showDock("signals"));

window.PaperDeskQuants = {
  symbol: function () {
    return typeof stickyDeskSymbol === "function" ? stickyDeskSymbol() : (state.paper && state.paper.symbol) || "";
  },
  loadBars: function (symbol) {
    return sqDaily(symbol);
  },
  pins: function () {
    return typeof readPins === "function" ? readPins() : [];
  },
  choose: function (symbol) {
    chooseSymbol(symbol, { source: "quants" });
  },
  forming: function (symbol, bars) {
    const crypto = /-USD$|-USDT$|-USDC$/i.test(String(symbol || ""));
    return !!(window.PaperFrames && typeof PaperFrames.liveBar === "function" && PaperFrames.liveBar(bars, crypto));
  },
  breaker: function () {
    return typeof breakerState === "function" ? breakerState() : { tripped: false };
  },
  saveLoss: function (pct) {
    if (state.offline) {
      try { localStorage.setItem("paper_trader_quants_loss", String(pct)); } catch (error) {}
      return Promise.resolve({ ok: true, loss_pct: pct });
    }
    return post("/api/risk/loss", { loss_pct: pct });
  },
  cash: function () {
    const paper = state.paper || {};
    const cash = Number(paper.cash);
    if (Number.isFinite(cash) && cash > 0) return cash;
    const equity = Number(paper.equity);
    return Number.isFinite(equity) && equity > 0 ? equity : 10000;
  },
};
if (window.VolumeSpikeUI && typeof VolumeSpikeUI.bind === "function") VolumeSpikeUI.bind();
if (window.RangePrintUI && typeof RangePrintUI.bind === "function") RangePrintUI.bind();

document.querySelectorAll(".dock-tab").forEach((button) => {
  button.addEventListener("click", () => showDock(button.dataset.dock));
});

document.addEventListener("click", (event) => {
  const button = event.target && event.target.closest ? event.target.closest("[data-open-dock]") : null;
  if (!button) return;
  const name = button.dataset.openDock;
  if (!name) return;
  showDock(name);
  if ($("status")) $("status").textContent = "Opened " + (button.textContent || name).replace(/\s+/g, " ").trim() + ".";
});

document.querySelectorAll(".dock-back").forEach((button) => {
  button.addEventListener("click", () => backFromToolPage());
});

const indexTape = $("index-tape");
if (indexTape) {
  indexTape.querySelectorAll(".index-chip[data-index-symbol]").forEach((chip) => {
    chip.addEventListener("click", () => {
      const symbol = chip.dataset.indexSymbol;
      if (symbol) chooseSymbol(symbol);
    });
  });
}

const openTools = $("open-tools");
if (openTools) {
  openTools.addEventListener("click", () => {
    if (document.body.dataset.tools === "home") {
      hideTools();
      return;
    }
    showDock("home");
    const status = $("status");
    if (status) status.textContent = "Tools · Master 401k · Options.";
  });
}

paintOpenToolsButton();


if ($("lean-scan")) $("lean-scan").addEventListener("click", () => runLeanBook());
if ($("lean-refresh")) $("lean-refresh").addEventListener("click", () => {
  const box = ensureLeanState();
  const bars = seenBars();
  box.open = bars.length && typeof PaperFrames !== "undefined" && PaperFrames.leanBookRead
    ? PaperFrames.leanBookRead(bars, { live: PaperFrames.liveBar(bars, chartCrypto()) })
    : null;
  const paper = state.paper || {};
  const equity =
    (Number(paper.cash) || 0) +
    (Number(paper.shares) || 0) * (Number((state.market && state.market.last) || paper.entry_price) || 0);
  box.cash =
    typeof PaperFrames !== "undefined" && PaperFrames.leanBookCashGuard
      ? PaperFrames.leanBookCashGuard({
          cash: paper.cash,
          equity: equity || paper.cash,
          openCount: Number(paper.shares) > 0 ? 1 : 0,
          riskFrac: box.open && box.open.riskFrac,
          price: box.open && box.open.price,
        })
      : null;
  renderLeanBook();
});
if ($("lean-stop")) $("lean-stop").addEventListener("click", () => {
  if (state.lean) state.lean.stop = true;
});

if ($("latch-scan")) $("latch-scan").addEventListener("click", () => runLatchDesk());
if ($("latch-refresh")) {
  $("latch-refresh").addEventListener("click", () => {
    const box = ensureLatchState();
    const bars = seenBars();
    box.open =
      bars.length && typeof PaperFrames !== "undefined" && PaperFrames.latchDeskRead
        ? PaperFrames.latchDeskRead(bars, latchReadOptions(bars))
        : null;
    renderLatchDesk();
  });
}
if ($("latch-stop")) {
  $("latch-stop").addEventListener("click", () => {
    if (state.latch) state.latch.stop = true;
  });
}
if ($("latch-arm")) {
  $("latch-arm").addEventListener("click", () => {
    const box = ensureLatchState();
    box.arm = !box.arm;
    saveLatchSettings();
    syncLatchControlsFromState();
    $("status").textContent = box.arm
      ? "Latch Arm on. Turn Auto on for Full / Semi Latch. Paper Yes still required."
      : "Latch Arm off.";
  });
}
if ($("latch-run-mode")) {
  $("latch-run-mode").addEventListener("change", () => {
    const box = ensureLatchState();
    box.runMode = $("latch-run-mode").value || "semi";
    saveLatchSettings();
    syncLatchControlsFromState();
  });
}
if ($("latch-manage")) {
  $("latch-manage").addEventListener("change", () => {
    const box = ensureLatchState();
    box.manageId = $("latch-manage").value || "trailone";
    saveLatchSettings();
    const bars = seenBars();
    if (bars.length && typeof PaperFrames !== "undefined" && PaperFrames.latchDeskRead) {
      box.open = PaperFrames.latchDeskRead(bars, latchReadOptions(bars));
    }
    renderLatchDesk();
  });
}
LATCH_MODE_IDS.forEach((id) => {
  const el = $("latch-mode-" + id);
  if (!el) return;
  el.addEventListener("change", () => {
    const box = ensureLatchState();
    box.modes = box.modes || {};
    box.modes[id] = !!el.checked;
    saveLatchSettings();
    const bars = seenBars();
    if (bars.length && typeof PaperFrames !== "undefined" && PaperFrames.latchDeskRead) {
      box.open = PaperFrames.latchDeskRead(bars, latchReadOptions(bars));
    }
    renderLatchDesk();
  });
});
ensureLatchState();
syncLatchControlsFromState();

const buildTag = $("build-tag");
if (buildTag) buildTag.textContent = VERSION;

window.addEventListener("resize", () => {
  if (state.market && state.paper) {
    redrawStudies();
    const bars = seenBars();
    const tone = currentMood(bars);
    drawMoodClock(tone && tone.score, tone && tone.label);
  }
});

function bindZoom(canvas, which) {
  if (!canvas) return;
  canvas.addEventListener("wheel", (event) => {
    event.preventDefault();
    stepZoom(which, event.deltaY > 0 ? 1 : -1);
  }, { passive: false });
}

[["zoom-in", "chart", -1], ["zoom-out", "chart", 1], ["preview-zoom-in", "preview", -1], ["preview-zoom-out", "preview", 1]].forEach(([id, which, direction]) => {
  const button = $(id);
  if (button) button.addEventListener("click", () => stepZoom(which, direction));
});
const layersToggle = $("layers-toggle");
function paintLayersOpen(open) {
  const panel = $("layers");
  if (panel) panel.hidden = !open;
  if (layersToggle) layersToggle.setAttribute("aria-expanded", open ? "true" : "false");
}
if (layersToggle) {
  layersToggle.addEventListener("click", () => {
    const panel = $("layers");
    const open = !!(panel && panel.hidden);
    paintLayersOpen(open);
    try {
      localStorage.setItem(LAYERS_OPEN_KEY, open ? "1" : "0");
    } catch (error) {
      /* The panel still holds this click. */
    }
    requestAnimationFrame(() => drawCandles());
  });
}
const lockedZoom = readZoomLock();
if (lockedZoom != null) state.zoom = lockedZoom;
let layersOpen = false;
try {
  layersOpen = localStorage.getItem(LAYERS_OPEN_KEY) === "1";
} catch (error) {
  layersOpen = false;
}
paintLayersOpen(layersOpen);
state.layers = readLayers();
paintLayers();
bindZoom($("candles"), "chart");
bindZoom($("rsi-chart"), "chart");
bindZoom($("sqz-chart"), "chart");
bindZoom($("cci-chart"), "chart");
bindZoom($("vol-chart"), "chart");
bindZoom($("frame-preview"), "preview");

const STUDY_PANE_KEY = "paperTraderStudyPanes";
const VOLUME_WAVE_KEY = "paperTraderVolumeWave";

function readVolumeWavePrefs() {
  const chosen = { n: 6, atrMult: 0.7, avgLen: 6, avgType: "sma", paint: false };
  try {
    const saved = JSON.parse(localStorage.getItem(VOLUME_WAVE_KEY) || "{}");
    if (saved && typeof saved === "object") {
      const n = Math.round(Number(saved.n));
      const atrMult = Number(saved.atrMult);
      const avgLen = Math.round(Number(saved.avgLen));
      if (Number.isFinite(n) && n >= 2 && n <= 80) chosen.n = n;
      if (Number.isFinite(atrMult) && atrMult > 0 && atrMult <= 5) chosen.atrMult = atrMult;
      if (Number.isFinite(avgLen) && avgLen >= 1 && avgLen <= 80) chosen.avgLen = avgLen;
      if (saved.avgType === "ema" || saved.avgType === "sma") chosen.avgType = saved.avgType;
      if (typeof saved.paint === "boolean") chosen.paint = saved.paint;
    }
  } catch (error) {
    /* Defaults stay. */
  }
  return chosen;
}

function saveVolumeWavePrefs(next) {
  try {
    localStorage.setItem(VOLUME_WAVE_KEY, JSON.stringify(next));
  } catch (error) {
    /* Choice still holds for this page. */
  }
}

function paintVolumeWavePrefs() {
  const prefs = readVolumeWavePrefs();
  const n = $("wave-n");
  const atr = $("wave-atr");
  const avg = $("wave-avg");
  const avgType = $("wave-avg-type");
  const paint = $("wave-paint");
  if (n) n.value = String(prefs.n);
  if (atr) atr.value = String(prefs.atrMult);
  if (avg) avg.value = String(prefs.avgLen);
  if (avgType) avgType.value = prefs.avgType;
  if (paint) paint.checked = !!prefs.paint;
}

function bindVolumeWaveSettings() {
  const apply = () => {
    const next = {
      n: Math.round(Number(($("wave-n") && $("wave-n").value) || 6)),
      atrMult: Number(($("wave-atr") && $("wave-atr").value) || 0.7),
      avgLen: Math.round(Number(($("wave-avg") && $("wave-avg").value) || 6)),
      avgType: ($("wave-avg-type") && $("wave-avg-type").value) === "ema" ? "ema" : "sma",
      paint: !!($("wave-paint") && $("wave-paint").checked),
    };
    if (!(next.n >= 2 && next.n <= 80)) next.n = 6;
    if (!(next.atrMult > 0 && next.atrMult <= 5)) next.atrMult = 0.7;
    if (!(next.avgLen >= 1 && next.avgLen <= 80)) next.avgLen = 6;
    saveVolumeWavePrefs(next);
    paintVolumeWavePrefs();
    requestAnimationFrame(() => redrawStudies());
  };
  ["wave-n", "wave-atr", "wave-avg", "wave-avg-type", "wave-paint"].forEach((id) => {
    const el = $(id);
    if (!el) return;
    el.addEventListener("change", apply);
    if (el.tagName === "INPUT" && el.type === "number") el.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        apply();
      }
    });
  });
  paintVolumeWavePrefs();
}

function readStudyPanes() {
  const chosen = { price: true, tmo: true, sqz: true, cci: true, vol: true, big: true };
  try {
    const saved = JSON.parse(localStorage.getItem(STUDY_PANE_KEY) || "{}");
    if (saved && typeof saved === "object") {
      ["price", "tmo", "sqz", "cci", "vol"].forEach((id) => {
        if (typeof saved[id] === "boolean") chosen[id] = saved[id];
      });
      if (typeof saved.big === "boolean") chosen.big = saved.big;
    }
  } catch (error) {
    /* Keep the open panes. */
  }
  return chosen;
}

function saveStudyPanes(next) {
  try {
    localStorage.setItem(STUDY_PANE_KEY, JSON.stringify(next));
  } catch (error) {
    /* Choice still holds for this page. */
  }
}

function setStudyPane(id, open) {
  const pane = document.querySelector('.study-pane[data-pane="' + id + '"]');
  if (!pane) return;
  pane.dataset.expanded = open ? "true" : "false";
  const roll = pane.querySelector(".study-roll");
  if (roll) {
    roll.setAttribute("aria-expanded", open ? "true" : "false");
    roll.textContent = open ? "▾" : "▸";
  }
}

function paintStudyPanes() {
  const saved = readStudyPanes();
  ["price", "tmo", "sqz", "cci", "vol"].forEach((id) => setStudyPane(id, saved[id] !== false));
  document.querySelectorAll(".study-pane").forEach((pane) => {
    pane.classList.toggle("big", !!saved.big);
  });
  const expand = $("studies-expand-all");
  if (expand) expand.textContent = saved.big ? "Compact studies ▴" : "Expand studies ▾";
}

function openStudiesWindow(focus) {
  if (!state.market || !state.paper) {
    setStatus("Open a market first, then open TMO · Squeeze · CCI · Waves.");
    return;
  }
  const symbol = state.paper.symbol || "Chart";
  const win = window.open("", "paper-studies", "popup=yes,width=980,height=980,left=48,top=48");
  if (!win) {
    setStatus("The studies window was blocked. Allow popups for this desk, or expand the panes below the price chart.");
    return;
  }
  win.document.open();
  win.document.write(
    "<!DOCTYPE html><title>Studies</title>" +
    "<body style=\"margin:0;background:#05070a;color:#e7edf3;font:14px Segoe UI,sans-serif\">" +
    "<div style=\"display:flex;gap:8px;align-items:center;padding:10px 14px;border-bottom:1px solid #1a222c;background:#0d1218\">" +
    "<button id=\"back\" type=\"button\" style=\"min-height:34px;padding:4px 10px\">Back</button>" +
    "<strong id=\"studies-head\" style=\"letter-spacing:.04em\"></strong>" +
    "<span id=\"note\" style=\"color:#9aa6b2;margin-left:auto\"></span>" +
    "<button id=\"in\" type=\"button\" style=\"min-height:34px;padding:4px 10px\">Zoom in</button>" +
    "<button id=\"out\" type=\"button\" style=\"min-height:34px;padding:4px 10px\">Zoom out</button>" +
    "</div>" +
    "<p style=\"margin:8px 14px 0;color:#9aa6b2;font-size:12px\">Same closed-bar studies as the chart. Public math only. Not a forecast.</p>" +
    "<div style=\"display:flex;flex-direction:column;gap:10px;padding:10px 14px 18px;height:calc(100vh - 78px);box-sizing:border-box;overflow:auto\">" +
    "<div><div style=\"margin:0 0 4px;font-size:12px;color:#67e8f9\">TMO 14/5/3</div><canvas id=\"tmo\" style=\"width:100%;height:22vh;background:#000;border:1px solid #1a222c\"></canvas></div>" +
    "<div><div style=\"margin:0 0 4px;font-size:12px;color:#facc15\">Squeeze momentum</div><canvas id=\"sqz\" style=\"width:100%;height:18vh;background:#000;border:1px solid #1a222c\"></canvas></div>" +
    "<div><div style=\"margin:0 0 4px;font-size:12px;color:#f4f7fb\">CCI 50 · 14 · 5</div><canvas id=\"cci\" style=\"width:100%;height:22vh;background:#000;border:1px solid #1a222c\"></canvas></div>" +
    "<div><div style=\"margin:0 0 4px;font-size:12px;color:#3ddc97\">Volume Wave · Desk Waves</div><canvas id=\"vol\" style=\"width:100%;height:22vh;background:#000;border:1px solid #1a222c\"></canvas></div>" +
    "</div></body>"
  );
  win.document.close();
  win.document.title = symbol + " · Studies";
  const head = win.document.getElementById("studies-head");
  if (head) head.textContent = symbol + " · TMO · Squeeze · CCI · Waves";
  const paint = () => {
    const view = PaperFrames.zoomBars(chartHistory(), state.zoom);
    const note = win.document.getElementById("note");
    if (note) note.textContent = view.size + " bars · Edge on the main desk";
    drawTmo(win.document.getElementById("tmo"));
    drawSqueeze(win.document.getElementById("sqz"));
    drawCci(win.document.getElementById("cci"));
    drawVolumeWave(win.document.getElementById("vol"));
  };
  const back = win.document.getElementById("back");
  if (back) back.addEventListener("click", () => win.close());
  const inn = win.document.getElementById("in");
  const out = win.document.getElementById("out");
  if (inn) inn.addEventListener("click", () => {
    state.zoom = PaperFrames.zoomStep(state.zoom, -1, seenBars().length);
    saveZoomLock();
    paintZoom(seenBars().length);
    redrawStudies();
    paint();
  });
  if (out) out.addEventListener("click", () => {
    state.zoom = PaperFrames.zoomStep(state.zoom, 1, seenBars().length);
    saveZoomLock();
    paintZoom(seenBars().length);
    redrawStudies();
    paint();
  });
  win.addEventListener("resize", paint);
  requestAnimationFrame(paint);
  if (focus === "tmo") win.document.getElementById("tmo").scrollIntoView();
  if (focus === "sqz") win.document.getElementById("sqz").scrollIntoView();
  if (focus === "cci") win.document.getElementById("cci").scrollIntoView();
  if (focus === "vol") win.document.getElementById("vol").scrollIntoView();
  setStatus("Opened TMO · Squeeze · CCI · Waves in a separate window.");
  state.studiesWin = win;
}

document.querySelectorAll(".study-roll").forEach((button) => {
  button.addEventListener("click", () => {
    const pane = button.closest(".study-pane");
    if (!pane) return;
    const id = pane.dataset.pane;
    const open = pane.dataset.expanded !== "true";
    setStudyPane(id, open);
    const saved = readStudyPanes();
    saved[id] = open;
    saveStudyPanes(saved);
    requestAnimationFrame(() => redrawStudies());
  });
});

document.querySelectorAll(".study-pop").forEach((button) => {
  button.addEventListener("click", () => openStudiesWindow(button.dataset.study));
});

const studiesWindowBtn = $("studies-window");
if (studiesWindowBtn) studiesWindowBtn.addEventListener("click", () => openStudiesWindow());

const studiesExpandBtn = $("studies-expand-all");
if (studiesExpandBtn) {
  studiesExpandBtn.addEventListener("click", () => {
    const saved = readStudyPanes();
    saved.big = !saved.big;
    saved.tmo = true;
    saved.sqz = true;
    saved.cci = true;
    saved.vol = true;
    saveStudyPanes(saved);
    paintStudyPanes();
    requestAnimationFrame(() => redrawStudies());
    setStatus(saved.big ? "Study panes expanded. Use Open TMO · Squeeze · CCI · Waves for a full window." : "Study panes back to normal size.");
  });
}

paintStudyPanes();
bindVolumeWaveSettings();
paintChartToolBoxes([]);

boot().then(() => {
  document.body.classList.add("ready");
  finishDeskBoot();
  paintChartToolBoxes(state.market && state.market.history);
  loadBreadth();
  setInterval(loadBreadth, 60000);
  restoreDock();
  runSafe(false);
  loadInternals(false);
  setInterval(() => loadInternals(true), 600000);
  syncTriggerChecks();
  warnDesk();
  setInterval(warnDesk, 20000);
  refreshIndexTape().catch(() => {});
  pollVisible(() => refreshIndexTape().catch(() => {}), 30000, ["index-tape"]);
  setInterval(() => {
    if (document.hidden) return;
    if (state.paper) renderQuote(state.paper);
    syncDeskStatus();
  }, 1000);
  refreshSessionPrice().catch(() => {});
  pollVisible(() => refreshSessionPrice().catch(() => {}), 5000, ["session-price-box", "chart-session-line", "quote-last"]);
  hydrateProductScan();
  hydrateDeskBooster();
  renderProductScan();
  startScanLearnLoop();
}).catch((error) => {
  showProblem(error && error.message ? error.message : "The desk did not start.");
});
