/* Paper Trader desk booster — pace, lanes, and learn gap.
   Fail closed: never unlocks Live, never invents quotes, never skips Safe.
   Safe · Balanced · Boost · Max · Auto (slows when Auto/busy/soft; speeds when calm / RTH). */
(function (root) {
  "use strict";

  const KEY = "paper_trader_booster_v1";
  const STALE_FLOOR_MS = 15000;

  const PROFILES = {
    safe: {
      id: "safe",
      label: "Safe",
      why: "Slowest quotes · one learn name · few scan lanes. Best when Auto is on or the desk is stressed.",
      quoteWait: 14000,
      quoteGap: 420,
      learnGap: 12000,
      batch: 1,
      lanesOffline: 2,
      lanesOnline: 3,
    },
    balanced: {
      id: "balanced",
      label: "Balanced",
      why: "Default desk pace. Steady quotes and learn without slamming the feed.",
      quoteWait: 9000,
      quoteGap: 220,
      learnGap: 8000,
      batch: 2,
      lanesOffline: 3,
      lanesOnline: 6,
    },
    boost: {
      id: "boost",
      label: "Boost",
      why: "Faster scans and tighter quote gap when the desk is calm. Still paper-only · Live locked.",
      quoteWait: 5500,
      quoteGap: 140,
      learnGap: 5000,
      batch: 3,
      lanesOffline: 4,
      lanesOnline: 8,
    },
    max: {
      id: "max",
      label: "Max",
      why: "Fastest closed-bar walks for open RTH when the feed is healthy. Safe check still gates Auto.",
      quoteWait: 3500,
      quoteGap: 90,
      learnGap: 3500,
      batch: 4,
      lanesOffline: 5,
      lanesOnline: 10,
    },
  };

  function load() {
    try {
      const raw = JSON.parse(localStorage.getItem(KEY) || "{}");
      const mode = raw && typeof raw.mode === "string" ? raw.mode : "auto";
      return {
        mode: mode === "safe" || mode === "balanced" || mode === "boost" || mode === "max" || mode === "auto" ? mode : "auto",
        applied: "",
        at: 0,
        note: "",
      };
    } catch (error) {
      return { mode: "auto", applied: "", at: 0, note: "" };
    }
  }

  function save(book) {
    try {
      localStorage.setItem(KEY, JSON.stringify({ mode: book.mode || "auto", at: book.at || 0 }));
    } catch (error) {
      /* Booster still holds for this page. */
    }
  }

  function profile(id) {
    return PROFILES[id] || PROFILES.balanced;
  }

  function pickAuto(input) {
    const source = input || {};
    // Safety first: Auto trading, soft tape, hidden tab, or busy scanners → slow down.
    if (source.hidden) return "safe";
    if (source.autoOn) return "safe";
    if (source.softHold) return "safe";
    if (source.busyScanners >= 2) return "safe";
    if (source.staleQuote) return "boost";
    if (source.busyScanners >= 1) return "balanced";
    // Calm + warm feed in regular hours → Max (still paper-only · Live locked).
    if (source.feedWarm && source.rthOpen) return "max";
    if (source.feedWarm) return "boost";
    return "balanced";
  }

  function applyLive(settings) {
    if (typeof root.PaperLive === "undefined" || !root.PaperLive) return;
    if (typeof root.PaperLive.pace === "function") root.PaperLive.pace(settings.quoteWait);
    if (typeof root.PaperLive.gap === "function") root.PaperLive.gap(settings.quoteGap);
  }

  function resolve(book, context) {
    const mode = (book && book.mode) || "auto";
    const want = mode === "auto" ? pickAuto(context) : mode;
    const applied = PROFILES[want] ? want : "balanced";
    const settings = Object.assign({}, profile(applied));
    // Hard floors — never let a bad profile starve quotes or slam the feed.
    if (!(settings.quoteWait >= 2000)) settings.quoteWait = 9000;
    if (!(settings.quoteGap >= 80)) settings.quoteGap = 220;
    if (!(settings.learnGap >= 2000)) settings.learnGap = 8000;
    if (!(settings.batch >= 1)) settings.batch = 2;
    if (!(settings.lanesOffline >= 1)) settings.lanesOffline = 3;
    if (!(settings.lanesOnline >= 1)) settings.lanesOnline = 6;
    settings.mode = mode === "auto" || PROFILES[mode] ? mode : "auto";
    settings.applied = applied;
    settings.auto = settings.mode === "auto";
    settings.liveLocked = true;
    settings.paperOnly = true;
    return settings;
  }

  /** Stale when age exceeds active quoteWait, with a 15s floor so Max does not false-alarm. */
  function quoteIsStale(asOfSec, quoteWaitMs) {
    const asOf = Number(asOfSec);
    if (!(asOf > 0)) return true;
    const wait = Number(quoteWaitMs);
    const thresholdMs = Math.max(STALE_FLOOR_MS, Number.isFinite(wait) && wait > 0 ? wait : 14000);
    return Date.now() - asOf * 1000 > thresholdMs;
  }

  function staleThresholdMs(quoteWaitMs) {
    const wait = Number(quoteWaitMs);
    return Math.max(STALE_FLOOR_MS, Number.isFinite(wait) && wait > 0 ? wait : 14000);
  }

  root.PaperBooster = {
    KEY,
    PROFILES,
    STALE_FLOOR_MS,
    load,
    save,
    profile,
    pickAuto,
    applyLive,
    resolve,
    quoteIsStale,
    staleThresholdMs,
  };
})(typeof globalThis !== "undefined" ? globalThis : window);
