// Run: node --test tests/ext_ai.test.js
const test = require("node:test");
const assert = require("node:assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const ctx = { console, setTimeout, clearTimeout, URLSearchParams };
ctx.globalThis = ctx;
vm.createContext(ctx);
for (const f of ["frames.js", "study.js", "ext_ai.js"]) vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "web", f), "utf8"), ctx);
const AI = ctx.PaperAI, C = AI.core;
const sig = (o) => Object.assign({ status: "LOCKED", is_closed_bar: true, hmm_regime: "BULL_TREND", gbm_win_prob: 70, meta_pass: true, edge_fire: true, consensus: true, lstm_seq_score: 50, model_state: "READY" }, o);
const bars = Array.from({ length: 300 }, (_, i) => {
  const c = 100 + i * 0.3 + Math.sin(i / 5) * 3;
  return { date: new Date(Date.UTC(2024, 0, 1 + i)).toISOString().slice(0, 10), open: c - 0.2, high: c + 1, low: c - 1, close: c, volume: 1000 + (i % 7) * 100 };
});

test("api surface and fail closed", async () => {
  for (const k of ["get", "request", "history", "onChange"]) assert.equal(typeof AI[k], "function");
  assert.equal(AI.get("SPY").status, "UNREAD");
  assert.equal((await AI.request(["SPY"])).SPY.status, "UNREAD");
  assert.equal((await AI.history("SPY")).length, 0);
  assert.ok(!C.isRead(sig({ status: "FORMING_PREVIEW" })));
  assert.ok(!C.isRead(sig({ is_closed_bar: false })));
  assert.ok(!C.isRead(sig({ gbm_win_prob: null })));
});
test("gates and precision", () => {
  assert.ok(C.consensusOk(sig({ gbm_win_prob: 58 })));
  assert.ok(!C.consensusOk(sig({ gbm_win_prob: 57 })));
  assert.ok(!C.consensusOk(sig({ hmm_regime: "BEAR_LIQUIDATION" })));
  assert.ok(!C.consensusOk(sig({ model_state: "SHADOW_ADVISORY_ONLY" })));
  assert.ok(C.latchOk(sig({ gbm_win_prob: 65 })));
  assert.ok(!C.latchOk(sig({ hmm_regime: "HIGH_VOL_CHOP" })));
  assert.ok(!C.latchOk(sig({ edge_fire: false })));
  assert.equal(C.boostPrecision(70, sig()), 82);
  assert.equal(C.boostPrecision(95, sig()), 100);
  assert.equal(C.boostPrecision(70, sig({ gbm_win_prob: 64 })), 70);
});
test("squeeze ranking", () => {
  const m = { A: sig({ lstm_breakout_prob: 20 }), B: sig({ lstm_breakout_prob: 80 }), C: null, D: sig({ lstm_breakout_prob: 10 }) };
  const rows = [{ symbol: "A", score: 90 }, { symbol: "C", score: 60 }, { symbol: "B", score: 40 }, { symbol: "D", score: 30, edgeFire: true }];
  assert.equal(C.rankSqueeze(rows, (s) => m[s]).map((r) => r.symbol).join(""), "DBCA");
});
test("caution only tightens", () => {
  assert.match(C.cautionBias({ bias: "Swing trades" }, sig({ hmm_regime: "HIGH_VOL_CHOP" })).bias, /Day/);
  assert.match(C.cautionBias({ bias: "Day trades" }, sig({ hmm_regime: "BEAR_LIQUIDATION" })).bias, /flat/);
  const flat = { bias: "Stay flat" };
  assert.equal(C.cautionBias(flat, sig()), flat);
  const night = { flat: true, label: "x" };
  assert.equal(C.cautionNight(night, sig()), night);
  assert.ok(C.cautionNight({ flat: false }, sig({ hmm_regime: "HIGH_VOL_CHOP" })).flat);
});
test("forecast and internals bounds", () => {
  const read = ctx.PaperFrames.marketForecastRead(bars, { symbol: "T" });
  const b = C.blendForecast(read, sig({ lstm_seq_score: 500 }));
  assert.ok(Math.abs(b.near.basePct - read.near.basePct - 0.03) < 1e-9);
  assert.ok(Math.abs(b.far.basePct - read.far.basePct - 0.015) < 1e-9);
  assert.ok(Math.abs(b.confidence - read.confidence) <= 8);
  assert.equal(C.blendForecast(read, { status: "UNREAD" }), read);
  const base = { ready: true, score: 100, coverage: 60, missing: [], parts: [{ weight: 60, points: 60 }] };
  assert.equal(C.blendInternals(base, sig({ hmm_regime: "BEAR_LIQUIDATION" })).score, 86);
  const u = C.blendInternals(base, null);
  assert.equal(u.score, 100);
  assert.equal(u.parts.length, 1);
});
test("replay, strategy columns, study series", () => {
  const rows = C.cleanHistory(bars.map((b, i) => ({ date: b.date, regime: i % 40 < 30 ? "BULL_TREND" : "BEAR_LIQUIDATION", prob: 70, meta: true, fire: i % 20 === 0 })));
  const r = C.replayEnsemble(bars, rows);
  assert.ok(r.trades >= 5);
  assert.equal(C.strategyAi(r, bars, rows).prob, 70);
  const s = C.studySeries(bars, rows, true);
  assert.equal(s.ai_regime[0], 1);
  assert.equal(s.ai_regime[35], -1);
  assert.equal(s.ai_prob[299], null);
  const run = ctx.PaperStudy.runStudy;
  assert.equal(run("plot P = ai_prob;", bars).plots[0].values[0], null);
  ctx.PaperStudy.setAiSeries(() => s);
  assert.equal(run("plot P = ai_prob + ai_meta;", bars).plots[0].values[0], 71);
  assert.throws(() => run("def ai_prob = 1;", bars), /read-only/);
  assert.throws(() => run("plot P = eval(1);", bars), /prices and math/);
  ctx.PaperStudy.setAiSeries(null);
});
test("journal stamps", () => {
  assert.equal(C.stampOf({ qty: 1 }), null);
  assert.equal(C.stampOf({ ai: { gbm_win_prob: 60 } }).gbm_win_prob, 60);
});
