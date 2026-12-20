/**
 * Range Print — closed bars, no look-ahead on the locked range, forming bar does not lock.
 * Run: node tests/range_print_engine.test.js
 */
"use strict";

const assert = require("assert");
const path = require("path");
const engine = require(path.join(__dirname, "..", "web", "range_print_engine.js"));

function bar(i, close, volume) {
  return {
    date: "2026-03-" + String((i % 28) + 1).padStart(2, "0"),
    open: close,
    high: close + 0.2,
    low: close - 0.2,
    close: close,
    volume: volume == null ? 1000 : volume,
  };
}

function quiet(count) {
  const bars = [];
  let close = 100;
  for (let i = 0; i < count; i += 1) {
    close += Math.sin(i / 5) * 0.15;
    bars.push(bar(i, close, 1000 + (i % 4) * 10));
  }
  return bars;
}

const short = engine.analyze(quiet(20), {});
assert.equal(short.ready, false);
assert.match(short.detail, /closed bars/);

const quietRead = engine.analyze(quiet(90), {});
assert.equal(quietRead.ready, true);
assert.ok(quietRead.last.range > 0);
assert.ok(quietRead.last.upper > quietRead.last.lower);
assert.equal(quietRead.implied.ready, false);
assert.equal(quietRead.implied.detail, "No implied feed");

const jumped = quiet(90);
const anchor = jumped.length - 1 - engine.PARAMS.horizon;
const base = engine.analyze(jumped, {});
jumped[jumped.length - 1] = bar(200, base.last.upper + base.last.range, 4000);
const breach = engine.analyze(jumped, {});
assert.equal(breach.last.state, "breach");
assert.ok(breach.last.close > breach.last.upper);
assert.equal(breach.last.anchor, anchor);

const locked = engine.analyze(jumped, { forming: false });
const withForming = jumped.concat([bar(201, locked.last.upper + locked.last.range * 2, 5000)]);
const formingRead = engine.analyze(withForming, { forming: true });
assert.equal(formingRead.last.state, locked.last.state);
assert.equal(formingRead.last.close, locked.last.close);
assert.equal(formingRead.forming.outside, true);

const before = engine.analyze(quiet(90), {});
const mutated = quiet(90);
mutated[mutated.length - 1] = bar(300, mutated[mutated.length - 1].close + 8, 1000);
const after = engine.analyze(mutated, {});
assert.equal(after.last.range, before.last.range);
assert.equal(after.last.anchorClose, before.last.anchorClose);

const ranked = engine.readinessOf(jumped, {});
assert.equal(ranked.ready, true);
assert.ok(ranked.score >= 50);

console.log("range print engine tests passed");
