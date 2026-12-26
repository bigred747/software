/**
 * FirstPrinciplesEngine v2.1.6 — closed-bar only.
 * Shannon entropy chop gate + 1D Kalman velocity. Never invents quotes.
 */
(function (root) {
  "use strict";

  function closedCloses(bars) {
    if (!Array.isArray(bars) || bars.length < 3) return [];
    // Prefer PaperFrames.closedBars (date-based live drop) then isConfirmed filter.
    let list = bars;
    if (root.PaperFrames && typeof root.PaperFrames.closedBars === "function") {
      try {
        list = root.PaperFrames.closedBars(bars) || bars;
      } catch (error) {
        list = bars;
      }
    }
    list = list.filter(function (b) {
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
      return { ok: true, entropy: 0, detail: "Flat returns · entropy 0 · closed bars only" };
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

  /** Simple 1D Kalman on closed closes — velocity = last filtered delta. */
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

  function FirstPrinciplesEngine() {
    this.last = {
      entropy: null,
      chopBlock: false,
      kalmanDirection: "FLAT",
      kalmanVelocity: 0,
      detail: "Waiting for closed bars",
      ok: false,
    };
  }

  FirstPrinciplesEngine.prototype.evaluateClosedBars = function (bars) {
    const closes = closedCloses(bars);
    if (closes.length < 8) {
      this.last = {
        entropy: null,
        chopBlock: false,
        kalmanDirection: "FLAT",
        kalmanVelocity: 0,
        detail:
          "Open a ticker on the chart · need 8+ closed bars (have " + closes.length + ")",
        ok: false,
      };
      return this.last;
    }
    const rets = returnsFromCloses(closes);
    const ent = shannonEntropy(rets, 10);
    const kal = kalmanVelocity(closes);
    this.last = {
      ok: !!(ent.ok && kal.ok),
      entropy: ent.entropy,
      chopBlock: !!ent.chopBlock,
      kalmanDirection: kal.direction,
      kalmanVelocity: kal.velocity,
      detail: ent.detail + " · " + kal.detail,
      closedBarsOnly: true,
      notAForecast: true,
    };
    return this.last;
  };

  /** Soft prune hint only — never invents strategy scores. */
  FirstPrinciplesEngine.prototype.pruneWeakStrategies = function (rows) {
    if (!Array.isArray(rows) || !rows.length) {
      return { ok: false, kept: [], pruned: [], detail: "No strategy rows · fail closed" };
    }
    const kept = [];
    const pruned = [];
    rows.forEach(function (row) {
      const factor = Number(row && (row.factor != null ? row.factor : row.health));
      if (!Number.isFinite(factor)) {
        kept.push(row);
        return;
      }
      if (factor < 0.85) pruned.push(row);
      else kept.push(row);
    });
    return {
      ok: true,
      kept: kept,
      pruned: pruned,
      detail: "Kept " + kept.length + " · pruned " + pruned.length + " · closed-bar factors only",
    };
  };

  root.FirstPrinciplesEngine = FirstPrinciplesEngine;
  root.firstPrinciplesEngine = new FirstPrinciplesEngine();
})(typeof window !== "undefined" ? window : globalThis);
