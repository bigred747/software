/**
 * quant.worker.js v2.1.6 — off-main-thread closed-bar math.
 * Shannon entropy · Kalman · ATR paper sizer · walk-forward gate.
 * Never invents quotes / OOS stats · fail closed.
 */
/* eslint-disable no-restricted-globals */
"use strict";

function closedCloses(bars) {
  if (!Array.isArray(bars) || bars.length < 3) return [];
  const list = bars.filter(function (b) {
    return b && b.close != null && b.isConfirmed !== false;
  });
  return list
    .map(function (b) {
      return Number(b.close);
    })
    .filter(function (n) {
      return Number.isFinite(n);
    });
}

function returnsFromCloses(closes) {
  const out = [];
  for (let i = 1; i < closes.length; i += 1) {
    const prev = closes[i - 1];
    if (!prev) continue;
    out.push((closes[i] - prev) / prev);
  }
  return out;
}

function shannonEntropy(returns, bins) {
  if (!returns.length) return { ok: false, entropy: null, detail: "No feed — never invent" };
  const n = Math.max(4, Math.min(24, bins || 10));
  let min = returns[0];
  let max = returns[0];
  returns.forEach(function (r) {
    if (r < min) min = r;
    if (r > max) max = r;
  });
  if (max === min) {
    return { ok: true, entropy: 0, chopBlock: false, detail: "Flat returns · entropy 0 · closed bars only" };
  }
  const counts = new Array(n).fill(0);
  returns.forEach(function (r) {
    let idx = Math.floor(((r - min) / (max - min)) * n);
    if (idx >= n) idx = n - 1;
    if (idx < 0) idx = 0;
    counts[idx] += 1;
  });
  const total = returns.length;
  let h = 0;
  counts.forEach(function (c) {
    if (!c) return;
    const p = c / total;
    h -= p * Math.log2(p);
  });
  const norm = h / Math.log2(n);
  return {
    ok: true,
    entropy: Math.round(norm * 1000) / 1000,
    chopBlock: norm > 0.85,
    detail:
      norm > 0.85
        ? "CHOP BLOCK · entropy " + norm.toFixed(3) + " (>0.85) · closed bars only"
        : "SIGNAL CLEAR · entropy " + norm.toFixed(3) + " · closed bars only",
  };
}

function kalmanVelocity(closes) {
  if (closes.length < 4) {
    return { ok: false, direction: "FLAT", velocity: 0, detail: "No feed — never invent" };
  }
  let x = closes[0];
  let v = 0;
  let p = 1;
  const q = 1e-5;
  const r = 1e-3;
  for (let i = 1; i < closes.length; i += 1) {
    const pred = x + v;
    p = p + q;
    const k = p / (p + r);
    const innov = closes[i] - pred;
    x = pred + k * innov;
    v = v + k * innov * 0.35;
    p = (1 - k) * p;
  }
  const direction = v > 1e-6 ? "UP" : v < -1e-6 ? "DOWN" : "FLAT";
  return {
    ok: true,
    direction: direction,
    velocity: Math.round(v * 1e6) / 1e6,
    filtered: x,
    detail: "Kalman " + direction + " · closed bars only · Not a forecast",
  };
}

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
  return (
    slice.reduce(function (a, b) {
      return a + b;
    }, 0) / slice.length
  );
}

function evaluateClosedBars(bars) {
  const closes = closedCloses(bars);
  if (closes.length < 8) {
    return {
      ok: false,
      entropy: null,
      chopBlock: false,
      kalmanDirection: "FLAT",
      kalmanVelocity: 0,
      detail: "No feed — never invent · need closed bars",
      closedBarsOnly: true,
      notAForecast: true,
    };
  }
  const ent = shannonEntropy(returnsFromCloses(closes), 10);
  const kal = kalmanVelocity(closes);
  return {
    ok: !!(ent.ok && kal.ok),
    entropy: ent.entropy,
    chopBlock: !!ent.chopBlock,
    kalmanDirection: kal.direction,
    kalmanVelocity: kal.velocity,
    detail: ent.detail + " · " + kal.detail,
    closedBarsOnly: true,
    notAForecast: true,
  };
}

