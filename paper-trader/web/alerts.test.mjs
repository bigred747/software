import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";
import test from "node:test";

const context = { console };
context.globalThis = context;
vm.createContext(context);
vm.runInContext(fs.readFileSync(new URL("./alerts.js", import.meta.url), "utf8"), context);
const A = context.PaperAlerts;
const plain = (value) => JSON.parse(JSON.stringify(value));

const report = (levels, extra = {}) => ({
  signals: Object.entries(levels).map(([name, [level, detail]]) => ({ name, level, detail: detail || "" })),
  mode: "PAPER_ACTIVE",
  authority: "SEMI_AUTO",
  ...extra,
});

function fakeAudio() {
  const log = { oscillators: [], resumed: 0 };
  class FakeContext {
    constructor() {
      this.state = "suspended";
      this.currentTime = 0;
      this.destination = {};
    }
    resume() {
      log.resumed += 1;
      this.state = "running";
    }
    createGain() {
      return { gain: { setValueAtTime() {}, exponentialRampToValueAtTime() {} }, connect() {} };
    }
    createOscillator() {
      const osc = { type: "", frequency: { value: 0 }, connect() {}, start() {}, stop() {} };
      log.oscillators.push(osc);
      return osc;
    }
  }
  return { FakeContext, log };
}

function fakeSpeech() {
  const spoken = [];
  const synth = {
    cancelled: 0,
    speak(utterance) {
      spoken.push(utterance.text);
    },
    cancel() {
      this.cancelled += 1;
    },
  };
  class Utterance {
    constructor(text) {
      this.text = text;
    }
  }
  return { synth, Utterance, spoken };
}

function rig(options = {}) {
  const audio = fakeAudio();
  const speech = fakeSpeech();
  let clock = 1000;
  const seen = [];
  const player = A.createPlayer({
    AudioContext: audio.FakeContext,
    speechSynthesis: speech.synth,
    Utterance: speech.Utterance,
    now: () => clock,
    onAlert: (alert) => seen.push(alert),
    ...options,
  });
  return { player, audio, speech, seen, tick: (ms) => { clock += ms; } };
}

test("a signal turning red is a critical drift alert with the reason", () => {
  const before = report({ "Model & Process Drift": ["GREEN", "within band"] });
  const after = report({ "Model & Process Drift": ["RED", "feature drift red · worst sma50_gap"] });
  const alerts = A.diffHealth(before, after);
  assert.equal(alerts.length, 1);
  assert.equal(alerts[0].severity, "critical");
  assert.equal(alerts[0].kind, "drift");
  assert.match(alerts[0].text, /Model drift is red/);
  assert.match(alerts[0].text, /sma50 gap/);
});

test("amber is a warning, recovery is info, and no change is silent", () => {
  const green = report({ "RiskGate & Breakers": ["GREEN", "ok"] });
  const amber = report({ "RiskGate & Breakers": ["AMBER", "close to limit"] });
  assert.equal(A.diffHealth(green, amber)[0].severity, "warning");
  assert.equal(A.diffHealth(amber, green)[0].severity, "info");
  assert.deepEqual(plain(A.diffHealth(green, green)), []);
  assert.deepEqual(plain(A.diffHealth(green, null)), []);
});

test("the first report only announces what is already red", () => {
  const first = report({
    "Model & Process Drift": ["AMBER", "champion age 20d"],
    "Data Feed Integrity": ["RED", "stale quote 40m"],
    "OMS & EventLog Sync": ["GREEN", "READY"],
  });
  const alerts = A.diffHealth(null, first);
  assert.equal(alerts.length, 1);
  assert.equal(alerts[0].kind, "feed");
});

test("execution mode and authority changes are alerts", () => {
  const paper = { mode: "PAPER_ACTIVE", authority: "SEMI_AUTO" };
  const locked = A.diffExecution(paper, { mode: "LOCKED", authority: "SEMI_AUTO" });
  assert.equal(locked[0].severity, "critical");
  assert.match(locked[0].text, /Desk locked/);
  const armed = A.diffExecution(paper, { mode: "LIVE_ARMED", authority: "SEMI_AUTO" });
  assert.match(armed[0].text, /Live is armed/);
  const auto = A.diffExecution(paper, { mode: "PAPER_ACTIVE", authority: "FULL_AUTO" });
  assert.equal(auto[0].severity, "warning");
  assert.deepEqual(plain(A.diffExecution(paper, paper)), []);
  assert.deepEqual(plain(A.diffExecution(null, paper)), []);
});

