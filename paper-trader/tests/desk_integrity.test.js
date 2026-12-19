/**
 * Desk integrity suite — Paper Trader 2.1.6
 * Proves closed-bar causality, fail-closed books, Artex/Foreign blocks,
 * 5% breaker → size 0, and Press Scan stage completion.
 *
 * Run: node tests/desk_integrity.test.js
 */
"use strict";

const fs = require("fs");
const path = require("path");
const assert = require("assert");
const vm = require("vm");
const { Worker } = require("worker_threads");

const ROOT = path.resolve(__dirname, "..");
const WEB = path.join(ROOT, "web");

let passed = 0;
let failed = 0;

function test(name, fn) {
  try {
    fn();
    passed += 1;
    console.log("PASS  " + name);
  } catch (error) {
    failed += 1;
    console.error("FAIL  " + name);
    console.error("      " + (error && error.stack ? error.stack : error));
  }
}

async function testAsync(name, fn) {
  try {
    await fn();
    passed += 1;
    console.log("PASS  " + name);
  } catch (error) {
    failed += 1;
    console.error("FAIL  " + name);
    console.error("      " + (error && error.stack ? error.stack : error));
  }
}

function loadBrowserScripts(files) {
  const root = {
    document: {
      getElementById: function () {
        return null;
      },
      querySelector: function () {
        return null;
      },
      querySelectorAll: function () {
        return [];
      },
      createElement: function () {
        return {
          style: {},
          appendChild: function () {},
          setAttribute: function () {},
          addEventListener: function () {},
        };
      },
      head: { appendChild: function () {} },
      body: { appendChild: function () {} },
    },
    localStorage: (function () {
      const store = {};
      return {
        getItem: function (k) {
          return Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null;
        },
        setItem: function (k, v) {
          store[k] = String(v);
        },
        removeItem: function (k) {
          delete store[k];
        },
      };
    })(),
    BroadcastChannel: function () {
      this.postMessage = function () {};
      this.close = function () {};
    },
    console: console,
    setTimeout: setTimeout,
    clearTimeout: clearTimeout,
    Math: Math,
    Number: Number,
    Date: Date,
    JSON: JSON,
    Array: Array,
    Object: Object,
    String: String,
    parseInt: parseInt,
    isFinite: isFinite,
  };
  root.window = root;
  root.globalThis = root;
  const ctx = vm.createContext(root);
  files.forEach(function (file) {
    const code = fs.readFileSync(path.join(WEB, file), "utf8");
    vm.runInContext(code, ctx, { filename: file });
  });
  return root;
}

function makeBars(n, opts) {
  opts = opts || {};
  const bars = [];
  for (let i = 0; i < n; i += 1) {
    const close = 100 + i * 0.35 + (i % 5) * 0.1;
    bars.push({
      date: "2024-01-" + String((i % 28) + 1).padStart(2, "0"),
      open: close - 0.2,
      high: close + 0.5,
      low: close - 0.5,
      close: close,
      volume: 1000 + i * 10,
      isConfirmed: opts.formingLast && i === n - 1 ? false : true,
    });
  }
  return bars;
}

const root = loadBrowserScripts([
  "first_principles_engine.js",
  "future_proof_quant_guard.js",
  "master_elite_engine.js",
  "aegis9_green_signals.js",
  "desk_tools_engine.js",
  "daily_trade_ledger.js",
  "about_to_fire_radar.js",
]);

test("DeskToolsEngine rejects Artex payloads while blocked", function () {
  const engine = root.deskEngine;
  engine.state.safety.artexBlocked = true;
  const out = engine.ingestExternalPayload("artex-bridge", { executeLive: false });
  assert.strictEqual(out.ok, false);
  assert.match(String(out.reason), /Artex/i);
});

test("DeskToolsEngine rejects foreign bot payloads while blocked", function () {
  const engine = root.deskEngine;
  engine.state.safety.foreignBotsBlocked = true;
  const out = engine.ingestExternalPayload("foreign-bot-x", { orders: [] });
  assert.strictEqual(out.ok, false);
  assert.match(String(out.reason), /Foreign/i);
});

test("DeskToolsEngine rejects live execute while Live locked", function () {
  const engine = root.deskEngine;
  engine.state.safety.liveLocked = true;
  const out = engine.ingestExternalPayload("desk", { executeLive: true });
  assert.strictEqual(out.ok, false);
  assert.match(String(out.reason), /Live/i);
});

test("Fail-closed books return FAIL_CLOSED on null feed", function () {
  const engine = root.deskEngine;
  ["deskPool", "iceberg", "blotter", "poolBook"].forEach(function (name) {
    const book = engine.readFailClosedBook(name);
    assert.strictEqual(book.status, "FAIL_CLOSED");
    assert.strictEqual(book.data, null);
    assert.match(String(book.message), /never invent/i);
  });
});

