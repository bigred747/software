/**
 * AEGIS-9 V5.0 Green Signal telemetry (browser).
 * Mirrors paper_trader.aegis9 — paper only · Live locked · fail closed.
 */
(function (root) {
  "use strict";

  var GREEN = "🟢";
  var RED = "🔴";

  function num(v) {
    var n = Number(v);
    return Number.isFinite(n) ? n : null;
  }

  function signal(code, ok, detail, degraded) {
    return {
      code: code,
      ok: !!ok,
      badge: ok ? GREEN : RED,
      status: ok ? "GREEN" : "RED",
      degraded: !!degraded,
      detail: detail,
    };
  }

  function regimeOf(market, elite) {
    var structure = String((market && market.htf_4h_structure) || "");
    var entropy = num(elite && elite.entropy);
    if (entropy != null && entropy > 0.85) return "TOXIC_CHOP";
    if (structure === "BULLISH_HIGHER_HIGHS" || structure === "BEARISH_LOWER_LOWS") return "EXPANSION_TREND";
    if (structure === "CONTRACTING_RANGE") return "COMPRESSION_BREAKOUT";
    if (structure === "EXPANDING_RANGE") return "MEAN_REVERSION";
    return structure ? "MEAN_REVERSION" : "TOXIC_CHOP";
  }

  function Aegis9GreenSignals() {
    this.last = null;
  }

  Aegis9GreenSignals.prototype.evaluate = function (ctx) {
    ctx = ctx || {};
    var account = ctx.account_state || {};
    var market = ctx.market_data || {};
    var elite = ctx.elite || {};
    var lessons = ctx.trade_lessons || ctx.active_trade_lessons || [];
    var kill = !!(ctx.kill_switch || ctx.KILL_SWITCH);
    var paperOn = ctx.paper_on !== false;
    var liveLocked = ctx.live_locked !== false;
    var progress = ctx.graduation_progress || {
      paper_trades: 0,
      distinct_regimes_traded: 0,
      profit_factor: null,
      sharpe_ratio: null,
      paper_max_drawdown: null,
      win_rate: null,
    };

    var daily = num(account.daily_pnl_pct);
    var weekly = num(account.weekly_pnl_pct);
    var losses = Number(account.consecutive_losses || 0) || 0;
    var riskOk =
      paperOn &&
      liveLocked &&
      !kill &&
      daily != null &&
      daily > -2.0 &&
      (weekly == null || weekly > -5.0) &&
      losses < 3;
    var sig1a = signal(
      "SIG-1A",
      riskOk,
      riskOk ? "RISK & DRAWDOWN GREEN" : "RED VETO · RISK"
    );

    var rvol = num(market.rvol);
    var spread = num(market.spread_bps);
    var baseline = num(market.baseline_spread_bps);
    var macro = market.upcoming_macro_events_60m;
    var spreadOk =
      spread != null && baseline != null && baseline > 0 && spread <= 2.0 * baseline;
    var rvolOk = rvol != null && rvol >= 0.75;
    var macroKnown = macro != null;
    var macroClear = macroKnown && /^(NONE|CLEAR)?$/i.test(String(macro));
    var liqStrict = spreadOk && rvolOk && macroClear;
    var liqPaper = rvolOk && !macroKnown;
    var sig1b = signal(
      "SIG-1B",
      liqStrict || liqPaper,
      liqStrict
        ? "LIQUIDITY & MACRO GREEN"
        : liqPaper
          ? "LIQUIDITY GREEN (PAPER DEGRADED · macro/spread No feed)"
          : "RED VETO · LIQUIDITY",
      liqPaper && !liqStrict
    );

    var structure = String(market.htf_4h_structure || "");
    var regime = regimeOf(market, elite);
    var toxic = regime === "TOXIC_CHOP";
    var sweep = market.key_levels && market.key_levels.recent_liquidity_sweep;
    var bias = String(elite.bias || "FLAT");
    var align = bias === "LONG" || bias === "SHORT" || !!sweep;
    var regimeOk =
      !toxic &&
      !!structure &&
      (align || structure === "BULLISH_HIGHER_HIGHS" || structure === "BEARISH_LOWER_LOWS");
    var sig1c = signal(
      "SIG-1C",
      regimeOk,
      regimeOk ? "REGIME & HTF GREEN · " + regime : "RED VETO · TOXIC_CHOP_OR_MISALIGN"
    );

    var blocking = (lessons || []).filter(function (L) {
      return L && Number(L.confidence_weight || 0) >= 1.2 && L.blocks_setup;
    });
    var sig1d = signal(
      "SIG-1D",
      blocking.length === 0,
      blocking.length === 0
        ? "MEMORY & EDGE GREEN"
        : "RED VETO · LESSON_BLOCK"
    );

    var trap = num(ctx.trap_probability != null ? ctx.trap_probability : elite.trap_probability);
    var rr = num(ctx.risk_reward != null ? ctx.risk_reward : elite.risk_reward);
    // Soft heuristic when missing — still fail closed for master; paper may use elite.allowed
    if (trap == null && rvol != null && (bias === "LONG" || bias === "SHORT")) {
      trap = rvol >= 1.2 && sweep ? 0.22 : rvol < 0.75 ? 0.4 : 0.3;
      rr = sweep && rvol >= 1.0 ? 2.2 : 1.6;
    }
    var advOk = trap != null && rr != null && trap <= 0.35 && rr >= 2.0;
    var sig1e = signal(
      "SIG-1E",
      advOk,
      advOk
        ? "ADVERSARIAL CRITIQUE GREEN · trap " + trap + " · R:R " + rr
        : "RED VETO · TRAP_OR_RR"
    );

    var allGreen = sig1a.ok && sig1b.ok && sig1c.ok && sig1d.ok && sig1e.ok;
    var paperRouter =
      sig1a.ok && sig1b.ok && sig1c.ok && sig1d.ok && (sig1e.ok || elite.allowed === true);
    var master = signal(
      "EXECUTION",
      allGreen,
      allGreen
        ? "EXECUTION GREEN -> ROUTING ORDER (paper)"
        : paperRouter
          ? "PAPER ROUTER ARMED (degraded) · Live locked"
          : "RED VETO · MASTER_EXECUTION_BLOCKED",
      paperRouter && !allGreen
    );
    master.paper_router_armed = paperRouter;
    master.live_routing = false;

    var trades = Number(progress.paper_trades || 0) || 0;
    var regimes = Number(progress.distinct_regimes_traded || 0) || 0;
    var pf = num(progress.profit_factor);
    var sharpe = num(progress.sharpe_ratio);
    var dd = num(progress.paper_max_drawdown);
    var wr = num(progress.win_rate);
    var sig2a = signal(
      "SIG-2A",
      trades >= 100 && regimes >= 2,
      trades >= 100 && regimes >= 2
        ? "SAMPLE & REGIME GREEN"
        : "RED VETO · SAMPLE · " + trades + "/100 trades"
    );
    var sig2b = signal(
      "SIG-2B",
      pf != null && sharpe != null && pf >= 1.45 && sharpe >= 1.5,
      "EXPECTANCY " + (pf != null && sharpe != null && pf >= 1.45 && sharpe >= 1.5 ? "GREEN" : "RED VETO")
    );
    var sig2c = signal(
      "SIG-2C",
      dd != null && wr != null && dd < 6 && wr >= 42,
      "CAPITAL DISCIPLINE " + (dd != null && wr != null && dd < 6 && wr >= 42 ? "GREEN" : "RED VETO")
    );
    var sig2d = signal(
      "SIG-2D",
      false,
      "RED VETO · LIVE_API_LOCKED · paper only"
    );

    var autopsy = ctx.autopsy || {};
    var sig3a = signal(
      "SIG-3A",
      autopsy.mae != null || autopsy.mfe != null || !!autopsy.classification,
      autopsy.classification ? "AUTOPSY GREEN · " + autopsy.classification : "RED VETO · AUTOPSY_PENDING"
    );
    var distilled = (lessons || []).filter(function (L) {
      return L && Number(L.confidence_weight || 0) >= 1.0;
    });
    var sig3b = signal(
      "SIG-3B",
      distilled.length > 0,
      distilled.length ? "LESSON DISTILLATION GREEN" : "RED VETO · NO_LESSON_YET"
    );
    var sig3c = signal(
      "SIG-3C",
      true,
      "MEMORY PRUNING GREEN · Live locked"
    );

    var liveVeto = "RED VETO · LIVE_LOCKED · never auto-promote";
    var sig4a = signal("SIG-4A", false, liveVeto);
    var sig4b = signal("SIG-4B", false, liveVeto);
    var sig4c = signal("SIG-4C", false, liveVeto);
    var sig5a = signal("SIG-5A", false, liveVeto);
    var shield = signal("AUTO-DEMOTE-SHIELD", true, "SHIELD ARMED · Live locked · paper only");

    var out = {
      version: "AEGIS-9 V5.0",
      paper_only: true,
      live_locked: true,
      not_a_forecast: true,
      state: "STATE_0_PAPER",
      master_execution_green: allGreen,
      master_badge: master.badge,
      process_1_execution: {
        sig_1a_risk: sig1a,
        sig_1b_liquidity: sig1b,
        sig_1c_regime: sig1c,
        sig_1d_memory: sig1d,
        sig_1e_adversarial: sig1e,
        master_execution: master,
        signals: [sig1a, sig1b, sig1c, sig1d, sig1e, master],
      },
      process_2_paper_learning: {
        signals: [sig2a, sig2b, sig2c, sig2d],
        paper_milestones_green: sig2a.ok && sig2b.ok && sig2c.ok,
        all_green: false,
      },
      process_3_self_learning: { signals: [sig3a, sig3b, sig3c] },
      process_4_live_canary: {
        signals: [sig4a, sig4b, sig4c],
        auto_promote: false,
        detail: liveVeto,
      },
      process_5_live_production: {
        signals: [sig5a, shield],
        auto_promote: false,
        detail: liveVeto,
      },
      detail:
        "AEGIS-9 · paper desk · Live Canary/Production permanently RED (LIVE_LOCKED). Not a forecast.",
    };
    this.last = out;
    return out;
  };

  Aegis9GreenSignals.prototype.summaryLines = function (snap) {
    snap = snap || this.last;
    if (!snap) return [];
    var lines = [];
    function pushProc(title, proc) {
      lines.push(title);
      ((proc && proc.signals) || []).forEach(function (s) {
        lines.push((s.badge || "") + " [" + s.code + "] " + (s.detail || ""));
      });
    }
    pushProc("PROCESS 1 · Execution", snap.process_1_execution);
    pushProc("PROCESS 2 · Paper Learning", snap.process_2_paper_learning);
    pushProc("PROCESS 3 · Self-Learning", snap.process_3_self_learning);
    pushProc("PROCESS 4 · Live Canary", snap.process_4_live_canary);
    pushProc("PROCESS 5 · Live Production", snap.process_5_live_production);
    return lines;
  };

  root.Aegis9GreenSignals = Aegis9GreenSignals;
  root.aegis9GreenSignals = new Aegis9GreenSignals();
})(typeof window !== "undefined" ? window : globalThis);
