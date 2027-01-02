// Run: node tests/flow_engine.test.js
"use strict";
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const F = require(path.join(__dirname, "..", "web", "ext_flow_engine.js"));

const bar = (o, h, l, c, d) => ({ date: d || "2024-01-01", open: o, high: h, low: l, close: c, volume: 100 });
const date = (i) => new Date(Date.UTC(2020, 0, 1 + i)).toISOString().slice(0, 10);

// Order blocks
const bull = [bar(100, 102, 95, 98)];
for (let i = 0; i < 5; i += 1) bull.push(bar(98 + i, 100 + i, 97 + i, 99 + i));
bull.forEach((b, i) => { b.date = date(i); });
let r = F.orderBlocks(bull);
assert.equal(r.blocks.length, 1);
assert.deepEqual([r.blocks[0].side, r.blocks[0].index, r.blocks[0].confirmIndex, r.blocks[0].high, r.blocks[0].low, r.blocks[0].avg], ["bull", 0, 5, 100, 95, 97.5]);
assert.ok(Math.abs(r.blocks[0].move - (5 / 98) * 100) < 1e-9);
assert.equal(r.bull[4], null);
assert.equal(r.bull[5].cloud, false);
assert.equal(F.orderBlocks(bull.slice(0, 5)).blocks.length, 0);
assert.equal(F.orderBlocks(bull, { forming: true }).blocks.length, 0);
assert.equal(F.orderBlocks(bull, { useWicks: true }).blocks[0].high, 102);
assert.equal(F.orderBlocks(bull, { threshold: 6 }).blocks.length, 0);
assert.equal(F.orderBlocks(bull, { periods: 4 }).blocks[0].confirmIndex, 4);
const longer = bull.concat([bar(103, 105, 102, 104, date(6))]);
r = F.orderBlocks(longer);
assert.equal(r.blocks.length, 1);
assert.equal(r.bull[6].cloud, true);
assert.equal(F.newBlocks(r, null, longer).length, 0);
assert.equal(F.newBlocks(r, date(4), longer).length, 1);
assert.equal(F.newBlocks(r, date(5), longer).length, 0);
assert.equal(F.newBlocks(F.orderBlocks(bull), null, bull).length, 1);

const bear = [bar(100, 105, 99, 102)];
for (let i = 0; i < 5; i += 1) bear.push(bar(102 - i, 103 - i, 100 - i, 101 - i));
r = F.orderBlocks(bear);
assert.deepEqual([r.blocks[0].side, r.blocks[0].high, r.blocks[0].low, r.blocks[0].avg], ["bear", 105, 100, 102.5]);
assert.equal(F.orderBlocks(bear, { useWicks: true }).blocks[0].low, 99);
const doji = bull.map((b) => ({ ...b }));
doji[3].close = doji[3].open;
assert.equal(F.orderBlocks(doji).blocks.length, 0);

// True range
const cfg = F.trailSettings({ atrPeriod: 2 });
let tr = F.trueRanges([bar(10, 11, 9, 10), bar(14, 15, 13, 14), bar(8, 9, 7, 8)], cfg);
assert.equal(tr[0], null);
assert.equal(tr[1], 5 - 1); // gap up: (15-10) - 0.5*(13-11)
assert.equal(tr[2], 7 - 2); // gap down: (14-7) - 0.5*(13-9)
// HiLo is capped at 1.5x the average range: avg = 3, cap = 4.5, HRef = 4.
tr = F.trueRanges([bar(10, 10.5, 9.5, 10), bar(10, 10.5, 9.5, 10), bar(10, 10.5, 9.5, 10), bar(10, 10.5, 9.5, 10), bar(10, 14, 6, 10)], F.trailSettings({ atrPeriod: 4 }));
assert.equal(tr[4], 1.5 * (11 / 4));
assert.equal(F.trueRanges([bar(10, 11, 9, 10), bar(14, 15, 13, 14)], F.trailSettings({ trailType: "unmodified" }))[1], 5);

// Trail
const flat = [bar(100, 101, 99, 100), bar(100, 101, 99, 100), bar(101, 103, 101, 102), bar(80, 81, 79, 80), bar(120, 121, 119, 120)];
let t = F.atrTrail(flat, { atrPeriod: 2, atrFactor: 2, trailType: "unmodified" });
assert.equal(t.rows[0], null);
assert.deepEqual([t.rows[1].dir, t.rows[1].trail, t.rows[1].ex], [1, 96, 101]);
assert.equal(t.rows[2].trail, 97);
assert.ok(Math.abs(t.rows[2].f1 - (103 - 6 * 0.618)) < 1e-9);
assert.deepEqual([t.rows[3].dir, t.rows[3].ex, t.rows[3].flip], [-1, 79, true]);
assert.deepEqual([t.rows[4].dir, t.rows[4].ex], [1, 121]);
assert.equal(F.atrTrail(flat, { atrPeriod: 2, firstTrade: "short" }).rows[1].dir, -1);
assert.deepEqual([11, 10, 9, 8, 7, 6].map((c) => F.zoneOf(1, c, 10, 8, 6)), [1, 2, 2, 3, 3, 4]);
assert.deepEqual([5, 6, 7, 8, 9, 10].map((c) => F.zoneOf(-1, c, 6, 8, 10)), [1, 2, 2, 3, 3, 4]);

