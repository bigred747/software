/**
 * FutureProofQuantGuard v2.1.6 — paper only · Live locked · fail closed.
 * Walk-forward champion gate + ATR/entropy/fear paper sizer. Never invents OOS stats.
 */
(function (root) {
  "use strict";

  function atrFromBars(bars, period) {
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
    return slice.reduce(function (a, b) {
      return a + b;
    }, 0) / slice.length;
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
  }

  /**
   * Accept only real OOS metrics. Missing numbers → fail closed (no invented Sharpe).
   */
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
      detail: "Champion " + c.strategyName + " · OOS Sharpe " + sharpe + " · closed bars only · Not a forecast",
    };
    this.challenger = challenger || null;
    return this.champion;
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

    if (!paperOn || !liveLocked) {
      return {
        allowed: false,
        sizeUnits: 0,
        effectiveRiskPct: 0,
        reason: "Paper · On and Live · Locked required",
      };
    }
    if (breakerTripped) {
      return {
        allowed: false,
        sizeUnits: 0,
        effectiveRiskPct: 0,
        reason: "Breaker tripped · buys held until tomorrow",
      };
    }
    if (!Number.isFinite(equity) || equity <= 0 || !Number.isFinite(price) || price <= 0) {
      return {
        allowed: false,
        sizeUnits: 0,
        effectiveRiskPct: 0,
        reason: "No feed — never invent · need equity + price",
      };
    }
    const atr = atrFromBars(bars, 14);
    if (atr == null || !(atr > 0)) {
      return {
        allowed: false,
        sizeUnits: 0,
        effectiveRiskPct: 0,
        reason: "Waiting for confirmed closed-bar ATR · fail closed",
      };
    }
    if (entropy == null || !Number.isFinite(Number(entropy))) {
      return {
        allowed: false,
        sizeUnits: 0,
        effectiveRiskPct: 0,
        reason: "Waiting for closed-bar entropy · fail closed",
      };
    }
    if (Number(entropy) > 0.88) {
      return {
        allowed: false,
        sizeUnits: 0,
        effectiveRiskPct: 0,
        reason: "CHOP BLOCK · entropy > 0.88 · no new paper size",
      };
    }

    // Base risk 0.65%, shrink with fear and entropy. Never invent fear — require it.
    if (fear == null || !Number.isFinite(Number(fear))) {
      return {
        allowed: false,
        sizeUnits: 0,
        effectiveRiskPct: 0,
        reason: "Fear gauge unread · fail closed · never invent",
      };
    }
    let riskPct = 0.65;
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
        };
      }
      riskPct *= Math.max(0.15, Math.min(1, eliteScale));
    }
    riskPct = Math.max(0.15, Math.min(1.0, riskPct));
    const riskCash = equity * (riskPct / 100);
    const stopDist = atr * 1.5;
    const units = stopDist > 0 ? Math.floor((riskCash / stopDist) * 1000) / 1000 : 0;
    if (!(units > 0)) {
      return {
        allowed: false,
        sizeUnits: 0,
        effectiveRiskPct: Math.round(riskPct * 100) / 100,
        reason: "Size rounds to 0 · ATR stop too wide for cash",
      };
    }
    return {
      allowed: true,
      sizeUnits: units,
      effectiveRiskPct: Math.round(riskPct * 100) / 100,
      atr: atr,
      eliteRiskScale: Number.isFinite(eliteScale) ? eliteScale : null,
      reason:
        "Paper size · risk " +
        riskPct.toFixed(2) +
        "% · ATR stop · Fear " +
        fearN +
        (Number.isFinite(eliteScale) ? " · Elite×" + eliteScale : "") +
        " · Live locked · Not a forecast",
    };
  };

  root.FutureProofQuantGuard = FutureProofQuantGuard;
  root.futureProofQuantGuard = new FutureProofQuantGuard({ maxDailyLossPct: 5 });
})(typeof window !== "undefined" ? window : globalThis);
