/**
 * FutureProofQuantGuard — paper only · Live locked · fail closed.
 * ATR / 1% risk sizing · BreakerLessonState · walk-forward champion.
 * Never invents OOS stats or quotes. Cash all-in is impossible here.
 */
(function (root) {
  "use strict";

  var BREAKER_LESSON_KEY = "paper_trader_breaker_lesson_v216";
  var MAX_BASE_RISK_PCT = 1.0;
  var MAX_NOTIONAL_PCT = 0.18; // 18% equity hard cap per name
  var ATR_STOP_MULT = 1.5;
  var ATR_TP_MULT = 3.0;
  var ENTROPY_CHOP = 0.85;

  function atrFromBars(bars, period) {
    period = period || 14;
    if (!Array.isArray(bars) || bars.length < period + 1) return null;
    const list = bars.filter(function (b) {
      return b && b.high != null && b.low != null && b.close != null && b.isConfirmed !== false;
    });
    if (list.length < period + 1) return null;
    const trs = [];
    for (let i = 1; i < list.length; i += 1) {
      const h = Number(list[i].high);
      const l = Number(list[i].low);
      const pc = Number(list[i - 1].close);
      trs.push(Math.max(h - l, Math.abs(h - pc), Math.abs(l - pc)));
    }
    const slice = trs.slice(-period);
    if (!slice.length) return null;
    return (
      slice.reduce(function (a, b) {
        return a + b;
      }, 0) / slice.length
    );
  }

  function utcDayKey(ts) {
    const d = new Date(ts || Date.now());
    return d.toISOString().slice(0, 10);
  }

  function loadBreakerLesson() {
    try {
      if (typeof localStorage === "undefined") return defaultLesson();
      const raw = localStorage.getItem(BREAKER_LESSON_KEY);
      if (!raw) return defaultLesson();
      const parsed = JSON.parse(raw);
      if (!parsed || typeof parsed !== "object") return defaultLesson();
      return Object.assign(defaultLesson(), parsed);
    } catch (e) {
      return defaultLesson();
    }
  }

  function defaultLesson() {
    return {
      version: 1,
      baseRiskPct: MAX_BASE_RISK_PCT,
      riskMode: "NORMAL", // NORMAL | RECOVERY | BREAKER_LOCKED
      recoveryWinsNeeded: 5,
      recoveryWins: 0,
      consecutiveLosses: 0,
      autoLockedUtcDay: null,
      lessons: [],
      lastTrip: null,
      detail: "Risk Mode NORMAL · 1.0% base · Live locked",
    };
  }

  function saveBreakerLesson(state) {
    try {
      if (typeof localStorage !== "undefined") {
        localStorage.setItem(BREAKER_LESSON_KEY, JSON.stringify(state));
      }
    } catch (e) {
      /* ignore */
    }
    return state;
  }

  function FutureProofQuantGuard(options) {
    options = options || {};
    this.maxDailyLossPct = Number(options.maxDailyLossPct) || 5;
    this.champion = {
      strategyName: "Waiting",
      oosSharpe: null,
      oosMaxDrawdownPct: null,
      ready: false,
      detail: "No walk-forward feed — fail closed · never invent OOS stats",
    };
    this.challenger = null;
    this.breakerLesson = loadBreakerLesson();
    this._refreshRiskMode();
  }

  FutureProofQuantGuard.prototype._refreshRiskMode = function () {
    const lesson = this.breakerLesson || loadBreakerLesson();
    const today = utcDayKey();
    if (lesson.autoLockedUtcDay && lesson.autoLockedUtcDay === today) {
      lesson.riskMode = "BREAKER_LOCKED";
      lesson.baseRiskPct = 0;
      lesson.detail = "Risk Mode BREAKER LOCKED · Auto held rest of UTC day · Live locked";
    } else if (lesson.autoLockedUtcDay && lesson.autoLockedUtcDay !== today) {
      // New UTC day after trip → recovery half-risk until 5 green closed trades.
      lesson.autoLockedUtcDay = null;
      lesson.baseRiskPct = 0.5;
      lesson.riskMode = "RECOVERY";
      lesson.recoveryWins = Number(lesson.recoveryWins) || 0;
      lesson.detail =
        "Risk Mode RECOVERY · 0.50% base · need " +
        Math.max(0, (lesson.recoveryWinsNeeded || 5) - lesson.recoveryWins) +
        " profitable closed trades · Live locked";
    } else if (Number(lesson.baseRiskPct) < MAX_BASE_RISK_PCT && Number(lesson.baseRiskPct) > 0) {
      lesson.riskMode = "RECOVERY";
      lesson.detail =
        "Risk Mode RECOVERY · " +
        Number(lesson.baseRiskPct).toFixed(2) +
        "% base · Live locked";
    } else {
      lesson.baseRiskPct = MAX_BASE_RISK_PCT;
      lesson.riskMode = "NORMAL";
      lesson.detail = "Risk Mode NORMAL · 1.0% base · Live locked";
    }
    this.breakerLesson = saveBreakerLesson(lesson);
    return this.breakerLesson;
  };

  FutureProofQuantGuard.prototype.getRiskMode = function () {
    return this._refreshRiskMode();
  };

  /**
   * Record drawdown warning / breaker trip as a closed-bar lesson.
   */
  FutureProofQuantGuard.prototype.recordBreakerLesson = function (payload) {
    payload = payload || {};
    const lesson = this.breakerLesson || loadBreakerLesson();
    const dd = Number(payload.drawdownPct);
    const row = {
      at: Date.now(),
      utcDay: utcDayKey(),
      activeTicker: String(payload.activeTicker || payload.symbol || ""),
      strategy: String(payload.strategy || ""),
      atrAtEntry: payload.atrAtEntry != null ? Number(payload.atrAtEntry) : null,
      entropyAtEntry: payload.entropyAtEntry != null ? Number(payload.entropyAtEntry) : null,
      positionNotionalPct:
        payload.positionNotionalPct != null ? Number(payload.positionNotionalPct) : null,
      drawdownPct: Number.isFinite(dd) ? dd : null,
      kind: payload.kind || (dd >= 5 ? "BREAKER_5" : dd >= 3 ? "WARN_3" : "NOTE"),
    };
    lesson.lessons = (lesson.lessons || []).concat([row]).slice(-40);
    if (row.kind === "BREAKER_5" || payload.breakerTripped) {
      lesson.lastTrip = row;
      lesson.autoLockedUtcDay = utcDayKey();
      lesson.riskMode = "BREAKER_LOCKED";
      lesson.baseRiskPct = 0;
      lesson.recoveryWins = 0;
      lesson.detail = "Risk Mode BREAKER LOCKED · trip logged · Auto held · Live locked";
    } else if (row.kind === "WARN_3") {
      lesson.baseRiskPct = Math.min(Number(lesson.baseRiskPct) || MAX_BASE_RISK_PCT, 0.75);
      lesson.riskMode = "RECOVERY";
      lesson.detail = "Risk Mode RECOVERY · warn ≥3% DD · base " + lesson.baseRiskPct + "% · Live locked";
    }
    this.breakerLesson = saveBreakerLesson(lesson);
    this._broadcastRisk();
    return this.breakerLesson;
  };

  FutureProofQuantGuard.prototype.recordClosedTradeLesson = function (trade) {
    trade = trade || {};
    const lesson = this._refreshRiskMode();
    const pnl = Number(trade.pnl);
    if (!Number.isFinite(pnl)) return lesson;
    if (pnl < 0) {
      lesson.consecutiveLosses = (Number(lesson.consecutiveLosses) || 0) + 1;
      if (lesson.consecutiveLosses >= 3) {
        lesson.autoLockedUtcDay = utcDayKey();
        lesson.riskMode = "BREAKER_LOCKED";
        lesson.baseRiskPct = 0;
        lesson.detail =
          "Risk Mode BREAKER LOCKED · 3 consecutive closed-bar losses · Auto held · Live locked";
      }
    } else if (pnl > 0) {
      lesson.consecutiveLosses = 0;
      if (lesson.riskMode === "RECOVERY" || Number(lesson.baseRiskPct) < MAX_BASE_RISK_PCT) {
        lesson.recoveryWins = (Number(lesson.recoveryWins) || 0) + 1;
        const need = Number(lesson.recoveryWinsNeeded) || 5;
        if (lesson.recoveryWins >= need) {
          if (Number(lesson.baseRiskPct) <= 0.5) {
            lesson.baseRiskPct = 0.75;
            lesson.recoveryWins = 0;
            lesson.detail = "Risk Mode RECOVERY · stepped up to 0.75% · Live locked";
          } else if (Number(lesson.baseRiskPct) < MAX_BASE_RISK_PCT) {
            lesson.baseRiskPct = MAX_BASE_RISK_PCT;
            lesson.riskMode = "NORMAL";
            lesson.recoveryWins = 0;
            lesson.detail = "Risk Mode NORMAL · restored 1.0% after recovery · Live locked";
          }
        } else {
          lesson.detail =
            "Risk Mode RECOVERY · " +
            lesson.recoveryWins +
            "/" +
            need +
            " green trades · Live locked";
        }
      }
    }
    this.breakerLesson = saveBreakerLesson(lesson);
    this._broadcastRisk();
    return this.breakerLesson;
  };

  FutureProofQuantGuard.prototype._broadcastRisk = function () {
    try {
      const engine = root.deskEngine;
      if (engine && engine.state) {
        engine.state.riskMemory = this.breakerLesson;
        if (typeof engine._persist === "function") engine._persist(true);
      }
    } catch (e) {
      /* ignore */
    }
  };

  FutureProofQuantGuard.prototype.setWalkForward = function (champion, challenger) {
    const c = champion || {};
    const sharpe = Number(c.oosSharpe);
    const dd = Number(c.oosMaxDrawdownPct);
    if (!c.strategyName || !Number.isFinite(sharpe) || !Number.isFinite(dd)) {
      this.champion = {
        strategyName: "Waiting",
        oosSharpe: null,
        oosMaxDrawdownPct: null,
        ready: false,
        detail: "No walk-forward feed — fail closed · never invent OOS stats",
      };
      this.challenger = null;
      return this.champion;
    }
    this.champion = {
      strategyName: String(c.strategyName),
      oosSharpe: Math.round(sharpe * 100) / 100,
      oosMaxDrawdownPct: Math.round(dd * 100) / 100,
      ready: true,
      detail:
        "Champion " +
        c.strategyName +
        " · OOS Sharpe " +
        sharpe +
        " · closed bars only · Not a forecast",
    };
    this.challenger = challenger || null;
    return this.champion;
  };

  /**
   * Mandatory ATR / fixed-fractional paper size. Cash all-in is impossible.
   */
  FutureProofQuantGuard.prototype.calculateSafePaperSize = function (input) {
    return this.sizePaperPosition(input);
  };

  FutureProofQuantGuard.prototype.sizePaperPosition = function (input) {
    input = input || {};
    const equity = Number(input.equity);
    const price = Number(input.price);
    const bars = input.bars;
    const entropy = input.entropy;
    const fear = input.fear;
    const liveLocked = input.liveLocked !== false;
    const paperOn = input.paperOn !== false;
    const breakerTripped = !!input.breakerTripped;
    const lesson = this._refreshRiskMode();

    if (!paperOn || !liveLocked) {
      return {
        allowed: false,
        sizeUnits: 0,
        effectiveRiskPct: 0,
        reason: "Paper · On and Live · Locked required",
        riskMode: lesson.riskMode,
      };
    }
    if (breakerTripped || lesson.riskMode === "BREAKER_LOCKED") {
      return {
        allowed: false,
        sizeUnits: 0,
        effectiveRiskPct: 0,
        reason: "Breaker / recovery lock · buys held · Live locked",
        riskMode: "BREAKER_LOCKED",
        stopPrice: null,
        takeProfitPrice: null,
      };
    }
    if (!Number.isFinite(equity) || equity <= 0 || !Number.isFinite(price) || price <= 0) {
      return {
        allowed: false,
        sizeUnits: 0,
        effectiveRiskPct: 0,
        reason: "No feed — never invent · need equity + price",
        riskMode: lesson.riskMode,
      };
    }
    const atrPeriod = Number(input.atrPeriod) === 6 ? 6 : 14;
    const atr = atrFromBars(bars, atrPeriod);
    if (atr == null || !(atr > 0)) {
      return {
        allowed: false,
        sizeUnits: 0,
        effectiveRiskPct: 0,
        reason: "Waiting for confirmed closed-bar ATR · fail closed",
        riskMode: lesson.riskMode,
      };
    }
    if (entropy == null || !Number.isFinite(Number(entropy))) {
      return {
        allowed: false,
        sizeUnits: 0,
        effectiveRiskPct: 0,
        reason: "Waiting for closed-bar entropy · fail closed",
        riskMode: lesson.riskMode,
      };
    }
    if (Number(entropy) > ENTROPY_CHOP) {
      return {
        allowed: false,
        sizeUnits: 0,
        effectiveRiskPct: 0,
        reason: "CHOP BLOCK · entropy > " + ENTROPY_CHOP + " · no new paper size",
        riskMode: lesson.riskMode,
      };
    }
    if (fear == null || !Number.isFinite(Number(fear))) {
      return {
        allowed: false,
        sizeUnits: 0,
        effectiveRiskPct: 0,
        reason: "Fear gauge unread · fail closed · never invent",
        riskMode: lesson.riskMode,
      };
    }

    let base = Number(lesson.baseRiskPct);
    if (!Number.isFinite(base) || base <= 0) base = MAX_BASE_RISK_PCT;
    base = Math.min(MAX_BASE_RISK_PCT, base);

    let riskPct = base;
    const fearN = Number(fear);
    if (fearN <= 25) riskPct *= 0.7;
    else if (fearN >= 75) riskPct *= 0.85;
    riskPct *= Math.max(0.35, 1 - Number(entropy));
    const eliteScale = Number(input.eliteRiskScale);
    if (Number.isFinite(eliteScale) && eliteScale >= 0) {
      if (!(eliteScale > 0)) {
        return {
          allowed: false,
          sizeUnits: 0,
          effectiveRiskPct: 0,
          reason: "Master Elite BLOCK · no new paper size",
          riskMode: lesson.riskMode,
        };
      }
      riskPct *= Math.max(0.15, Math.min(1, eliteScale));
    }
    riskPct = Math.max(0.15, Math.min(MAX_BASE_RISK_PCT, riskPct));

    const stopMult = Number(input.atrStopMult) > 0 ? Number(input.atrStopMult) : ATR_STOP_MULT;
    const tpMult = Number(input.atrTpMult) > 0 ? Number(input.atrTpMult) : ATR_TP_MULT;
    const stopDist = atr * stopMult;
    const riskCash = equity * (riskPct / 100);
    let units = stopDist > 0 ? Math.floor((riskCash / stopDist) * 1000) / 1000 : 0;

    // Hard notional cap — never cash all-in even if ATR is tiny.
    const maxNotional = equity * MAX_NOTIONAL_PCT;
    const maxUnits = price > 0 ? Math.floor((maxNotional / price) * 1000) / 1000 : 0;
    if (maxUnits > 0) units = Math.min(units, maxUnits);

    const stopPrice = Math.round((price - stopDist) * 10000) / 10000;
    const takeProfitPrice = Math.round((price + atr * tpMult) * 10000) / 10000;
    const notionalPct = price > 0 && equity > 0 ? Math.round(((units * price) / equity) * 10000) / 100 : 0;

    if (!(units > 0)) {
      return {
        allowed: false,
        sizeUnits: 0,
        effectiveRiskPct: Math.round(riskPct * 100) / 100,
        reason: "Size rounds to 0 · ATR stop too wide for cash",
        riskMode: lesson.riskMode,
        atr: atr,
        stopPrice: stopPrice,
        takeProfitPrice: takeProfitPrice,
      };
    }

    return {
      allowed: true,
      sizeUnits: units,
      effectiveRiskPct: Math.round(riskPct * 100) / 100,
      atr: atr,
      stopDistance: stopDist,
      stopPrice: stopPrice,
      takeProfitPrice: takeProfitPrice,
      notionalPct: notionalPct,
      maxNotionalPct: MAX_NOTIONAL_PCT * 100,
      riskMode: lesson.riskMode,
      baseRiskPct: base,
      eliteRiskScale: Number.isFinite(eliteScale) ? eliteScale : null,
      cashAllIn: false,
      reason:
        "Safe paper size · risk " +
        riskPct.toFixed(2) +
        "% · ATR×" +
        stopMult +
        " stop · TP ATR×" +
        tpMult +
        " · notional≤" +
        Math.round(MAX_NOTIONAL_PCT * 100) +
        "% · " +
        lesson.riskMode +
        " · Live locked · Not a forecast",
    };
  };

  root.FutureProofQuantGuard = FutureProofQuantGuard;
  root.futureProofQuantGuard = new FutureProofQuantGuard({ maxDailyLossPct: 5 });
  root.BREAKER_LESSON_KEY = BREAKER_LESSON_KEY;
})(typeof window !== "undefined" ? window : globalThis);