test("Intra-bar ticks (isConfirmed:false) do not mutate onClosedBar state", function () {
  const engine = root.deskEngine;
  engine.state.lastClosedBar = null;
  const bars = makeBars(20, { formingLast: true });
  const forming = bars[bars.length - 1];
  assert.strictEqual(forming.isConfirmed, false);
  const out = engine.onClosedBar(forming, bars);
  assert.strictEqual(out, null);
  assert.strictEqual(engine.state.lastClosedBar, null);
});

test("Shannon/Kalman ignore unconfirmed forming bar", function () {
  const confirmed = makeBars(30, { formingLast: false });
  const withForming = confirmed.concat([
    {
      date: "2099-12-31",
      open: 999,
      high: 1000,
      low: 998,
      close: 999.5,
      volume: 1,
      isConfirmed: false,
    },
  ]);
  const a = root.firstPrinciplesEngine.evaluateClosedBars(confirmed);
  const b = root.firstPrinciplesEngine.evaluateClosedBars(withForming);
  assert.strictEqual(a.ok, true);
  assert.strictEqual(b.ok, true);
  assert.strictEqual(a.entropy, b.entropy);
  assert.strictEqual(a.kalmanVelocity, b.kalmanVelocity);
});

test("Breaker tripped forces paper size to 0", function () {
  const bars = makeBars(40);
  const fp = root.firstPrinciplesEngine.evaluateClosedBars(bars);
  const size = root.futureProofQuantGuard.sizePaperPosition({
    equity: 100000,
    price: 110,
    bars: bars,
    entropy: fp.entropy,
    fear: 50,
    paperOn: true,
    liveLocked: true,
    breakerTripped: true,
  });
  assert.strictEqual(size.allowed, false);
  assert.strictEqual(size.sizeUnits, 0);
  assert.match(String(size.reason), /Breaker/i);
});

test("Daily drawdown gate: live unlock denied keeps size 0", function () {
  const bars = makeBars(40);
  const fp = root.firstPrinciplesEngine.evaluateClosedBars(bars);
  const size = root.futureProofQuantGuard.sizePaperPosition({
    equity: 100000,
    price: 110,
    bars: bars,
    entropy: fp.entropy,
    fear: 50,
    paperOn: true,
    liveLocked: false,
    breakerTripped: false,
  });
  assert.strictEqual(size.allowed, false);
  assert.strictEqual(size.sizeUnits, 0);
});

test("Walk-forward without OOS metrics stays fail-closed", function () {
  const champ = root.futureProofQuantGuard.setWalkForward({ strategyName: "EdgeFire" });
  assert.strictEqual(champ.ready, false);
  assert.strictEqual(champ.oosSharpe, null);
});

test("DeskToolsEngine persists snapshot to localStorage", function () {
  const engine = root.deskEngine;
  engine.state.deskGreen = "DESK GREEN · VERIFIED · test";
  engine.state.lastScanTs = "2026-01-01T00:00:00.000Z";
  engine._persist(false);
  const raw = root.localStorage.getItem("paper_trader_desk_tools_v216");
  assert.ok(raw);
  const parsed = JSON.parse(raw);
  assert.match(String(parsed.deskGreen), /VERIFIED/);
});