function sizePaperPosition(input) {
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
    return { allowed: false, sizeUnits: 0, effectiveRiskPct: 0, reason: "Paper · On and Live · Locked required" };
  }
  if (breakerTripped) {
    return { allowed: false, sizeUnits: 0, effectiveRiskPct: 0, reason: "Breaker tripped · buys held until tomorrow" };
  }
  if (!Number.isFinite(equity) || equity <= 0 || !Number.isFinite(price) || price <= 0) {
    return { allowed: false, sizeUnits: 0, effectiveRiskPct: 0, reason: "No feed — never invent · need equity + price" };
  }
  const atr = atrFromBars(bars, 14);
  if (atr == null || !(atr > 0)) {
    return { allowed: false, sizeUnits: 0, effectiveRiskPct: 0, reason: "Waiting for confirmed closed-bar ATR · fail closed" };
  }
  if (entropy == null || !Number.isFinite(Number(entropy))) {
    return { allowed: false, sizeUnits: 0, effectiveRiskPct: 0, reason: "Waiting for closed-bar entropy · fail closed" };
  }
  if (Number(entropy) > 0.85) {
    return { allowed: false, sizeUnits: 0, effectiveRiskPct: 0, reason: "CHOP BLOCK · entropy > 0.85 · no new paper size" };
  }
  if (fear == null || !Number.isFinite(Number(fear))) {
    return { allowed: false, sizeUnits: 0, effectiveRiskPct: 0, reason: "Fear gauge unread · fail closed · never invent" };
  }
  const baseRisk = Number(input.baseRiskPct);
  let riskPct = Number.isFinite(baseRisk) && baseRisk > 0 ? Math.min(1.0, baseRisk) : 1.0;
  const fearN = Number(fear);
  if (fearN <= 25) riskPct *= 0.7;
  else if (fearN >= 75) riskPct *= 0.85;
  riskPct *= Math.max(0.35, 1 - Number(entropy));
  const eliteScale = Number(input.eliteRiskScale);
  if (Number.isFinite(eliteScale) && eliteScale >= 0) {
    if (!(eliteScale > 0)) {
      return { allowed: false, sizeUnits: 0, effectiveRiskPct: 0, reason: "Master Elite BLOCK · no new paper size" };
    }
    riskPct *= Math.max(0.15, Math.min(1, eliteScale));
  }
  riskPct = Math.max(0.15, Math.min(1.0, riskPct));
  const stopMult = Number(input.atrStopMult) > 0 ? Number(input.atrStopMult) : 1.5;
  const riskCash = equity * (riskPct / 100);
  const stopDist = atr * stopMult;
  let units = stopDist > 0 ? Math.floor((riskCash / stopDist) * 1000) / 1000 : 0;
  const maxNotional = equity * 0.18;
  const maxUnits = price > 0 ? Math.floor((maxNotional / price) * 1000) / 1000 : 0;
  if (maxUnits > 0) units = Math.min(units, maxUnits);
  const stopPrice = Math.round((price - stopDist) * 10000) / 10000;
  const takeProfitPrice = Math.round((price + atr * 3) * 10000) / 10000;
  if (!(units > 0)) {
    return {
      allowed: false,
      sizeUnits: 0,
      effectiveRiskPct: Math.round(riskPct * 100) / 100,
      reason: "Size rounds to 0 · ATR stop too wide for cash",
      cashAllIn: false,
      stopPrice: stopPrice,
      takeProfitPrice: takeProfitPrice,
    };
  }
  return {
    allowed: true,
    sizeUnits: units,
    effectiveRiskPct: Math.round(riskPct * 100) / 100,
    atr: atr,
    stopPrice: stopPrice,
    takeProfitPrice: takeProfitPrice,
    notionalPct: Math.round(((units * price) / equity) * 10000) / 100,
    maxNotionalPct: 18,
    cashAllIn: false,
    eliteRiskScale: Number.isFinite(eliteScale) ? eliteScale : null,
    reason:
      "Safe paper size · risk " +
      riskPct.toFixed(2) +
      "% · ATR×" +
      stopMult +
      " · ≤18% notional · Live locked · Not a forecast",
  };
}

function gateWalkForward(champion) {
  const c = champion || {};
  const sharpe = Number(c.oosSharpe);
  const dd = Number(c.oosMaxDrawdownPct);
  if (!c.strategyName || !Number.isFinite(sharpe) || !Number.isFinite(dd)) {
    return {
      strategyName: "Waiting",
      oosSharpe: null,
      oosMaxDrawdownPct: null,
      ready: false,
      detail: "No walk-forward feed — fail closed · never invent OOS stats",
    };
  }
  return {
    strategyName: String(c.strategyName),
    oosSharpe: Math.round(sharpe * 100) / 100,
    oosMaxDrawdownPct: Math.round(dd * 100) / 100,
    ready: true,
    detail: "Champion " + c.strategyName + " · OOS Sharpe " + sharpe + " · closed bars only · Not a forecast",
  };
}

self.onmessage = function (event) {
  const msg = event.data || {};
  const id = msg.id;
  const type = msg.type;
  try {
    let result = null;
    if (type === "evaluateClosedBars") result = evaluateClosedBars(msg.bars || []);
    else if (type === "sizePaperPosition") result = sizePaperPosition(msg.input || {});
    else if (type === "gateWalkForward") result = gateWalkForward(msg.champion || {});
    else if (type === "ping") result = { ok: true, version: "2.1.6" };
    else throw new Error("Unknown quant worker type: " + type);
    self.postMessage({ id: id, ok: true, result: result });
  } catch (error) {
    self.postMessage({
      id: id,
      ok: false,
      error: error && error.message ? error.message : String(error),
    });
  }
};
