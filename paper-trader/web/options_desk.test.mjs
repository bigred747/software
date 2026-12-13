import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";
import test from "node:test";

const context = { console, Math };
context.globalThis = context;
vm.createContext(context);
vm.runInContext(fs.readFileSync(new URL("./options_desk.js", import.meta.url), "utf8"), context);
const O = context.PaperOptionsDesk;

function wave(count, step, drift) {
  const out = [];
  let price = 100;
  for (let i = 0; i < count; i += 1) {
    price += Math.sin(i / step) * 2 + drift;
    out.push(price);
  }
  return out;
}

test("Fisher is a finite number on rising, falling, and flat closes", () => {
  for (const closes of [wave(120, 5, 0.4), wave(120, 5, -0.4), wave(120, 7, 0), new Array(120).fill(50)]) {
    const read = O.fisherSoap(closes, 14);
    assert.ok(Number.isFinite(read.fisher), JSON.stringify(read));
    assert.ok(Number.isFinite(read.soap));
  }
});

test("Fisher leans the same way as the trend", () => {
  assert.ok(O.fisherSoap(wave(120, 40, 0.8), 14).fisher > 0);
  assert.ok(O.fisherSoap(wave(120, 40, -0.8), 14).fisher < 0);
});

test("the options desk stays dry run and exposes the five research strategies", () => {
  assert.equal(O.DRY_RUN, true);
  assert.equal(O.STRATS.length, 5);
});
