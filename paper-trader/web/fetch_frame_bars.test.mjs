import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import vm from "node:vm";

const source = fs.readFileSync(new URL("./app.js", import.meta.url), "utf8");
const start = source.indexOf("async function fetchFrameBars(");
const end = source.indexOf("window.fetchFrameBars = fetchFrameBars;");
assert.ok(start > 0 && end > start, "fetchFrameBars is in app.js");

function build(state) {
  const calls = [];
  const context = {
    state,
    window: {},
    PaperLive: { frame: () => [] },
    getJSON: async (url) => {
      calls.push(url);
      return { bars: [{ date: "2026-12-11", close: 1 }] };
    },
  };
  vm.createContext(context);
  vm.runInContext(source.slice(start, end) + "\nthis.fetchFrameBars = fetchFrameBars;", context);
  return { fetch: context.fetchFrameBars, calls };
}

const chartBars = [{ date: "2026-12-11", close: 338.65 }];

test("daily bars already on the chart answer only for the chart's own symbol", async () => {
  const { fetch, calls } = build({
    frames: [{ id: "1D", bars: chartBars }],
    market: { symbol: "AAPL" },
    paper: { symbol: "AAPL" },
    catalog: [],
    offline: false,
  });
  assert.equal(await fetch("AAPL", "1D"), chartBars);
  assert.equal(calls.length, 0);
});

test("another symbol is fetched, never handed the chart's bars", async () => {
  const { fetch, calls } = build({
    frames: [{ id: "1D", bars: chartBars }],
    market: { symbol: "AAPL" },
    paper: { symbol: "AAPL" },
    catalog: [],
    offline: false,
  });
  for (const symbol of ["VOO", "QQQM", "SCHG", "SMH", "AVUV"]) {
    const bars = await fetch(symbol, "1D");
    assert.notEqual(bars, chartBars);
  }
  assert.equal(calls.length, 5);
  assert.match(calls[0], /symbol=VOO/);
});
