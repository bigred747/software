/* Audible and spoken desk alerts. Browser-native only: Web Audio chimes and speechSynthesis.
   Turns changes in the desk health report, the execution mode, and risk vetoes into short alerts.
   Pure helpers (diffHealth, diffExecution, vetoAlert) have no browser dependency and are unit tested. */
(function (root) {
  "use strict";

  const RANK = { GREEN: 0, AMBER: 1, RED: 2 };
  const KIND_BY_SIGNAL = {
    "Model & Process Drift": "drift",
    "RiskGate & Breakers": "risk",
    "OMS & EventLog Sync": "oms",
    "Data Feed Integrity": "feed",
    "Security & Lock Posture": "lock",
  };
  const SPOKEN_NAME = {
    drift: "Model drift",
    risk: "Risk gate",
    oms: "Order book sync",
    feed: "Market data feed",
    lock: "Lock posture",
  };
  const MODE_TEXT = { LOCKED: "locked", PAPER_ACTIVE: "paper active", LIVE_ARMED: "live armed" };
  const AUTHORITY_TEXT = { MANUAL_ONLY: "manual only", SEMI_AUTO: "semi auto", FULL_AUTO: "full auto" };
  const COOLDOWN_MS = 10 * 60 * 1000;
  const MAX_QUEUE = 3;

  function level(value) {
    const name = String(value || "RED").toUpperCase();
    return Object.prototype.hasOwnProperty.call(RANK, name) ? name : "RED";
  }

  function clean(text) {
    return String(text || "").replace(/\s+/g, " ").trim();
  }

  function spokenDetail(detail) {
    return clean(detail).replace(/[·|_]+/g, " ").replace(/\s+/g, " ").slice(0, 120);
  }

  function signalMap(report) {
    const map = {};
    const rows = report && Array.isArray(report.signals) ? report.signals : [];
    for (const row of rows) {
      if (row && row.name && row.name !== "Master Composite Green Signal") map[row.name] = row;
    }
    return map;
  }

  /* Alerts for what got worse (or recovered) between two health reports. The first report only
     announces signals that are already RED, so opening the page never reads out a wall of amber. */
  function diffHealth(prev, next) {
    const out = [];
    if (!next) return out;
    const before = signalMap(prev);
    const after = signalMap(next);
    for (const name of Object.keys(after)) {
      const row = after[name];
      const now = level(row.level);
      const was = before[name] ? level(before[name].level) : null;
      const kind = KIND_BY_SIGNAL[name] || "health";
      const label = SPOKEN_NAME[kind] || name;
      const detail = spokenDetail(row.detail);
      if (was === null) {
        if (now === "RED") out.push({ key: kind + ":RED", kind, severity: "critical", text: label + " is red. " + detail });
        continue;
      }
      if (RANK[now] > RANK[was]) {
        if (now === "RED") out.push({ key: kind + ":RED", kind, severity: "critical", text: label + " is red. " + detail });
        else out.push({ key: kind + ":AMBER", kind, severity: "warning", text: label + " needs attention. " + detail });
      } else if (RANK[now] < RANK[was] && now === "GREEN") {
        out.push({ key: kind + ":CLEAR", kind, severity: "info", text: label + " is back to green." });
      }
    }
    return out;
  }

  /* Alerts for execution state changes (mode and authority). */
  function diffExecution(prev, next) {
    const out = [];
    if (!prev || !next) return out;
    const was = String(prev.mode || "");
    const now = String(next.mode || "");
    if (was && now && was !== now) {
      const text = "Execution mode is now " + (MODE_TEXT[now] || now.toLowerCase()) + ".";
      if (now === "LOCKED") out.push({ key: "mode:LOCKED", kind: "execution", severity: "critical", text: "Desk locked. " + text });
      else if (now === "LIVE_ARMED") out.push({ key: "mode:LIVE_ARMED", kind: "execution", severity: "critical", text: "Live is armed. " + text });
      else out.push({ key: "mode:" + now, kind: "execution", severity: "info", text });
    }
    const authWas = String(prev.authority || "");
    const authNow = String(next.authority || "");
    if (authWas && authNow && authWas !== authNow) {
      const severity = authNow === "FULL_AUTO" ? "warning" : "info";
      out.push({ key: "authority:" + authNow, kind: "execution", severity, text: "Authority is now " + (AUTHORITY_TEXT[authNow] || authNow.toLowerCase()) + "." });
    }
    return out;
  }

  /* A rejected order or tripped breaker, read from the error text the desk returned. */
  function vetoAlert(message) {
    const text = clean(message);
    const veto = /RiskGate veto:?\s*(.*)/i.exec(text);
    if (veto) {
      const reasons = clean(veto[1]).replace(/_/g, " ");
      return { key: "veto:" + reasons, kind: "risk", severity: "critical", text: "Risk veto. Order blocked" + (reasons ? ". " + reasons : "") + "." };
    }
    if (/circuit breaker is on/i.test(text)) {
      return { key: "veto:breaker", kind: "risk", severity: "critical", text: "Circuit breaker is on. Buys are stopped until tomorrow." };
    }
    if (/Desk is LOCKED/i.test(text)) {
      return { key: "veto:locked", kind: "execution", severity: "warning", text: "Order refused. The desk is locked." };
    }
    return null;
  }

  /* Spoken result of a ticket the desk was asked to place. */
  function orderAlert(outcome, detail) {
    if (outcome === "error") {
      const text = clean(detail && detail.message ? detail.message : detail);
      const veto = vetoAlert(text);
      if (veto) return veto;
      return { key: "order:error:" + text.slice(0, 60), kind: "execution", severity: "warning", text: "Order not placed. " + text.slice(0, 140) };
    }
    if (outcome === "working") {
      const side = String((detail && detail.side) || "").toLowerCase() === "sell" ? "sell" : "buy";
      return { key: "order:working:" + Date.now(), kind: "execution", severity: "info", text: "Working paper " + side + " order placed." };
    }
    if (outcome === "filled") {
      const side = String((detail && detail.side) || "").toLowerCase() === "sell" ? "Sold" : "Bought";
      return { key: "order:filled:" + Date.now(), kind: "execution", severity: "info", text: side + " on the paper account." };
    }
    return null;
  }

  const CHIMES = {
    critical: { wave: "square", gain: 0.07, notes: [[880, 0.16], [660, 0.16], [880, 0.16], [660, 0.22]] },
    warning: { wave: "triangle", gain: 0.06, notes: [[660, 0.2], [523, 0.24]] },
    info: { wave: "sine", gain: 0.04, notes: [[523, 0.12], [784, 0.2]] },
  };

  /* The player owns the AudioContext and the speech queue. Everything it touches can be injected. */
  function createPlayer(options) {
    const opts = options || {};
    const Audio = opts.AudioContext || (root.AudioContext || root.webkitAudioContext);
    const synth = opts.speechSynthesis !== undefined ? opts.speechSynthesis : root.speechSynthesis;
    const Utterance = opts.Utterance || root.SpeechSynthesisUtterance;
    const clock = opts.now || (() => Date.now());
    const cooldownMs = opts.cooldownMs === undefined ? COOLDOWN_MS : opts.cooldownMs;
    const sink = typeof opts.onAlert === "function" ? opts.onAlert : null;
    const lastSeen = {};
    const history = [];
    let context = null;
    let enabled = true;
    let pending = 0;

    function audio() {
      if (!Audio) return null;
      if (!context) {
        try {
          context = new Audio();
        } catch (error) {
          context = null;
        }
      }
      return context;
    }

    function unlock() {
      const ctx = audio();
      if (ctx && ctx.state === "suspended" && typeof ctx.resume === "function") ctx.resume();
      return !!ctx;
    }

    function chime(severity) {
      const ctx = audio();
      const plan = CHIMES[severity] || CHIMES.info;
      if (!ctx) return false;
      let at = ctx.currentTime + 0.02;
      for (const note of plan.notes) {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = plan.wave;
        osc.frequency.value = note[0];
        gain.gain.setValueAtTime(plan.gain, at);
        gain.gain.exponentialRampToValueAtTime(0.0001, at + note[1]);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(at);
        osc.stop(at + note[1] + 0.02);
        at += note[1] + 0.04;
      }
      return true;
    }

    function speak(text, severity) {
      if (!synth || !Utterance || !text) return false;
      if (severity === "critical" && typeof synth.cancel === "function") {
        synth.cancel();
        pending = 0;
      }
      if (pending >= MAX_QUEUE) return false;
      const utterance = new Utterance(text);
      utterance.lang = "en-US";
      utterance.rate = severity === "critical" ? 1.05 : 1;
      utterance.onend = utterance.onerror = () => {
        pending = Math.max(0, pending - 1);
      };
      pending += 1;
      synth.speak(utterance);
      return true;
    }

    /* Plays one alert unless its key was played inside the cooldown. Returns true when it played. */
    function notify(alert) {
      if (!alert || !alert.text) return false;
      const when = clock();
      const key = alert.key || alert.text;
      if (lastSeen[key] !== undefined && when - lastSeen[key] < cooldownMs) return false;
      lastSeen[key] = when;
      history.push({ at: when, key, severity: alert.severity, text: alert.text });
      if (history.length > 50) history.shift();
      if (sink) sink(alert);
      if (!enabled) return false;
      chime(alert.severity);
      speak(alert.text, alert.severity);
      return true;
    }

    return {
      notify,
      unlock,
      chime,
      speak,
      history: () => history.slice(),
      setEnabled(value) {
        enabled = !!value;
        if (!enabled && synth && typeof synth.cancel === "function") synth.cancel();
        pending = 0;
      },
      isEnabled: () => enabled,
    };
  }

  /* Watches the health report, execution mode, and request errors and hands alerts to a player. */
  function createWatcher(player) {
    let health = null;
    let execution = null;
    return {
      onHealth(report) {
        if (!report || !Array.isArray(report.signals) || !report.signals.length) return [];
        const alerts = diffHealth(health, report);
        health = report;
        const mode = { mode: report.mode, authority: report.authority };
        const changes = diffExecution(execution, mode);
        execution = mode;
        const all = alerts.concat(changes);
        for (const alert of all) player.notify(alert);
        return all;
      },
      onError(message) {
        const alert = vetoAlert(message);
        if (alert) player.notify(alert);
        return alert;
      },
    };
  }

  const api = { diffHealth, diffExecution, vetoAlert, orderAlert, createPlayer, createWatcher, COOLDOWN_MS };
  root.PaperAlerts = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
