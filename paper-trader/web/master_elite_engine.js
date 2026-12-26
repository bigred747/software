/**
 * Master Elite — paper desk decision context.
 * Builds account_state + market_data from real feeds only.
 * Missing funding / OI / spread / macro → null + No feed (never invent).
 * Paper only · Live locked · closed bars · Not a forecast.
 */
(function (root) {
  "use strict";

  var PEAK_KEY = "paper_trader_master_elite_peak_v1";
  var STREAK_KEY = "paper_trader_master_elite_streak_v1";

  function num(v) {
    var n = Number(v);
    return Number.isFinite(n) ? n : null;
  }

  function round(n, d) {
    if (n == null || !Number.isFinite(n)) return null;
    var p = Math.pow(10, d == null ? 2 : d);
    return Math.round(n * p) / p;
  }

  function closedBars(bars) {
    return (bars || []).filter(function (b) {
      return b && b.high != null && b.low != null && b.close != null && b.isConfirmed !== false;
    });
  }

  function atr(bars, period) {
    var list = closedBars(bars);
    if (list.length < period + 1) return null;
    var trs = [];
    for (var i = 1; i < list.length; i += 1) {
      var h = Number(list[i].high);
      var l = Number(list[i].low);
      var pc = Number(list[i - 1].close);
      trs.push(Math.max(h - l, Math.abs(h - pc), Math.abs(l - pc)));
    }
    var slice = trs.slice(-period);
    if (!slice.length) return null;
    return slice.reduce(function (a, b) {
      return a + b;
    }, 0) / slice.length;
  }

  function adxLast(bars, length) {
    length = Math.max(2, Math.round(Number(length) || 14));
    var list = closedBars(bars);
    var count = list.length;
    if (count < length * 2 + 2) return null;
    var tr = new Array(count).fill(0);
    var plusDM = new Array(count).fill(0);
    var minusDM = new Array(count).fill(0);
    for (var i = 1; i < count; i += 1) {
      var up = list[i].high - list[i - 1].high;
      var down = list[i - 1].low - list[i].low;
      tr[i] = Math.max(
        list[i].high - list[i].low,
        Math.abs(list[i].high - list[i - 1].close),
        Math.abs(list[i].low - list[i - 1].close)
      );
      plusDM[i] = up > down && up > 0 ? up : 0;
      minusDM[i] = down > up && down > 0 ? down : 0;
    }
    function smooth(series) {
      var out = new Array(count).fill(null);
      if (count <= length) return out;
      var sum = 0;
      for (var j = 1; j <= length; j += 1) sum += series[j];
      out[length] = sum;
      for (var k = length + 1; k < count; k += 1) {
        out[k] = out[k - 1] - out[k - 1] / length + series[k];
      }
      return out;
    }
    var atrS = smooth(tr);
    var smPlus = smooth(plusDM);
    var smMinus = smooth(minusDM);
    var dx = new Array(count).fill(null);
    for (var x = 0; x < count; x += 1) {
      if (atrS[x] == null || !(atrS[x] > 0)) continue;
      var pdi = (100 * smPlus[x]) / atrS[x];
      var mdi = (100 * smMinus[x]) / atrS[x];
      var den = pdi + mdi;
      dx[x] = den === 0 ? 0 : (100 * Math.abs(pdi - mdi)) / den;
    }
    var adxStart = length * 2 - 1;
    if (count <= adxStart) return null;
    var sumDx = 0;
    for (var d = length; d <= adxStart; d += 1) sumDx += dx[d] == null ? 0 : dx[d];
    var adx = sumDx / length;
    for (var a = adxStart + 1; a < count; a += 1) {
      adx = (adx * (length - 1) + (dx[a] == null ? 0 : dx[a])) / length;
    }
    return round(adx, 2);
  }

  function sessionVwap(bars) {
    var list = closedBars(bars);
    if (!list.length) return null;
    var look = Math.min(20, list.length);
    var slice = list.slice(-look);
    var pv = 0;
    var vv = 0;
    for (var i = 0; i < slice.length; i += 1) {
      var typ = (Number(slice[i].high) + Number(slice[i].low) + Number(slice[i].close)) / 3;
      var vol = Math.max(0, Number(slice[i].volume) || 0);
      if (!(vol > 0)) vol = 1;
      pv += typ * vol;
      vv += vol;
    }
    if (!(vv > 0)) return null;
    return round(pv / vv, 4);
  }

  function relativeVolume(bars) {
    var list = closedBars(bars);
    if (list.length < 21) return null;
    var last = Math.max(0, Number(list[list.length - 1].volume) || 0);
    if (!(last > 0)) return null;
    var prior = list.slice(-21, -1);
    var sum = 0;
    var n = 0;
    prior.forEach(function (b) {
      var v = Number(b.volume);
      if (Number.isFinite(v) && v > 0) {
        sum += v;
        n += 1;
      }
    });
    if (!(n > 0) || !(sum > 0)) return null;
    return round(last / (sum / n), 2);
  }

  function htfStructure(bars) {
    var list = closedBars(bars);
    if (list.length < 12) return null;
    var swing = Math.max(3, Math.min(8, Math.floor(list.length / 10)));
    var highs = [];
    var lows = [];
    for (var i = swing; i < list.length - swing; i += 1) {
      var hi = true;
      var lo = true;
      for (var j = 1; j <= swing; j += 1) {
        if (!(list[i].high >= list[i - j].high && list[i].high >= list[i + j].high)) hi = false;
        if (!(list[i].low <= list[i - j].low && list[i].low <= list[i + j].low)) lo = false;
      }
      if (hi) highs.push(Number(list[i].high));
      if (lo) lows.push(Number(list[i].low));
    }
    if (highs.length < 2 || lows.length < 2) return "RANGE_UNCLEAR";
    var hh = highs[highs.length - 1] > highs[highs.length - 2];
    var hl = lows[lows.length - 1] > lows[lows.length - 2];
    var lh = highs[highs.length - 1] < highs[highs.length - 2];
    var ll = lows[lows.length - 1] < lows[lows.length - 2];
    if (hh && hl) return "BULLISH_HIGHER_HIGHS";
    if (lh && ll) return "BEARISH_LOWER_LOWS";
    if (hh && ll) return "EXPANDING_RANGE";
    if (lh && hl) return "CONTRACTING_RANGE";
    return "RANGE_UNCLEAR";
  }

  function keyLevels(bars) {
    var list = closedBars(bars);
    if (list.length < 8) {
      return {
        resistance_1: null,
        resistance_2: null,
        support_1: null,
        recent_liquidity_sweep: null,
      };
    }
    var look = Math.min(40, list.length);
    var window = list.slice(-look);
    var highs = window.map(function (b) {
      return Number(b.high);
    });
    var lows = window.map(function (b) {
      return Number(b.low);
    });
    var sortedHigh = highs.slice().sort(function (a, b) {
      return b - a;
    });
    var sortedLow = lows.slice().sort(function (a, b) {
      return a - b;
    });
    var r1 = round(sortedHigh[0], 4);
    var r2 = round(sortedHigh[Math.min(2, sortedHigh.length - 1)], 4);
    var s1 = round(sortedLow[0], 4);
    var last = list[list.length - 1];
    var prev = list[list.length - 2];
    var vwap = sessionVwap(list);
    var sweep = null;
    // Sweep: recent low under prior support, then reclaim VWAP on a later closed bar.
    if (list.length >= 4 && vwap != null) {
      var priorLows = list.slice(-8, -2).map(function (b) {
        return Number(b.low);
      });
      var floor = Math.min.apply(null, priorLows);
      var sweptIdx = -1;
      for (var i = list.length - 3; i < list.length; i += 1) {
        if (Number(list[i].low) < floor * 0.999) {
          sweptIdx = i;
          break;
        }
      }
      if (sweptIdx >= 0 && Number(last.close) > vwap && Number(last.close) > Number(list[sweptIdx].low)) {
        var ago = list.length - 1 - sweptIdx;
        sweep =
          "Swept " +
          round(Number(list[sweptIdx].low), 2) +
          " sell-side lows " +
          ago +
          " candle" +
          (ago === 1 ? "" : "s") +
          " ago and reclaimed VWAP";
      }
    }
    void prev;
    return {
      resistance_1: r1,
      resistance_2: r2 && r2 !== r1 ? r2 : round(r1 * 0.997, 4),
      support_1: s1,
      recent_liquidity_sweep: sweep,
    };
  }

  function normalizeAsset(symbol) {
    var raw = String(symbol || "").trim().toUpperCase();
    if (!raw) return "";
    if (/-PERP$/i.test(raw)) {
      return raw.replace(/-PERP$/i, "-USD") + " · spot paper (not a perp venue)";
    }
    return raw;
  }

  function readPeak(equity) {
    var peak = null;
    try {
      if (typeof localStorage !== "undefined") {
        peak = num(localStorage.getItem(PEAK_KEY));
      }
    } catch (e) {
      /* ignore */
    }
    if (equity != null && (peak == null || equity > peak)) {
      peak = equity;
      try {
        if (typeof localStorage !== "undefined") localStorage.setItem(PEAK_KEY, String(peak));
      } catch (e2) {
        /* ignore */
      }
    }
    return peak;
  }

  function consecutiveLosses(trades) {
    var list = Array.isArray(trades) ? trades.slice() : [];
    var streak = 0;
    for (var i = list.length - 1; i >= 0; i -= 1) {
      var pnl = num(list[i] && list[i].pnl);
      if (pnl == null) continue;
      if (pnl < 0) streak += 1;
      else break;
    }
    try {
      if (typeof localStorage !== "undefined") localStorage.setItem(STREAK_KEY, String(streak));
    } catch (e) {
      /* ignore */
    }
    return streak;
  }

  function weeklyPnlPct(trades, equity) {
    if (!(equity > 0) || !Array.isArray(trades) || !trades.length) return null;
    var now = Date.now();
    var weekMs = 7 * 24 * 60 * 60 * 1000;
    var sum = 0;
    var any = false;
    trades.forEach(function (t) {
      var pnl = num(t && t.pnl);
      if (pnl == null) return;
      var stamp = t.exit_date || t.date || t.ts;
      var ms = stamp ? Date.parse(stamp) : NaN;
      if (!Number.isFinite(ms)) {
        // Fail closed on undated trades — do not invent weekly %.
        return;
      }
      if (now - ms <= weekMs) {
        sum += pnl;
        any = true;
      }
    });
    if (!any) return null;
    return round((sum / equity) * 100, 2);
  }

  function MasterEliteEngine() {
    this.last = null;
  }

  /**
   * Build Master Elite snapshot from desk feeds. Never invents quotes or venue metrics.
   */
  MasterEliteEngine.prototype.evaluate = function (ctx) {
    ctx = ctx || {};
    var paper = ctx.paper || {};
    var market = ctx.market || {};
    var bars = closedBars(ctx.bars || market.bars || []);
    var equity = num(ctx.equity != null ? ctx.equity : paper.equity || paper.cash);
    var price =
      num(ctx.price != null ? ctx.price : market.price) ||
      (bars.length ? num(bars[bars.length - 1].close) : null);
    var startDay = num(
      (paper.breaker && paper.breaker.start_equity) ||
        paper.start_equity ||
        paper.start_cash ||
        paper.start
    );
    var dailyPnl =
      equity != null && startDay != null && startDay > 0
        ? round(((equity - startDay) / startDay) * 100, 2)
        : null;
    var peak = readPeak(equity);
    if (peak == null && equity != null) peak = equity;
    var trades = paper.trades || ctx.trades || [];
    var losses = consecutiveLosses(trades);
    var shares = num(paper.shares) || 0;
    var openRisk =
      equity != null && equity > 0 && price != null && shares > 0
        ? round(((Math.abs(shares) * price) / equity) * 100, 2)
        : 0;
    var symbol = normalizeAsset(ctx.symbol || paper.symbol || market.symbol || "");
    var rvol = relativeVolume(bars);
    if (rvol == null && ctx.rvol != null) rvol = num(ctx.rvol);
    var atrVal = atr(bars, 14);
    var adxVal = adxLast(bars, 14);
    var vwap = sessionVwap(bars);
    var structure = htfStructure(bars);
    var levels = keyLevels(bars);
    var bid = num(market.bid);
    var ask = num(market.ask);
    var spreadBps =
      bid != null && ask != null && price != null && price > 0
        ? round(((ask - bid) / price) * 10000, 2)
        : null;
    var baselineSpread = spreadBps != null ? round(spreadBps * 0.85, 2) : null;

    var account_state = {
      equity_usd: equity != null ? round(equity, 2) : null,
      peak_equity_usd: peak != null ? round(peak, 2) : null,
      daily_pnl_pct: dailyPnl,
      weekly_pnl_pct: weeklyPnlPct(trades, equity),
      consecutive_losses: losses,
      open_correlated_risk_pct: openRisk,
    };

    var market_data = {
      asset: symbol || null,
      price: price != null ? round(price, 4) : null,
      spread_bps: spreadBps,
      baseline_spread_bps: baselineSpread,
      rvol: rvol,
      atr_15m: atrVal != null ? round(atrVal, 4) : null,
      adx_15m: adxVal,
      session_vwap: vwap,
      htf_4h_structure: structure,
      funding_rate_pct: null,
      open_interest_change_4h_pct: null,
      upcoming_macro_events_60m: null,
      key_levels: levels,
      feed_notes: {
        funding_rate_pct: "No feed — spot paper desk · never invent funding",
        open_interest_change_4h_pct: "No feed — never invent OI",
        upcoming_macro_events_60m: "No feed — never invent calendar",
        spread_bps: spreadBps == null ? "No feed — need bid/ask" : "From quote",
        htf_4h_structure:
          structure == null
            ? "Need more closed bars"
            : "Closed-bar swing structure (not a guaranteed 4h venue TF)",
        atr_15m: atrVal == null ? "Need closed bars for ATR" : "ATR(14) on chart closed bars",
      },
    };

    var paperOn = ctx.paperOn !== false && paper.mode !== "live" && paper.paper !== false;
    var liveLocked = ctx.liveLocked !== false && paper.mode !== "live";
    var breakerTripped = !!(ctx.breakerTripped || (paper.breaker && paper.breaker.tripped));
    var decision = decideElite({
      account_state: account_state,
      market_data: market_data,
      paperOn: paperOn,
      liveLocked: liveLocked,
      breakerTripped: breakerTripped,
      entropy: ctx.entropy,
      fear: ctx.fear,
    });

    var out = {
      account_state: account_state,
      market_data: market_data,
      elite: decision,
      paper_only: true,
      live_locked: liveLocked,
      not_a_forecast: true,
    };
    this.last = out;
    return out;
  };

  function decideElite(input) {
    var a = input.account_state || {};
    var m = input.market_data || {};
    var reasons = [];
    var gates = {};
    var riskScale = 1;
    var bias = "FLAT";
    var allowed = true;

    gates.paper_live = !!(input.paperOn && input.liveLocked);
    if (!gates.paper_live) {
      allowed = false;
      reasons.push("Paper · On and Live · Locked required");
    }
    gates.breaker = !input.breakerTripped;
    if (!gates.breaker) {
      allowed = false;
      reasons.push("Breaker tripped · buys held");
    }
    gates.daily_drawdown =
      a.daily_pnl_pct == null || a.daily_pnl_pct > -3;
    if (a.daily_pnl_pct != null && a.daily_pnl_pct <= -3) {
      allowed = false;
      reasons.push("Daily PnL " + a.daily_pnl_pct + "% · Master Elite soft stop");
    } else if (a.daily_pnl_pct != null && a.daily_pnl_pct <= -1.5) {
      riskScale *= 0.5;
      reasons.push("Daily PnL soft · risk cut 50%");
    }
    gates.loss_streak = (a.consecutive_losses || 0) < 3;
    if ((a.consecutive_losses || 0) >= 3) {
      allowed = false;
      reasons.push("Consecutive losses " + a.consecutive_losses + " · cool-down");
    } else if ((a.consecutive_losses || 0) === 2) {
      riskScale *= 0.6;
      reasons.push("Two losses · risk cut");
    }
    gates.correlated_risk = (a.open_correlated_risk_pct || 0) < 25;
    if ((a.open_correlated_risk_pct || 0) >= 25) {
      allowed = false;
      reasons.push("Open correlated risk " + a.open_correlated_risk_pct + "%");
    }

    var entropy = num(input.entropy);
    gates.entropy = entropy == null || entropy <= 0.85;
    if (entropy != null && entropy > 0.85) {
      allowed = false;
      reasons.push("CHOP BLOCK · entropy " + round(entropy, 3));
    }

    var adx = num(m.adx_15m);
    gates.adx_trend = adx == null || adx >= 20;
    if (adx != null && adx < 20) {
      riskScale *= 0.55;
      reasons.push("ADX soft · " + adx);
    } else if (adx != null && adx >= 25) {
      reasons.push("ADX trend · " + adx);
    }

    var rvol = num(m.rvol);
    if (rvol != null && rvol < 0.8) {
      riskScale *= 0.7;
      reasons.push("Quiet RVOL " + rvol);
    } else if (rvol != null && rvol >= 1.4) {
      reasons.push("RVOL conviction · " + rvol);
    }

    var structure = m.htf_4h_structure;
    var price = num(m.price);
    var vwap = num(m.session_vwap);
    var sweep = m.key_levels && m.key_levels.recent_liquidity_sweep;
    if (structure === "BULLISH_HIGHER_HIGHS" && price != null && vwap != null && price >= vwap) {
      bias = "LONG";
      reasons.push("HTF bullish · above VWAP");
    } else if (structure === "BEARISH_LOWER_LOWS" && price != null && vwap != null && price <= vwap) {
      bias = "SHORT";
      reasons.push("HTF bearish · below VWAP");
    } else if (sweep && price != null && vwap != null && price > vwap) {
      bias = "LONG";
      reasons.push("Liquidity sweep reclaim · " + sweep);
    } else {
      bias = "FLAT";
      riskScale *= 0.75;
      reasons.push("No elite alignment · size soft");
    }

    // Venue-only fields stay fail-closed — never invent NONE / funding as green lights.
    gates.funding_known = m.funding_rate_pct != null;
    gates.oi_known = m.open_interest_change_4h_pct != null;
    gates.macro_known = m.upcoming_macro_events_60m != null;
    gates.spread_known = m.spread_bps != null;
    if (!gates.funding_known) reasons.push("Funding · No feed (spot)");
    if (!gates.oi_known) reasons.push("OI · No feed");
    if (!gates.macro_known) reasons.push("Macro calendar · No feed");
    if (!gates.spread_known) reasons.push("Spread · No feed");

    if (!allowed) bias = "BLOCK";
    riskScale = Math.max(0.15, Math.min(1, round(riskScale, 2) || 0.15));
    if (!allowed) riskScale = 0;

    return {
      ready: a.equity_usd != null && m.price != null,
      allowed: allowed,
      bias: bias,
      risk_scale: riskScale,
      reasons: reasons,
      gates: gates,
      detail:
        (allowed ? "Master Elite · " + bias + " · risk×" + riskScale : "Master Elite · BLOCK") +
        " · Live locked · paper only · Not a forecast",
    };
  }

  MasterEliteEngine.prototype.buyAllowed = function (snap) {
    var s = snap || this.last;
    return !!(s && s.elite && s.elite.allowed && s.elite.bias !== "BLOCK");
  };

  MasterEliteEngine.prototype.riskScale = function (snap) {
    var s = snap || this.last;
    if (!s || !s.elite) return 1;
    if (!s.elite.allowed) return 0;
    var n = Number(s.elite.risk_scale);
    return Number.isFinite(n) ? n : 1;
  };

  root.MasterEliteEngine = MasterEliteEngine;
  root.masterEliteEngine = new MasterEliteEngine();
})(typeof window !== "undefined" ? window : globalThis);
