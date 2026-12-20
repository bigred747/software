/* Quants & Volume Spikes — closed-bar signal engine.
 * OHLCV only unless a bar carries buyVolume and sellVolume.
 * Confirmed arrows lock on the closed bar. A forming bar can pulse and never locks.
 * Paper only. Live locked. Not a forecast. Never invents a quote.
 */
(function (root) {
  "use strict";

  const PARAMS = {
    rvolLen: 20,
    rvolTrigger: 2.2,
    zTrigger: 2.0,
    squeezeLookback: 50,
    squeezePercentile: 0.25,
    accelMultiple: 1.5,
    bbLen: 20,
    bbMult: 2,
    atrLen: 14,
    emaFast: 9,
    emaSlow: 21,
    vwapLen: 20,
    cooldownBars: 3,
    cooldownOverrideZ: 3.5,
    slipBps: 5,
    feeBps: 5,
    adxLen: 14,
    adxTrend: 22,
    adxChop: 18,
    minDollarVolume: 25000,
  };

  function adxAt(bars, closes, i, len) {
    if (i < len * 2) return null;
    let trSum = 0;
    let plusSum = 0;
    let minusSum = 0;
    const dx = [];
    for (let j = i - len * 2 + 1; j <= i; j += 1) {
      const up = num(bars[j].high) - num(bars[j - 1].high);
      const down = num(bars[j - 1].low) - num(bars[j].low);
      const plus = up > down && up > 0 ? up : 0;
      const minus = down > up && down > 0 ? down : 0;
      const tr = trueRange(bars[j], closes[j - 1]);
      trSum += tr;
      plusSum += plus;
      minusSum += minus;
      if (j >= i - len + 1 && trSum > 0) {
        const plusDi = 100 * plusSum / trSum;
        const minusDi = 100 * minusSum / trSum;
        const denom = plusDi + minusDi;
        dx.push(denom > 0 ? 100 * Math.abs(plusDi - minusDi) / denom : 0);
        trSum = trSum * (len - 1) / len;
        plusSum = plusSum * (len - 1) / len;
        minusSum = minusSum * (len - 1) / len;
      }
    }
    if (!dx.length) return null;
    return dx.reduce((sum, value) => sum + value, 0) / dx.length;
  }

  function num(value) {
    const n = Number(value);
    return Number.isFinite(n) ? n : 0;
  }

  function finite(value) {
    return typeof value === "number" && Number.isFinite(value);
  }

  function smaAt(values, index, length) {
    if (index + 1 < length) return null;
    let sum = 0;
    for (let i = index - length + 1; i <= index; i += 1) sum += values[i];
    return sum / length;
  }

  function stdevAt(values, index, length, mean) {
    if (mean == null || index + 1 < length) return null;
    let sum = 0;
    for (let i = index - length + 1; i <= index; i += 1) {
      const d = values[i] - mean;
      sum += d * d;
    }
    return Math.sqrt(sum / length);
  }

  function emaSeries(values, length) {
    const out = new Array(values.length).fill(null);
    if (values.length < length) return out;
    let sum = 0;
    for (let i = 0; i < length; i += 1) sum += values[i];
    let ema = sum / length;
    out[length - 1] = ema;
    const k = 2 / (length + 1);
    for (let i = length; i < values.length; i += 1) {
      ema = values[i] * k + ema * (1 - k);
      out[i] = ema;
    }
    return out;
  }

  function barDelta(bar) {
    const volume = Math.max(0, num(bar.volume));
    const buy = bar.buyVolume != null ? num(bar.buyVolume) : bar.buy_volume != null ? num(bar.buy_volume) : null;
    const sell = bar.sellVolume != null ? num(bar.sellVolume) : bar.sell_volume != null ? num(bar.sell_volume) : null;
    if (buy != null && sell != null && (buy > 0 || sell > 0)) {
      return { delta: buy - sell, source: "taker" };
    }
    const high = num(bar.high);
    const low = num(bar.low);
    const span = high - low;
    if (!(span > 0) || !(volume > 0)) return { delta: 0, source: "ohlcv" };
    return { delta: ((num(bar.close) - num(bar.open)) / span) * volume, source: "ohlcv" };
  }

  function sessionKey(bar) {
    const raw = String((bar && bar.date) || "");
    if (raw.length > 10 && /[T ]\d/.test(raw)) return raw.slice(0, 10);
    return "";
  }

  function trueRange(bar, prevClose) {
    const high = num(bar.high);
    const low = num(bar.low);
    if (!(prevClose > 0)) return Math.max(0, high - low);
    return Math.max(high - low, Math.abs(high - prevClose), Math.abs(low - prevClose));
  }

  function percentileRank(values, current) {
    if (!values.length || !finite(current)) return null;
    let below = 0;
    for (let i = 0; i < values.length; i += 1) {
      if (values[i] <= current) below += 1;
    }
    return below / values.length;
  }

  function bullishEngulf(bars, i) {
    if (i < 1) return false;
    const cur = bars[i];
    const prev = bars[i - 1];
    return num(cur.close) > num(cur.open) && num(prev.close) < num(prev.open) && num(cur.close) >= num(prev.open) && num(cur.open) <= num(prev.close);
  }

  function bearishEngulf(bars, i) {
    if (i < 1) return false;
    const cur = bars[i];
    const prev = bars[i - 1];
    return num(cur.close) < num(cur.open) && num(prev.close) > num(prev.open) && num(cur.close) <= num(prev.open) && num(cur.open) >= num(prev.close);
  }

  function absorption(bar, side) {
    const high = num(bar.high);
    const low = num(bar.low);
    const span = high - low;
    if (!(span > 0)) return false;
    const loc = (num(bar.close) - low) / span;
    if (side === "BUY") return loc >= 0.7 && num(bar.close) >= num(bar.open);
    return loc <= 0.3 && num(bar.close) <= num(bar.open);
  }

  function analyze(bars, opts) {
    const list = Array.isArray(bars) ? bars : [];
    const forming = !!(opts && opts.forming);
    const params = Object.assign({}, PARAMS, (opts && opts.params) || {});
    const closedCount = forming && list.length ? list.length - 1 : list.length;
    const rows = [];
    const closes = list.map((bar) => num(bar.close));
    const volumes = list.map((bar) => Math.max(0, num(bar.volume)));
    const emaFast = emaSeries(closes, params.emaFast);
    const emaSlow = emaSeries(closes, params.emaSlow);
    const widths = new Array(list.length).fill(null);
    const atrs = new Array(list.length).fill(null);
    let cvd = 0;
    let session = "";
    let sessionPV = 0;
    let sessionV = 0;
    let lastBuy = -999;
    let lastSell = -999;
    let cvdSource = "ohlcv";

    for (let i = 0; i < list.length; i += 1) {
      const bar = list[i];
      const close = closes[i];
      const volume = volumes[i];
      const deltaInfo = barDelta(bar);
      if (deltaInfo.source === "taker") cvdSource = "taker";
      cvd += deltaInfo.delta;

      const key = sessionKey(bar);
      if (key) {
        if (key !== session) {
          session = key;
          sessionPV = 0;
          sessionV = 0;
        }
        const typical = (num(bar.high) + num(bar.low) + close) / 3;
        sessionPV += typical * volume;
        sessionV += volume;
      }

      let vwap = null;
      if (key && sessionV > 0) vwap = sessionPV / sessionV;
      else if (i + 1 >= params.vwapLen) {
        let pv = 0;
        let vv = 0;
        for (let j = i - params.vwapLen + 1; j <= i; j += 1) {
          const typical = (num(list[j].high) + num(list[j].low) + closes[j]) / 3;
          pv += typical * volumes[j];
          vv += volumes[j];
        }
        vwap = vv > 0 ? pv / vv : null;
      }

      const mid = smaAt(closes, i, params.bbLen);
      const sd = stdevAt(closes, i, params.bbLen, mid);
      const upper = mid != null && sd != null ? mid + params.bbMult * sd : null;
      const lower = mid != null && sd != null ? mid - params.bbMult * sd : null;
      const width = mid > 0 && upper != null && lower != null ? (upper - lower) / mid : null;
      widths[i] = width;

      const prevClose = i > 0 ? closes[i - 1] : close;
      const tr = trueRange(bar, prevClose);
      if (i + 1 >= params.atrLen) {
        let sum = 0;
        for (let j = i - params.atrLen + 1; j <= i; j += 1) {
          sum += trueRange(list[j], j > 0 ? closes[j - 1] : closes[j]);
        }
        atrs[i] = sum / params.atrLen;
      }

      // Baseline excludes the current bar so a spike cannot lift its own average.
      let rvol = null;
      let z = null;
      if (i >= params.rvolLen) {
        let sum = 0;
        for (let j = i - params.rvolLen; j < i; j += 1) sum += volumes[j];
        const mean = sum / params.rvolLen;
        let varSum = 0;
        for (let j = i - params.rvolLen; j < i; j += 1) {
          const d = volumes[j] - mean;
          varSum += d * d;
        }
        const sdVol = Math.sqrt(varSum / params.rvolLen);
        rvol = mean > 0 ? volume / mean : null;
        z = sdVol > 0 ? (volume - mean) / sdVol : volume > mean ? params.zTrigger : 0;
      }

      const widthWindow = [];
      if (i + 1 >= params.bbLen + params.squeezeLookback - 1) {
        for (let j = i - params.squeezeLookback + 1; j <= i; j += 1) {
          if (widths[j] != null) widthWindow.push(widths[j]);
        }
      }
      const widthPct = widthWindow.length === params.squeezeLookback ? percentileRank(widthWindow, width) : null;
      const atrPctClose = atrs[i] > 0 && close > 0 ? atrs[i] / close : null;
      const squeeze = widthPct != null && widthPct <= params.squeezePercentile;
      const priorVol = i > 0 ? volumes[i - 1] : 0;
      const accel = priorVol > 0 && volume > params.accelMultiple * priorVol;
      const preSpike = !!(squeeze && accel && ((rvol != null && rvol > 1) || (z != null && z > 0)));

      const cvdSlope = deltaInfo.delta;
      const emaUp = emaFast[i] != null && emaSlow[i] != null && emaFast[i] > emaSlow[i];
      const emaDown = emaFast[i] != null && emaSlow[i] != null && emaFast[i] < emaSlow[i];
      const volHit = (z != null && z >= params.zTrigger) || (rvol != null && rvol >= params.rvolTrigger);
      const priorUpper = i > 0 ? rows[i - 1] && rows[i - 1].bbUpper : null;
      const priorLower = i > 0 ? rows[i - 1] && rows[i - 1].bbLower : null;
      const priorSqueeze = i > 0 && rows[i - 1] && rows[i - 1].squeeze;
      const brokeUp = priorUpper != null && close > priorUpper;
      const brokeDown = priorLower != null && close < priorLower;
      const buyShape = brokeUp || ((squeeze || priorSqueeze) && (bullishEngulf(list, i) || absorption(bar, "BUY")));
      const sellShape = brokeDown || ((squeeze || priorSqueeze) && (bearishEngulf(list, i) || absorption(bar, "SELL")));

      const adx = adxAt(list, closes, i, params.adxLen);
      const atrWindow = [];
      if (i + 1 >= params.squeezeLookback) {
        for (let j = i - params.squeezeLookback + 1; j <= i; j += 1) {
          if (atrs[j] > 0 && closes[j] > 0) atrWindow.push(atrs[j] / closes[j]);
        }
      }
      const atrPctRank = atrWindow.length === params.squeezeLookback && atrPctClose != null ? percentileRank(atrWindow, atrPctClose) : null;
      let dollar = 0;
      let dollarCount = 0;
      for (let j = Math.max(0, i - 19); j <= i; j += 1) {
        dollar += closes[j] * volumes[j];
        dollarCount += 1;
      }
      const dollarVolume = dollarCount ? dollar / dollarCount : null;
      let regime = "Quiet";
      if (dollarVolume != null && dollarVolume < params.minDollarVolume) regime = "Illiquid";
      else if (squeeze) regime = "Low-Vol Squeeze";
      else if (adx != null && adx >= params.adxTrend && emaUp && vwap != null && close > vwap) regime = "Trending Bull";
      else if (adx != null && adx >= params.adxTrend && emaDown && vwap != null && close < vwap) regime = "Trending Bear";
      else if (adx != null && adx < params.adxChop && atrPctRank != null && atrPctRank >= 0.7) regime = "High-Vol Chop";
      const deadTape = regime === "Illiquid" || regime === "High-Vol Chop";

      const closed = i < closedCount;
      const buyReady =
        closed &&
        volHit &&
        cvdSlope > 0 &&
        vwap != null &&
        close > vwap &&
        buyShape &&
        emaUp &&
        !deadTape;
      const sellReady =
        closed &&
        volHit &&
        cvdSlope < 0 &&
        vwap != null &&
        close < vwap &&
        sellShape &&
        emaDown &&
        !deadTape;

      let arrow = "";
      if (buyReady) {
        const cooled = i - lastBuy >= params.cooldownBars || (z != null && z > params.cooldownOverrideZ);
        if (cooled) {
          arrow = "BUY";
          lastBuy = i;
        }
      } else if (sellReady) {
        const cooled = i - lastSell >= params.cooldownBars || (z != null && z > params.cooldownOverrideZ);
        if (cooled) {
          arrow = "SELL";
          lastSell = i;
        }
      }

      const liveBuy =
        !closed &&
        volHit &&
        cvdSlope > 0 &&
        vwap != null &&
        close > vwap &&
        buyShape &&
        emaUp &&
        !deadTape;
      const liveSell =
        !closed &&
        volHit &&
        cvdSlope < 0 &&
        vwap != null &&
        close < vwap &&
        sellShape &&
        emaDown &&
        !deadTape;

      if (!deadTape && (arrow || (volHit && (brokeUp || brokeDown)))) regime = "Expansion / Breakout";
      else if (!deadTape && preSpike) regime = "Pre-Spike Accumulation";

      const tight = widthPct == null ? 0 : Math.max(0, 1 - widthPct);
      const zPart = z == null ? 0 : Math.max(0, Math.min(1, z / 3));
      const priceUp = i > 0 && close > closes[i - 1];
      const diverged = i > 0 && ((priceUp && cvdSlope < 0) || (!priceUp && close < closes[i - 1] && cvdSlope > 0));
      const readiness = Math.round(100 * (0.45 * tight + 0.4 * zPart + 0.15 * (diverged ? 1 : preSpike ? 0.7 : 0)));

      rows.push({
        index: i,
        date: String(bar.date || ""),
        open: num(bar.open),
        high: num(bar.high),
        low: num(bar.low),
        close: close,
        volume: volume,
        rvol: rvol,
        z: z,
        cvd: cvd,
        cvdSlope: cvdSlope,
        cvdSource: deltaInfo.source,
        vwap: vwap,
        bbMid: mid,
        bbUpper: upper,
        bbLower: lower,
        bbWidth: width,
        widthPct: widthPct,
        atrPct: atrPctClose,
        adx: adx,
        dollarVolume: dollarVolume,
        squeeze: squeeze,
        preSpike: preSpike,
        emaFast: emaFast[i],
        emaSlow: emaSlow[i],
        arrow: arrow,
        liveAlert: liveBuy ? "BUY" : liveSell ? "SELL" : "",
        closed: closed,
        regime: regime,
        readiness: readiness,
      });
    }

    const lastClosed = closedCount > 0 ? rows[closedCount - 1] : null;
    const formingRow = forming && rows.length ? rows[rows.length - 1] : null;
    const arrows = rows.filter((row) => row.arrow);
    return {
      ready: !!(lastClosed && lastClosed.rvol != null && lastClosed.vwap != null),
      params: params,
      rows: rows,
      arrows: arrows,
      last: lastClosed,
      forming: formingRow,
      cvdSource: cvdSource,
      liquidity: {
        feed: cvdSource === "taker" ? "Taker volume" : "OHLCV",
        spread: null,
        status: "No L2 feed · spread unread · never invented",
      },
      regime: (formingRow && formingRow.regime) || (lastClosed && lastClosed.regime) || "Quiet",
      readiness: lastClosed ? lastClosed.readiness : 0,
    };
  }

  function replay(bars, opts) {
    const analysis = analyze(bars, Object.assign({ forming: false }, opts || {}));
    const params = analysis.params;
    const startCash = num(opts && opts.cash) > 0 ? num(opts.cash) : 10000;
    const maxNotional = num(opts && opts.maxNotional) > 0 ? num(opts.maxNotional) : startCash;
    const lossPct = num(opts && opts.lossPct) > 0 ? num(opts.lossPct) : 0;
    let stopped = false;
    const slip = params.slipBps / 10000;
    const fee = params.feeBps / 10000;
    let cash = startCash;
    let shares = 0;
    let entry = 0;
    const fills = [];
    analysis.arrows.forEach((row) => {
      const mark = row.close > 0 ? row.close : 0;
      const equityNow = cash + shares * mark;
      if (lossPct > 0 && startCash > 0 && equityNow <= startCash * (1 - lossPct / 100)) stopped = true;
      if (stopped && shares > 0 && row.close > 0) {
        const price = row.close * (1 - slip);
        const proceeds = shares * price * (1 - fee);
        const pnl = proceeds - shares * entry;
        cash += proceeds;
        fills.push({ date: row.date, side: "SELL", price: price, shares: shares, rvol: row.rvol, z: row.z, slipBps: params.slipBps, pnl: pnl });
        shares = 0;
        entry = 0;
        return;
      }
      if (stopped) return;
      if (row.arrow === "BUY" && shares <= 0 && row.close > 0) {
        const price = row.close * (1 + slip);
        const budget = Math.min(cash, maxNotional);
        const qty = price > 0 ? Math.floor((budget / (price * (1 + fee))) * 10000) / 10000 : 0;
        if (!(qty > 0)) return;
        const cost = qty * price * (1 + fee);
        if (cost > cash + 1e-8) return;
        cash -= cost;
        shares = qty;
        entry = price;
        fills.push({
          date: row.date,
          side: "BUY",
          price: price,
          shares: qty,
          rvol: row.rvol,
          z: row.z,
          slipBps: params.slipBps,
          pnl: 0,
        });
      } else if (row.arrow === "SELL" && shares > 0 && row.close > 0) {
        const price = row.close * (1 - slip);
        const proceeds = shares * price * (1 - fee);
        const pnl = proceeds - shares * entry;
        cash += proceeds;
        fills.push({
          date: row.date,
          side: "SELL",
          price: price,
          shares: shares,
          rvol: row.rvol,
          z: row.z,
          slipBps: params.slipBps,
          pnl: pnl,
        });
        shares = 0;
        entry = 0;
      }
    });
    const last = analysis.last;
    const mark = last && last.close > 0 ? last.close : 0;
    const equity = cash + shares * mark;
    return {
      analysis: analysis,
      fills: fills,
      cash: cash,
      shares: shares,
      equity: equity,
      pnl: equity - startCash,
      startCash: startCash,
    };
  }

  function readinessOf(bars, opts) {
    const analysis = analyze(bars, opts);
    const last = analysis.last;
    return {
      ready: analysis.ready,
      score: analysis.readiness,
      regime: analysis.regime,
      rvol: last ? last.rvol : null,
      z: last ? last.z : null,
      arrow: last ? last.arrow : "",
      squeeze: !!(last && last.squeeze),
      preSpike: !!(last && last.preSpike),
      cvdSource: analysis.cvdSource,
    };
  }

  const api = {
    PARAMS: PARAMS,
    analyze: analyze,
    replay: replay,
    readinessOf: readinessOf,
    barDelta: barDelta,
  };
  root.VolumeSpikeEngine = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
