/**
 * DeskToolsPanel v2.1.6 — Tools dock telemetry UI.
 * Binds DeskToolsEngine + FirstPrinciples + QuantGuard. Desk CSS vars only.
 * Paper only · Live locked · Never invents quotes · Fail closed.
 */
(function (root) {
  "use strict";

  function DeskToolsPanel(containerSelector, options) {
    options = options || {};
    this.container =
      typeof containerSelector === "string"
        ? document.querySelector(containerSelector)
        : containerSelector;
    this.pageNumber = options.pageNumber != null ? options.pageNumber : 1;
    this.fpEngine = options.fpEngine || root.firstPrinciplesEngine || null;
    this.quantGuard =
      options.quantGuard || root.futureProofQuantGuard || null;
    this.liveTelemetry = {
      entropy: null,
      kalmanDirection: "FLAT",
      kalmanVelocity: 0,
      lastPositionSizing: {
        allowed: false,
        sizeUnits: 0,
        effectiveRiskPct: 0,
        reason: "Waiting for confirmed closed-bar arrow",
      },
    };
    this._unsubscribe = null;
    if (this.container) {
      this._injectStyles();
      const engine = root.deskEngine;
      if (engine && typeof engine.subscribe === "function") {
        this._unsubscribe = engine.subscribe((state) => this.render(state));
      } else {
        this.render({});
      }
    }
  }

  DeskToolsPanel.prototype.setActiveTickerBadge = function (symbol) {
    this.activeTickerSymbol = symbol ? String(symbol).toUpperCase() : "";
    const engine = root.deskEngine;
    this.render((engine && engine.state) || {});
  };

  DeskToolsPanel.prototype.updateQuantTelemetry = function (payload) {
    payload = payload || {};
    if (payload.entropy !== undefined) this.liveTelemetry.entropy = payload.entropy;
    if (payload.kalmanDirection !== undefined) {
      this.liveTelemetry.kalmanDirection = payload.kalmanDirection;
    }
    if (payload.kalmanVelocity !== undefined) {
      this.liveTelemetry.kalmanVelocity = payload.kalmanVelocity;
    }
    if (payload.positionSizing !== undefined) {
      this.liveTelemetry.lastPositionSizing = payload.positionSizing;
    }
    const engine = root.deskEngine;
    this.render((engine && engine.state) || {});
  };

  DeskToolsPanel.prototype.refreshFromDesk = function (ctx) {
    ctx = ctx || {};
    const bars = ctx.bars || [];
    const self = this;
    const applyFp = function (fp) {
      if (!fp) return;
      self.liveTelemetry.entropy = fp.entropy;
      self.liveTelemetry.kalmanDirection = fp.kalmanDirection;
      self.liveTelemetry.kalmanVelocity = fp.kalmanVelocity || 0;
      self.liveTelemetry.fpDetail = fp.detail;
    };
    if (ctx.elite) this.liveTelemetry.elite = ctx.elite;
    if (ctx.aegis9) this.liveTelemetry.aegis9 = ctx.aegis9;
    const sizeInput = {
      equity: ctx.equity,
      price: ctx.price,
      bars: bars,
      entropy: this.liveTelemetry.entropy,
      fear: ctx.fear,
      paperOn: ctx.paperOn !== false,
      liveLocked: ctx.liveLocked !== false,
      breakerTripped: !!ctx.breakerTripped,
      eliteRiskScale:
        ctx.elite && ctx.elite.elite && Number.isFinite(Number(ctx.elite.elite.risk_scale))
          ? Number(ctx.elite.elite.risk_scale)
          : undefined,
    };
    const finish = function () {
      const engine = root.deskEngine;
      self.render((engine && engine.state) || {});
    };
    const bridge = root.quantBridge;
    if (bridge && typeof bridge.evaluateClosedBars === "function") {
      Promise.resolve(bridge.evaluateClosedBars(bars))
        .then(function (fp) {
          applyFp(fp);
          sizeInput.entropy = self.liveTelemetry.entropy;
          return bridge.sizePaperPosition
            ? bridge.sizePaperPosition(sizeInput)
            : self.quantGuard && self.quantGuard.sizePaperPosition(sizeInput);
        })
        .then(function (sizing) {
          if (sizing) self.liveTelemetry.lastPositionSizing = sizing;
          finish();
        })
        .catch(function () {
          finish();
        });
      return;
    }
    if (this.fpEngine && typeof this.fpEngine.evaluateClosedBars === "function") {
      applyFp(this.fpEngine.evaluateClosedBars(bars));
      sizeInput.entropy = this.liveTelemetry.entropy;
    }
    if (this.quantGuard && typeof this.quantGuard.sizePaperPosition === "function") {
      this.liveTelemetry.lastPositionSizing = this.quantGuard.sizePaperPosition(sizeInput);
    }
    finish();
  };

  DeskToolsPanel.prototype.render = function (state) {
    if (!this.container) return;
    state = state || {};
    const engine = root.deskEngine;
    const version = (engine && engine.version) || "2.1.6";
    const activeSym =
      this.activeTickerSymbol ||
      (state.activeTicker && state.activeTicker.symbol) ||
      (engine && engine.getActiveSymbol && engine.getActiveSymbol()) ||
      "";
    const deskGreen = String(state.deskGreen || "Desk green · waiting");
    const isVerifiedGreen = /VERIFIED|All 20/i.test(deskGreen) && !/RED|Not green|waiting/i.test(deskGreen);
    const scanning = !!(engine && engine.isScanning);
    const safety = state.safety || {};
    const learner = state.learner || {};
    const booster = learner.booster || { mode: "Auto → Safe", gapMs: 420, learnIntervalMs: 12000 };
    const books = state.books || { status: "Fail closed (No feed — never invent)" };
    const connections = state.connections || { broker: "Not connected", schwab: "not connected" };
    const feeds = state.feeds || {};
    const signals = state.signals || {};
    const champ =
      (this.quantGuard && this.quantGuard.champion) || {
        strategyName: "Waiting",
        oosSharpe: null,
        oosMaxDrawdownPct: null,
        ready: false,
        detail: "No walk-forward feed — fail closed",
      };
    const pos = this.liveTelemetry.lastPositionSizing || {};
    const entropy = this.liveTelemetry.entropy;
    const entropyReady = entropy != null && Number.isFinite(Number(entropy));
    const entropySafe = entropyReady && Number(entropy) <= 0.85;
    const entropyPct = entropyReady ? Math.min(100, Math.round(Number(entropy) * 100)) : 0;
    const riskMem =
      (state.riskMemory && state.riskMemory.riskMode && state.riskMemory) ||
      (this.quantGuard && this.quantGuard.getRiskMode && this.quantGuard.getRiskMode()) ||
      { riskMode: "NORMAL", baseRiskPct: 1.0, detail: "Risk Mode NORMAL · 1.0% base · Live locked" };
    const riskMode = String(riskMem.riskMode || "NORMAL");
    const riskTone =
      riskMode === "BREAKER_LOCKED" ? "dtp-red" : riskMode === "RECOVERY" ? "dtp-amber" : "dtp-green";
    const riskLabel =
      riskMode === "BREAKER_LOCKED"
        ? "BREAKER LOCKED"
        : riskMode === "RECOVERY"
          ? "RECOVERY " + Number(riskMem.baseRiskPct || 0.5).toFixed(2) + "%"
          : "NORMAL 1.0%";
    const autoBlock = state.autoBlockReason || this.liveTelemetry.autoBlockReason || "";
    const chartSync = state.chartSync || {};
    const pillars = chartSync.pillars || {};
    const pillarPill = function (name, side) {
      if (side === "bull") return pill(true, name + " · GREEN");
      return pill(false, name + " · RED");
    };
    const stickyText = chartSync.stickyLocked && chartSync.stickySymbol
      ? "GREEN · LOCKED: " + chartSync.stickySymbol
      : "RED · ticker unlocked";

    // Phone parity: panel matrix shows Tools scan rows; numbered Processes stay in the list above.
    const processRows = Array.isArray(state.processMatrix) ? state.processMatrix : [];
    const toolRows = Array.isArray(state.toolsMatrix) ? state.toolsMatrix : [];
    const tools = toolRows.length ? toolRows : processRows;
    const numbered = !toolRows.length && processRows.length;

    const toolsHtml = tools
      .map(function (t) {
        const status = t.status || (t.ok ? "GREEN" : "WAITING");
        const tone =
          status === "GREEN" ? "dtp-green" : status === "RED" ? "dtp-red" : "dtp-amber";
        const name = numbered
          ? t.id + ". " + (t.name || t.label || "Process")
          : t.name || t.label || t.id || "Tool";
        const detail = t.detail || "";
        return (
          '<div class="dtp-tool-row">' +
          '<span class="dtp-tool-name"></span>' +
          '<span class="dtp-tool-detail"></span>' +
          '<span class="dtp-pill ' +
          tone +
          '"></span>' +
          "</div>"
        );
      })
      .join("");

    this.container.innerHTML =
      '<div class="dtp-shell" data-page="' +
      this.pageNumber +
      '">' +
      '<div class="dtp-header">' +
      '<div class="dtp-title-group">' +
      '<span class="dtp-badge ' +
      (isVerifiedGreen ? "dtp-green" : "dtp-amber") +
      '">' +
      escapeHtml(deskGreen) +
      "</span>" +
      '<span class="dtp-meta">v' +
      escapeHtml(version) +
      " · Page " +
      this.pageNumber +
      "/25 · Live locked · Paper only</span>" +
      (activeSym
        ? '<span class="dtp-pill dtp-green" title="Sticky active ticker">ACTIVE: ' +
          escapeHtml(activeSym) +
          "</span>"
        : "") +
      "</div>" +
      '<button type="button" id="dtp-press-scan-btn" class="dtp-scan-btn"' +
      (scanning ? " disabled" : "") +
      ">" +
      (scanning ? "Scanning 20 Tools…" : "Press Scan · Safe + Signals + 20 Tools") +
      "</button>" +
      "</div>" +
      '<div class="dtp-strip">' +
      pill(true, "Paper · " + (safety.paperOn !== false ? "On" : "Off")) +
      pill(true, "Live · " + (safety.liveLocked !== false ? "Locked" : "UNLOCKED")) +
      pill(!safety.breakerTripped, "Breaker · Armed at " + (safety.breakerPct || 5) + "%/day") +
      '<span class="dtp-pill ' +
      riskTone +
      '">Risk Mode · ' +
      escapeHtml(riskLabel) +
      "</span>" +
      pill(!!safety.artexBlocked || safety.artexBlocked == null, "Artex blocked · GREEN") +
      pill(!!safety.foreignBotsBlocked || safety.foreignBotsBlocked == null, "Foreign bots · GREEN") +
      pill(
        !!chartSync.fibOk,
        "Fib 10-Timeframe Sync · " +
          (chartSync.fibOk ? "GREEN" : /Loading/i.test(String(chartSync.fibDetail || "")) ? "WAIT" : "RED") +
          (chartSync.fibReady != null ? " · " + chartSync.fibReady + "/" + (chartSync.fibTotal || 10) : "")
      ) +
      pillarPill("Big 4 Pillar 1 Trend Hull ATR", pillars.trend) +
      pillarPill("Big 4 Pillar 2 Momentum TMO/CCI", pillars.momentum) +
      pillarPill("Big 4 Pillar 3 Squeeze & Entropy", pillars.squeeze) +
      pillarPill("Big 4 Pillar 4 Volume & Kalman", pillars.volume) +
      pill(!!chartSync.stickyLocked, stickyText) +
      mutedPill("Broker · " + (connections.broker || "Not connected")) +
      mutedPill("Schwab · " + (connections.schwab || "not connected")) +
      "</div>" +
      (autoBlock
        ? '<div class="dtp-sub dtp-autoblock">' + escapeHtml(autoBlock) + "</div>"
        : "") +
      '<div class="dtp-grid">' +
      card(
        "Risk Mode & Breaker Lessons",
        '<span class="dtp-pill ' +
          riskTone +
          '">' +
          escapeHtml(riskLabel) +
          "</span>",
        escapeHtml(riskMem.detail || "Risk memory · Live locked") +
          '<div class="dtp-sub">ATR / ≤1% risk · ≤18% notional · cash all-in banned · closed-bar lessons</div>'
      ) +
      card(
        "Walk-Forward Champion (Closed Bars Only)",
        escapeHtml(champ.strategyName || "Waiting") +
          (champ.ready && champ.oosSharpe != null
            ? ' <span class="dtp-tag">OOS Sharpe ' + escapeHtml(String(champ.oosSharpe)) + "</span>"
            : ' <span class="dtp-tag">fail closed</span>'),
        escapeHtml(
          champ.ready
            ? "Max OOS DD: " + champ.oosMaxDrawdownPct + "% · Not a forecast"
            : champ.detail || "No walk-forward feed — never invent OOS stats"
        ) +
          "<div class=\"dtp-sub\">Process: " +
          escapeHtml(learner.newProcessStatus || "Waiting for a closed-bar process change") +
          "</div>"
      ) +
      card(
        "First-Principles Noise & Velocity Gate",
        (entropyReady ? "Entropy: " + Number(entropy).toFixed(3) : "Entropy: unread") +
          " " +
          '<span class="dtp-pill ' +
          (entropyReady ? (entropySafe ? "dtp-green" : "dtp-red") : "dtp-amber") +
          '">' +
          (entropyReady
            ? entropySafe
              ? "SIGNAL CLEAR (&lt;0.85)"
              : "CHOP BLOCK (&gt;0.85)"
            : "NO FEED") +
          "</span>",
        (!entropyReady
          ? '<div class="dtp-sub">' +
            escapeHtml(
              this.liveTelemetry.fpDetail ||
                "Open a ticker on the chart — Entropy starts after 8 closed bars"
            ) +
            "</div>"
          : "") +
          '<div class="dtp-bar-bg"><div class="dtp-bar-fill" style="width:' +
          entropyPct +
          '%"></div></div>' +
          '<div class="dtp-sub">Kalman Velocity: ' +
          escapeHtml(String(this.liveTelemetry.kalmanDirection || "FLAT")) +
          " (" +
          Number(this.liveTelemetry.kalmanVelocity || 0).toFixed(4) +
          ")" +
          (feeds.fearAndGreed != null ? " · Fear " + escapeHtml(String(feeds.fearAndGreed)) : " · Fear unread") +
          "</div>"
      ) +
      card(
        "Volatility & Fear Paper Sizer",
        "Risk: " +
          escapeHtml(String(pos.effectiveRiskPct != null ? pos.effectiveRiskPct : 0)) +
          '% <span class="dtp-tag">Units: ' +
          escapeHtml(String(pos.sizeUnits != null ? pos.sizeUnits : 0)) +
          "</span>",
        escapeHtml(pos.reason || "Waiting for confirmed closed-bar arrow") +
          '<div class="dtp-sub">Setup: ' +
          escapeHtml(signals.bestSetup || "Armed · waiting") +
          "</div>"
      ) +
      card(
        "Fail-Closed Books & Native Endpoints",
        "",
        "Desk Pool / Iceberg / Blotter: <strong>" +
          escapeHtml(
            books.status ||
              "CORRECT · private books = No feed (never invent) · Live locked"
          ) +
          "</strong>" +
          '<div class="dtp-sub">' +
          escapeHtml(
            books.howTo ||
              "Open Tools → Desk Pool for Form Prints · Civic · Big Prints. Pool/Iceberg/Blotter stay No feed on purpose."
          ) +
          "</div>" +
          '<div class="dtp-sub">Options: ' +
          escapeHtml(books.options || "/api/tools/option-finder · Live locked") +
          "</div>" +
          '<div class="dtp-sub">401k: ' +
          escapeHtml(books.master401k || "/api/tools/master-401k · Live locked") +
          " · " +
          escapeHtml(books.forecaster || "Forecaster · Wired") +
          "</div>"
      ) +
      this._dailyLedgerCardHtml(state) +
      this._aboutToFireCardHtml(state) +
      masterElitePanelCard(this.liveTelemetry.elite) +
      aegis9PanelCard(this.liveTelemetry.aegis9) +
      "</div>" +
      '<div class="dtp-matrix-header">' +
      "<strong>20 TOOLS / PROCESSES · GREEN / RED</strong>" +
      "<span>Booster: " +
      escapeHtml(booster.mode || "Auto → Safe") +
      " · gap " +
      escapeHtml(String(booster.gapMs || 420)) +
      "ms · learn " +
      escapeHtml(String((booster.learnIntervalMs || 12000) / 1000)) +
      "s</span>" +
      "</div>" +
      '<div class="dtp-matrix" id="dtp-matrix-rows">' +
      toolsHtml +
      "</div>" +
      "</div>";

    // Fill text safely after HTML shell (avoid XSS from strategy names).
    const rows = this.container.querySelectorAll(".dtp-tool-row");
    tools.forEach(function (t, i) {
      const row = rows[i];
      if (!row) return;
      const status = t.status || (t.ok ? "GREEN" : "WAITING");
      const name = numbered
        ? t.id + ". " + (t.name || t.label || "Process")
        : t.name || t.label || t.id || "Tool";
      row.querySelector(".dtp-tool-name").textContent = name;
      row.querySelector(".dtp-tool-detail").textContent = t.detail || "";
      row.querySelector(".dtp-pill").textContent = status;
    });

    const scanBtn = this.container.querySelector("#dtp-press-scan-btn");
    if (scanBtn) {
      scanBtn.onclick = function () {
        const deskScan = document.getElementById("desk-green-scan");
        if (deskScan) deskScan.click();
        else if (engine && typeof engine.pressScan === "function") engine.pressScan();
      };
    }
    this._bindLedgerControls();
    this._bindRadarClicks();
  };

  DeskToolsPanel.prototype._dailyLedgerCardHtml = function (state) {
    const ledger = root.dailyTradeLedger;
    const risk =
      (state && state.riskMemory) ||
      (this.quantGuard && this.quantGuard.getRiskMode && this.quantGuard.getRiskMode()) ||
      {};
    let summary =
      (state && state.dailyLedger) ||
      (ledger && ledger.daySummary
        ? ledger.daySummary(this._ledgerDay || undefined, {
            riskMode: risk.riskMode,
            baseRiskPct: risk.baseRiskPct,
            equity: this.liveTelemetry.equity,
            startEquity: this.liveTelemetry.startEquity,
            drawdownPct: this.liveTelemetry.drawdownPct,
          })
        : null);
    if (!summary) {
      return card(
        "Daily Trade Record",
        'Waiting <span class="dtp-tag">fail closed</span>',
        "Only real paper fills are logged · never invent · Live locked"
      );
    }
    const days = (ledger && ledger.availableDays && ledger.availableDays()) || [summary.date];
    const options = days
      .slice(0, 30)
      .map(function (d) {
        return (
          '<option value="' +
          escapeHtml(d) +
          '"' +
          (d === summary.date ? " selected" : "") +
          ">" +
          escapeHtml(d) +
          "</option>"
        );
      })
      .join("");
    const tradeLines = (summary.trades || [])
      .slice(0, 8)
      .map(function (t) {
        const ticker = String(t.ticker || "").toUpperCase();
        return (
          '<button type="button" class="dtp-radar-row" data-ticker="' +
          escapeHtml(ticker) +
          '" data-ticker-source="daily-ledger">' +
          escapeHtml(t.time || "") +
          " · " +
          escapeHtml(ticker) +
          " · " +
          escapeHtml(t.lessonTag || t.status || "") +
          (t.pnlDollars != null
            ? " · " + (Number(t.pnlDollars) >= 0 ? "+" : "") + Number(t.pnlDollars).toFixed(2)
            : t.entryPrice != null
              ? " · entry " + Number(t.entryPrice).toFixed(4)
              : "") +
          "</button>"
        );
      })
      .join("");
    return (
      '<div class="dtp-card dtp-ledger-card">' +
      '<div class="dtp-card-title">Daily Trade Record &amp; Lesson Ledger</div>' +
      '<div class="dtp-stat-main">' +
      escapeHtml(String(summary.tradeCount || 0)) +
      " trades · Win " +
      escapeHtml(summary.winRate != null ? summary.winRate + "%" : "—") +
      ' <span class="dtp-tag">Net ' +
      escapeHtml(
        summary.netPnlDollars != null
          ? (summary.netPnlDollars >= 0 ? "+" : "") + summary.netPnlDollars
          : "—"
      ) +
      (summary.netPnlPct != null ? " / " + summary.netPnlPct + "%" : "") +
      "</span></div>" +
      '<div class="dtp-sub">Risk Tier ' +
      escapeHtml(summary.riskTier || "1.0%") +
      " · " +
      escapeHtml(summary.riskMode || "NORMAL") +
      " · Breaker headroom " +
      escapeHtml(String(summary.breakerHeadroomPct != null ? summary.breakerHeadroomPct : "—")) +
      "%</div>" +
      '<div class="dtp-ledger-controls">' +
      '<label class="dtp-sub">Day <select id="dtp-ledger-day">' +
      options +
      "</select></label>" +
      '<button type="button" id="dtp-ledger-export" class="dtp-scan-btn dtp-mini">Export CSV</button>' +
      "</div>" +
      (tradeLines ||
        '<div class="dtp-sub">No real paper fills this day · never invent · Live locked</div>') +
      "</div>"
    );
  };

  DeskToolsPanel.prototype._aboutToFireCardHtml = function (state) {
    const scan =
      (state && state.aboutToFire) ||
      (root.aboutToFireRadar && root.aboutToFireRadar.lastScan) ||
      { rows: [], detail: "Waiting for closed-bar scan · Live locked" };
    const rows = Array.isArray(scan.rows) ? scan.rows : [];
    const lines = rows
      .map(function (r) {
        return (
          '<button type="button" class="dtp-radar-row" data-radar-symbol="' +
          escapeHtml(r.symbol) +
          '">' +
          "<strong>" +
          escapeHtml(r.symbol) +
          "</strong> · " +
          escapeHtml(r.direction || "") +
          " · " +
          escapeHtml(r.readiness || "") +
          '<span class="dtp-sub">' +
          escapeHtml(r.missingTrigger || "") +
          "</span></button>"
        );
      })
      .join("");
    return (
      '<div class="dtp-card dtp-radar-card">' +
      '<div class="dtp-card-title">About to Fire Radar</div>' +
      '<div class="dtp-stat-main">' +
      escapeHtml(String(rows.length)) +
      ' primed <span class="dtp-tag">Edge 5–7 · closed bars</span></div>' +
      '<div class="dtp-sub">' +
      escapeHtml(scan.detail || "Closed bars only · Live locked · Not a forecast") +
      "</div>" +
      (lines ||
        '<div class="dtp-sub">No primed Edge 5/7+ in scanned universe · fail closed</div>') +
      "</div>"
    );
  };

  DeskToolsPanel.prototype._bindLedgerControls = function () {
    const self = this;
    const daySel = this.container.querySelector("#dtp-ledger-day");
    const exportBtn = this.container.querySelector("#dtp-ledger-export");
    if (daySel) {
      daySel.onchange = function () {
        self._ledgerDay = daySel.value;
        const engine = root.deskEngine || root.__DESK_ENGINE__;
        if (root.dailyTradeLedger && engine && engine.state) {
          const risk =
            engine.state.riskMemory ||
            (self.quantGuard && self.quantGuard.getRiskMode && self.quantGuard.getRiskMode()) ||
            {};
          engine.state.dailyLedger = root.dailyTradeLedger.daySummary(self._ledgerDay, {
            riskMode: risk.riskMode,
            baseRiskPct: risk.baseRiskPct,
          });
        }
        self.render((engine && engine.state) || {});
      };
    }
    if (exportBtn) {
      exportBtn.onclick = function () {
        if (root.dailyTradeLedger && typeof root.dailyTradeLedger.downloadCsv === "function") {
          root.dailyTradeLedger.downloadCsv(self._ledgerDay);
        }
      };
    }
  };

  DeskToolsPanel.prototype._bindRadarClicks = function () {
    const self = this;
    const rows = this.container.querySelectorAll("[data-radar-symbol]");
    rows.forEach(function (btn) {
      btn.onclick = function () {
        const sym = btn.getAttribute("data-radar-symbol");
        if (!sym) return;
        if (root.aboutToFireRadar && typeof root.aboutToFireRadar.selectTicker === "function") {
          root.aboutToFireRadar.selectTicker(sym, "about-to-fire");
        } else if (root.__DESK_ENGINE__ && typeof root.__DESK_ENGINE__.selectTicker === "function") {
          root.__DESK_ENGINE__.selectTicker(sym, "about-to-fire", { broadcast: true });
        }
        if (typeof root.chooseSymbol === "function") {
          try {
            root.chooseSymbol(sym, { source: "about-to-fire" });
            return;
          } catch (e) {
            /* chooseSymbol may be local to app closure */
          }
        }
        // Option Buy/Sell buttons also carry data-symbol, so only use the ticker list.
        const pick = document.querySelector('#symbol [data-symbol="' + sym + '"]');
        if (pick && typeof pick.click === "function") pick.click();
      };
    });
  };

  function pill(ok, text) {
    return '<span class="dtp-pill ' + (ok ? "dtp-green" : "dtp-red") + '">' + escapeHtml(text) + "</span>";
  }
  function mutedPill(text) {
    return '<span class="dtp-pill dtp-muted">' + escapeHtml(text) + "</span>";
  }
  function card(title, main, subHtml) {
    return (
      '<div class="dtp-card">' +
      '<div class="dtp-card-title">' +
      escapeHtml(title) +
      "</div>" +
      (main ? '<div class="dtp-stat-main">' + main + "</div>" : "") +
      '<div class="dtp-sub">' +
      subHtml +
      "</div>" +
      "</div>"
    );
  }
  function aegis9PanelCard(snap) {
    if (!snap) {
      return card(
        "AEGIS-9 Green Signals",
        'Waiting <span class="dtp-tag">fail closed</span>',
        "Open a ticker · Master Elite first · Live locked · Not a forecast"
      );
    }
    const master =
      (snap.process_1_execution && snap.process_1_execution.master_execution) || {};
    const signals = (snap.process_1_execution && snap.process_1_execution.signals) || [];
    const lines = signals
      .slice(0, 6)
      .map(function (s) {
        return (
          '<div class="dtp-sub">' +
          escapeHtml(String(s.badge || "")) +
          " [" +
          escapeHtml(String(s.code || "")) +
          "] " +
          escapeHtml(String(s.detail || "")) +
          "</div>"
        );
      })
      .join("");
    return card(
      "AEGIS-9 Green Signals",
      escapeHtml(String(snap.master_badge || "🔴")) +
        " " +
        escapeHtml(
          master.ok ? "EXECUTION GREEN" : master.paper_router_armed ? "PAPER ROUTER" : "EXECUTION RED"
        ) +
        ' <span class="dtp-pill dtp-green">Live locked</span>',
      lines +
        '<div class="dtp-sub">' +
        escapeHtml(String(snap.detail || "AEGIS-9 · paper only · Not a forecast")) +
        "</div>"
    );
  }
  function masterElitePanelCard(snap) {
    if (!snap || !snap.elite) {
      return card(
        "Master Elite Context",
        'Waiting <span class="dtp-tag">fail closed</span>',
        "Open a ticker · paper equity + closed bars · Live locked · Not a forecast"
      );
    }
    const e = snap.elite;
    const a = snap.account_state || {};
    const m = snap.market_data || {};
    const tone = e.allowed
      ? e.bias === "LONG" || e.bias === "SHORT"
        ? "dtp-green"
        : "dtp-amber"
      : "dtp-red";
    return card(
      "Master Elite Context",
      escapeHtml(String(e.bias || "FLAT")) +
        ' <span class="dtp-pill ' +
        tone +
        '">' +
        escapeHtml(e.allowed ? "ARM · risk×" + e.risk_scale : "BLOCK") +
        "</span>",
      "Equity " +
        escapeHtml(a.equity_usd != null ? String(a.equity_usd) : "—") +
        " · Day " +
        escapeHtml(a.daily_pnl_pct != null ? a.daily_pnl_pct + "%" : "—") +
        " · Losses " +
        escapeHtml(a.consecutive_losses != null ? String(a.consecutive_losses) : "—") +
        '<div class="dtp-sub">' +
        escapeHtml(String(m.asset || "—")) +
        " · ADX " +
        escapeHtml(m.adx_15m != null ? String(m.adx_15m) : "—") +
        " · RVOL " +
        escapeHtml(m.rvol != null ? String(m.rvol) : "—") +
        " · " +
        escapeHtml(String(m.htf_4h_structure || "structure unread")) +
        "</div>" +
        '<div class="dtp-sub">' +
        escapeHtml(String(e.detail || "")) +
        " · Funding/OI/macro stay No feed on spot paper</div>"
    );
  }
  function escapeHtml(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  DeskToolsPanel.prototype._injectStyles = function () {
    if (document.getElementById("dtp-styles-v216")) return;
    const style = document.createElement("style");
    style.id = "dtp-styles-v216";
    style.textContent = `
      .dtp-shell { background: var(--panel); color: var(--text); padding: 12px; border-radius: var(--radius); border: 1px solid var(--line); margin: 10px 0 14px; }
      .dtp-header { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 10px; padding-bottom: 10px; border-bottom: 1px solid var(--line); }
      .dtp-title-group { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
      .dtp-meta { font-size: 12px; color: var(--muted); }
      .dtp-scan-btn { background: var(--up-mid); color: var(--text); border: 1px solid var(--up); padding: 8px 12px; border-radius: var(--radius-sm); font-weight: 650; cursor: pointer; }
      .dtp-scan-btn:disabled { opacity: 0.55; cursor: wait; }
      .dtp-strip { display: flex; flex-wrap: wrap; gap: 6px; margin: 10px 0; }
      .dtp-pill { font-size: 11px; font-weight: 650; padding: 3px 8px; border-radius: 6px; border: 1px solid var(--line); }
      .dtp-badge { font-size: 13px; font-weight: 700; padding: 4px 10px; border-radius: var(--radius-sm); border: 1px solid var(--line); }
      .dtp-green { background: var(--up-deep); color: var(--up); border-color: var(--up-mid); }
      .dtp-amber { background: var(--warn-deep); color: var(--warn); }
      .dtp-red { background: var(--down-deep); color: var(--down); }
      .dtp-muted { background: var(--panel-ink); color: var(--muted); }
      .dtp-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px; margin-bottom: 12px; }
      .dtp-card { background: var(--panel-ink); border: 1px solid var(--line); border-radius: var(--radius-sm); padding: 10px; }
      .dtp-card-title { font-size: 11px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); margin-bottom: 4px; }
      .dtp-stat-main { font-size: 15px; font-weight: 700; margin-bottom: 4px; display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
      .dtp-tag { font-size: 11px; background: var(--button); padding: 2px 6px; border-radius: 4px; color: var(--fast); }
      .dtp-sub { font-size: 12px; color: var(--muted); margin-top: 3px; }
      .dtp-bar-bg { height: 5px; background: var(--button); border-radius: 4px; overflow: hidden; margin: 6px 0; }
      .dtp-bar-fill { height: 100%; background: var(--fast); }
      .dtp-matrix-header { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 6px; font-size: 12px; margin-bottom: 8px; color: var(--text); }
      .dtp-matrix { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 6px; }
      .dtp-tool-row { display: flex; justify-content: space-between; align-items: center; gap: 8px; background: var(--panel-ink); padding: 6px 10px; border-radius: var(--radius-sm); border: 1px solid var(--line); font-size: 12px; }
      .dtp-tool-name { font-weight: 650; color: var(--text); }
      .dtp-tool-detail { color: var(--muted); font-size: 11px; flex: 1; text-align: right; }
      .dtp-ledger-controls { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin: 8px 0 4px; }
      .dtp-mini { padding: 4px 8px; font-size: 11px; }
      .dtp-radar-row { display: block; width: 100%; text-align: left; background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius-sm); padding: 6px 8px; margin: 4px 0; cursor: pointer; color: var(--text); font-size: 12px; }
      .dtp-radar-row:hover { border-color: var(--up-mid); }
      .dtp-radar-row .dtp-sub { display: block; margin-top: 2px; }
      #dtp-ledger-day { background: var(--panel); color: var(--text); border: 1px solid var(--line); border-radius: 4px; padding: 2px 4px; }
      @media (max-width: 720px) {
        .dtp-tool-detail { display: none; }
        .dtp-scan-btn { width: 100%; }
      }
    `;
    document.head.appendChild(style);
  };

  DeskToolsPanel.prototype.destroy = function () {
    if (this._unsubscribe) this._unsubscribe();
    this._unsubscribe = null;
  };

  root.DeskToolsPanel = DeskToolsPanel;
})(typeof window !== "undefined" ? window : globalThis);
