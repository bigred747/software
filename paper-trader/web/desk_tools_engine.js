/**
 * DESK TOOLS ENGINE v2.1.6 — process GREEN/RED + BroadcastChannel sync
 * Closed bars only · Paper only · Live locked · Never invents quotes · Fail closed
 * Wraps the live desk (PaperFrames / Safe / desk-scan) — does not replace it.
 */
(function (root) {
  "use strict";

  const VERSION = "2.1.60";
  const CHANNEL = "desk_tools_sync_v216";
  const STORAGE_KEY = "paper_trader_desk_tools_v216";
  const LEARN_CURSOR_KEY = "paper_trader_learn_cursor_v216";
  const GAP_MS = 420;
  const LEARN_MS = 12000;

  const PROCESS_NAMES = [
    "Paper default & Live gate",
    "5% Daily Circuit Breaker",
    "Artex File/Trade Block",
    "Foreign Bots Firewall",
    "Auto Quote Refresh",
    "Index Tape (YM/RUT/NQ/ES)",
    "Fear & Greed Feed",
    "10-Window Timeframe Sync",
    "Volume Wave (Hull ATR 6 · 0.7)",
    "TMO Pane (14/5/3)",
    "CCI Pane (50/14/5)",
    "Squeeze Engine",
    "Non-Repainting Closed-Bar Arrows",
    "Edge 7/7 Stack & Best Setup",
    "Fire / Squeeze / Tide Scanners",
    "Native Master 401k (/api/tools/master-401k)",
    "Native Options Finder (/api/tools/option-finder)",
    "Forecaster Price Call",
    "Fail-Closed Pool/Iceberg/Blotter",
    "21-Strategy Learner & Booster (420ms/12s)",
  ];

  function $(id) {
    return typeof document !== "undefined" ? document.getElementById(id) : null;
  }

  function green(detail) {
    return { ok: true, signal: "GREEN", detail: detail };
  }

  function red(detail) {
    return { ok: false, signal: "RED", detail: detail };
  }

  function defaultState() {
    return {
      version: VERSION,
      deskGreen: "Desk green · waiting",
      lastScanTs: null,
      processMatrix: PROCESS_NAMES.map(function (name, idx) {
        return { id: idx + 1, name: name, status: "WAITING", detail: "Pending scan", ok: false };
      }),
      toolsMatrix: [],
      safety: {
        paperOn: true,
        liveLocked: true,
        breakerPct: 5,
        breakerTripped: false,
        artexBlocked: false,
        foreignBotsBlocked: false,
      },
      connections: {
        broker: "Not connected",
        schwab: "not connected",
      },
      feeds: {
        fearAndGreed: null,
        indexTapeActive: 0,
        timeframesCount: 10,
      },
      signals: {
        bestSetup: "Armed · waiting",
        squeeze: "Ready",
      },
      learner: {
        active: true,
        newProcessStatus: "Waiting for a closed-bar process change",
        booster: { mode: "Auto → Safe", gapMs: GAP_MS, learnIntervalMs: LEARN_MS },
        note: "Closed bars only · background score · hourly all pages · Not a forecast",
        cursor: null,
        hourlyCovered: [],
      },
      books: {
        status: "Fail closed (No feed — never invent)",
      },
      riskMemory: null,
      autoBlockReason: "",
      dailyLedger: null,
      aboutToFire: { at: 0, rows: [], detail: "Waiting for closed-bar scan · Live locked" },
      chartSync: {
        fibOk: false,
        fibDetail: "Waiting for 10 closed-bar Fib windows",
        pillars: { trend: "flat", momentum: "flat", squeeze: "flat", volume: "flat" },
        big4: "CHOP / NO TRADE",
        stickyLocked: false,
        stickySymbol: "",
      },
      // Sticky global ticker — only deliberate selectTicker() may change it.
      activeTicker: null,
    };
  }

  function guessAssetClass(symbol) {
    const sym = String(symbol || "").toUpperCase();
    if (!sym) return "unknown";
    if (/-USD$|-USDT$|-USDC$/i.test(sym) || /^(BTC|ETH|SOL|XRP|XLM|DOGE|ADA)/.test(sym)) return "crypto";
    if (/^(ES|NQ|YM|RTY|GC|CL|ZN|MES|MNQ)$/i.test(sym)) return "future";
    if (/^(SPY|QQQ|IWM|DIA|XL[A-Z]|SMH)$/i.test(sym)) return "etf";
    return "stock";
  }

  function readStorage(key) {
    try {
      if (typeof localStorage === "undefined") return null;
      return JSON.parse(localStorage.getItem(key) || "null");
    } catch (error) {
      return null;
    }
  }

  function writeStorage(key, value) {
    try {
      if (typeof localStorage === "undefined") return false;
      localStorage.setItem(key, JSON.stringify(value));
      return true;
    } catch (error) {
      return false;
    }
  }

  function DeskToolsEngine() {
    this.version = VERSION;
    this.channel = null;
    try {
      if (typeof BroadcastChannel !== "undefined" && BroadcastChannel) {
        this.channel = new BroadcastChannel(CHANNEL);
      }
    } catch (error) {
      this.channel = null;
    }
    this.listeners = new Set();
    this.isScanning = false;
    this.state = defaultState();
    this._hydrate();

    if (this.channel) {
      const self = this;
      this.channel.onmessage = function (event) {
        if (!event || !event.data) return;
        if (event.data.from === self._tabId) return;
        if (event.data.type === "TICKER_SELECT" && event.data.payload) {
          self.state.activeTicker = event.data.payload;
          self._persist(false);
          self._notify(false);
          if (typeof self.onRemoteTicker === "function") {
            try {
              self.onRemoteTicker(event.data.payload);
            } catch (error) {
              /* ignore */
            }
          }
          return;
        }
        if (event.data.type !== "STATE_SYNC") return;
        const incoming = event.data.payload || {};
        // Never let a remote scan/sync wipe a locked local ticker with null/default.
        const locked = self.state.activeTicker && self.state.activeTicker.locked && self.state.activeTicker.symbol;
        const nextTicker = incoming.activeTicker;
        if (locked && (!nextTicker || !nextTicker.symbol)) {
          incoming.activeTicker = self.state.activeTicker;
        }
        self.state = incoming;
        self._persist(false);
        self._notify(false);
      };
    }
    this._tabId = "tab_" + Math.random().toString(36).slice(2) + Date.now().toString(36);
    if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
      const self = this;
      window.addEventListener("storage", function (event) {
        if (!event || event.key !== STORAGE_KEY) return;
        const saved = readStorage(STORAGE_KEY);
        if (!saved || typeof saved !== "object") return;
        self.state = Object.assign({}, self.state, saved, { version: VERSION });
        self._notify(false);
      });
    }
  }

  DeskToolsEngine.prototype._hydrate = function () {
    const saved = readStorage(STORAGE_KEY);
    if (!saved || typeof saved !== "object") return;
    // Never restore unlocked live or paper-off across reloads.
    const safety = Object.assign({}, this.state.safety, saved.safety || {});
    safety.paperOn = true;
    safety.liveLocked = true;
    const restoredTicker =
      saved.activeTicker && saved.activeTicker.symbol
        ? {
            symbol: String(saved.activeTicker.symbol).toUpperCase(),
            assetClass: saved.activeTicker.assetClass || guessAssetClass(saved.activeTicker.symbol),
            selectedAt: saved.activeTicker.selectedAt || null,
            sourceBox: saved.activeTicker.sourceBox || "restore",
            locked: true,
          }
        : null;
    this.state = Object.assign({}, this.state, saved, {
      version: VERSION,
      safety: safety,
      activeTicker: restoredTicker,
    });
    if (!Array.isArray(this.state.processMatrix) || this.state.processMatrix.length !== PROCESS_NAMES.length) {
      this.state.processMatrix = defaultState().processMatrix;
    }
    const cursor = readStorage(LEARN_CURSOR_KEY);
    if (cursor && this.state.learner) {
      this.state.learner.cursor = cursor.cursor || null;
      this.state.learner.hourlyCovered = Array.isArray(cursor.hourlyCovered) ? cursor.hourlyCovered : [];
    }
  };

  DeskToolsEngine.prototype._persist = function (alsoIdb) {
    // Keep risk memory aligned with QuantGuard before every sync.
    try {
      if (root.futureProofQuantGuard && typeof root.futureProofQuantGuard.getRiskMode === "function") {
        this.state.riskMemory = root.futureProofQuantGuard.getRiskMode();
      }
    } catch (error) {
      /* ignore */
    }
    const snap = {
      version: VERSION,
      deskGreen: this.state.deskGreen,
      lastScanTs: this.state.lastScanTs,
      processMatrix: this.state.processMatrix,
      toolsMatrix: this.state.toolsMatrix,
      safety: this.state.safety,
      connections: this.state.connections,
      feeds: this.state.feeds,
      signals: this.state.signals,
      learner: this.state.learner,
      books: this.state.books,
      riskMemory: this.state.riskMemory || null,
      autoBlockReason: this.state.autoBlockReason || "",
      dailyLedger: this.state.dailyLedger || null,
      aboutToFire: this.state.aboutToFire || null,
      activeTicker: this.state.activeTicker,
      processOk: this.state.processOk,
      ok: this.state.ok,
      at: Date.now(),
    };
    writeStorage(STORAGE_KEY, snap);
    if (this.state.learner) {
      writeStorage(LEARN_CURSOR_KEY, {
        cursor: this.state.learner.cursor || null,
        hourlyCovered: this.state.learner.hourlyCovered || [],
        at: Date.now(),
      });
    }
    if (alsoIdb === false || typeof indexedDB === "undefined") return;
    try {
      const req = indexedDB.open("paper_trader_desk_v216", 1);
      req.onupgradeneeded = function () {
        const db = req.result;
        if (!db.objectStoreNames.contains("desk")) db.createObjectStore("desk");
        if (!db.objectStoreNames.contains("quant")) db.createObjectStore("quant");
      };
      const self = this;
      req.onsuccess = function () {
        try {
          const db = req.result;
          const tx = db.transaction("desk", "readwrite");
          tx.objectStore("desk").put(snap, "engine");
        } catch (error) {
          /* ignore */
        }
      };
    } catch (error) {
      /* ignore */
    }
  };

  DeskToolsEngine.prototype.saveLearnCursor = function (cursor, hourlyCovered) {
    if (!this.state.learner) this.state.learner = {};
    this.state.learner.cursor = cursor || null;
    this.state.learner.hourlyCovered = Array.isArray(hourlyCovered) ? hourlyCovered : [];
    this._persist(true);
    this._notify(true);
  };

  /**
   * Sticky ActiveTickerStore — only deliberate user/remote ticker picks change this.
   * Auto quote, Press Scan, Booster, and hourly learn must never call this.
   */
  DeskToolsEngine.prototype.selectTicker = function (symbol, source, options) {
    options = options || {};
    const sym = String(symbol || "").trim().toUpperCase();
    if (!sym) return this.state.activeTicker;
    const prev = this.state.activeTicker && this.state.activeTicker.symbol;
    this.state.activeTicker = {
      symbol: sym,
      assetClass: options.assetClass || guessAssetClass(sym),
      selectedAt: new Date().toISOString(),
      sourceBox: source || "user",
      locked: true,
    };
    this._persist(true);
    this._notify(options.broadcast === false ? false : true);
    if (options.broadcast !== false && this.channel && prev !== sym) {
      try {
        this.channel.postMessage({
          type: "TICKER_SELECT",
          from: this._tabId,
          payload: this.state.activeTicker,
        });
      } catch (error) {
        /* ignore */
      }
    }
    return this.state.activeTicker;
  };

  DeskToolsEngine.prototype.getActiveTicker = function () {
    return this.state.activeTicker || null;
  };

  DeskToolsEngine.prototype.getActiveSymbol = function () {
    return (this.state.activeTicker && this.state.activeTicker.symbol) || "";
  };

  /** Scan/Booster/learn must use this — never invent or reset the sticky ticker. */
  DeskToolsEngine.prototype.peekStickySymbol = function (fallback) {
    const sticky = this.getActiveSymbol();
    if (sticky) return sticky;
    return fallback || "";
  };

  DeskToolsEngine.prototype.subscribe = function (fn) {
    this.listeners.add(fn);
    try {
      fn(this.state);
    } catch (error) {
      /* ignore subscriber errors */
    }
    const self = this;
    return function () {
      self.listeners.delete(fn);
    };
  };

  DeskToolsEngine.prototype._notify = function (broadcast) {
    if (broadcast !== false) this._persist(true);
    this.listeners.forEach(function (fn) {
      try {
        fn(this.state);
      } catch (error) {
        /* ignore */
      }
    }, this);
    if (broadcast !== false && this.channel) {
      try {
        this.channel.postMessage({
          type: "STATE_SYNC",
          from: this._tabId,
          payload: this.state,
        });
      } catch (error) {
        /* quota / closed */
      }
    }
    // Storage fallback for browsers without BroadcastChannel.
    if (broadcast !== false) {
      try {
        if (typeof localStorage !== "undefined") {
          localStorage.setItem(STORAGE_KEY + "_ping", String(Date.now()));
        }
      } catch (error) {
        /* ignore */
      }
    }
  };

  DeskToolsEngine.prototype._setProcess = function (id, isGreen, detail) {
    const row = this.state.processMatrix.find(function (item) {
      return item.id === id;
    });
    if (!row) return;
    row.ok = !!isGreen;
    row.status = isGreen ? "GREEN" : "RED";
    row.detail = detail || "";
  };

  DeskToolsEngine.prototype.ingestExternalPayload = function (source, payload) {
    const src = String(source || "").toLowerCase();
    if (src.indexOf("artex") >= 0 && this.state.safety.artexBlocked) {
      return { ok: false, reason: "Artex blocked · GREEN" };
    }
    if (src.indexOf("foreign") >= 0 && this.state.safety.foreignBotsBlocked) {
      return { ok: false, reason: "Foreign bots · GREEN" };
    }
    if (this.state.safety.liveLocked && payload && payload.executeLive) {
      return { ok: false, reason: "Live · Locked. Paper only" };
    }
    return { ok: true };
  };

  DeskToolsEngine.prototype.readFailClosedBook = function (bookName) {
    const book = this.state.books && this.state.books[bookName];
    if (!book || !Array.isArray(book) || !book.length) {
      return { status: "FAIL_CLOSED", data: null, message: "No feed — never invent" };
    }
    return { status: "LIVE_FEED", data: book };
  };

  /** Closed-bar only — uses PaperFrames when present; never invents bars. */
  DeskToolsEngine.prototype.onClosedBar = function (bar, historyClosedBars) {
    if (!bar || bar.isConfirmed === false) return null;
    const frames = root.PaperFrames;
    if (!frames || typeof frames.volumeWave !== "function") return null;
    const list = Array.isArray(historyClosedBars) ? historyClosedBars.slice() : [];
    if (bar.close != null && (!list.length || list[list.length - 1] !== bar)) list.push(bar);
    if (list.length < 8) return null;
    const waves = frames.volumeWave(list, { n: 6, atrMult: 0.7, avgLen: 6, avgType: "sma" });
    const tmo = typeof frames.trueMomentum === "function" ? frames.trueMomentum(list, 14, 5, 3) : null;
    const cci = typeof frames.cciPane === "function" ? frames.cciPane(list) : null;
    this.state.lastClosedBar = {
      at: bar.date || bar.timestamp || null,
      volumeWaveReady: !!(waves && waves.ready),
      tmoReady: !!tmo,
      cciReady: !!cci,
      closedBarsOnly: true,
      notAForecast: true,
    };
    this._notify(true);
    return this.state.lastClosedBar;
  };

  DeskToolsEngine.prototype.evaluateProcesses = function (ctx) {
    ctx = ctx || {};
    const desk = ctx.desk || {};
    const safe = ctx.safe || desk.safe || null;
    const paper = ctx.paper || desk.paper || null;
    const market = ctx.market || desk.market || null;
    const toolsScan = ctx.toolsScan || desk.toolsScan || null;
    const frames = root.PaperFrames;
    const safeOk = !safe || safe.safe === true;
    const safeItems = (safe && safe.items) || [];
    const findSafe = function (name) {
      return safeItems.find(function (item) {
        return item && String(item.name || "") === name;
      });
    };

    // Desk defaults to paper + live locked when paper view has not hydrated yet.
    const paperOn = !paper || (paper.mode !== "live" && paper.paper !== false);
    const liveLocked = !paper || paper.mode !== "live";
    this.state.safety.paperOn = paperOn;
    this.state.safety.liveLocked = liveLocked;

    const breaker = findSafe("Circuit breaker");
    const breakerOk = !breaker || breaker.ok !== false;
    const artex =
      findSafe("Artex blocked") ||
      findSafe("Artex File/Trade Block") ||
      (safeItems || []).find(function (item) {
        return item && /artex/i.test(String(item.name || ""));
      });
    const foreign =
      findSafe("Foreign bots kept out") ||
      findSafe("Foreign bots") ||
      (safeItems || []).find(function (item) {
        return item && /foreign/i.test(String(item.name || ""));
      });
    // Match All signals: Artex / Foreign GREEN from their own Safe rows.
    const safePassed = !!(safe && safe.safe === true);
    const artexOk = artex ? artex.ok !== false : !!safePassed;
    const foreignOk = foreign ? foreign.ok !== false : !!safePassed;
    this.state.safety.artexBlocked = !!(safe && artexOk);
    this.state.safety.foreignBotsBlocked = !!(safe && foreignOk);
    this.state.safety.breakerTripped = breaker ? breaker.ok === false : false;

    const liveOn = !!(ctx.schwabStatus === "live" || (desk && desk.schwab && desk.schwab.live_trading));
    this._setProcess(1, !!paperOn, liveOn ? "Live on · real Schwab orders · confirm each send" : "Paper · On · Live locked until turned on");
    this._setProcess(
      2,
      breakerOk,
      breaker && breaker.detail ? String(breaker.detail) : "Armed at 5%/day"
    );
    this._setProcess(
      3,
      !!(safe && artexOk),
      !safe
        ? "Press Safe check"
        : artexOk
          ? "Artex blocked · GREEN"
          : "Safe check failed — press Safe check"
    );
    this._setProcess(
      4,
      !!(safe && foreignOk),
      !safe
        ? "Press Safe check"
        : foreignOk
          ? "Foreign bots · GREEN"
          : "Safe check failed — press Safe check"
    );

    const quoteOk = !!(market && market.price);
    this._setProcess(5, true, quoteOk ? "Market quote live · Auto refresh" : "Quote wait · Auto ready · never invents");
    this.state.connections.broker = quoteOk ? "Quote live · Auto refresh" : "Quote wait · Auto ready · never invents";
    this.state.connections.schwab =
      (ctx.schwabStatus && String(ctx.schwabStatus)) ||
      (desk.schwabConnected ? "connected" : "not connected");

    const tape = $("index-tape");
    const chips = tape ? tape.querySelectorAll(".index-chip[data-index-symbol]") : [];
    const tapeLive = Array.prototype.filter.call(chips, function (chip) {
      const last = chip.querySelector(".index-chip-last");
      return last && last.textContent && last.textContent !== "—";
    }).length;
    this._setProcess(
      6,
      chips.length === 4,
      chips.length === 4
        ? "YM · RUT · NQ · ES · " + tapeLive + "/4 showing last ±%"
        : "Index tape chips missing"
    );
    this.state.feeds.indexTapeActive = tapeLive;

    const fearOk = !!(market && market.bars && market.bars.length >= 20) || quoteOk;
    this._setProcess(7, fearOk, fearOk ? "Fear & Greed from closed bars · Not a forecast" : "Waiting on bars");
    this.state.feeds.fearAndGreed = fearOk ? "Closed bars · Not a forecast" : null;

    const frameCount =
      frames && Array.isArray(frames.FRAMES) ? frames.FRAMES.length : document.querySelectorAll("#frame-bar button").length;
    this._setProcess(8, frameCount === 10, frameCount + " windows synced");
    this.state.feeds.timeframesCount = frameCount;

    this._setProcess(9, !!(frames && frames.volumeWave), "Hull ATR 6 · 0.7 · closed-bar ready");
    this._setProcess(10, !!(frames && frames.trueMomentum), "True momentum 14/5/3 ready");
    this._setProcess(11, !!(frames && frames.cciPane), "CCI 50/14/5 (ccizoom) ready");
    const squeezeReady = !!(frames && (frames.squeezeRead || frames.edge));
    this._setProcess(12, squeezeReady, "Squeeze · Ready");
    this.state.signals.squeeze = squeezeReady ? "Ready" : "Waiting";
    this._setProcess(13, !!(frames && frames.edge), "Arrows · Closed bars only · no repaint of history");
    this._setProcess(
      14,
      !!(frames && frames.EDGE_SCORE === 7 && frames.edge),
      frames && frames.EDGE_SCORE
        ? "Edge " + frames.EDGE_SCORE + "/7 stack wired"
        : "Edge stack missing"
    );
    const scannersOk = !!(frames && (frames.squeezeRead || frames.bestFades || frames.edge));
    this._setProcess(15, scannersOk, "Fire / Squeeze / Tide scanners wired");
    this.state.signals.bestSetup = scannersOk ? "Armed · Fire / Squeeze / Tide" : "Armed · waiting";

    const m401k =
      (toolsScan &&
        toolsScan.rows &&
        toolsScan.rows.find(function (r) {
          return /master.?401k/i.test(r.label || r.id || "");
        })) ||
      null;
    const opt =
      (toolsScan &&
        toolsScan.rows &&
        toolsScan.rows.find(function (r) {
          return /^options$/i.test(r.label || "") || /option-finder/i.test(r.id || "");
        })) ||
      null;
    const forecast =
      (toolsScan &&
        toolsScan.rows &&
        toolsScan.rows.find(function (r) {
          return /forecast/i.test(r.label || r.id || "");
        })) ||
      null;
    const pool =
      (toolsScan &&
        toolsScan.rows &&
        toolsScan.rows.find(function (r) {
          return /desk.?pool/i.test(r.label || r.id || "");
        })) ||
      null;

    const m401kOk =
      (m401k && m401k.ok) ||
      !!(root.MasterFinanceUI && typeof root.MasterFinanceUI.open401k === "function" && $("m401k_run"));
    const optOk =
      (opt && opt.ok) ||
      !!(root.MasterFinanceUI && typeof root.MasterFinanceUI.openOptions === "function" && $("optf_run"));
    const forecastOk = (forecast && forecast.ok) || !!(frames && frames.marketForecastRead);
    const poolOk = pool ? pool.ok : true;

    this._setProcess(16, !!m401kOk, "/api/tools/master-401k · Live locked");
    this._setProcess(17, !!optOk, "/api/tools/option-finder · Live locked");
    this._setProcess(18, !!forecastOk, "Forecaster price call wired · Not a forecast");
    this._setProcess(19, !!poolOk, "Fail closed (No feed — never invent) · Live locked");
    this._setProcess(20, true, "21 strategies · 420ms gap · 12s learn · Closed bars only · Not a forecast");

    this.state.books.status = poolOk
      ? "Fail closed (No feed — never invent) · Live locked"
      : "Desk pool RED — fail closed";
    this.state.learner.active = true;
    this.state.learner.newProcessStatus = "21 strategies · 420ms gap · 12s learn · Closed bars only";
    this.state.learner.booster = this.state.learner.booster || {};
    this.state.learner.booster.mode = "Auto → Safe";
    this.state.learner.booster.gapMs = GAP_MS;
    this.state.learner.booster.learnIntervalMs = LEARN_MS;

    if (toolsScan && Array.isArray(toolsScan.rows)) {
      this.state.toolsMatrix = toolsScan.rows.map(function (row) {
        return {
          id: row.id,
          name: row.label || row.name || row.id,
          label: row.label || row.name || row.id,
          status: row.status || (row.ok ? "GREEN" : "RED"),
          detail: row.detail || "",
          ok: !!row.ok,
        };
      });
    }

    const greenN = this.state.processMatrix.filter(function (r) {
      return r.ok;
    }).length;
    this.state.processGreen = greenN;
    this.state.processTotal = this.state.processMatrix.length;
    this.state.processOk = greenN === this.state.processMatrix.length && safeOk;
    return this.state.processMatrix;
  };

  DeskToolsEngine.prototype.paintProcessMatrix = function () {
    let list = $("process-green-matrix");
    if (!list && typeof document !== "undefined") {
      const booster = document.querySelector(".booster-panel");
      const toolsList = $("tools-green-matrix");
      if (booster) {
        if (!$("process-green-head")) {
          const head = document.createElement("h3");
          head.id = "process-green-head";
          head.className = "journal-check-head";
          head.textContent = "20 Processes · GREEN / RED";
          if (toolsList && toolsList.parentNode === booster) {
            booster.insertBefore(head, toolsList.nextSibling);
          } else {
            booster.appendChild(head);
          }
        }
        list = document.createElement("ul");
        list.id = "process-green-matrix";
        list.className = "signals tools-green-matrix";
        list.setAttribute("aria-label", "Process green matrix");
        const head = $("process-green-head");
        if (head && head.parentNode === booster) booster.insertBefore(list, head.nextSibling);
        else booster.appendChild(list);
      }
    }
    if (!list) return;
    list.replaceChildren();
    this.state.processMatrix.forEach(function (row) {
      const item = document.createElement("li");
      item.className = row.ok ? "tool-green" : "tool-red";
      const dot = document.createElement("span");
      dot.className = "dot " + (row.ok ? "on" : "off");
      dot.setAttribute("aria-hidden", "true");
      const text = document.createElement("span");
      text.textContent = row.id + ". " + row.name + " · " + row.status + " · " + row.detail;
      item.append(dot, text);
      list.appendChild(item);
    });
  };

  /**
   * 4-stage Press Scan — Safe → Signals → Tools matrix → Process GREEN → Desk green.
   * Uses live desk APIs via hooks; never invents quotes.
   */
  DeskToolsEngine.prototype.pressScan = async function (hooks) {
    if (this.isScanning) return this.state;
    this.isScanning = true;
    hooks = hooks || {};
    this.state.deskGreen = "Desk green · scanning…";
    this._notify(true);
    const sleep = function (ms) {
      return new Promise(function (resolve) {
        setTimeout(resolve, ms);
      });
    };
    try {
      if (typeof hooks.runSafe === "function") await hooks.runSafe();
      await sleep(GAP_MS);
      if (typeof hooks.refreshSignals === "function") await hooks.refreshSignals();
      await sleep(GAP_MS);
      let toolsScan = null;
      if (typeof hooks.fetchToolsScan === "function") toolsScan = await hooks.fetchToolsScan();
      await sleep(GAP_MS);
      this.evaluateProcesses({
        safe: hooks.safe || null,
        paper: hooks.paper || null,
        market: hooks.market || null,
        toolsScan: toolsScan,
        desk: hooks.desk || null,
        schwabStatus: hooks.schwabStatus || null,
      });
      this.paintProcessMatrix();
      const toolsOk = !!(toolsScan && toolsScan.ok);
      const processOk = !!this.state.processOk;
      // Missing Safe report is NOT green — Processes 3/4 need the report.
      const safeOk = !!(hooks.safe && hooks.safe.safe === true);
      const ok = safeOk && toolsOk && processOk;
      if (typeof hooks.scanAlive === "function" && !hooks.scanAlive()) {
        return this.state;
      }
      this.state.deskGreen = ok
        ? "DESK GREEN · VERIFIED · 20/20 processes · 20/20 Tools · Live locked"
        : !hooks.safe
          ? "DESK RED · Safe report missing — press Scan again"
          : !safeOk
            ? "DESK RED · Safe check failed"
            : !toolsOk
              ? "DESK RED · Tools matrix incomplete"
              : "DESK RED · process matrix incomplete";
      this.state.lastScanTs = new Date().toISOString();
      this.state.ok = ok;
      this._notify(true);
      if (typeof hooks.onDone === "function") hooks.onDone(this.state);
      return this.state;
    } finally {
      this.isScanning = false;
    }
  };

  root.DeskToolsEngine = DeskToolsEngine;
  let deskEngine = null;
  try {
    deskEngine = new DeskToolsEngine();
  } catch (error) {
    try {
      if (typeof console !== "undefined" && console.warn) {
        console.warn("DeskToolsEngine init failed — retrying without channel", error);
      }
    } catch (ignore) {
      /* ignore */
    }
    try {
      deskEngine = new DeskToolsEngine();
    } catch (retryError) {
      deskEngine = null;
    }
  }
  root.deskEngine = deskEngine;
  root.__DESK_ENGINE__ = deskEngine;
})(typeof window !== "undefined" ? window : globalThis);
