/* Range Print — this desk's own closed-bar range read.
 * Measures how far price has actually been moving, then checks the latest
 * closed move against that range. The range is not a direction and not a forecast.
 * A forming bar can be noted and never locks. Missing bars stay unread.
 * Paper only. Live locked. Never invents a quote or an implied volatility.
 */
(function (root) {
  "use strict";

  const PARAMS = {
    horizon: 5,
    shortLook: 20,
    longLook: 60,
    stretch: 0.85,
    coil: 0.8,
    expand: 1.25,
    volumeLook: 20,
    volumeConfirm: 1.5,
    minBars: 66,
  };

  function finite(value) {
    return typeof value === "number" && Number.isFinite(value);
  }

  function num(value) {
    const n = Number(value);
    return finite(n) ? n : null;
  }

  function closedBars(bars, forming) {
    const rows = Array.isArray(bars) ? bars.slice() : [];
    if (forming && rows.length) return rows.slice(0, -1);
    return rows;
  }

  function stdev(values) {
    if (!values || values.length < 2) return null;
    let sum = 0;
    for (let i = 0; i < values.length; i += 1) sum += values[i];
    const mean = sum / values.length;
    let acc = 0;
    for (let i = 0; i < values.length; i += 1) {
      const d = values[i] - mean;
      acc += d * d;
    }
    return Math.sqrt(acc / (values.length - 1));
  }

  function logReturns(closes, endIndex, count) {
    if (endIndex < count || count < 2) return null;
    const out = [];
    for (let i = endIndex - count + 1; i <= endIndex; i += 1) {
      const prev = closes[i - 1];
      const cur = closes[i];
      if (!(prev > 0) || !(cur > 0)) return null;
      out.push(Math.log(cur / prev));
    }
    return out;
  }

  function realizedVol(closes, endIndex, count) {
    const rets = logReturns(closes, endIndex, count);
    if (!rets) return null;
    const sd = stdev(rets);
    if (!(sd > 0)) return null;
    return sd * Math.sqrt(252);
  }

  function smaVolume(bars, endIndex, length) {
    if (endIndex + 1 < length) return null;
    let sum = 0;
    for (let i = endIndex - length + 1; i <= endIndex; i += 1) {
      const vol = num(bars[i] && bars[i].volume);
      if (vol == null || vol < 0) return null;
      sum += vol;
    }
    return sum / length;
  }

  function bandAt(bars, closes, index, horizon) {
    const anchor = index - horizon;
    if (anchor < PARAMS.longLook) return null;
    const shortVol = realizedVol(closes, anchor, PARAMS.shortLook);
    const longVol = realizedVol(closes, anchor, PARAMS.longLook);
    const anchorClose = closes[anchor];
    if (!(shortVol > 0) || !(longVol > 0) || !(anchorClose > 0)) return null;
    const range = anchorClose * shortVol * Math.sqrt(horizon / 252);
    if (!(range > 0)) return null;
    const close = closes[index];
    const move = close - anchorClose;
    const utilization = Math.abs(move) / range;
    let state = "inside";
    if (close > anchorClose + range || close < anchorClose - range) state = "breach";
    else if (utilization >= PARAMS.stretch) state = "stretched";
    const coil = shortVol / longVol;
    let regime = "steady";
    if (coil <= PARAMS.coil) regime = "coiled";
    else if (coil >= PARAMS.expand) regime = "expanding";
    const avgVol = smaVolume(bars, index, PARAMS.volumeLook);
    const lastVol = num(bars[index] && bars[index].volume);
    const rvol = avgVol && avgVol > 0 && lastVol != null ? lastVol / avgVol : null;
    return {
      index: index,
      anchor: anchor,
      anchorClose: anchorClose,
      close: close,
      shortVol: shortVol,
      longVol: longVol,
      range: range,
      upper: anchorClose + range,
      lower: anchorClose - range,
      move: move,
      utilization: utilization,
      state: state,
      regime: regime,
      coil: coil,
      rvol: rvol,
      structure: move > 0 ? "up" : move < 0 ? "down" : "flat",
    };
  }

  function scoreOf(row) {
    if (!row) return 0;
    let score = 35;
    if (row.regime === "coiled") score += 25;
    if (row.regime === "expanding") score += 8;
    if (row.state === "stretched") score += 12;
    if (row.state === "breach") score += 18;
    if (row.state === "breach" && row.rvol != null && row.rvol >= PARAMS.volumeConfirm) score += 15;
    if (row.utilization != null && row.utilization >= 1.4) score += 5;
    return Math.max(0, Math.min(100, Math.round(score)));
  }

  function impliedCompare(close, horizon, impliedVol) {
    const iv = num(impliedVol);
    if (!(close > 0) || !(iv > 0) || iv > 5) {
      return { ready: false, detail: "No implied feed" };
    }
    const priced = close * iv * Math.sqrt(horizon / 365);
    return {
      ready: true,
      priced: priced,
      detail: "Implied range from the supplied volatility. Not invented.",
    };
  }

  function analyze(bars, opts) {
    const options = opts || {};
    const forming = !!options.forming;
    const horizon = Number(options.horizon) > 0 ? Math.floor(Number(options.horizon)) : PARAMS.horizon;
    const closed = closedBars(bars, forming);
    const closes = closed.map(function (bar) {
      return num(bar && bar.close);
    });
    if (closed.length < PARAMS.minBars || closes.some(function (value) { return !(value > 0); })) {
      return {
        ready: false,
        detail: "Need " + PARAMS.minBars + " closed bars. Missing bars stay unread.",
        rows: [],
        last: null,
        forming: null,
        implied: { ready: false, detail: "No implied feed" },
        score: 0,
      };
    }
    const rows = [];
    for (let i = 0; i < closed.length; i += 1) {
      const row = bandAt(closed, closes, i, horizon);
      if (row) rows.push(row);
    }
    const last = rows.length ? rows[rows.length - 1] : null;
    let formingNote = null;
    if (forming && Array.isArray(bars) && bars.length && last) {
      const liveClose = num(bars[bars.length - 1] && bars[bars.length - 1].close);
      if (liveClose != null) {
        const outside = liveClose > last.upper || liveClose < last.lower;
        formingNote = {
          close: liveClose,
          outside: outside,
          detail: outside
            ? "Forming bar is outside the locked range. Not locked."
            : "Forming bar is still inside the locked range. Not locked.",
        };
      }
    }
    const implied = impliedCompare(last ? last.close : null, horizon, options.impliedVol);
    return {
      ready: !!last,
      detail: last
        ? "Closed-bar range from realized movement. Not a direction. Not a forecast."
        : "Range unread.",
      horizon: horizon,
      rows: rows,
      last: last,
      forming: formingNote,
      implied: implied,
      score: scoreOf(last),
      state: last ? last.state : "unread",
      regime: last ? last.regime : "unread",
    };
  }

  function readinessOf(bars, opts) {
    const analysis = analyze(bars, opts);
    const last = analysis.last;
    return {
      ready: analysis.ready,
      score: analysis.score,
      state: analysis.state,
      regime: analysis.regime,
      utilization: last ? last.utilization : null,
      range: last ? last.range : null,
      rvol: last ? last.rvol : null,
      structure: last ? last.structure : "",
    };
  }

  const api = {
    PARAMS: PARAMS,
    analyze: analyze,
    readinessOf: readinessOf,
  };
  root.RangePrintEngine = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
