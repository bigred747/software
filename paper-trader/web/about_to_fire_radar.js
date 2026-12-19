/**
 * AboutToFireRadar — primed Edge 5/7 · 6/7 · 7/7 setups · closed bars only.
 * Scans crypto + index tape using existing PaperFrames Edge / gatePrint.
 * Never invents quotes. Live locked · Paper only.
 */
(function (root) {
  "use strict";

  var CHANNEL = "desk_tools_sync_v216";
  var ENTROPY_CHOP = 0.85;
  var INDEX_TAPE = ["YM", "RTY", "NQ", "ES"];

  var MISSING_HINTS = {
    tmoOs: "Waiting on TMO 14/5/3 above −10 (oversold exit)",
    tmo: "Waiting on TMO 14/5/3 cross green",
    dots: "Squeeze still coiling — need 5 dots or active squeeze",
    above: "Needs squeeze momentum above 0 on a confirmed closed bar",
    cci: "Waiting on CCI 50 · 14 · 5 into +100 zone",
    wave: "Needs 1 closed bar above Hull ATR upper band (Volume Wave up)",
    vix: "Waiting on VIX falling vs prior closed day",
  };

  function AboutToFireRadar(options) {
    options = options || {};
    this.maxRows = Number(options.maxRows) || 12;
    this.lastScan = { at: 0, rows: [], detail: "Waiting for closed-bar scan · Live locked" };
    this.channel = null;
    this.tabId = "radar-" + Math.random().toString(36).slice(2, 9);
    try {
      if (typeof BroadcastChannel !== "undefined") {
        this.channel = new BroadcastChannel(options.channel || CHANNEL);
      }
    } catch (e) {
      this.channel = null;
    }
  }

  AboutToFireRadar.prototype._missingTrigger = function (parts, print) {
    var list = parts || {};
    var keys = Object.keys(MISSING_HINTS);
    var missingKeys = keys.filter(function (k) {
      return !list[k];
    });
    if (!missingKeys.length) {
      return "Edge 7/7 · waiting final closed-bar confirmation / Auto gate";
    }
    return (
      MISSING_HINTS[missingKeys[0]] ||
      (print && print.shortMiss) ||
      "Missing: " + missingKeys.join(", ")
    );
  };

  AboutToFireRadar.prototype._scoreRow = function (symbol, edge, entropy, healthOk) {
    if (!edge || !edge.ready) return null;
    var score = Number(edge.score);
    if (!(score >= 5)) return null;
    if (entropy != null && Number.isFinite(Number(entropy)) && Number(entropy) > ENTROPY_CHOP) {
      return null;
    }
    if (healthOk === false) return null;

    var print =
      typeof PaperFrames !== "undefined" && PaperFrames.gatePrint
        ? PaperFrames.gatePrint(edge.parts)
        : { onCount: score, missing: [], shortMiss: "" };
    var stage = edge.stage || (score >= 7 ? "fire" : score >= 6 ? "aim" : "ready");
    var call = String(edge.call || "WAIT").toUpperCase();
    var bull =
      call === "BUY" || call === "HOLD" || stage === "fire" || stage === "aim" || stage === "ready";
    var direction = bull ? "BULL PRIMED" : call === "SELL" ? "BEAR PRIMED" : "BULL PRIMED";
    var readiness =
      score >= 7
        ? "Edge 7/7 · " + (stage === "fire" ? "Fire ready" : "waiting confirmation")
        : score >= 6
          ? "Edge 6/7 · Aim"
          : "Edge 5/7 · Ready" + (listHasSqueeze(edge) ? " · Squeeze Coiling" : "");

    return {
      symbol: String(symbol).toUpperCase(),
      direction: direction,
      score: score,
      stage: stage,
      readiness: readiness,
      missingTrigger: this._missingTrigger(edge.parts, print),
      entropy: entropy != null ? Number(entropy) : null,
      call: call,
      at: Date.now(),
    };
  };

  function listHasSqueeze(edge) {
    return !!(edge && edge.parts && (edge.parts.dots || !edge.parts.above));
  }

  AboutToFireRadar.prototype._universe = function (ctx) {
    ctx = ctx || {};
    var set = {};
    var push = function (sym) {
      var s = String(sym || "")
        .trim()
        .toUpperCase();
      if (s) set[s] = true;
    };
    INDEX_TAPE.forEach(push);
    (ctx.fires || []).forEach(function (row) {
      push(row.symbol || row);
    });
    (ctx.picks || []).forEach(function (row) {
      push(row.symbol || row);
    });
    (ctx.pins || []).forEach(push);
    if (ctx.activeSymbol) push(ctx.activeSymbol);
    (ctx.crypto || []).forEach(push);
    // Catalog crypto (up to 73) when provided — never invent bars for unread names.
    (ctx.catalog || []).forEach(function (row) {
      if (!row) return;
      var sym = row.symbol || row;
      var cat = String(row.category || "").toLowerCase();
      if (cat === "crypto" || /-USD$/i.test(String(sym))) push(sym);
    });
    return Object.keys(set);
  };

  /**
   * Scan primed setups. barsFor(symbol) must return confirmed closed bars or null.
   * Fail closed when unread — never invent quotes.
   */
  AboutToFireRadar.prototype.scan = function (ctx) {
    ctx = ctx || {};
    var barsFor = typeof ctx.barsFor === "function" ? ctx.barsFor : null;
    var edgeFor = typeof ctx.edgeFor === "function" ? ctx.edgeFor : null;
    var entropyFor = typeof ctx.entropyFor === "function" ? ctx.entropyFor : null;
    var healthFor = typeof ctx.healthFor === "function" ? ctx.healthFor : null;
    if (!barsFor && !edgeFor) {
      this.lastScan = {
        at: Date.now(),
        rows: [],
        detail: "No closed-bar feed · fail closed · Live locked",
      };
      return this.lastScan;
    }

    var universe = this._universe(ctx);
    var rows = [];
    var self = this;
    universe.forEach(function (symbol) {
      try {
        var edge = null;
        if (edgeFor) edge = edgeFor(symbol);
        else {
          var bars = barsFor(symbol);
          if (!bars || !bars.length) return;
          if (typeof PaperFrames === "undefined" || !PaperFrames.edge) return;
          var settled =
            PaperFrames.closedBars
              ? PaperFrames.closedBars(bars, !!ctx.cryptoMap && !!ctx.cryptoMap[symbol])
              : bars.filter(function (b) {
                  return b && b.isConfirmed !== false;
                });
          if (!settled.length) return;
          edge = PaperFrames.edge(settled, {
            live: PaperFrames.liveBar ? PaperFrames.liveBar(bars, false) : false,
            vixBars: ctx.vixBars || [],
          });
        }
        if (!edge) return;
        var entropy = entropyFor ? entropyFor(symbol, edge) : null;
        var healthOk = healthFor ? healthFor(symbol, edge) : true;
        var row = self._scoreRow(symbol, edge, entropy, healthOk);
        if (row) rows.push(row);
      } catch (e) {
        /* skip unread symbol — fail closed */
      }
    });

    rows.sort(function (a, b) {
      return b.score - a.score || a.symbol.localeCompare(b.symbol);
    });
    rows = rows.slice(0, this.maxRows);
    this.lastScan = {
      at: Date.now(),
      rows: rows,
      detail: rows.length
        ? rows.length + " primed · Edge 5–7 · entropy ≤ " + ENTROPY_CHOP + " · closed bars only · Live locked"
        : "No primed Edge 5/7+ setups in scanned universe · fail closed · Live locked",
    };
    this._broadcast();
    return this.lastScan;
  };

  AboutToFireRadar.prototype._broadcast = function () {
    try {
      var engine = root.deskEngine || root.__DESK_ENGINE__;
      if (engine && engine.state) {
        engine.state.aboutToFire = this.lastScan;
        if (typeof engine._persist === "function") engine._persist(true);
      }
    } catch (e) {
      /* ignore */
    }
    if (this.channel) {
      try {
        this.channel.postMessage({
          type: "RADAR_SYNC",
          from: this.tabId,
          payload: this.lastScan,
        });
      } catch (e) {
        /* ignore */
      }
    }
  };

  AboutToFireRadar.prototype.selectTicker = function (symbol, source) {
    var sym = String(symbol || "")
      .trim()
      .toUpperCase();
    if (!sym) return null;
    var engine = root.__DESK_ENGINE__ || root.deskEngine;
    if (engine && typeof engine.selectTicker === "function") {
      return engine.selectTicker(sym, source || "about-to-fire", { broadcast: true });
    }
    return null;
  };

  root.AboutToFireRadar = AboutToFireRadar;
  root.aboutToFireRadar = new AboutToFireRadar();
})(typeof window !== "undefined" ? window : globalThis);
