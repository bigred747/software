/**
 * Volume spike engine — closed-bar arrows, CVD fallback, no look-ahead, paper replay.
 * Run: node tests/volume_spike_engine.test.js
 */
"use strict";

const assert = require("assert");
const path = require("path");
const engine = require(path.join(__dirname, "..", "web", "volume_spike_engine.js"));

function bar(i, close, volume, extra) {
  const open = extra && extra.open != null ? extra.open : close - 0.2;
  const high = extra && extra.high != null ? extra.high : Math.max(open, close) + 0.15;
  const low = extra && extra.low != null ? extra.low : Math.min(open, close) - 0.15;
  return {
    date: "2026-01-" + String((i % 28) + 1).padStart(2, "0"),
    open: open,
    high: high,
    low: low,
    close: close,
    volume: volume,
  };
}

function quietSeries(count) {
  const bars = [];
  for (let i = 0; i < count; i += 1) {
    const close = 100 + Math.sin(i / 7) * 0.15;
    bars.push(bar(i, close, 1000 + (i % 3) * 8, { open: close - 0.05, high: close + 0.08, low: close - 0.08 }));
  }
  return bars;
}

function withSpike(side) {
  const bars = quietSeries(90);
  const prev = bars[bars.length - 1];
  if (side === "BUY") {
    bars.push({
      date: "2026-04-02",
      open: prev.close + 0.05,
      high: prev.close + 4.2,
      low: prev.close - 0.05,
      close: prev.close + 3.8,
      volume: 9000,
    });
  } else {
    bars.push({
      date: "2026-04-02",
      open: prev.close - 0.05,
      high: prev.close + 0.05,
      low: prev.close - 4.2,
      close: prev.close - 3.8,
      volume: 9000,
    });
  }
  return bars;
}

let passed = 0;
function test(name, fn) {
  fn();
  passed += 1;
  console.log("PASS  " + name);
}

test("OHLCV CVD fallback uses candle delta and stays finite", () => {
  const delta = engine.barDelta({ open: 10, high: 12, low: 10, close: 12, volume: 100 });
  assert.strictEqual(delta.source, "ohlcv");
  assert.ok(Math.abs(delta.delta - 100) < 1e-9);
  const flat = engine.barDelta({ open: 10, high: 10, low: 10, close: 10, volume: 50 });
  assert.strictEqual(flat.delta, 0);
});

test("taker volume wins when buy and sell volume exist", () => {
  const delta = engine.barDelta({ open: 10, high: 11, low: 9, close: 10.5, volume: 100, buyVolume: 70, sellVolume: 30 });
  assert.strictEqual(delta.source, "taker");
  assert.strictEqual(delta.delta, 40);
});

test("BUY arrow confirms on a closed upside volume spike", () => {
  const analysis = engine.analyze(withSpike("BUY"), { forming: false });
  const last = analysis.last;
  assert.ok(analysis.ready, "engine should be ready");
  assert.ok(last.rvol >= 2.2 || last.z >= 2, "spike volume");
  assert.strictEqual(last.arrow, "BUY");
  assert.strictEqual(last.liveAlert, "");
  assert.ok(analysis.arrows.some((row) => row.arrow === "BUY"));
});

test("SELL arrow confirms on a closed downside volume spike", () => {
  const analysis = engine.analyze(withSpike("SELL"), { forming: false });
  assert.strictEqual(analysis.last.arrow, "SELL");
});

test("forming bar pulses and does not lock an arrow", () => {
  const bars = withSpike("BUY");
  const analysis = engine.analyze(bars, { forming: true });
  const forming = analysis.forming;
  assert.ok(forming);
  assert.strictEqual(forming.arrow, "");
  assert.strictEqual(forming.closed, false);
  assert.strictEqual(forming.liveAlert, "BUY");
  assert.ok(!analysis.arrows.some((row) => row.index === forming.index));
});

test("confirmed arrows do not change when a later bar is appended", () => {
  const bars = withSpike("BUY");
  const before = engine.analyze(bars, { forming: false });
  const locked = before.arrows.map((row) => row.index + ":" + row.arrow).join(",");
  bars.push(bar(99, bars[bars.length - 1].close + 0.1, 1100));
  const after = engine.analyze(bars, { forming: false });
  const kept = after.arrows
    .filter((row) => row.index < before.rows.length)
    .map((row) => row.index + ":" + row.arrow)
    .join(",");
  assert.strictEqual(kept, locked);
});

test("replay stays long-only paper and applies slippage", () => {
  const bars = withSpike("BUY").concat(withSpike("SELL").slice(-1));
  // Rebuild a path: quiet, buy spike, then later sell spike.
  const pathBars = quietSeries(90);
  const buy = withSpike("BUY").slice(-1)[0];
  pathBars.push(buy);
  for (let i = 0; i < 6; i += 1) {
    const close = buy.close + 0.2;
    pathBars.push(bar(i, close, 1000, { open: close - 0.05 }));
  }
  const last = pathBars[pathBars.length - 1];
  pathBars.push({
    date: "2026-05-02",
    open: last.close - 0.05,
    high: last.close + 0.05,
    low: last.close - 4.4,
    close: last.close - 4.0,
    volume: 9500,
  });
  // Walk the averages down so the later sell spike can clear EMA and the lower band.
  let walk = pathBars[pathBars.length - 1].close;
  pathBars.pop();
  for (let i = 0; i < 8; i += 1) {
    walk -= 0.55;
    pathBars.push(bar(20 + i, walk, 1100, { open: walk + 0.1, high: walk + 0.15, low: walk - 0.15 }));
  }
  const floor = pathBars[pathBars.length - 1];
  pathBars.push({
    date: "2026-05-03",
    open: floor.close - 0.05,
    high: floor.close + 0.05,
    low: floor.close - 5.2,
    close: floor.close - 4.8,
    volume: 9800,
  });
  const result = engine.replay(pathBars, { cash: 10000, maxNotional: 1000 });
  assert.ok(result.fills.some((fill) => fill.side === "BUY"));
  const buyFill = result.fills.find((fill) => fill.side === "BUY");
  assert.ok(buyFill.price > 0);
  assert.strictEqual(buyFill.slipBps, 5);
  assert.ok(result.shares === 0 || result.fills.some((fill) => fill.side === "SELL"));
  assert.ok(Number.isFinite(result.pnl));
});

test("defaults stay paper-safe", () => {
  assert.strictEqual(engine.PARAMS.rvolTrigger, 2.2);
  assert.strictEqual(engine.PARAMS.zTrigger, 2);
  assert.strictEqual(engine.PARAMS.cooldownBars, 3);
  const analysis = engine.analyze(quietSeries(80), { forming: false });
  assert.strictEqual(analysis.liquidity.spread, null);
  assert.ok(/never invented/.test(analysis.liquidity.status));
});

console.log(passed + " passed");
