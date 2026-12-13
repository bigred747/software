import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const dir = dirname(fileURLToPath(import.meta.url));
const source = readFileSync(join(dir, "booster.js"), "utf8");

function loadBooster(storage) {
  const store = storage || new Map();
  const root = {
    localStorage: {
      getItem(key) {
        return store.has(key) ? store.get(key) : null;
      },
      setItem(key, value) {
        store.set(key, String(value));
      },
    },
    PaperLive: {
      waits: [],
      gaps: [],
      pace(ms) {
        this.waits.push(ms);
      },
      gap(ms) {
        this.gaps.push(ms);
      },
    },
  };
  vm.runInNewContext(source, { window: root, globalThis: root, localStorage: root.localStorage, console });
  return { api: root.PaperBooster, root, store };
}

const { api } = loadBooster();

assert.ok(api.PROFILES.safe);
assert.ok(api.PROFILES.balanced);
assert.ok(api.PROFILES.boost);
assert.ok(api.PROFILES.max);
assert.equal(api.profile("nope").id, "balanced");

// Auto pace matrix — safety first, then feed warmth / RTH.
assert.equal(api.pickAuto({ hidden: true }), "safe");
assert.equal(api.pickAuto({ autoOn: true }), "safe");
assert.equal(api.pickAuto({ softHold: true }), "safe");
assert.equal(api.pickAuto({ busyScanners: 2 }), "safe");
assert.equal(api.pickAuto({ busyScanners: 1 }), "balanced");
assert.equal(api.pickAuto({ staleQuote: true }), "boost");
assert.equal(api.pickAuto({ feedWarm: true, rthOpen: true }), "max");
assert.equal(api.pickAuto({ feedWarm: true }), "boost");
assert.equal(api.pickAuto({}), "balanced");

const resolvedAuto = api.resolve({ mode: "auto" }, { feedWarm: true, rthOpen: true });
assert.equal(resolvedAuto.mode, "auto");
assert.equal(resolvedAuto.applied, "max");
assert.equal(resolvedAuto.auto, true);
assert.ok(resolvedAuto.quoteWait >= 2000);
assert.ok(resolvedAuto.quoteGap >= 80);

const resolvedBoost = api.resolve({ mode: "boost" }, { autoOn: true });
assert.equal(resolvedBoost.applied, "boost");
assert.equal(resolvedBoost.auto, false);

const { api: api2, root, store } = loadBooster();
api2.save({ mode: "max", at: 1 });
assert.equal(JSON.parse(store.get(api2.KEY)).mode, "max");
const loaded = api2.load();
assert.equal(loaded.mode, "max");
api2.applyLive(api2.profile("safe"));
assert.deepEqual(root.PaperLive.waits, [14000]);
assert.deepEqual(root.PaperLive.gaps, [420]);

// Corrupt storage fails closed to auto.
store.set(api2.KEY, "{not-json");
assert.equal(api2.load().mode, "auto");
store.set(api2.KEY, JSON.stringify({ mode: "hacked" }));
assert.equal(api2.load().mode, "auto");

console.log("booster.test.mjs ok");
