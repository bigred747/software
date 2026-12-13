import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";
import test from "node:test";

const context = { console };
context.globalThis = context;
vm.createContext(context);
vm.runInContext(fs.readFileSync(new URL("./prefs.js", import.meta.url), "utf8"), context);
const P = context.PaperPrefsModule;

function memory(seed = {}) {
  const rows = new Map(Object.entries(seed));
  return {
    get length() {
      return rows.size;
    },
    key: (index) => Array.from(rows.keys())[index] ?? null,
    getItem: (key) => (rows.has(key) ? rows.get(key) : null),
    setItem: (key, value) => rows.set(key, String(value)),
    removeItem: (key) => rows.delete(key),
  };
}

test("only desk settings are mirrored; secrets never are", () => {
  assert.ok(P.wanted("paperTraderPins"));
  assert.ok(P.wanted("paper_trader_strategy_v1"));
  assert.ok(P.wanted("paperTraderF401kProfile"));
  for (const key of ["paper.deskSyncToken", "paperTraderSchwabAppKey", "paperTraderSessionV1", "random", "paper_trader_probe"]) {
    assert.equal(P.wanted(key), false, key);
  }
});

test("a browser with nothing saved gets the pins back, and keeps what it already has", () => {
  const storage = memory({ paperTraderSymbol: "AMD" });
  const prefs = P.create({ storage, setTimeout: () => 1 });
  const count = prefs.restore({ paperTraderPins: '["NVDA"]', paperTraderSymbol: "NVDA", paper_trader_probe: "1", other: "x" });
  assert.equal(count, 1);
  assert.equal(storage.getItem("paperTraderPins"), '["NVDA"]');
  assert.equal(storage.getItem("paperTraderSymbol"), "AMD");
  assert.equal(storage.getItem("other"), null);
  assert.deepEqual(Array.from(prefs.pendingKeys()), [], "restoring is not a change to send back");
});

test("changes are batched, a failed send is retried, and unchanged values are never sent twice", async () => {
  const storage = memory({ paperTraderPins: "[1]", other: "x" });
  const sent = [];
  let fail = true;
  const prefs = P.create({ storage, setTimeout: () => 1 });
  prefs.attach((body) => {
    sent.push(body);
    return fail ? Promise.reject(new Error("down")) : Promise.resolve({});
  });
  assert.deepEqual(Array.from(prefs.pendingKeys()), ["paperTraderPins"], "first send seeds the desk from this browser");
  prefs.queue("paperTraderSymbol", "NVDA");
  prefs.queue("paper.deskSyncToken", "secret");
  assert.equal(await prefs.flush(), false);
  assert.deepEqual(Object.keys(sent[0].prefs).sort(), ["paperTraderPins", "paperTraderSymbol"]);
  fail = false;
  assert.equal(await prefs.flush(), true);
  assert.equal(sent.length, 2);
  prefs.queue("paperTraderPins", "[1]");
  assert.deepEqual(Array.from(prefs.pendingKeys()), [], "same value as the desk already has");
  prefs.queue("paperTraderPins", null);
  assert.equal(await prefs.flush(), true);
  assert.deepEqual(Array.from(sent[2].remove), ["paperTraderPins"]);
});

test("big caches and learning data are never mirrored", () => {
  for (const key of ["paper_trader_learn_v1", "paper_trader_fill_learn_v1", "paper_trader_product_scan_v1", "paper_trader_internals_v1", "paperTraderBreaker", "paper_trader_book_v1"]) {
    assert.equal(P.wanted(key), false, key);
  }
  const storage = memory({ paperTraderPins: "x".repeat(30000) });
  const prefs = P.create({ storage, setTimeout: () => 1 });
  prefs.attach(() => Promise.resolve({}));
  assert.deepEqual(Array.from(prefs.pendingKeys()), [], "values over 20 KB are skipped");
});