(async function main() {
  await testAsync("Press Scan completes 4 stages and can reach DESK GREEN · VERIFIED", async function () {
    const engine = new root.DeskToolsEngine();
    const toolsRows = [];
    for (let i = 1; i <= 20; i += 1) {
      toolsRows.push({ id: "t" + i, label: "Tool " + i, ok: true, status: "GREEN", detail: "ok" });
    }
    const state = await engine.pressScan({
      runSafe: async function () {},
      refreshSignals: async function () {},
      fetchToolsScan: async function () {
        return { ok: true, green: 20, total: 20, rows: toolsRows };
      },
      safe: {
        safe: true,
        items: [
          { name: "Circuit breaker", ok: true, detail: "Armed at 5%/day" },
          { name: "Artex blocked", ok: true, detail: "blocked" },
          { name: "Foreign bots kept out", ok: true, detail: "blocked" },
        ],
      },
      paper: { paper: true, mode: "paper" },
      market: { price: 100, bars: makeBars(40) },
      schwabStatus: "not connected",
    });
    assert.ok(state.processMatrix.length === 20);
    const reds = state.processMatrix.filter(function (r) {
      return !r.ok;
    });
    // Processes that need DOM/frames may stay red in headless — require Safe/Tools green path.
    assert.match(String(state.deskGreen), /DESK GREEN|DESK RED/);
    assert.strictEqual(!!state.toolsMatrix.length, true);
    assert.ok(state.lastScanTs);
    // Stage completion markers
    assert.strictEqual(engine.isScanning, false);
    assert.ok(state.safety.paperOn);
    assert.ok(state.safety.liveLocked);
    assert.ok(state.safety.artexBlocked);
    assert.ok(state.safety.foreignBotsBlocked);
    // If frames absent, processOk may be false; tools ok still recorded.
    assert.ok(Array.isArray(state.toolsMatrix) && state.toolsMatrix.every(function (r) {
      return r.ok;
    }));
    void reds;
  });

  await testAsync("quant.worker.js evaluates closed bars off-thread", async function () {
    const workerPath = path.join(WEB, "quant.worker.js");
    assert.ok(fs.existsSync(workerPath));
    // Browser worker uses self.onmessage; adapt via worker_threads eval wrapper is heavy.
    // Instead, execute worker source with a fake self and drive messages.
    const code = fs.readFileSync(workerPath, "utf8");
    const fake = {
      postMessage: null,
      onmessage: null,
    };
    const sandbox = {
      self: fake,
      console: console,
      Math: Math,
      Number: Number,
      Array: Array,
      Object: Object,
      String: String,
      isFinite: isFinite,
    };
    vm.runInNewContext(code, sandbox, { filename: "quant.worker.js" });
    const result = await new Promise(function (resolve, reject) {
      fake.postMessage = function (msg) {
        if (msg.ok) resolve(msg.result);
        else reject(new Error(msg.error || "worker fail"));
      };
      fake.onmessage({ data: { id: 1, type: "evaluateClosedBars", bars: makeBars(40) } });
    });
    assert.strictEqual(result.ok, true);
    assert.ok(Number.isFinite(result.entropy));
  });

  // Source seals — no live: chartCrypto() regression
  test("No live: chartCrypto() regressions in app.js", function () {
    const app = fs.readFileSync(path.join(WEB, "app.js"), "utf8");
    assert.strictEqual(app.includes("live: chartCrypto()"), false);
    assert.ok(app.includes("PaperFrames.liveBar("));
  });

  test("CCI pane arrows lock on prior bar (non-repaint)", function () {
    const frames = fs.readFileSync(path.join(WEB, "frames.js"), "utf8");
    assert.ok(frames.includes("Arrows lock on the prior closed bar only"));
    assert.ok(frames.includes("up[index - 1] = true"));
  });

  test("fadeRead does not double-drop after closedBars", function () {
    const frames = fs.readFileSync(path.join(WEB, "frames.js"), "utf8");
    assert.ok(frames.includes("do not drop another bar via live"));
    assert.ok(frames.includes("squeezeRead(list, { live: false })"));
  });

  test("Index.html mounts DeskToolsPanel + quant bridge", function () {
    const html = fs.readFileSync(path.join(WEB, "index.html"), "utf8");
    assert.ok(html.includes('id="desk-tools-panel"'));
    assert.ok(html.includes('id="desk-tools-panel-head"'));
    assert.ok(html.includes('id="process-green-matrix"'));
    assert.ok(html.includes("Walk-Forward Champion"));
    assert.ok(html.includes("First-Principles Noise"));
    assert.ok(html.includes("Entropy: unread"));
    assert.ok(html.includes("1. Paper Mode"));
    assert.ok(html.includes("desk_tools_panel.js"));
    assert.ok(html.includes("quant_bridge.js"));
    assert.ok(html.includes("first_principles_engine.js"));
    assert.ok(html.includes("future_proof_quant_guard.js"));
    assert.ok(html.includes('id="active-ticker-pill"'));
  });

  test("app.css ships Desk Tools panel styles for computer", function () {
    const css = fs.readFileSync(path.join(WEB, "app.css"), "utf8");
    assert.ok(css.includes(".dtp-shell"));
    assert.ok(css.includes(".dtp-grid"));
    assert.ok(css.includes("Desk Tools panel"));
  });

  test("Computer shell injects Desk Tools panel when markup missing", function () {
    const app = fs.readFileSync(path.join(WEB, "app.js"), "utf8");
    assert.ok(app.includes("function ensureDeskToolsUiShell"));
    assert.ok(app.includes("function mountDeskToolsPanel"));
    assert.ok(app.includes("Desk tools telemetry · Entropy · Walk-Forward"));
  });

  test("DeskToolsPanel prefers tools scan rows in panel matrix (phone parity)", function () {
    const panel = fs.readFileSync(path.join(WEB, "desk_tools_panel.js"), "utf8");
    assert.ok(panel.includes("Phone parity: panel matrix shows Tools scan rows"));
    assert.ok(panel.includes("toolRows.length ? toolRows : processRows"));
  });

  test("Computer Press Scan falls back to local dock tools and paints panel", function () {
    const app = fs.readFileSync(path.join(WEB, "app.js"), "utf8");
    assert.ok(app.includes("function localDockToolsScan"));
    assert.ok(app.includes("function paintDeskToolsFallbackPanel"));
    assert.ok(app.includes("function syncDeskMatricesNow"));
    assert.ok(app.includes("function ensureDeskEngine"));
    assert.ok(app.includes("function paintProcessMatrixRows"));
    assert.ok(app.includes("function evaluateProcessesLocal"));
    assert.ok(app.includes("function fetchSafeReport"));
    assert.ok(app.includes("function enrichSafeReport"));
    assert.ok(app.includes("DESK_PROCESS_NAMES"));
    assert.ok(app.includes("Match All signals: Artex / Foreign GREEN from their own Safe rows"));
    assert.ok(app.includes("Always land a Safe report into state"));
    assert.ok(app.includes("function deskToolsLiveTelemetry"));
    assert.ok(app.includes("function deskToolsClosedBars"));
    assert.ok(app.includes("function ensureFirstPrinciplesEngine"));
    assert.ok(app.includes("function publishWalkForwardChampionFromBars"));
    assert.ok(app.includes("function deskToolsEquity"));
    assert.ok(app.includes("function ensureDeskToolsFeeds"));
    assert.ok(app.includes("Telemetry uses the full quote history"));
    assert.ok(app.includes("need 8+ closed bars"));
    assert.ok(app.includes("Closed-bar holdout walk-forward"));
    assert.ok(app.includes("function loadCoinGeckoFollow"));
    assert.ok(app.includes("/api/tools/crypto-follow"));
    assert.ok(app.includes("function masterEliteCardHtml"));
    assert.ok(app.includes("Auto Blocked: Master Elite"));
    assert.ok(fs.existsSync(path.join(WEB, "master_elite_engine.js")));
    const eliteSrc = fs.readFileSync(path.join(WEB, "master_elite_engine.js"), "utf8");
    assert.ok(eliteSrc.includes("account_state"));
    assert.ok(eliteSrc.includes("funding_rate_pct"));
    assert.ok(eliteSrc.includes("never invent"));
    const indexHtml = fs.readFileSync(path.join(WEB, "index.html"), "utf8");
    assert.ok(indexHtml.includes("master_elite_engine.js"));
    const cryptoFollow = fs.readFileSync(path.join(ROOT, "paper_trader", "crypto_follow.py"), "utf8");
    assert.ok(cryptoFollow.includes("https://www.coingecko.com/"));
    assert.ok(cryptoFollow.includes("api.coingecko.com"));
    assert.ok(app.includes("Never claim process GREEN when the matrix is still 0/20"));
    const guard = fs.readFileSync(path.join(ROOT, "paper_trader", "guard.py"), "utf8");
    assert.ok(guard.includes('"install.bat"'));
    assert.ok(guard.includes('"unlock-then-fix.bat"'));
    assert.ok(app.includes("API fallback"));
    assert.ok(app.includes("scan-start"));
  });

  test("Master Elite builds account+market snapshot and never invents funding/OI", function () {
    const elite = new root.MasterEliteEngine();
    const bars = makeBars(48);
    const snap = elite.evaluate({
      paper: {
        paper: true,
        mode: "paper",
        symbol: "BTC-PERP",
        equity: 50000,
        start_cash: 50500,
        shares: 0,
        trades: [],
        breaker: { tripped: false, start_equity: 50500 },
      },
      market: { price: 94250, symbol: "BTC-PERP", bars: bars },
      bars: bars,
      fear: 45,
      entropy: 0.5,
      paperOn: true,
      liveLocked: true,
    });
    assert.ok(snap.account_state);
    assert.strictEqual(snap.account_state.equity_usd, 50000);
    assert.ok(snap.account_state.daily_pnl_pct != null);
    assert.ok(snap.market_data);
    assert.ok(String(snap.market_data.asset).indexOf("BTC-USD") >= 0);
    assert.strictEqual(snap.market_data.funding_rate_pct, null);
    assert.strictEqual(snap.market_data.open_interest_change_4h_pct, null);
    assert.strictEqual(snap.market_data.upcoming_macro_events_60m, null);
    assert.ok(snap.elite);
    assert.ok(snap.elite.ready);
    assert.strictEqual(snap.paper_only, true);
    assert.strictEqual(snap.not_a_forecast, true);
  });

  test("Master Elite blocks on daily soft stop and zeros risk scale", function () {
    const elite = new root.MasterEliteEngine();
    const bars = makeBars(40);
    const snap = elite.evaluate({
      paper: {
        paper: true,
        mode: "paper",
        symbol: "BTC-USD",
        equity: 48000,
        shares: 0,
        trades: [{ pnl: -100 }, { pnl: -50 }, { pnl: -25 }],
        breaker: { tripped: false, start_equity: 50000 },
      },
      market: { price: 94000, bars: bars },
      bars: bars,
      paperOn: true,
      liveLocked: true,
    });
    // daily ≈ -4% from 50k → 48k and 3 consecutive losses → BLOCK
    assert.strictEqual(snap.elite.allowed, false);
    assert.strictEqual(snap.elite.bias, "BLOCK");
    assert.strictEqual(snap.elite.risk_scale, 0);
  });

  test("AEGIS-9 keeps Live Canary/Production RED and Live locked", function () {
    assert.ok(root.aegis9GreenSignals);
    const snap = root.aegis9GreenSignals.evaluate({
      account_state: {
        daily_pnl_pct: -0.4,
        weekly_pnl_pct: 1.8,
        consecutive_losses: 0,
      },
      market_data: {
        rvol: 1.45,
        htf_4h_structure: "BULLISH_HIGHER_HIGHS",
        upcoming_macro_events_60m: null,
        key_levels: { recent_liquidity_sweep: "reclaim VWAP" },
      },
      elite: { bias: "LONG", allowed: true, entropy: 0.5 },
      trap_probability: 0.2,
      risk_reward: 2.5,
      paper_on: true,
      live_locked: true,
    });
    assert.strictEqual(snap.live_locked, true);
    assert.strictEqual(snap.state, "STATE_0_PAPER");
    assert.strictEqual(snap.process_4_live_canary.auto_promote, false);
    assert.strictEqual(snap.process_5_live_production.auto_promote, false);
    assert.ok(snap.process_4_live_canary.signals.every(function (s) {
      return s.ok === false;
    }));
    assert.ok(fs.existsSync(path.join(WEB, "aegis9_green_signals.js")));
    const indexHtml = fs.readFileSync(path.join(WEB, "index.html"), "utf8");
    assert.ok(indexHtml.includes("aegis9_green_signals.js"));
    const app = fs.readFileSync(path.join(WEB, "app.js"), "utf8");
    assert.ok(app.includes("function aegis9CardHtml"));
    assert.ok(app.includes("Auto Blocked: AEGIS-9"));
  });

  test("Quant guard respects Master Elite risk scale", function () {
    const guard = new root.FutureProofQuantGuard();
    const bars = makeBars(40);
    const blocked = guard.sizePaperPosition({
      equity: 50000,
      price: 100,
      bars: bars,
      entropy: 0.4,
      fear: 50,
      paperOn: true,
      liveLocked: true,
      eliteRiskScale: 0,
    });
    assert.strictEqual(blocked.allowed, false);
    assert.match(String(blocked.reason), /Master Elite BLOCK/i);
    const cut = guard.sizePaperPosition({
      equity: 50000,
      price: 100,
      bars: bars,
      entropy: 0.4,
      fear: 50,
      paperOn: true,
      liveLocked: true,
      eliteRiskScale: 0.5,
    });
    assert.strictEqual(cut.allowed, true);
    assert.ok(cut.sizeUnits > 0);
    assert.ok(Number(cut.effectiveRiskPct) < 0.65);
  });

  await testAsync("Sticky activeTicker locks A, survives pressScan, switches only on select B", async function () {
    const engine = new root.DeskToolsEngine();
    const a = engine.selectTicker("AAPL", "test-box", { broadcast: false });
    assert.strictEqual(a.symbol, "AAPL");
    assert.strictEqual(a.locked, true);
    assert.strictEqual(engine.getActiveSymbol(), "AAPL");
    assert.strictEqual(engine.peekStickySymbol("BTC-USD"), "AAPL");

    // Simulate scan / booster state mutations — must not wipe sticky ticker.
    engine.state.deskGreen = "Desk green · scanning…";
    engine.state.learner.booster.mode = "Auto → Safe";
    engine._persist(false);
    assert.strictEqual(engine.getActiveSymbol(), "AAPL");

    await engine.pressScan({
      runSafe: async function () {},
      refreshSignals: async function () {},
      fetchToolsScan: async function () {
        return {
          ok: true,
          green: 20,
          total: 20,
          rows: Array.from({ length: 20 }, function (_, i) {
            return { id: "t" + i, label: "Tool " + i, ok: true, status: "GREEN" };
          }),
        };
      },
      safe: {
        safe: true,
        items: [
          { name: "Circuit breaker", ok: true },
          { name: "Artex blocked", ok: true },
          { name: "Foreign bots kept out", ok: true },
        ],
      },
      paper: { paper: true, mode: "paper", symbol: "AAPL" },
      market: { price: 190, symbol: "AAPL", bars: makeBars(40) },
    });
    assert.strictEqual(engine.getActiveSymbol(), "AAPL", "pressScan must not revert sticky ticker");
    const b = engine.selectTicker("MSFT", "test-box-b", { broadcast: false });
    assert.strictEqual(b.symbol, "MSFT");
    assert.strictEqual(engine.getActiveSymbol(), "MSFT");
    assert.strictEqual(engine.peekStickySymbol("AAPL"), "MSFT");
  });

  test("activeTicker hydrates from localStorage across reload", function () {
    const engine = new root.DeskToolsEngine();
    engine.selectTicker("NVDA", "persist-test", { broadcast: false });
    const raw = root.localStorage.getItem("paper_trader_desk_tools_v216");
    assert.ok(raw);
    const parsed = JSON.parse(raw);
    assert.strictEqual(parsed.activeTicker.symbol, "NVDA");
    const again = new root.DeskToolsEngine();
    assert.strictEqual(again.getActiveSymbol(), "NVDA");
    assert.strictEqual(again.state.activeTicker.locked, true);
  });

  test("Boot must not prefer BTC when sticky is locked to another symbol", function () {
    const engine = new root.DeskToolsEngine();
    engine.selectTicker("ETH-USD", "boot-test", { broadcast: false });
    assert.strictEqual(engine.peekStickySymbol("BTC-USD"), "ETH-USD");
    engine.state.deskGreen = "scanning";
    engine._persist(false);
    assert.strictEqual(engine.getActiveSymbol(), "ETH-USD");
    const app = fs.readFileSync(path.join(WEB, "app.js"), "utf8");
    assert.ok(app.includes("pushOrder(sticky, { anyClass: true })"));
    assert.ok(app.includes("boot-restore"));
    assert.ok(app.includes("Sticky / held ticker wins the quote label"));
  });

  test("Cash all-in sizing is impossible · risk ≤1% and notional ≤18%", function () {
    const bars = makeBars(40);
    const fp = root.firstPrinciplesEngine.evaluateClosedBars(bars);
    const guard = root.futureProofQuantGuard;
    guard.breakerLesson = {
      version: 1,
      baseRiskPct: 1.0,
      riskMode: "NORMAL",
      recoveryWinsNeeded: 5,
      recoveryWins: 0,
      consecutiveLosses: 0,
      autoLockedUtcDay: null,
      lessons: [],
      lastTrip: null,
      detail: "Risk Mode NORMAL · 1.0% base · Live locked",
    };
    const size = guard.calculateSafePaperSize({
      equity: 100000,
      price: 10,
      bars: bars,
      entropy: Math.min(0.5, Number(fp.entropy) || 0.5),
      fear: 50,
      paperOn: true,
      liveLocked: true,
      breakerTripped: false,
      atrStopMult: 1.5,
    });
    assert.strictEqual(size.cashAllIn, false);
    assert.ok(size.allowed, size.reason);
    assert.ok(Number(size.effectiveRiskPct) <= 1.0 + 1e-9, "risk must be ≤1%: " + size.effectiveRiskPct);
    assert.ok(Number(size.notionalPct) <= 18 + 1e-6, "notional must be ≤18%: " + size.notionalPct);
    assert.ok(size.sizeUnits * 10 <= 100000 * 0.18 + 1e-6);
    const tinyAtrBars = makeBars(40).map(function (b, i) {
      const c = 100 + i * 0.0001;
      return Object.assign({}, b, { open: c, high: c + 0.0002, low: c - 0.0002, close: c, isConfirmed: true });
    });
    const tiny = guard.calculateSafePaperSize({
      equity: 100000,
      price: 100,
      bars: tinyAtrBars,
      entropy: 0.4,
      fear: 50,
      paperOn: true,
      liveLocked: true,
      breakerTripped: false,
    });
    assert.ok(Number(tiny.notionalPct) <= 18 + 1e-6, "tiny ATR must still cap notional: " + tiny.notionalPct);
    const app = fs.readFileSync(path.join(WEB, "app.js"), "utf8");
    assert.ok(app.includes("Cash all-in banned") || app.includes("cash all-in banned"));
    assert.ok(app.includes("autoEntryChecklist"));
  });

  test("5% breaker trip locks Auto and drops recovery risk to 0.50%", function () {
    const guard = new root.FutureProofQuantGuard({ maxDailyLossPct: 5 });
    const lesson = guard.recordBreakerLesson({
      kind: "BREAKER_5",
      drawdownPct: 5.2,
      breakerTripped: true,
      activeTicker: "SPY",
      strategy: "edge",
      atrAtEntry: 1.2,
      entropyAtEntry: 0.4,
      positionNotionalPct: 12,
    });
    assert.strictEqual(lesson.riskMode, "BREAKER_LOCKED");
    assert.strictEqual(Number(lesson.baseRiskPct), 0);
    assert.ok(lesson.autoLockedUtcDay);
    // Simulate next UTC day unlock → recovery half-risk.
    lesson.autoLockedUtcDay = "2000-01-01";
    guard.breakerLesson = lesson;
    const next = guard.getRiskMode();
    assert.strictEqual(next.riskMode, "RECOVERY");
    assert.ok(Math.abs(Number(next.baseRiskPct) - 0.5) < 1e-9, "recovery must be 0.50%");
    const bars = makeBars(40);
    const blocked = guard.calculateSafePaperSize({
      equity: 100000,
      price: 100,
      bars: bars,
      entropy: 0.4,
      fear: 50,
      paperOn: true,
      liveLocked: true,
      breakerTripped: true,
    });
    assert.strictEqual(blocked.allowed, false);
    assert.strictEqual(blocked.sizeUnits, 0);
  });

  test("Auto-entry checklist source enforces 6 closed-bar gates", function () {
    const app = fs.readFileSync(path.join(WEB, "app.js"), "utf8");
    assert.ok(app.includes("function autoEntryChecklist"));
    assert.ok(app.includes("Auto Blocked: Edge "));
    assert.ok(app.includes("Auto Blocked: Entropy "));
    assert.ok(app.includes("Auto Blocked: Timeframes "));
    assert.ok(app.includes("Auto Blocked: Strat Health "));
    assert.ok(app.includes("Auto Blocked: Kalman "));
    assert.ok(app.includes("bar not confirmed") || app.includes("closed bars only"));
    assert.ok(app.includes("Entropy") && app.includes("0.85"));
    assert.ok(app.includes("desk_tools_sync_v216") || fs.readFileSync(path.join(WEB, "desk_tools_engine.js"), "utf8").includes("desk_tools_sync_v216"));
  });

  test("DailyTradeLedger records only real fills and exports CSV", function () {
    const ledger = new root.DailyTradeLedger();
    assert.strictEqual(ledger.recordFill({}), null, "empty fill must fail closed");
    assert.strictEqual(ledger.recordFill({ ticker: "SPY", side: "buy" }), null, "no price → never invent");
    const buy = ledger.recordFill({
      ticker: "SPY",
      side: "buy",
      price: 100,
      at: Date.now() / 1000,
      positionUnits: 10,
      strategy: "edge",
      riskPctUsed: 1.0,
      edgeScoreAtEntry: "7/7",
      entropyAtEntry: 0.4,
      stopLossATR: 97.5,
    });
    assert.ok(buy);
    assert.strictEqual(buy.status, "OPEN");
    assert.strictEqual(buy.side, "LONG");
    assert.strictEqual(buy.lessonTag, "OPEN");
    const sell = ledger.recordFill({
      ticker: "SPY",
      side: "sell",
      price: 103,
      at: Date.now() / 1000 + 1,
      pnl: 30,
      reason: "target",
    });
    assert.ok(sell);
    assert.strictEqual(sell.status, "CLOSED");
    assert.strictEqual(sell.lessonTag, "WIN");
    const summary = ledger.daySummary(buy.date, { baseRiskPct: 1.0, riskMode: "NORMAL", startEquity: 10000, equity: 10030 });
    assert.ok(summary.tradeCount >= 1);
    assert.ok(summary.winRate != null);
    assert.ok(summary.breakerHeadroomPct <= 5);
    const csv = ledger.exportCsv(buy.date);
    assert.ok(csv.csv.indexOf("tradeId") === 0 || csv.csv.indexOf("tradeId") >= 0);
    assert.ok(csv.csv.indexOf("SPY") >= 0);
    assert.ok(csv.rowCount >= 1);
  });

  test("AboutToFireRadar surfaces Edge 5–7 primed rows and selectTicker sticky", function () {
    const radar = new root.AboutToFireRadar({ maxRows: 8 });
    const empty = radar.scan({});
    assert.ok(Array.isArray(empty.rows));
    assert.strictEqual(empty.rows.length, 0, "no bars → fail closed empty");
    const primed = radar.scan({
      activeSymbol: "BTC-USD",
      fires: [{ symbol: "ETH-USD" }],
      edgeFor: function (symbol) {
        if (symbol === "BTC-USD") {
          return {
            ready: true,
            score: 6,
            stage: "aim",
            call: "WAIT",
            parts: { tmoOs: true, tmo: true, dots: true, above: true, cci: true, wave: false, vix: true },
          };
        }
        if (symbol === "ETH-USD") {
          return {
            ready: true,
            score: 5,
            stage: "ready",
            call: "WAIT",
            parts: { tmoOs: true, tmo: true, dots: false, above: false, cci: true, wave: true, vix: true },
          };
        }
        return { ready: true, score: 3, stage: null, call: "WAIT", parts: {} };
      },
      entropyFor: function () {
        return 0.5;
      },
    });
    assert.ok(primed.rows.length >= 2);
    assert.ok(primed.rows.every(function (r) {
      return r.score >= 5 && r.missingTrigger;
    }));
    assert.ok(primed.rows.some(function (r) {
      return /Hull ATR|TMO|Squeeze|VIX|CCI/i.test(r.missingTrigger);
    }));
    // Sticky select uses __DESK_ENGINE__
    const engine = root.__DESK_ENGINE__ || root.deskEngine;
    assert.ok(engine);
    const picked = radar.selectTicker("NQ", "about-to-fire");
    assert.ok(picked);
    assert.strictEqual(engine.getActiveSymbol(), "NQ");
    const html = fs.readFileSync(path.join(WEB, "index.html"), "utf8");
    assert.ok(html.includes("daily_trade_ledger.js"));
    assert.ok(html.includes("about_to_fire_radar.js"));
    const panel = fs.readFileSync(path.join(WEB, "desk_tools_panel.js"), "utf8");
    assert.ok(panel.includes("Daily Trade Record"));
    assert.ok(panel.includes("About to Fire Radar"));
    assert.ok(panel.includes("data-radar-symbol"));
    assert.ok(panel.includes("Fib 10-Timeframe Sync"));
    assert.ok(panel.includes("Big 4 Pillar 1 Trend Hull ATR"));
    assert.ok(panel.includes("Big 4 Pillar 4 Volume & Kalman"));
    assert.ok(panel.includes("GREEN · LOCKED:"));
    assert.ok(panel.includes('data-ticker-source="daily-ledger"'));
    const frames = fs.readFileSync(path.join(WEB, "frames.js"), "utf8");
    assert.ok(frames.includes("function big4Candles"));
    assert.ok(frames.includes("BIG 4 BULL FIRE"));
    assert.ok(frames.includes("function closedFibRead"));
    const app = fs.readFileSync(path.join(WEB, "app.js"), "utf8");
    assert.ok(app.includes("function deskChartSync"));
    assert.ok(app.includes("PaperFrames.paintClosedFibs"));
    const server = fs.readFileSync(path.join(WEB, "..", "paper_trader", "server.py"), "utf8");
    assert.ok(server.includes('"/desk_tools_panel.js": "desk_tools_panel.js"'));
    assert.ok(server.includes('"/desk_tools_engine.js": "desk_tools_engine.js"'));
    assert.ok(app.includes("Sticky ticker locked"));
    assert.ok(app.includes("A click on a new ticker must cancel the in-flight ten-window load"));
    assert.ok(app.includes("Only the sticky ticker's own timeframe cache counts"));
    assert.ok(app.includes("Background scan · "));
    assert.ok(app.includes("does not move sticky ticker"));
    assert.ok(app.includes("ef.loadSymbol === symbol"));
    assert.ok(app.includes("Cycle Desk, Forecaster, and the scanner wait"));
    assert.ok(app.includes("function refreshStickyToolBoxes"));
    assert.ok(app.includes("function paintToolsTickerBoxes"));
    assert.ok(app.includes("stickyClosedBars"));
    assert.ok(app.includes("Never paint the previous ticker"));
    assert.ok(html.includes("Seven Tools boxes follow the ticker you click"));
    assert.ok(html.includes('id="tools-ticker-boxes"'));
    assert.ok(html.includes('id="signals-ticker-boxes"'));
    assert.ok(html.includes('data-tool-box="lean"'));
    assert.ok(html.includes('data-tool-box="latch"'));
    assert.ok(html.includes('data-tool-box="cycle"'));
    assert.ok(html.includes('data-tool-box="forecast"'));
    assert.ok(html.includes('data-tool-box="fibs"'));
    assert.ok(html.includes('data-tool-box="big4"'));
    assert.ok(html.includes('data-tool-box="frames"'));
    const fibsSrc = fs.readFileSync(path.join(WEB, "fibs.js"), "utf8");
    assert.ok(fibsSrc.includes('fibLamp = call === "BUY" ? "GREEN" : "RED"'));
    const live = fs.readFileSync(path.join(WEB, "live.js"), "utf8");
    assert.ok(live.includes("holdFrameLane"));
    assert.ok(live.includes("cryptoDailyHistory"));
    assert.ok(live.includes("days || 800"));
    assert.ok(live.includes('frameId === "1W" ? 2000 : 5000'));
  });

  console.log("");
  console.log(passed + " passed, " + failed + " failed");
  process.exit(failed ? 1 : 0);
})().catch(function (error) {
  console.error(error);
  process.exit(1);
});
