/* Paper Trader · Options research desk. MAP + Fisher-style SOAP on closed dailies only.
   DRY_RUN always · Live HARD-LOCKED · never routes orders. Research labels only. */
(function (root) {
  "use strict";

  const DRY_RUN = true;
  const STRATS = ["LONG_CALL", "PUT_CREDIT_SPREAD", "CALL_CREDIT_SPREAD", "CALL_BUTTERFLY", "LONG_PUT"];

  const deskState = { symbol: "SPY", last: null, bound: false, busy: false };

  function $(id) {
    return root.document && root.document.getElementById(id);
  }

  function escapeHtml(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
  }

  function closedDaily(bars) {
    if (!bars || !bars.length) return [];
    if (root.PaperFrames && typeof PaperFrames.closedBars === "function") {
      return PaperFrames.closedBars(bars, false);
    }
    return bars.length > 1 ? bars.slice(0, -1) : bars;
  }

  function closes(list) {
    return list.map((b) => b.close).filter((c) => c > 0);
  }

  function emaSeries(vals, len) {
    const out = new Array(vals.length).fill(null);
    if (vals.length < len) return out;
    const k = 2 / (len + 1);
    let prev = vals[0];
    for (let i = 0; i < vals.length; i += 1) {
      prev = i === 0 ? vals[0] : vals[i] * k + prev * (1 - k);
      if (i >= len - 1) out[i] = prev;
    }
    return out;
  }

  function sma(vals, len) {
    if (vals.length < len) return null;
    let sum = 0;
    for (let i = vals.length - len; i < vals.length; i += 1) sum += vals[i];
    return sum / len;
  }

  function rsi(vals, len) {
    if (vals.length < len + 1) return null;
    let gain = 0;
    let loss = 0;
    for (let i = vals.length - len; i < vals.length; i += 1) {
      const d = vals[i] - vals[i - 1];
      if (d >= 0) gain += d;
      else loss -= d;
    }
    if (loss === 0) return 100;
    return 100 - 100 / (1 + gain / loss);
  }

  function trueRanges(list) {
    const tr = [];
    for (let i = 1; i < list.length; i += 1) {
      const c = list[i];
      const p = list[i - 1];
      tr.push(Math.max(c.high - c.low, Math.abs(c.high - p.close), Math.abs(c.low - p.close)));
    }
    return tr;
  }

  function atr(list, len) {
    const tr = trueRanges(list);
    if (tr.length < len) return null;
    let sum = 0;
    for (let i = tr.length - len; i < tr.length; i += 1) sum += tr[i];
    return sum / len;
  }

  function adxLite(list, len) {
    if (list.length < len + 2) return null;
    let plus = 0;
    let minus = 0;
    let trSum = 0;
    for (let i = list.length - len; i < list.length; i += 1) {
      const cur = list[i];
      const prev = list[i - 1];
      const up = cur.high - prev.high;
      const down = prev.low - cur.low;
      plus += up > down && up > 0 ? up : 0;
      minus += down > up && down > 0 ? down : 0;
      trSum += Math.max(cur.high - cur.low, Math.abs(cur.high - prev.close), Math.abs(cur.low - prev.close));
    }
    if (!(trSum > 0)) return null;
    const diP = (100 * plus) / trSum;
    const diM = (100 * minus) / trSum;
    const dx = (100 * Math.abs(diP - diM)) / (diP + diM + 1e-9);
    return { adx: dx, diP, diM };
  }

  function vwapApprox(list) {
    let pv = 0;
    let vol = 0;
    const slice = list.slice(-20);
    slice.forEach((b) => {
      const tp = (b.high + b.low + b.close) / 3;
      const v = Math.max(0, b.volume || 0);
      pv += tp * v;
      vol += v;
    });
    if (vol <= 0) {
      const last = list[list.length - 1];
      return (last.high + last.low + last.close) / 3;
    }
    return pv / vol;
  }

  function fvgSweepLite(list) {
    if (list.length < 4) return { bias: 0, note: "need bars" };
    const a = list[list.length - 3];
    const b = list[list.length - 2];
    const c = list[list.length - 1];
    const bullGap = a.high < c.low ? c.low - a.high : 0;
    const bearGap = a.low > c.high ? a.low - c.high : 0;
  const sweepLow = c.low < b.low && c.close > b.low;
    const sweepHigh = c.high > b.high && c.close < b.high;
    let bias = 0;
    if (bullGap > 0 || sweepLow) bias += 1;
    if (bearGap > 0 || sweepHigh) bias -= 1;
    return {
      bias,
      note: sweepLow ? "sweep low" : sweepHigh ? "sweep high" : bullGap > 0 ? "bull FVG" : bearGap > 0 ? "bear FVG" : "none",
    };
  }

  function fisherSoap(vals, len) {
    const slice = vals.slice(-Math.max(len * 3, 30));
    if (slice.length < len + 2) return null;
    const raw = [];
    for (let i = 0; i < slice.length; i += 1) {
      const lo = Math.min(...slice.slice(Math.max(0, i - len + 1), i + 1));
      const hi = Math.max(...slice.slice(Math.max(0, i - len + 1), i + 1));
      const x = hi === lo ? 0 : (2 * ((slice[i] - lo) / (hi - lo)) - 1);
      raw.push(Math.max(-0.999, Math.min(0.999, x)));
    }
    let fish = 0;
    let prev = 0;
    raw.forEach((v) => {
      // v already spans -1..1; keep val inside that range so the log stays finite.
      const val = Math.max(-0.999, Math.min(0.999, 0.33 * v + 0.67 * prev));
      prev = val;
      fish = 0.5 * Math.log((1 + val) / (1 - val)) + 0.5 * fish;
    });
    const soap = rsi(slice, len) || 50;
    return { fisher: fish, soap };
  }

  function mapScore(closes) {
    if (closes.length < 120) return null;
    const e8 = emaSeries(closes, 8);
    const e21 = emaSeries(closes, 21);
    const e55 = emaSeries(closes, 55);
    const i = closes.length - 1;
    const stack =
      (e8[i] > e21[i] ? 1 : -1) + (e21[i] > e55[i] ? 1 : -1) + (closes[i] > e21[i] ? 1 : -1);
    const slope = e21[i] - e21[i - 5];
    return { stack, slope, agree: stack > 0 ? "bull" : stack < 0 ? "bear" : "mixed" };
  }

  function realizedVol(closes, len) {
    if (closes.length < len + 1) return null;
    const rets = [];
    for (let i = closes.length - len; i < closes.length; i += 1) {
      if (closes[i - 1] > 0) rets.push(Math.log(closes[i] / closes[i - 1]));
    }
    if (!rets.length) return null;
    const mean = rets.reduce((a, b) => a + b, 0) / rets.length;
    const varr = rets.reduce((s, r) => s + (r - mean) * (r - mean), 0) / rets.length;
    return Math.sqrt(varr) * Math.sqrt(252);
  }

  function volZScore(closes, shortLen, longLen) {
    if (closes.length < longLen + 5) return null;
    const short = realizedVol(closes, shortLen);
    const history = [];
    for (let end = closes.length - longLen; end < closes.length; end += 1) {
      const sub = closes.slice(0, end + 1);
      const rv = realizedVol(sub, shortLen);
      if (rv != null) history.push(rv);
    }
    if (history.length < 8 || short == null) return null;
    const mean = history.reduce((a, b) => a + b, 0) / history.length;
    const sd = Math.sqrt(history.reduce((s, v) => s + (v - mean) * (v - mean), 0) / history.length) || 1e-9;
    return { rv: short, z: (short - mean) / sd, vrp: short - mean };
  }

  function confluenceFive(list, closes) {
    const price = closes[closes.length - 1];
    const e21 = emaSeries(closes, 21);
    const i = closes.length - 1;
    const emaPts = price > e21[i] ? 1 : price < e21[i] ? -1 : 0;
    const adx = adxLite(list, 14);
    const adxPts = adx && adx.adx >= 22 ? (adx.diP > adx.diM ? 1 : -1) : 0;
    const r = rsi(closes, 14);
    const rsiPts = r == null ? 0 : r > 55 ? 1 : r < 45 ? -1 : 0;
    const vw = vwapApprox(list);
    const vwapPts = price > vw ? 1 : price < vw ? -1 : 0;
    const fvg = fvgSweepLite(list);
    const fvgPts = fvg.bias;
    const score = emaPts + adxPts + rsiPts + vwapPts + fvgPts;
    return {
      score,
      max: 5,
      parts: { ema: emaPts, adx: adxPts, rsi: rsiPts, vwap: vwapPts, fvg: fvgPts },
      adx,
      rsi: r,
      vwap: vw,
      fvg,
    };
  }

  function expectedMove(price, atrVal) {
    if (!(price > 0) || !(atrVal > 0)) return null;
    const move = atrVal * Math.sqrt(30 / 21);
    return { low: price - move, high: price + move, pct: (move / price) * 100 };
  }

  function strikeStep(price) {
    if (price >= 200) return 5;
    if (price >= 50) return 1;
    return 0.5;
  }

  function roundStrike(price, bias) {
    const step = strikeStep(price);
    const base = Math.round(price / step) * step;
    if (bias === "up") return base + step;
    if (bias === "down") return base - step;
    return base;
  }

  function adviseStrikes(sym, price, em, strat, conf) {
    const step = strikeStep(price);
    const atm = roundStrike(price, "flat");
    const bias = conf && conf.score > 0 ? "bull" : conf && conf.score < 0 ? "bear" : "flat";
    if (!em) return sym + " · waiting on ATR for expected-move strikes.";
    const lines = [];
    lines.push(sym + " · last " + price.toFixed(2) + " · EM ±" + em.pct.toFixed(1) + "% (" + em.low.toFixed(2) + "–" + em.high.toFixed(2) + ")");
    if (strat === "LONG_CALL" || strat === "LONG_PUT") {
      const k = bias === "bull" ? atm : bias === "bear" ? atm + step : atm;
      lines.push("Long " + (strat === "LONG_CALL" ? "call" : "put") + " near " + k.toFixed(2) + " · paper research · DRY_RUN");
    } else if (strat === "PUT_CREDIT_SPREAD") {
      const short = roundStrike(em.low, "down");
      lines.push("Sell put near " + short.toFixed(2) + " · buy put " + (short - 5 * step).toFixed(2) + " · credit spread (paper)");
    } else if (strat === "CALL_CREDIT_SPREAD") {
      const short = roundStrike(em.high, "up");
      lines.push("Sell call near " + short.toFixed(2) + " · buy call " + (short + 5 * step).toFixed(2) + " · credit spread (paper)");
    } else if (strat === "CALL_BUTTERFLY") {
      const body = roundStrike(price, "flat");
      lines.push("Call fly body " + body.toFixed(2) + " · wings ±" + (3 * step).toFixed(2) + " · neutral paper template");
    }
    return lines.join(" · ");
  }

  function stratVerdict(strat, conf, map, vol) {
    let label = "RED";
    let why = "Confluence weak";
    const bullish = conf.score >= 2 || (map && map.agree === "bull");
    const bearish = conf.score <= -2 || (map && map.agree === "bear");
    const neutral = !bullish && !bearish;
    if (strat === "LONG_CALL") {
      label = bullish ? "GREEN" : "RED";
      why = bullish ? "Trend + confluence support long call" : "No bull stack";
    } else if (strat === "LONG_PUT") {
      label = bearish ? "GREEN" : "RED";
      why = bearish ? "Bear MAP / SOAP agrees" : "No bear stack";
    } else if (strat === "PUT_CREDIT_SPREAD") {
      label = bullish || neutral ? "GREEN" : "RED";
      why = "Sell put credit when tape not bearish";
    } else if (strat === "CALL_CREDIT_SPREAD") {
      label = bearish || neutral ? "GREEN" : "RED";
      why = "Sell call credit when tape not bullish";
    } else if (strat === "CALL_BUTTERFLY") {
      label = neutral && vol && vol.z != null && vol.z < 0 ? "GREEN" : "RED";
      why = "Fly works when vol compressed & range-bound";
    }
    return { strat, label, why, dryRun: DRY_RUN };
  }

  async function fetchDaily(sym) {
    const fn = typeof root.fetchFrameBars === "function" ? root.fetchFrameBars : null;
    if (!fn) return null;
    try {
      const bars = await fn(sym, "1D");
      return bars && bars.length ? bars : null;
    } catch (error) {
      return null;
    }
  }

  function readSymbol() {
    const el = $("opt-desk-symbol");
    const v = el && el.value ? String(el.value).trim().toUpperCase() : "";
    return v || deskState.symbol;
  }

  async function analyzeSymbol(sym) {
    const bars = await fetchDaily(sym);
    if (!bars) {
      return {
        ready: false,
        sym,
        why: "No closed daily bars — desk stays WAIT (no invented prices).",
      };
    }
    const list = closedDaily(bars);
    const cls = closes(list);
    if (cls.length < 60) {
      return { ready: false, sym, why: "Need more closed dailies for MAP/SOAP." };
    }
    const price = cls[cls.length - 1];
    const map = mapScore(cls);
    const fish = fisherSoap(cls, 14);
    const conf = confluenceFive(list, cls);
    const atrVal = atr(list, 14);
    const em = expectedMove(price, atrVal);
    const vol = volZScore(cls, 10, 60);
    const rows = STRATS.map((strat) => {
      const verdict = stratVerdict(strat, conf, map, vol);
      return Object.assign({ strikes: adviseStrikes(sym, price, em, strat, conf) }, verdict);
    });
    return {
      ready: true,
      sym,
      price,
      map,
      fish,
      conf,
      em,
      vol,
      rows,
      hud: adviseStrikes(sym, price, em, rows.find((r) => r.label === "GREEN")?.strat || "LONG_CALL", conf),
    };
  }

  function paintBoard(box, data) {
    if (!box) return;
    if (!data || !data.ready) {
      box.innerHTML =
        '<p class="muted">' +
        escapeHtml((data && data.why) || "Press Run or change symbol — paper options research only.") +
        "</p>";
      return;
    }
    box.innerHTML =
      '<p><strong>' +
      escapeHtml(data.sym) +
      "</strong> · " +
      data.price.toFixed(2) +
      " · MAP " +
      escapeHtml((data.map && data.map.agree) || "—") +
      " · Fisher " +
      (data.fish && Number.isFinite(data.fish.fisher) ? data.fish.fisher.toFixed(2) : "—") +
      " · SOAP RSI " +
      (data.fish ? data.fish.soap.toFixed(1) : "—") +
      "</p>" +
      "<p>Confluence " +
      data.conf.score +
      "/" +
      data.conf.max +
      " · VRP z " +
      (data.vol ? data.vol.z.toFixed(2) : "—") +
      " · <span class=\"muted\">DRY_RUN · Live locked</span></p>" +
      "<p class=\"muted\">" +
      escapeHtml(data.hud) +
      "</p>";
  }

  function paintRows(body, data) {
    if (!body) return;
    if (!data || !data.ready) {
      body.innerHTML = "";
      return;
    }
    body.innerHTML = data.rows
      .map(
        (r) => {
          const rank = Number(r.rank) || 0;
          const circle = rank >= 1 && rank <= 3 ? '<span class="trade-rank r' + rank + '" title="Rank ' + rank + '">' + rank + "</span>" : "";
          const openOnSell = r.strat === "PUT_CREDIT_SPREAD" || r.strat === "CALL_CREDIT_SPREAD";
          const buyBtn =
            '<span class="trade-rank-wrap">' +
            (openOnSell ? "" : circle) +
            '<button type="button" class="opt-buy" data-opt-structure="' +
            escapeHtml(r.strat) +
            '" data-opt-side="buy">Buy</button></span>';
          const sellBtn =
            r.strat === "CALL_BUTTERFLY"
              ? '<span class="muted">Buy only</span>'
              : '<span class="trade-rank-wrap">' +
                (openOnSell ? circle : "") +
                '<button type="button" class="opt-sell" data-opt-structure="' +
                escapeHtml(r.strat) +
                '" data-opt-side="sell">Sell</button></span>';
          return (
            "<tr><td>" +
            r.strat +
            '</td><td class="' +
            (r.label === "GREEN" ? "buy" : "sell") +
            '">' +
            r.label +
            "</td><td>" +
            buyBtn +
            "</td><td>" +
            sellBtn +
            '</td><td class="muted">' +
            escapeHtml(r.strikes) +
            "</td><td>" +
            escapeHtml(r.why) +
            "</td></tr>"
          );
        }
      )
      .join("");
  }

  async function rankDeskRows(data) {
    if (!data || !data.ready || !data.rows) return data;
    const names = data.rows.map((row) => row.strat);
    const picks = await Promise.all(
      names.map(async (name) => {
        try {
          const response = await fetch("/api/options/structure?symbol=" + encodeURIComponent(data.sym) + "&structure=" + encodeURIComponent(name));
          return await response.json();
        } catch (error) {
          return { ok: false, structure: name };
        }
      })
    );
    data.chainOk = picks.some((pick) => pick && pick.ok);
    const ranked = picks
      .filter((pick) => pick && pick.ok)
      .sort((a, b) => (Number(b.score) || -1) - (Number(a.score) || -1))
      .slice(0, 3);
    if (!ranked.length) {
      const bullish = !!(data.map && data.map.agree === "bull") || !!(data.conf && data.conf.score >= 2 && !(data.map && data.map.agree === "bear"));
      const bearish = !!(data.map && data.map.agree === "bear") || !!(data.conf && data.conf.score <= -2);
      const order = bullish
        ? ["LONG_CALL", "PUT_CREDIT_SPREAD", "CALL_BUTTERFLY", "CALL_CREDIT_SPREAD", "LONG_PUT"]
        : bearish
          ? ["LONG_PUT", "CALL_CREDIT_SPREAD", "CALL_BUTTERFLY", "PUT_CREDIT_SPREAD", "LONG_CALL"]
          : ["CALL_BUTTERFLY", "PUT_CREDIT_SPREAD", "CALL_CREDIT_SPREAD", "LONG_CALL", "LONG_PUT"];
      order.forEach((name) => {
        const row = data.rows.find((item) => item.strat === name && item.label === "GREEN");
        if (row && ranked.length < 3) ranked.push({ structure: name, desk: true });
      });
    }
    data.rows.forEach((row) => {
      row.rank = 0;
      const hit = ranked.findIndex((pick) => pick.structure === row.strat);
      if (hit >= 0) row.rank = hit + 1;
      const pick = picks.find((item) => item && item.structure === row.strat && item.ok);
      if (pick && pick.expiration) {
        row.strikes =
          (row.strikes || "") +
          " · best expiry " +
          pick.expiration +
          (pick.dte != null ? " · " + pick.dte + " DTE" : "") +
          (pick.strike != null ? " · strike " + pick.strike : "");
      }
    });
    return data;
  }

  function paintNote(note, data) {
    if (!note) return;
    note.textContent =
      data && data.ready
        ? "Circle 1 is the best trade. Circle 2 and 3 are next. A Schwab score replaces the desk rank when the chain is readable. Butterflies are buy only."
        : "Live locked · paper research only · load daily bars via fetchFrameBars.";
  }

  async function runOptionsDesk() {
    if (deskState.busy) return deskState.last;
    deskState.busy = true;
    const sym = readSymbol();
    deskState.symbol = sym;
    try {
      const data = await rankDeskRows(await analyzeSymbol(sym));
      deskState.last = data;
      paintBoard($("opt-desk-board"), data);
      paintRows($("opt-desk-rows"), data);
      paintNote($("opt-desk-note"), data);
      return data;
    } finally {
      deskState.busy = false;
    }
  }

  function bindOptionsDeskUi() {
    if (deskState.bound) return;
    deskState.bound = true;
    const symEl = $("opt-desk-symbol");
    if (symEl && !symEl.value) symEl.value = deskState.symbol;
    const runBtn = $("opt-desk-run");
    if (runBtn) runBtn.addEventListener("click", () => runOptionsDesk());
    const rows = $("opt-desk-rows");
    if (rows && !rows._tradeBound) {
      rows._tradeBound = true;
      rows.addEventListener("click", (event) => {
        const button = event.target && event.target.closest ? event.target.closest("[data-opt-structure]") : null;
        if (!button) return;
        const structure = button.getAttribute("data-opt-structure");
        const side = button.getAttribute("data-opt-side") || "buy";
        if (structure === "CALL_BUTTERFLY" && side !== "buy") return;
        if (typeof root.PaperOptionStructure === "function") {
          root.PaperOptionStructure({ symbol: readSymbol(), structure: structure, side: side });
        }
      });
    }
    if (symEl) {
      symEl.addEventListener("change", () => runOptionsDesk());
      symEl.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter") runOptionsDesk();
      });
    }
  }

  root.PaperOptionsDesk = {
    DRY_RUN,
    STRATS,
    runOptionsDesk,
    bindOptionsDeskUi,
    analyzeSymbol,
    confluenceFive,
    mapScore,
    fisherSoap,
    expectedMove,
    stratVerdict,
    state: deskState,
  };
})(typeof globalThis !== "undefined" ? globalThis : window);