test("risk vetoes and a tripped breaker are read from the desk's error text", () => {
  const veto = A.vetoAlert("RiskGate veto: vol_spike, slippage_cap");
  assert.equal(veto.severity, "critical");
  assert.match(veto.text, /Risk veto/);
  assert.match(veto.text, /vol spike, slippage cap/);
  assert.match(A.vetoAlert("The circuit breaker is on. Buys stop until tomorrow.").text, /Circuit breaker/);
  assert.match(A.vetoAlert("Desk is LOCKED — unlock paper first").text, /locked/);
  assert.equal(A.vetoAlert("Port must be from 1024 to 65535"), null);
});

test("order outcomes are spoken: refusals with the reason, working orders, and fills", () => {
  const refused = A.orderAlert("error", new Error("Desk is LOCKED — unlock paper or clear kill-switch first"));
  assert.match(refused.text, /desk is locked/i);
  const blocked = A.orderAlert("error", "Regime SHOCK blocks new entries");
  assert.equal(blocked.severity, "warning");
  assert.match(blocked.text, /Order not placed\. Regime SHOCK/);
  assert.match(A.orderAlert("error", "RiskGate veto: vol_spike").text, /Risk veto/);
  assert.match(A.orderAlert("working", { side: "buy" }).text, /Working paper buy order placed/);
  assert.match(A.orderAlert("filled", { side: "sell" }).text, /Sold/);
  assert.equal(A.orderAlert("other", {}), null);
});

test("an alert chimes and speaks once, then respects the cooldown", () => {
  const { player, audio, speech, seen, tick } = rig();
  const alert = { key: "drift:RED", kind: "drift", severity: "critical", text: "Model drift is red." };
  assert.equal(player.notify(alert), true);
  assert.deepEqual(speech.spoken, ["Model drift is red."]);
  assert.equal(audio.log.oscillators.length, 4);
  assert.equal(audio.log.oscillators[0].type, "square");
  assert.equal(player.notify(alert), false);
  assert.equal(speech.spoken.length, 1);
  tick(A.COOLDOWN_MS + 1);
  assert.equal(player.notify(alert), true);
  assert.equal(speech.spoken.length, 2);
  assert.equal(seen.length, 2);
});

test("a critical alert cuts off queued speech first", () => {
  const { player, speech } = rig();
  player.notify({ key: "a", severity: "warning", text: "one" });
  player.notify({ key: "b", severity: "critical", text: "two" });
  assert.ok(speech.synth.cancelled >= 1);
  assert.deepEqual(speech.spoken, ["one", "two"]);
});

test("muting keeps the banner callback but makes no sound", () => {
  const { player, audio, speech, seen } = rig();
  player.setEnabled(false);
  assert.equal(player.notify({ key: "x", severity: "critical", text: "Risk veto." }), false);
  assert.equal(seen.length, 1);
  assert.equal(audio.log.oscillators.length, 0);
  assert.deepEqual(speech.spoken, []);
});

test("unlock resumes a suspended audio context", () => {
  const { player, audio } = rig();
  assert.equal(player.unlock(), true);
  assert.equal(audio.log.resumed, 1);
});

test("the player works with no audio or speech in the browser", () => {
  const player = A.createPlayer({ AudioContext: null, speechSynthesis: null, Utterance: null });
  assert.equal(player.notify({ key: "k", severity: "critical", text: "Nothing to play with." }), true);
});

test("the watcher turns health reports, mode changes, and errors into alerts", () => {
  const { player, speech } = rig({ cooldownMs: 0 });
  const watcher = A.createWatcher(player);
  const green = report({ "Model & Process Drift": ["GREEN", "within band"] });
  assert.deepEqual(plain(watcher.onHealth(green)), []);
  const red = report({ "Model & Process Drift": ["RED", "feature drift red"] }, { mode: "LOCKED" });
  const alerts = watcher.onHealth(red);
  assert.deepEqual(plain(alerts.map((row) => row.kind)), ["drift", "execution"]);
  assert.equal(speech.spoken.length, 2);
  assert.ok(watcher.onError("RiskGate veto: slippage_cap"));
  assert.equal(speech.spoken.length, 3);
  assert.equal(watcher.onError("something else"), null);
  assert.deepEqual(plain(watcher.onHealth({ signals: [] })), []);
});

test("the desk page loads alerts.js and wires it to the health poll, errors, and the Voice button", () => {
  const app = fs.readFileSync(new URL("./app.js", import.meta.url), "utf8");
  const page = fs.readFileSync(new URL("./index.html", import.meta.url), "utf8");
  assert.ok(page.indexOf("alerts.js") > 0 && page.indexOf("alerts.js") < page.indexOf("app.js?"));
  assert.match(page, /id="alert-banner"[^>]*role="alert"/);
  assert.match(app, /alertWatcher\.onHealth\(report\)/);
  assert.match(app, /alertWatcher\.onError\(payload\.error\)/);
  assert.match(app, /syncAlertSound\(\);/);
});