// Forming bars
const now = new Date("2026-03-11T15:10:00Z"); // Wednesday 11:10 New York
const at = (d) => [bar(1, 1, 1, 1, d)];
assert.equal(F.isForming(at("2026-03-11 11:05"), "15m", false, now), true);
assert.equal(F.isForming(at("2026-03-11 10:45"), "15m", false, now), false);
assert.equal(F.isForming(at("2026-03-11"), "1D", false, now), true);
assert.equal(F.isForming(at("2026-03-07"), "1W", false, now), true);
assert.equal(F.isForming(at("2026-02-28"), "1M", false, now), true);
assert.equal(F.isForming(at("2026-01-31"), "1M", false, now), false);
assert.equal(F.isForming(at("2026-Q1"), "1Q", false, now), true);

// Strategy
function walk(n) {
  const out = [];
  let c = 100;
  for (let i = 0; i < n; i += 1) {
    const o = c;
    c = o * (1 + 0.012 * Math.sin(i / 25) + 0.01 * Math.sin(i * 1.7));
    out.push(bar(o, Math.max(o, c) * 1.005, Math.min(o, c) * 0.995, c, date(i)));
  }
  return out;
}
const bars = walk(600);
const plan = F.rungPlan(bars);
assert.ok(plan.enter.some(Boolean) && plan.exit.some(Boolean));
for (let i = 0; i < bars.length; i += 1) {
  if (!plan.enter[i]) continue;
  assert.ok(!plan.exit[i]);
  assert.ok(plan.votes[i].ready >= 3 && plan.votes[i].longs / plan.votes[i].ready >= 0.6);
}
for (const cut of [150, 233, 401]) {
  const part = F.rungPlan(bars.slice(0, cut));
  assert.deepEqual(part.enter, plan.enter.slice(0, cut));
  assert.deepEqual(part.exit, plan.exit.slice(0, cut));
  assert.deepEqual(part.votes, plan.votes.slice(0, cut));
}
assert.equal(F.rungPlan(bars.slice(0, 50)).ready, false);
const rung = F.rungSeries(bars, 5, {});
assert.equal(rung[138], null);
assert.ok(rung[139]);
assert.equal(rung[143], rung[139]);

const board = F.frameBoard({ "1D": bars }, { now });
assert.equal(board.rows.length, 10);
assert.match(board.rows[6].label, /^1D: ZONE [1-4]$/);
assert.equal(board.rows[0].label, "1m: —");

// Strategies board
const ctx = {};
ctx.globalThis = ctx;
vm.createContext(ctx);
["frames.js", "ext_flow_engine.js"].forEach((f) => vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "web", f), "utf8"), ctx));
assert.ok(ctx.PaperFrames.STRATEGY_IDS.includes("rungdesk"));
const row = (list, live) => ctx.PaperFrames.strategies(list, { live }).rows.find((x) => x.id === "rungdesk");
const full = row(bars, false);
assert.equal(full.name, "Rung Desk");
assert.ok(full.ready && full.trades > 0);
const flatAt = plan.exit.findIndex((v, i) => v && i >= 130);
const first = plan.enter.findIndex((v, i) => v && i > flatAt);
assert.equal(row(bars.slice(0, first + 1), false).call, "BUY");
const out = plan.exit.findIndex((v, i) => v && i > first);
assert.equal(row(bars.slice(0, out + 1), false).call, "SELL");
assert.equal(row(bars.slice(0, first + 2), true).call, "BUY");
assert.equal(F.frameBoard({}).verdict, "UNREAD");
assert.equal(F.tenFrameCall("BUY", "UNREAD"), "WAIT");
assert.equal(F.tenFrameCall("WAIT", "BUY"), "BUY");
assert.equal(F.tenFrameCall("HOLD", "EXIT"), "SELL");
const rising = Array.from({ length: 60 }, (_, i) => ({ date: "2020-01-01", open: 100 + i, high: 102 + i, low: 99 + i, close: 101 + i }));
const tenAll = {};
F.FRAMES.forEach((id) => { tenAll[id] = rising; });
assert.equal(F.frameBoard(tenAll).verdict, "BUY");
console.log("flow engine tests passed");
