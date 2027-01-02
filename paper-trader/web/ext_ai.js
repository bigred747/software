/* AI desk surfaces. Closed-bar reads from /api/ai only. Anything missing shows AI UNREAD. */
(function (root) {
  "use strict";

  const UNREAD = "AI UNREAD";
  const BULL = "BULL_TREND";
  const CHOP = "HIGH_VOL_CHOP";
  const BEAR = "BEAR_LIQUIDATION";
  const REGIMES = [BULL, CHOP, BEAR];
  const SHORT = { BULL_TREND: "BULL", HIGH_VOL_CHOP: "CHOP", BEAR_LIQUIDATION: "BEAR" };
  const REGIME_NUM = { BULL_TREND: 1, HIGH_VOL_CHOP: 0, BEAR_LIQUIDATION: -1 };
  const GATES = [["hmm", "HMM"], ["gbm", "GBM"], ["meta", "Meta"], ["edge", "Edge"], ["tide", "Tide"], ["risk", "Risk"], ["breaker", "Breaker"]];
  const FRAMES = ["39m", "78m", "195m", "1D", "1W"];
  const STAMP_KEYS = ["hmm_regime", "gbm_win_prob", "meta_confidence", "ppo_size_mult", "feature_hash"];
  const GBM_MIN = 58;
  const GBM_STRONG = 65;
  const PRECISION_BONUS = 12;
  const PSI_MAX = 0.25;
  const LATENCY_MAX = 50;
  const TTL = 120000;
  const TRAIN_TTL = 15000;
  const MAX_TRAIN_POLLS = 24;
  const BATCH = 20;
  const LIST_CAP = 20;

  // ---------- pure helpers ----------
  function num(value) {
    if (value === null || value === undefined || value === "" || typeof value === "boolean") return null;
    const n = Number(value);
    return Number.isFinite(n) ? n : null;
  }
  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
  function sym(value) { return String(value || "").trim().toUpperCase(); }
  function day(value) { return String(value || "").slice(0, 10); }
  function regimeOf(value) {
    const text = String(value == null ? "" : value).toUpperCase();
    if (REGIME_NUM[text] !== undefined) return text;
    if (value === 1 || text === "1" || text === "BULL") return BULL;
    if (value === -1 || text === "-1" || text === "BEAR") return BEAR;
    if (value === 0 || text === "0" || text === "CHOP") return CHOP;
    return "";
  }
  function truthy(value) { return value === true || value === 1 || value === "1" || /^(pass|true|yes)$/i.test(String(value)); }
  function fixed(value, places) { const n = num(value); return n === null ? "—" : n.toFixed(places == null ? 2 : places); }
  function pct(value) { const n = num(value); return n === null ? "—" : Math.round(n) + "%"; }
  function signed(value, places) { const n = num(value); return n === null ? "—" : (n > 0 ? "+" : "") + n.toFixed(places || 0); }
  function mult(value) { const n = num(value); return n === null ? "—" : n.toFixed(2) + "×"; }
  function price(value) {
    const n = num(value);
    if (n === null) return "—";
    const a = Math.abs(n);
    return n.toFixed(a >= 10 || a === 0 ? 2 : a >= 0.1 ? 4 : 6);
  }
  function money(value) {
    const n = num(value);
    return n === null ? "—" : (n < 0 ? "-$" : "$") + Math.abs(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }
  function shortRegime(value) { return SHORT[regimeOf(value)] || UNREAD; }
  function tone(value) { const r = regimeOf(value); return r === BULL ? "up" : r === BEAR ? "down" : r === CHOP ? "warn" : "unread"; }

  function unreadSignal(symbol, reason) {
    return { symbol: sym(symbol), status: "UNREAD", model_state: "UNREAD", is_closed_bar: false, hmm_regime: null, gbm_win_prob: null, meta_pass: false, consensus: false, reason: reason || "No AI read yet." };
  }
  function isRead(s) {
    return !!(s && s.status === "LOCKED" && s.is_closed_bar !== false && regimeOf(s.hmm_regime) && num(s.gbm_win_prob) !== null);
  }
  function metaPass(s) { return isRead(s) && s.meta_pass === true; }
  function metaText(s) {
    if (!isRead(s)) return UNREAD;
    const conf = num(s.meta_confidence);
    return (metaPass(s) ? "PASS" : "BLOCK") + (conf === null ? "" : " " + pct(conf));
  }
  function why(s) {
    if (!s) return "";
    if (s.reason) return String(s.reason);
    if (Array.isArray(s.rationale) && s.rationale.length) return String(s.rationale[0]);
    return "";
  }
  function unreadLine(s) {
    const state_ = s && s.model_state && s.model_state !== "UNREAD" ? " (" + s.model_state + ")" : "";
    const reason = why(s);
    return UNREAD + state_ + (reason ? " · " + reason : "");
  }
  function summary(s) {
    return isRead(s) ? s.hmm_regime + " · GBM " + pct(s.gbm_win_prob) + " · Meta " + metaText(s) : unreadLine(s);
  }
  function chipText(s) { return isRead(s) ? "AI " + pct(s.gbm_win_prob) + " · " + shortRegime(s.hmm_regime) : UNREAD; }

  function consensusOk(s) {
    return isRead(s) && s.consensus === true && s.edge_fire === true && regimeOf(s.hmm_regime) !== BEAR &&
      num(s.gbm_win_prob) >= GBM_MIN && metaPass(s) && s.model_state !== "SHADOW_ADVISORY_ONLY";
  }
  function latchOk(s) {
    return isRead(s) && s.edge_fire === true && regimeOf(s.hmm_regime) === BULL && num(s.gbm_win_prob) >= GBM_STRONG &&
      metaPass(s) && s.consensus !== false && s.model_state !== "SHADOW_ADVISORY_ONLY";
  }
  function precisionBonus(s) { return metaPass(s) && num(s.gbm_win_prob) >= GBM_STRONG ? PRECISION_BONUS : 0; }
  function boostPrecision(base, s) {
    const n = num(base);
    if (n === null) return base;
    const bonus = precisionBonus(s);
    return bonus ? Math.min(100, n + bonus) : n;
  }

  function probMap(map, short) {
    if (!map || typeof map !== "object") return UNREAD;
    const parts = REGIMES.filter((r) => num(map[r]) !== null).map((r) => (short ? SHORT[r] : r) + " " + pct(map[r]));
    return parts.length ? parts.join(" · ") : UNREAD;
  }

  function feature(s, patterns) {
    const f = isRead(s) && s.features && typeof s.features === "object" ? s.features : null;
    if (!f) return null;
    const keys = Object.keys(f);
    for (const pattern of patterns) {
      const key = keys.find((k) => pattern.test(k) && f[k] !== null && f[k] !== undefined);
      if (key) return typeof f[key] === "boolean" ? (f[key] ? 1 : 0) : num(f[key]);
    }
    return null;
  }
  const FEATURES = {
    rvol: [/^rvol$/i, /rvol|rel_?vol|relative_vol/i],
    volz: [/^(vol|volume)_?z(_?score)?$/i, /(vol|volume).*z|z.*(vol|volume)/i],
    cvd: [/^cvd_slope$/i, /cvd|delta_slope|cum.*delta/i],
    big: [/^big_?print/i, /big_?print|initiative/i],
    ice: [/^iceberg/i, /iceberg|absorption/i],
  };
  function featText(s, key, places) {
    const v = feature(s, FEATURES[key]);
    return v === null ? UNREAD : v.toFixed(places == null ? 2 : places);
  }

  function cleanHistory(rows) {
    return (Array.isArray(rows) ? rows : [])
      .filter((r) => r && r.date)
      .map((r) => ({ date: day(r.date), regime: regimeOf(r.regime != null ? r.regime : r.hmm_regime), prob: num(r.prob != null ? r.prob : r.gbm_win_prob), meta: truthy(r.meta != null ? r.meta : r.meta_pass), fire: truthy(r.fire != null ? r.fire : r.edge_fire) }))
      .filter((r) => r.regime && r.prob !== null)
      .sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0));
  }
  function historyMap(rows) { return new Map((rows || []).map((r) => [r.date, r])); }
  function rowPasses(r) { return !!r && r.regime !== BEAR && r.prob >= GBM_MIN && r.meta; }
  function rowEnters(r) { return rowPasses(r) && r.fire; }

  // Squeeze: Edge Fire first, then release / unread / fakeout tiers, then the desk order.
  function squeezeTier(s) {
    const p = isRead(s) ? num(s.lstm_breakout_prob) : null;
    if (p === null) return 1;
    return p >= 60 ? 2 : p < 40 ? 0 : 1;
  }
  function rankSqueeze(rows, lookup) {
    return (rows || []).slice().sort((a, b) =>
      Number(!!b.edgeFire) - Number(!!a.edgeFire) ||
      squeezeTier(lookup(b.symbol)) - squeezeTier(lookup(a.symbol)) ||
      b.score - a.score || ((b.read && b.read.dots) || 0) - ((a.read && a.read.dots) || 0));
  }

  // Rank Board / Scout: only ever more cautious.
  function cautionBias(d, s) {
    if (!d || !isRead(s)) return d;
    const r = regimeOf(s.hmm_regime);
    const text = String(d.bias || "");
    if (/flat|tide|defensive/i.test(text)) return d;
    if (r === BEAR && /swing|day/i.test(text)) return Object.assign({}, d, { bias: "Stay flat · AI", why: "AI caution: SPY HMM " + BEAR + " (desk read " + text + "). " + (d.why || "") });
    if (r === CHOP && /swing/i.test(text)) return Object.assign({}, d, { bias: "Day trades · AI", why: "AI caution: SPY HMM " + CHOP + " (desk read " + text + "). " + (d.why || "") });
    return d;
  }
  function cautionNight(n, s) {
    if (!n || n.flat || !isRead(s) || regimeOf(s.hmm_regime) === BULL) return n;
    return Object.assign({}, n, { flat: true, label: "Stay flat overnight · AI", why: "AI caution: SPY HMM " + s.hmm_regime + ". " + (n.why || "") });
  }
  function alignment(kind, item, s) {
    if (!isRead(s)) return "HMM alignment · " + unreadLine(s);
    const r = regimeOf(s.hmm_regime);
    const head = "HMM alignment · SPY " + r + " · ";
    if (!item || (kind === "tide" && !item.ready)) return head + "waiting for the desk read";
    if (kind === "tide") {
      if (item.on) return head + (r === BULL ? "disagrees; Tide stays ON (AI cannot relax it)" : "aligned; Tide stays ON");
      if (r === BEAR) return head + "AI CAUTION: bear regime while Tide is off. Treat new longs as Tide-on";
      if (r === CHOP) return head + "AI caution: chop while Tide is off. Size down";
      return head + "aligned with Tide off";
    }
    if (kind === "night") {
      if (item.flat) return head + (r === BULL ? "disagrees; stays flat (AI cannot relax it)" : "aligned; flat overnight");
      return head + (r === BULL ? "aligned" : "AI caution: stay flat overnight");
    }
    const text = String(item.bias || "");
    const flat = /flat|tide|defensive/i.test(text);
    const next = cautionBias(item, s);
    if (next !== item) return head + "AI caution: " + text + " → " + next.bias;
    if (flat) return head + (r === BULL ? "disagrees; stays flat (AI cannot relax it)" : "aligned");
    return head + (r === BULL ? "aligned" : "desk read kept");
  }

  // Forecaster blend.
  function roundPx(close, v) {
    if (close >= 1000 || v >= 1000) return Math.round(v);
    if (close >= 100 || v >= 100) return Math.round(v * 10) / 10;
    return Math.round(v * 100) / 100;
  }
  function blendBand(band, close, score, cap) {
    if (!band || num(band.basePct) === null) return band;
    const shift = (clamp(score, -100, 100) / 100) * cap;
    const basePct = band.basePct + shift;
    const bullPct = Math.max(basePct, band.bullPct + shift);
    const bearPct = Math.max(-0.95, Math.min(basePct, band.bearPct + shift));
    return Object.assign({}, band, { basePct, bullPct, bearPct, base: roundPx(close, close * (1 + basePct)), bull: roundPx(close, close * (1 + bullPct)), bear: roundPx(close, close * (1 + bearPct)), aiShift: shift });
  }
  const FORECAST_RULE = "AI blend: LSTM score / 100 × 3 points on the 63-day band and × 1.5 points on the 252-day band shifts base, bull and bear. Confidence moves up to ±8 with LSTM agreement, kept within 5–92.";
  function blendForecast(read, s) {
    const score = isRead(s) ? num(s.lstm_seq_score) : null;
    const close = read && num(read.close);
    if (!read || !read.ready || score === null || !(close > 0) || !read.near) return read;
    const near = blendBand(read.near, close, score, 0.03);
    const far = blendBand(read.far, close, score, 0.015);
    const dir = Math.sign(read.near.basePct || 0);
    const delta = Math.round(8 * (clamp(score, -100, 100) / 100) * dir);
    const confidence = clamp(Math.round(Number(read.confidence) + delta), 5, 92);
    const tag = "AI LSTM " + signed(score) + " → 63d " + signed(near.aiShift * 100, 1) + " pts, confidence " + signed(confidence - read.confidence) + " (desk " + read.confidence + ")";
    return Object.assign({}, read, {
      near, far, confidence, aiBlended: true, aiDesk: read,
      confidenceWhy: tag + " · " + (read.confidenceWhy || ""),
      why: "AI-blended 63d call · last " + read.close + " · base " + near.base + " · bull " + near.bull + " · bear " + near.bear + " · confidence " + confidence + "/100. Desk base was " + read.near.base + ". Not a crystal ball. Edge still gates buys. Paper only.",
      assumptions: (read.assumptions || []).concat([FORECAST_RULE]),
    });
  }

  // Internals: weight 10 folded into the same earned / available ratio.
  function blendInternals(base, s) {
    if (!base || !Array.isArray(base.parts)) return base;
    const name = "HMM Broad Market Regime";
    if (!isRead(s)) return Object.assign({}, base, { missing: (base.missing || []).concat([name]) });
    const r = regimeOf(s.hmm_regime);
    const says = r === BULL ? "good" : r === BEAR ? "bad" : "neutral";
    const parts = base.parts.concat([{ id: "ai_hmm", name, weight: 10, says, points: says === "good" ? 10 : says === "neutral" ? 5 : 0, text: "SPY HMM " + r + (s.bar_date ? " on the " + day(s.bar_date) + " close" : "") + " (weight 10, normalized to 100)." }]);
    const total = parts.reduce((a, p) => a + p.weight, 0);
    const earned = parts.reduce((a, p) => a + p.points, 0);
    const score = Math.round((earned / total) * 100);
    // Readiness stays on the real market gauges.
    const ready = !!base.ready;
    const label = !ready ? "Unknown" : score >= 65 ? "Supportive" : score >= 40 ? "Mixed" : "Defensive";
    return Object.assign({}, base, { parts, score, label, ready, coverage: base.coverage });
  }

  // AI Ensemble Meta replay over history rows.
  function atrAt(bars, i) {
    if (i < 14) return null;
    let sum = 0;
    for (let k = i - 13; k <= i; k += 1) {
      const b = bars[k], p = bars[k - 1].close;
      sum += Math.max(b.high - b.low, Math.abs(b.high - p), Math.abs(b.low - p));
    }
    return sum / 14;
  }
  function replayEnsemble(bars, rows) {
    const map = historyMap(rows);
    const list = bars || [];
    const start = list.findIndex((b) => map.has(day(b.date)));
    if (start < 0) return null;
    const log = [];
    let open = null, pending = null;
    const exitWhy = (r, held) => (r && r.regime === BEAR ? "HMM bear" : held >= 10 ? "10-bar timeout" : "");
    const closeAt = (i, px, reason) => { log.push({ entryDate: open.date, exitDate: list[i].date, entry: open.entry, exit: px, pct: px / open.entry - 1, why: reason }); open = null; };
    for (let i = start; i < list.length; i += 1) {
      const b = list[i];
      if (pending && pending.side === "buy" && !open) open = { entry: b.open, date: b.date, i, stop: b.open - 1.5 * pending.atr, target: b.open + 3 * pending.atr };
      else if (pending && pending.side === "sell" && open) closeAt(i, b.open, pending.why);
      pending = null;
      if (open) {
        if (b.low <= open.stop) closeAt(i, Math.min(b.open, open.stop), "1.5 ATR stop");
        else if (b.high >= open.target) closeAt(i, Math.max(b.open, open.target), "3 ATR target");
      }
      const r = map.get(day(b.date));
      if (open) {
        const w = exitWhy(r, i - open.i + 1);
        if (w) pending = { side: "sell", why: w };
      } else if (rowEnters(r)) {
        const atr = atrAt(list, i);
        if (atr > 0) pending = { side: "buy", atr };
      }
    }
    const stats = (trades) => {
      let wins = 0, gw = 0, gl = 0, g = 1, worst = 0;
      trades.forEach((t) => { if (t.pct > 0) { wins += 1; gw += t.pct; } else gl -= t.pct; g *= 1 + t.pct; worst = Math.min(worst, t.pct); });
      return { trades: trades.length, wins, winRate: trades.length ? wins / trades.length : 0, total: g - 1, worst, profitFactor: gl > 0 ? gw / gl : gw > 0 ? Infinity : null };
    };
    const book = stats(log);
    const last = list[list.length - 1].close;
    const openPct = open ? last / open.entry - 1 : null;
    return Object.assign(book, {
      id: "aimeta", name: "AI Ensemble Meta", who: "AI desk", ready: true,
      call: pending ? pending.side.toUpperCase() : open ? "HOLD" : "WAIT",
      total: (1 + book.total) * (open ? 1 + openPct : 1) - 1,
      hold: last / list[start].open - 1, recent: stats(log.slice(-8)), log, openSince: open ? open.date : null,
    });
  }
  // Per-strategy AI columns from the history row on the signal bar before each entry.
  function strategyAi(row, bars, rows) {
    const map = historyMap(rows);
    const index = new Map((bars || []).map((b, i) => [day(b.date), i]));
    const dates = ((row && row.log) || []).map((t) => t.entryDate).concat(row && row.openSince ? [row.openSince] : []);
    const hits = dates.map((d) => { const i = index.get(day(d)); return i > 0 ? map.get(day(bars[i - 1].date)) : null; }).filter(Boolean);
    if (!hits.length) return null;
    return { prob: hits.reduce((a, r) => a + r.prob, 0) / hits.length, passed: hits.filter((r) => r.meta).length, seen: hits.length };
  }

  function stampOf(obj) {
    if (!obj || typeof obj !== "object") return null;
    const sources = [obj, obj.ai, obj.ai_stamp, obj.fill_stamp, obj.ai_fill, obj.stamp, obj.meta];
    for (const src of sources) {
      if (src && typeof src === "object" && STAMP_KEYS.some((k) => src[k] !== null && src[k] !== undefined && src[k] !== "")) return src;
    }
    return null;
  }

  function studySeries(bars, rows, forming) {
    const map = historyMap(rows);
    const out = { ai_prob: [], ai_regime: [], ai_meta: [] };
    (bars || []).forEach((b, i) => {
      const r = forming && i === bars.length - 1 ? null : map.get(day(b.date));
      out.ai_prob.push(r ? r.prob : null);
      out.ai_regime.push(r ? REGIME_NUM[r.regime] : null);
      out.ai_meta.push(r ? (r.meta ? 1 : 0) : null);
    });
    return out;
  }

  // ---------- client ----------
  const cache = new Map(); // SYM -> {signal, at, tries}
  const hist = new Map();
  const frameCache = new Map();
  const listeners = new Set();
  const queued = new Map();
  let flushTimer = 0;
  let offlineReason = "";
  let status = null;
  let statusSym = "";
  let statusAt = 0;
  let statusBusy = false;
  let trainPolls = 0;
  let aiAuto = false;
  let halted = false;
  let haltRegime = "";
  const acted = new Set();
  let ordering = false;

  const desk = typeof state !== "undefined" ? state : null;
  function available() {
    if (offlineReason) return false;
    if (root.PAPER_CATALOG || (desk && desk.offline) || (root.location && root.location.protocol === "file:")) return false;
    return typeof root.fetch === "function";
  }
  function offReason() { return offlineReason || "AI runs on the computer desk."; }

  async function api(path, body) {
    if (!available()) throw new Error(offReason());
    const opts = body === undefined ? { cache: "no-store" } : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
    const res = await root.fetch("/api/ai/" + path, opts);
    let data = null;
    try { data = await res.json(); } catch (e) { data = null; }
    if (res.status === 404 && (!data || data.error === "Not found")) {
      offlineReason = "AI service is not running on this desk.";
      emit([]);
      throw new Error(offlineReason);
    }
    if (!res.ok || !data) throw new Error((data && (data.error || data.detail || data.reason)) || "AI desk did not answer.");
    return data;
  }
  function q(symbol) { return "?symbol=" + encodeURIComponent(sym(symbol)); }

  function get(symbol) {
    const key = sym(symbol);
    if (!available()) return unreadSignal(key, offReason());
    const hit = cache.get(key);
    return hit ? hit.signal : unreadSignal(key);
  }
  function store(symbol, signal) {
    const key = sym(symbol);
    const prev = cache.get(key);
    const next = signal && typeof signal === "object" ? Object.assign({ symbol: key }, signal) : unreadSignal(key, "No AI read returned.");
    if (!isRead(next) && /queue is full/i.test(next.reason || "")) next.model_state = "TRAINING";
    const training = next.model_state === "TRAINING";
    cache.set(key, { signal: next, at: Date.now(), tries: training ? ((prev && prev.tries) || 0) + 1 : 0 });
  }
  function stale(key) {
    const hit = cache.get(key);
    if (!hit) return true;
    const age = Date.now() - hit.at;
    if (hit.signal.model_state === "TRAINING") return age > (hit.tries < MAX_TRAIN_POLLS ? TRAIN_TTL : TTL * 5);
    return age > TTL;
  }
  function emit(symbols) {
    listeners.forEach((fn) => { try { fn(symbols); } catch (e) { console.error("PaperAI", e); } });
  }
  function onChange(fn) {
    if (typeof fn !== "function") return () => {};
    listeners.add(fn);
    return () => listeners.delete(fn);
  }
  function request(symbols) {
    const list = Array.from(new Set((Array.isArray(symbols) ? symbols : [symbols]).map(sym).filter(Boolean)));
    const waits = [];
    if (available()) {
      list.forEach((key) => {
        if (!queued.has(key) && stale(key)) {
          let done;
          const p = new Promise((r) => { done = r; });
          queued.set(key, { p, done, sent: false });
        }
        if (queued.has(key)) waits.push(queued.get(key).p);
      });
      if (waits.length && !flushTimer) flushTimer = setTimeout(flush, 60);
    }
    return Promise.all(waits).then(() => { const out = {}; list.forEach((k) => { out[k] = get(k); }); return out; });
  }
  async function flush() {
    const keys = Array.from(queued.keys()).filter((k) => !queued.get(k).sent).slice(0, BATCH);
    if (!keys.length) { flushTimer = 0; return; }
    keys.forEach((k) => { queued.get(k).sent = true; });
    try {
      const data = await api("batch", { symbols: keys });
      const signals = data.signals || {};
      keys.forEach((k) => store(k, signals[k]));
    } catch (e) {
      keys.forEach((k) => store(k, unreadSignal(k, e.message)));
    }
    keys.forEach((k) => { const w = queued.get(k); queued.delete(k); w.done(); });
    emit(keys);
    flushTimer = queued.size ? setTimeout(flush, 400) : 0;
  }
  function want(symbols) { if (available()) request(symbols); }

  function cachedRows(path, store_, symbol, clean) {
    const key = sym(symbol);
    if (!key || !available()) return Promise.resolve([]);
    const hit = store_.get(key);
    const pending = hit && hit.rows.some((r) => r && r.status === "TRAINING");
    if (hit && (hit.busy || Date.now() - hit.at < (pending ? TRAIN_TTL : hit.rows.length ? TTL * 2 : TTL / 2))) return hit.p;
    const entry = { rows: hit ? hit.rows : [], at: 0, busy: true, p: null, error: "" };
    entry.p = api(path + q(key)).then((d) => { entry.rows = clean(d.rows); }).catch((e) => { entry.error = e.message; entry.rows = []; })
      .then(() => {
        entry.busy = false; entry.at = Date.now();
        const changed = !hit || JSON.stringify(hit.rows) !== JSON.stringify(entry.rows) || hit.error !== entry.error;
        if (entry.rows.some((r) => r && r.status === "TRAINING")) setTimeout(schedule, TRAIN_TTL + 200);
        if (changed) { if (path === "history") onHistory(key); emit([key]); }
        return entry.rows;
      });
    store_.set(key, entry);
    return entry.p;
  }
  function history(symbol) { return cachedRows("history", hist, symbol, cleanHistory); }
  function histRows(symbol) { const h = hist.get(sym(symbol)); return h ? h.rows : []; }
  function frames(symbol) { return cachedRows("frames", frameCache, symbol, (r) => (Array.isArray(r) ? r : [])); }

  const core = { isRead, consensusOk, latchOk, boostPrecision, rankSqueeze, squeezeTier, cautionBias, cautionNight, alignment, blendForecast, blendInternals, replayEnsemble, strategyAi, stampOf, studySeries, cleanHistory, feature };
  const PaperAI = { get, request, history, onChange, core };
  root.PaperAI = PaperAI;

  if (typeof document === "undefined" || !desk || typeof render !== "function") return;

  // ---------- DOM helpers ----------
  const $id = (id) => document.getElementById(id);
  function el(tag, cls, text, id) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    if (id) n.id = id;
    return n;
  }
  function setText(n, text, cls) {
    if (!n) return;
    if (n.textContent !== text) n.textContent = text;
    if (cls !== undefined && n.className !== cls) n.className = cls;
  }
  function button(text, fn, cls, id) {
    const b = el("button", cls || "quiet", text, id);
    b.type = "button";
    b.addEventListener("click", fn);
    return b;
  }
  function place(anchor, where, node) { if (anchor) anchor.insertAdjacentElement(where, node); return node; }
  function panel(id, title) {
    const box = el("section", "ai-panel", null, id);
    box.setAttribute("aria-label", title);
    box.appendChild(el("h3", "ai-title", title));
    const body = el("div", "ai-body");
    box.appendChild(body);
    return { box, body };
  }
  function line(id) { return el("p", "ai-line unread", UNREAD, id); }
  function setLine(n, text, s) { setText(n, text, "ai-line " + (isRead(s) ? tone(s.hmm_regime) : "unread")); }
  function kpis(host, items) {
    const stamp = JSON.stringify(items);
    if (host._ai === stamp) return;
    host._ai = stamp;
    const grid = el("div", "ai-kpis");
    items.forEach(([k, v, t]) => {
      const c = el("div", "ai-kpi");
      c.append(el("span", "k", k), el("strong", t || (v === UNREAD ? "unread" : ""), v));
      grid.appendChild(c);
    });
    host.replaceChildren(grid);
  }
  function table(headers, rows, cls) {
    const wrap = el("div", "table-wrap");
    const t = el("table", "ai-table" + (cls ? " " + cls : ""));
    const head = el("thead"), tr = el("tr");
    headers.forEach((h) => tr.appendChild(el("th", "", h)));
    head.appendChild(tr);
    const body = el("tbody");
    rows.forEach((r) => {
      const row = el("tr");
      r.forEach((c) => row.appendChild(c && typeof c === "object" ? el("td", c.cls || "", c.text) : el("td", "", c == null ? "—" : String(c))));
      body.appendChild(row);
    });
    t.append(head, body);
    wrap.appendChild(t);
    return wrap;
  }
  function once(host, key, build) {
    const stamp = JSON.stringify(key);
    if (host._ai === stamp) return;
    host._ai = stamp;
    host.replaceChildren(...[].concat(build()).filter(Boolean));
  }
  function safe(fn) { return function () { try { return fn.apply(this, arguments); } catch (e) { console.error("ext_ai", e); } }; }
  function wrap(name, make) {
    const orig = root[name];
    if (typeof orig !== "function") return;
    root[name] = make(orig);
  }
  function after(name, fn) {
    const run = safe(fn);
    wrap(name, (orig) => function () { const out = orig.apply(this, arguments); run.apply(this, arguments); return out; });
  }
  // Render with a temporary adjusted copy; the stored desk result stays untouched.
  function swapRender(name, holder, key, adjust) {
    wrap(name, (orig) => function () {
      const box = holder();
      const base = box && box[key];
      let next = base;
      try { if (base) next = adjust(base); } catch (e) { console.error("ext_ai", e); }
      if (next === base) return orig.apply(this, arguments);
      box[key] = next;
      try { return orig.apply(this, arguments); } finally { if (box[key] === next) box[key] = base; }
    });
  }

  function openSym() { return sym((desk.paper && desk.paper.symbol) || (typeof stickyDeskSymbol === "function" ? stickyDeskSymbol() : "")); }
  function toolSym() { return sym((typeof stickyDeskSymbol === "function" && stickyDeskSymbol()) || openSym()); }
  function view() { return document.body.dataset.tools ? "dock:" + document.body.dataset.tools : document.body.dataset.tab || "home"; }
  function on(name) { return view() === name || view() === "dock:" + name; }
  function breaker() { try { return breakerState() || {}; } catch (e) { return {}; } }
  function tripped() { return halted || !!breaker().tripped; }
  function closedDaily() {
    const bars = typeof seenBars === "function" ? seenBars() : [];
    return bars.length && PaperFrames.liveBar(bars, chartCrypto()) ? bars.slice(0, -1) : bars;
  }

  // Add columns to an existing table. `at` is the insert index (default: before a trailing blank header).
  function columns(bodyId, headers, symAt, cellsFor, opts) {
    const body = $id(bodyId);
    if (!body) return;
    const o = opts || {};
    const headRow = body.closest("table").querySelector("thead tr");
    if (!headRow) return;
    if (!headRow._ai) {
      const n = headRow.children.length;
      const at = o.at != null ? o.at : headRow.children[n - 1].textContent.trim() === "" ? n - 1 : n;
      headRow._ai = { n, at };
      const ref = headRow.children[at] || null;
      headers.forEach((h) => headRow.insertBefore(el("th", "ai-col", h), ref));
    }
    const { n, at } = headRow._ai;
    const asks = [];
    Array.from(body.children).forEach((tr, i) => {
      let cells = tr._ai;
      if (!cells) {
        if (tr.children.length === 1 && tr.children[0].colSpan > 1) { tr.children[0].colSpan = n + headers.length; return; }
        if (tr.children.length !== n) return;
        const raw = o.data ? o.data[i] : tr.children[symAt].textContent.trim();
        tr._aiRaw = raw;
        const ref = tr.children[at] || null;
        cells = tr._ai = headers.map(() => tr.insertBefore(el("td", "ai-col"), ref));
      }
      const raw = tr._aiRaw;
      const key = o.data ? raw : /^[A-Z0-9^][A-Z0-9.\-=^]*$/.test(raw) ? raw : "";
      if (!key) { cells.forEach((c) => setText(c, "")); return; }
      if (!o.data && i < (o.cap || LIST_CAP) && (!o.ask || o.ask(tr))) asks.push(key);
      cellsFor(key, tr).forEach((c, k) => {
        const v = c && typeof c === "object" ? c : { text: c };
        setText(cells[k], v.text, "ai-col " + (v.cls || (v.text === UNREAD ? "unread" : "")));
      });
    });
    if (asks.length && (!o.page || on(o.page))) (o.want || want)(asks);
  }
  const cRegime = (s) => (isRead(s) ? { text: shortRegime(s.hmm_regime), cls: tone(s.hmm_regime) } : UNREAD);
  const cProb = (s) => (isRead(s) ? pct(s.gbm_win_prob) : UNREAD);
  const cMeta = (s) => (isRead(s) ? { text: metaText(s), cls: metaPass(s) ? "up" : "down" } : UNREAD);

  // ---------- status ----------
  async function refreshStatus(force) {
    const key = openSym();
    if (!key || !available()) { paintAll(); return; }
    if (statusBusy) return;
    if (!force && key === statusSym && Date.now() - statusAt < 5000) return;
    if (key !== statusSym) { status = null; trainPolls = 0; }
    statusBusy = true;
    statusSym = key;
    statusAt = Date.now();
    try {
      const data = await api("status" + q(key));
      if (statusSym !== key) return;
      status = data;
      aiAuto = data.ai_auto === true && !tripped();
      let signal = data.signal || unreadSignal(key);
      if (!signal.model_state && data.model_state) signal = Object.assign({}, signal, { model_state: data.model_state });
      // /signal queues background training for an untrained model.
      if ((data.model_state || signal.model_state) === "UNTRAINED" && !isRead(signal) && !asked.has(key)) {
        asked.add(key);
        try { signal = await api("signal" + q(key)); } catch (e) { /* keep status read */ }
      }
      const before = cache.get(key);
      store(key, signal);
      if (isRead(signal) && before && !isRead(before.signal)) { hist.delete(key); frameCache.delete(key); }
      if (modelState() === "TRAINING") trainPolls += 1;
    } catch (e) {
      status = null;
      store(key, unreadSignal(key, e.message));
    } finally {
      statusBusy = false;
      statusAt = Date.now();
    }
    emit([key]);
    if (openSym() !== key) refreshStatus(true);
    else safe(autoStep)();
  }
  const asked = new Set();
  function modelState() {
    const s = get(openSym());
    if (!available()) return "UNREAD";
    if (s.model_state === "TRAINING") return "TRAINING";
    return (status && statusSym === openSym() && status.model_state) || s.model_state || "UNREAD";
  }
  function health() { return (status && statusSym === openSym() && status.health) || {}; }
  function preview() {
    const p = status && statusSym === openSym() ? status.preview : null;
    return p && p.status === "FORMING_PREVIEW" ? p : null;
  }

  let trainNote = "";
  async function train() {
    const key = openSym();
    if (!key) return;
    trainNote = "Asking the desk to train / verify " + key + "…";
    paintAll();
    try {
      const d = await api("train", { symbol: key });
      trainNote = key + " · " + (d.model_state || (d.ok ? "OK" : "Not started")) + (d.detail ? " · " + d.detail : "");
      trainPolls = 0;
      hist.delete(key);
      frameCache.delete(key);
    } catch (e) { trainNote = "Train / Verify failed: " + e.message; }
    await refreshStatus(true);
    paintAll();
  }
  function trainButton(id) { return button("Train / Verify AI", train, "quiet ai-train", id); }

  // ---------- header & home ----------
  const pill = el("span", "cmd-pill ai-pill unread", "AI DESK: " + UNREAD + " | UNREAD | — ms", "ai-pill");
  pill.setAttribute("aria-live", "polite");
  const headPreview = el("span", "ai-preview", "Forming Bar Preview — Not Locked", "ai-preview");
  headPreview.hidden = true;
  const headTrain = trainButton("ai-train");
  const killBtn = $id("desk-kill");
  if (killBtn) { place(killBtn, "beforebegin", pill); place(killBtn, "beforebegin", headPreview); place(killBtn, "beforebegin", headTrain); }
  const navPill = el("span", "cmd-pill ai-pill ai-nav-pill unread", "", "ai-nav-pill");
  place($id("nav-kill"), "beforebegin", navPill);
  ["desk-kill", "nav-kill", "halt"].forEach((id) => { const b = $id(id); if (b) b.title = ((b.title ? b.title + " " : "") + "Halting also stops AI Auto."); });

  const home = panel("ai-home", "AI Desk");
  const homeKpis = el("div");
  const homePreview = el("p", "ai-preview");
  const homeNote = el("p", "muted ai-note");
  const homeTrain = trainButton("ai-train-home");
  const homeRow = el("div", "ai-row");
  homeRow.append(homeTrain, homeNote);
  home.body.append(homeKpis, homePreview, homeRow);
  place(document.querySelector("#view-home .home-pages"), "afterend", home.box);

  function pillText() {
    const s = get(openSym());
    const ms = num(s.latency_ms) !== null ? num(s.latency_ms) : num(health().latency_ms);
    return "AI DESK: " + (isRead(s) ? s.hmm_regime : UNREAD) + " | " + modelState() + " | " + (ms === null ? "—" : Math.round(ms)) + " ms";
  }
  function previewText() {
    const p = preview();
    if (!p) return "";
    const bits = ["Forming Bar Preview — Not Locked"];
    if (regimeOf(p.hmm_regime)) bits.push(p.hmm_regime);
    if (num(p.gbm_win_prob) !== null) bits.push("GBM " + pct(p.gbm_win_prob));
    bits.push("non-binding, never a gate");
    return bits.join(" · ");
  }
  function killText() {
    const b = breaker();
    const r = b.hmm_regime || haltRegime;
    const tail = r ? " HMM regime at halt: " + r + "." : "";
    return tripped() ? "Halt is on. AI Auto is stopped and AI buys are blocked until the next Denver day." + tail : "Kill switch / Sell all also stops AI Auto." + (r ? " HMM regime: " + r + "." : "");
  }
  function paintHeader() {
    const s = get(openSym());
    const t = isRead(s) ? tone(s.hmm_regime) : "unread";
    setText(pill, pillText(), "cmd-pill ai-pill " + t);
    setText(navPill, pillText(), "cmd-pill ai-pill ai-nav-pill " + t);
    pill.title = navPill.title = (openSym() || "") + " · " + summary(s);
    const pv = previewText();
    headPreview.hidden = !pv;
    headPreview.title = pv;
    homePreview.hidden = !pv;
    setText(homePreview, pv);
    document.querySelectorAll(".ai-train").forEach((b) => { b.disabled = !available() || !openSym() || modelState() === "TRAINING"; });
    const ok = isRead(s);
    kpis(homeKpis, [
      ["Market", openSym() || "—"],
      ["HMM regime", ok ? s.hmm_regime : UNREAD, t],
      ["GBM win prob", cProb(s)],
      ["Meta-label", ok ? metaText(s) : UNREAD, ok ? (metaPass(s) ? "up" : "down") : ""],
      ["Consensus", ok ? (consensusOk(s) ? "APPROVED" : "HOLD") : UNREAD, ok ? (consensusOk(s) ? "up" : "warn") : ""],
      ["Model", modelState()],
    ]);
    setText(homeNote, [trainNote, ok ? "Closed bar " + day(s.bar_date) + "." : why(s), killText()].filter(Boolean).join(" "));
  }

  // ---------- chart ----------
  const chartLine = line("ai-chart");
  place($id("chart-flags"), "afterend", chartLine);
  if (typeof LAYERS !== "undefined") {
    LAYERS.push(["airegime", "AI Regime & Meta-Label", "airegime", false]);
    let saved = false;
    try { saved = (JSON.parse(localStorage.getItem(LAYERS_KEY) || "{}") || {}).airegime === true; } catch (e) { saved = false; }
    desk.layers.airegime = saved;
    const host = $id("layers");
    if (host) host.replaceChildren();
    paintLayers();
  }
  function paintChartLine() {
    const key = openSym();
    const s = get(key);
    let text = "AI · " + summary(s);
    if (desk.layers && desk.layers.airegime) {
      history(key);
      const n = histRows(key).length;
      text += chartShowsFrameBars() ? " · AI layer draws on 1D only" : n ? " · AI layer: " + n + " closed bars (green bull, amber chop, red bear)" : " · AI layer: " + UNREAD + " (no history)";
    }
    setLine(chartLine, text, s);
  }
  const SHADE = { BULL_TREND: "rgba(61,220,151,0.13)", HIGH_VOL_CHOP: "rgba(230,180,80,0.13)", BEAR_LIQUIDATION: "rgba(255,107,122,0.15)" };
  PaperAI.paintChart = safe(function (phase, c) {
    if (!desk.layers || !desk.layers.airegime || chartShowsFrameBars()) return;
    const key = openSym();
    history(key);
    const rows = histRows(key);
    if (!rows.length) return;
    const map = historyMap(rows);
    const forming = PaperFrames.liveBar(c.history, chartCrypto());
    const at = (i) => (i < 0 || (forming && i >= c.history.length - 1) ? null : map.get(day(c.history[i].date)) || null);
    const ctx = c.ctx;
    ctx.save();
    if (phase === "under") {
      for (let i = 0; i < c.bars.length; i += 1) {
        const r = at(c.dropped + i);
        if (!r) continue;
        ctx.fillStyle = SHADE[r.regime];
        ctx.fillRect(c.pad + i * c.slot, 16, c.slot + 0.5, Math.max(0, c.priceBottom - 28));
      }
    } else {
      ctx.font = "bold 10px Segoe UI, sans-serif";
      ctx.textAlign = "center";
      const tip = Math.max(14, Math.min(22, c.slot * 1.8));
      const stamp = (i, r, withArrow) => {
        const x = c.pad + i * c.slot + c.slot / 2;
        const y0 = Math.min(c.priceBottom - tip - 8, c.y(c.bars[i].low) + tip + 10);
        if (!withArrow) { ctx.fillStyle = "#67e8f9"; drawArrow(ctx, x, y0, true, 8); }
        const yy = Math.min(c.priceBottom - 8, withArrow ? y0 + tip + 42 : y0 + 18);
        const label = pct(r.prob);
        const w = ctx.measureText(label).width + 8;
        ctx.fillStyle = r.meta ? "#67e8f9" : "#5c6770";
        ctx.fillRect(x - w / 2, yy - 7, w, 14);
        ctx.fillStyle = r.meta ? "#07090b" : "#eef3f7";
        ctx.fillText(label, x, yy + 4);
      };
      const done = new Set();
      const edge = desk.layers.edge ? currentEdge(c.history) : null;
      ((edge && edge.ready && edge.marks) || []).forEach((m) => {
        const i = m.index - c.dropped;
        if (m.side !== "buy" || i < 0 || i >= c.bars.length) return;
        const r = at(m.index - 1); // the arrow sits on the fill bar; the read is the signal bar before it
        if (r) { stamp(i, r, true); done.add(m.index - 1); }
      });
      for (let i = 0; i < c.bars.length; i += 1) {
        const r = at(c.dropped + i);
        if (r && r.fire && !done.has(c.dropped + i)) stamp(i, r, false);
      }
    }
    ctx.restore();
  });

  // ---------- markets ----------
  const pinRows = new Map();
  const PIN_PAGES = { today: "markets", "fire-five": "markets", "go-long-five": "markets", "ps-stock-pins": "productscan", "ps-etf-pins": "productscan", "ps-future-pins": "productscan", "ps-crypto-pins": "productscan" };
  function paintPins(id) {
    const bar = $id(id);
    const rows = pinRows.get(id);
    if (!bar || !rows) return;
    const scan = id.indexOf("ps-") === 0;
    rows.forEach((row, i) => {
      const b = bar.children[i];
      if (!b) return;
      let chip = b.querySelector(".ai-chip");
      if (!chip) { chip = el("span", "ai-chip"); b.appendChild(chip); }
      const s = get(row.symbol);
      let text = scan ? (isRead(s) ? "AI Score " + (num(s.ai_score) === null ? "—" : Math.round(s.ai_score)) + " · " + shortRegime(s.hmm_regime) : UNREAD) : chipText(s);
      if (id === "fire-five" && row.aiBonus) text += " · +" + row.aiBonus + " P";
      setText(chip, text, "ai-chip " + (isRead(s) ? tone(s.hmm_regime) : "unread"));
      chip.title = scan ? "AI Score · HMM Regime. " + summary(s) : "AI Prob % · HMM Regime. " + summary(s);
    });
    if (on(PIN_PAGES[id])) want(rows.slice(0, LIST_CAP).map((r) => r.symbol));
  }
  after("renderScoreButtons", (bar, rows) => {
    if (!bar || !PIN_PAGES[bar.id]) return;
    pinRows.set(bar.id, (rows || []).filter((r) => r && r.symbol));
    paintPins(bar.id);
  });
  after("renderTideFade", () => {
    pinRows.set("go-long-five", ((desk.tide && desk.tide.fades) || []).filter((r) => r && r.symbol));
    paintPins("go-long-five");
  });
  const marketsLine = line("ai-markets");
  place($id("today-note"), "beforebegin", marketsLine);
  function basePrecision(row) { return row.aiBase != null ? row.aiBase : row.precision; }
  function boostRow(row) {
    const base = basePrecision(row);
    if (num(base) === null) return row;
    const s = get(row.symbol);
    return Object.assign({}, row, { aiBase: base, aiBonus: precisionBonus(s), precision: boostPrecision(base, s) });
  }
  wrap("bestFires", (orig) => function (rows) {
    let list = rows;
    try {
      list = (rows || []).map((row) => {
        if (!row || !row.symbol || !(row.fire === true || row.edge === "BUY")) return row;
        const base = row.aiBase != null ? row.aiBase : rowPrecision(row);
        return boostRow(Object.assign({}, row, { aiBase: base }));
      });
    } catch (e) { list = rows; }
    return orig.call(this, list);
  });
  wrap("confirmLockForSymbol", (orig) => function (symbol, timing, extras) {
    let next = extras;
    try {
      const s = get(symbol);
      if (precisionBonus(s)) {
        const given = extras && extras.precision != null ? extras.precision : null;
        const fire = (desk.fires || []).find((r) => r.symbol === symbol && r.aiBase != null);
        let base = given;
        if (given !== null && fire && given === fire.precision) base = fire.aiBase;
        if (given === null) base = orig.call(this, symbol, timing, extras).precision;
        if (num(base) !== null) next = Object.assign({}, extras, { precision: boostPrecision(base, s) });
      }
    } catch (e) { next = extras; }
    return orig.call(this, symbol, timing, next);
  });
  function reboostFires() {
    const fires = desk.fires || [];
    if (!fires.length) return;
    if (on("markets")) want(fires.map((r) => r.symbol));
    const next = fires.map(boostRow);
    if (next.every((r, i) => r.precision === fires[i].precision)) return;
    desk.fires = next.sort((a, b) => (b.precision || 0) - (a.precision || 0));
    if (!/Auto|Precision gate|Waiting for your Yes|left the Fire|wants/.test(desk.fireNote || "")) desk.fireNote = fireNoteText(desk.fires, !desk.scanDone);
    renderFireFive();
  }
  function paintMarkets() {
    ["today", "fire-five", "go-long-five"].forEach(paintPins);
    const s = get(openSym());
    setLine(marketsLine, "AI Prob % · HMM Regime on each chip. Meta PASS with GBM ≥ 65 adds +12 Fire Precision (cap 100). Open market: " + chipText(s), s);
  }

  // ---------- trade ----------
  function consensusCard(id) {
    const card = panel(id, "AI Triple-Consensus & PPO Sizing");
    card.box.classList.add("ai-card");
    return card;
  }
  function fillCard(card, key) {
    const s = get(key);
    const ok = isRead(s);
    const gates = (ok && s.gates) || {};
    once(card.body, [key, s, tripped()], () => {
      const out = [];
      out.push(el("p", "ai-line " + (ok ? (consensusOk(s) ? "up" : "warn") : "unread"), (key || "—") + " · " + (ok ? (consensusOk(s) ? "Consensus APPROVED" : "Consensus HOLD") + " · closed bar " + day(s.bar_date) + (s.model_state === "SHADOW_ADVISORY_ONLY" ? " · SHADOW ADVISORY ONLY" : "") : unreadLine(s))));
      const k = el("div");
      const shares = num(s.recommended_shares);
      kpis(k, [
        ["Regime", ok ? s.hmm_regime : UNREAD, tone(ok && s.hmm_regime)],
        ["GBM %", cProb(s)],
        ["Meta", ok ? metaText(s) : UNREAD, ok ? (metaPass(s) ? "up" : "down") : ""],
        ["PPO shares", ok ? (shares === null ? "—" : String(Math.round(shares * 10000) / 10000)) + " (" + mult(s.ppo_size_multiplier) + ")" : UNREAD],
        ["PPO stop / target", ok ? mult(s.ppo_stop_atr_mult) + " / " + mult(s.ppo_target_atr_mult) + " ATR" : UNREAD],
      ]);
      out.push(k);
      const g = el("ul", "ai-gates");
      GATES.forEach(([id, label]) => {
        const v = id === "breaker" && tripped() ? false : gates[id];
        g.appendChild(el("li", v === true ? "up" : v === false ? "down" : "unread", label + " " + (v === true ? "✓" : v === false ? "✕" : "—")));
      });
      out.push(g);
      if (ok && Array.isArray(s.rationale) && s.rationale.length) out.push(el("p", "muted ai-note", s.rationale.slice(0, 3).join(" · ")));
      return out;
    });
  }
  const ticketCard = consensusCard("ai-ticket");
  const tradeRow = el("div", "ai-row");
  const autoBtn = button("AI Auto off", toggleAuto, "fire-auto-btn", "ai-auto");
  const buyBtn = button("AI buy", () => aiOrder(openSym(), "consensus", "you"), "buy", "ai-buy");
  tradeRow.append(autoBtn, buyBtn);
  const tradeNote = el("p", "muted ai-note", "", "ai-trade-note");
  const tradePreview = el("p", "ai-preview");
  ticketCard.box.append(tradePreview, tradeRow, tradeNote);
  place($id("ticket-note"), "beforebegin", ticketCard.box);
  const modalCard = consensusCard("ai-confirm");
  modalCard.box.hidden = true;
  place($id("cm-warn"), "beforebegin", modalCard.box);
  let modalSym = "";
  let orderNote = "";

  wrap("confirmOrder", (orig) => function (plan) {
    if (!confirmWait) {
      safe(() => {
        const row = ((plan && plan.rows) || []).find((r) => r[0] === "Market");
        modalSym = row && (plan.side === "buy" || plan.side === "sell") ? sym(row[1]) : "";
        modalCard.box.hidden = !modalSym;
        if (modalSym) { fillCard(modalCard, modalSym); if (modalSym !== openSym()) want([modalSym]); }
      })();
    }
    return orig.apply(this, arguments);
  });

  function orderBlock(key, mode) {
    if (!available()) return offReason();
    if (tripped()) return "Circuit breaker is on. AI buys stop until tomorrow.";
    const p = desk.paper;
    if (!p || p.paper !== true || p.mode === "live") return "AI buys need paper mode.";
    if (sym(p.symbol) !== key) return "Open " + key + " first.";
    if (Number(p.shares) > 0) return "Already long on " + key + ".";
    const s = get(key);
    if (!isRead(s)) return unreadLine(s);
    if (s.model_state === "SHADOW_ADVISORY_ONLY") return "Model drift: shadow advisory only.";
    if (mode === "latch" ? !latchOk(s) : !consensusOk(s)) return mode === "latch" ? "AI Meta Latch needs Edge Fire + BULL_TREND + GBM ≥ 65 + meta PASS." : "Needs consensus: HMM not bear, GBM ≥ 58, meta PASS and Edge Fire.";
    const tide = tideBuyReason();
    return tide || "";
  }
  function noteOrder(text) {
    orderNote = text && !/[.!?…]$/.test(text) ? text + "." : text;
    const st = $id("status");
    if (st) st.textContent = text;
    paintAll();
    return text;
  }
  async function aiOrder(key, mode, source) {
    key = sym(key);
    if (ordering || confirmWait) return "";
    const block = orderBlock(key, mode);
    if (block) return noteOrder("AI buy held: " + block);
    ordering = true;
    try {
      const s = get(key);
      const name = mode === "latch" ? "AI Meta Latch" : "AI Triple-Consensus";
      const plan = orderPlan("buy", key, source === "auto" ? "auto" : "you", { row: { name, ready: true, call: "BUY" }, closed: day(s.bar_date) });
      plan.title = (source === "auto" ? "Auto signal: " : "Confirm: ") + name + " BUY " + key;
      plan.rows = plan.rows.map((r) => (r[0] === "Action" ? ["Action", "BUY: " + (num(s.recommended_shares) === null ? "" : "about " + Math.round(num(s.recommended_shares) * 10000) / 10000 + " shares, ") + "PPO size " + mult(s.ppo_size_multiplier) + " of the ATR risk size. The desk re-checks every gate."] : r[0] === "Started by" && source !== "auto" ? ["Started by", name + " · you pressed it"] : r));
      if (!(await confirmOrder(plan))) return noteOrder("Canceled at the second warning. Nothing was traded.");
      await whenIdle();
      const again = orderBlock(key, mode);
      if (again) return noteOrder("AI buy held: " + again);
      const d = await api("order", { symbol: key, confirmed: true, mode });
      if (d.ok === false || d.error) return noteOrder("AI buy refused: " + (d.error || d.detail || d.reason || d.message || "gate check failed"));
      try { render(await getJSON("/api/paper")); } catch (e) { /* next refresh paints it */ }
      refreshStatus(true);
      return noteOrder(name + " · " + key + ": " + (d.detail || d.message || d.reason || "paper buy sent."));
    } catch (e) {
      return noteOrder("AI buy refused: " + e.message);
    } finally { ordering = false; }
  }
  async function setAuto(enabled) {
    try {
      const d = await api("auto", { enabled, confirmed: true });
      aiAuto = d.ai_auto === true;
      return d;
    } catch (e) { if (!enabled) aiAuto = false; throw e; }
  }
  async function toggleAuto() {
    try {
      if (aiAuto) { await setAuto(false); noteOrder("AI Auto is off."); return; }
      if (tripped()) { noteOrder("Circuit breaker is on. AI Auto stays off."); return; }
      const ok = await confirmOrder({ side: "buy", title: "Turn AI Auto on?", rows: [["Market", openSym()], ["Action", "When AI consensus approves the open market, AI Auto opens the Yes sheet for a paper buy."], ["Lasts", "Until you turn it off, the kill switch fires, or the desk restarts."]], checks: lineUp("buy", openSym(), "you", null) });
      if (!ok) return;
      const d = await setAuto(true);
      noteOrder(aiAuto ? "AI Auto is on. Every buy still asks Yes." : "AI Auto stayed off. " + (d.detail || d.reason || d.error || ""));
      safe(autoStep)();
    } catch (e) { noteOrder("AI Auto: " + e.message); }
  }
  function autoStep() {
    const key = openSym();
    if (!aiAuto || tripped() || ordering || confirmWait || desk.switching || orderBlock(key, "consensus")) return;
    const tag = key + "|auto|" + day(get(key).bar_date);
    if (acted.has(tag)) return;
    acted.add(tag);
    aiOrder(key, "consensus", "auto");
  }
  function paintTrade() {
    const key = openSym();
    fillCard(ticketCard, key);
    if (modalSym && confirmWait) fillCard(modalCard, modalSym);
    const pv = previewText();
    tradePreview.hidden = !pv;
    setText(tradePreview, pv);
    setText(autoBtn, aiAuto ? "AI Auto on" : "AI Auto off", "fire-auto-btn" + (aiAuto ? " on" : ""));
    autoBtn.setAttribute("aria-pressed", aiAuto ? "true" : "false");
    autoBtn.disabled = !available() || (tripped() && !aiAuto);
    const block = orderBlock(key, "consensus");
    buyBtn.disabled = !!block;
    buyBtn.title = block || "Ask Yes, then send a paper AI buy";
    setText(tradeNote, [orderNote, block ? "AI buy waits: " + block : "AI buy asks Yes before sending."].filter(Boolean).join(" "));
  }

  // ---------- kill switch ----------
  const killLine = el("p", "breaker-note ai-note", "", "ai-kill");
  place($id("breaker-note"), "afterend", killLine);
  function onHalt(payload) {
    halted = true;
    aiAuto = false;
    const b = (payload && payload.breaker) || {};
    haltRegime = b.hmm_regime || (payload && payload.hmm_regime) || haltRegime;
    if (available()) setAuto(false).catch(() => {});
    safe(paintTrade)();
    paintAll();
  }
  if (killBtn) killBtn.addEventListener("click", () => {
    setTimeout(async () => {
      try {
        const p = await getJSON("/api/paper");
        if (p && p.breaker && p.breaker.tripped) {
          onHalt(p);
          if (desk.paper && p.symbol === desk.paper.symbol) render(p);
        }
      } catch (e) { /* breaker note covers it */ }
    }, 1500);
  });
  let wasTripped = false;
  after("renderBreaker", () => {
    const now = !!breaker().tripped;
    if (now && !wasTripped) onHalt(desk.paper);
    if (!now && wasTripped) { halted = false; haltRegime = ""; schedule(); }
    wasTripped = now;
    setText(killLine, killText());
  });

  // ---------- 401k ----------
  const k1 = line("ai-401k"), k2 = line("ai-401k-mc");
  place($id("f401k-board"), "beforebegin", k1);
  place($id("f401k-forecast"), "beforebegin", k2);
  function paint401k() {
    want(["SPY"]);
    const s = get("SPY");
    const r = isRead(s) ? regimeOf(s.hmm_regime) : "";
    const head = "HMM Macro Regime (SPY) · ";
    if (!r) { setLine(k1, head + unreadLine(s), s); setLine(k2, head + UNREAD, s); return; }
    const advice = { BULL_TREND: "supports holding the 80/20 ratchet.", HIGH_VOL_CHOP: "expect wider swings around the 80/20 band; avoid chasing rebalances.", BEAR_LIQUIDATION: "review the cash sleeve and draw cushion before adding equity." }[r];
    const mc = { BULL_TREND: "current regime is friendlier than average.", HIGH_VOL_CHOP: "current volatility is above a calm path.", BEAR_LIQUIDATION: "early-drawdown (sequence) risk is elevated now." }[r];
    setLine(k1, head + r + " · 80/20 ratchet advisory: " + advice + " Advisory only; the ratchet math is unchanged.", s);
    setLine(k2, head + r + " · Monte Carlo context: " + mc + " The simulation inputs are unchanged.", s);
  }

  // ---------- options ----------
  const optLine = line("ai-options");
  const optBest = line("ai-options-best");
  place($id("opt-desk-board"), "afterend", optLine);
  place($id("opt-best-note"), "afterend", optBest);
  const VOL = { BULL_TREND: "Calm / trending", HIGH_VOL_CHOP: "High vol / chop", BEAR_LIQUIDATION: "Stress / liquidation" };
  function moveText(s) { const m = num(s.expected_move); return m === null ? UNREAD : "±" + price(Math.abs(m)) + (num(s.close) ? " (" + ((Math.abs(m) / s.close) * 100).toFixed(1) + "%)" : ""); }
  function optDesk() {
    const d = root.PaperOptionsDesk && root.PaperOptionsDesk.state && root.PaperOptionsDesk.state.last;
    return d && d.ready ? d : null;
  }
  function bestHasChain(tr) { return !!tr.children[1] && tr.children[1].classList.contains("opt-green"); }
  // Options reads go through the server's own Schwab chain check.
  const optCache = new Map();
  let optBusy = false;
  function optGet(symbol) { const h = optCache.get(sym(symbol)); return h ? h.signal : unreadSignal(sym(symbol)); }
  async function optWant(list) {
    if (!available() || optBusy) return;
    const due = Array.from(new Set(list.map(sym))).filter((k) => {
      const h = optCache.get(k);
      return k && (!h || Date.now() - h.at > (h.signal.model_state === "TRAINING" ? TRAIN_TTL : TTL));
    }).slice(0, 10);
    if (!due.length) return;
    optBusy = true;
    let signals = {};
    try { signals = (await api("batch", { symbols: due, asset_class: "options" })).signals || {}; } catch (e) { signals = {}; }
    due.forEach((k) => optCache.set(k, { signal: signals[k] || unreadSignal(k), at: Date.now() }));
    optBusy = false;
    if (due.some((k) => optGet(k).model_state === "TRAINING")) setTimeout(schedule, TRAIN_TTL + 200);
    schedule();
  }
  function paintOptions() {
    const d = optDesk();
    const head = "HMM volatility · LSTM expected move (10 bars) · ";
    if (!d || !d.chainOk) setLine(optLine, head + UNREAD + " · needs a Schwab chain", null);
    else {
      optWant([d.sym]);
      const s = optGet(d.sym);
      setLine(optLine, head + (isRead(s) ? d.sym + " " + VOL[regimeOf(s.hmm_regime)] + " (" + s.hmm_regime + ") · " + moveText(s) : unreadLine(s)), s);
    }
    const body = $id("opt-best-body");
    const live = body ? Array.from(body.children).filter(bestHasChain) : [];
    if (!live.length) setLine(optBest, "Best Contract AI · " + UNREAD + " · needs a Schwab chain", null);
    else {
      const top = live[0].children[0].textContent.trim();
      const s = optGet(top);
      setLine(optBest, "Best Contract AI · " + top + " · " + (isRead(s) ? VOL[regimeOf(s.hmm_regime)] + " · LSTM move " + moveText(s) : unreadLine(s)), s);
    }
    columns("opt-best-body", ["HMM Vol State", "LSTM Exp Move"], 0, (k, tr) => {
      const s = bestHasChain(tr) ? optGet(k) : null;
      return isRead(s) ? [{ text: VOL[regimeOf(s.hmm_regime)], cls: tone(s.hmm_regime) }, moveText(s)] : [UNREAD, UNREAD];
    }, { at: 4, page: "optionsdesk", ask: bestHasChain, want: optWant, cap: 10 });
  }

  // ---------- study ----------
  const studyLine = line("ai-study");
  place($id("study-status"), "afterend", studyLine);
  const usesAi = () => /\bai_(prob|regime|meta)\b/i.test(desk.studyCode || "");
  if (root.PaperStudy && PaperStudy.setAiSeries) {
    PaperStudy.setAiSeries((bars) => {
      if (!desk.market || bars !== desk.market.bars) return null;
      const key = sym(desk.market.symbol || openSym());
      history(key);
      return studySeries(bars, histRows(key), PaperFrames.liveBar(bars, chartCrypto()));
    });
  }
  function onHistory(key) {
    if (key !== openSym()) return;
    safe(() => {
      if (usesAi()) rerunStudy();
      if ((usesAi() || desk.layers.airegime) && desk.market && desk.paper) drawCandles();
    })();
  }
  function paintStudy() {
    const key = openSym();
    history(key);
    const rows = histRows(key);
    const last = rows[rows.length - 1];
    setText(studyLine, "Read-only AI series: ai_prob (0–100), ai_regime (-1 bear, 0 chop, 1 bull), ai_meta (0/1). Daily bars only; bars without history stay empty. " +
      (last ? key + " " + last.date + ": ai_prob " + fixed(last.prob, 1) + ", ai_regime " + REGIME_NUM[last.regime] + ", ai_meta " + (last.meta ? 1 : 0) + "." : UNREAD), "ai-line " + (last ? tone(last.regime) : "unread"));
  }

  // ---------- strategies ----------
  const stratPanel = panel("ai-strat", "AI Ensemble Meta");
  const stratBody = $id("strat-board");
  if (stratBody) place(stratBody.closest(".table-wrap"), "afterend", stratPanel.box);
  let stratOpen = false;
  let stratMemo = { key: "", val: null };
  function paintStrategies() {
    if (!stratBody) return;
    const key = openSym();
    history(key);
    const rows = histRows(key);
    const board = desk.board;
    const bars = closedDaily();
    const memoKey = key + "|" + desk.boardKey + "|" + rows.length + "|" + (rows.length ? rows[rows.length - 1].date : "");
    if (stratMemo.key !== memoKey) stratMemo = { key: memoKey, val: rows.length ? replayEnsemble(bars, rows) : null, per: {} };
    const ai = stratMemo.val;
    const old = stratBody.querySelector("tr[data-ai-row]");
    const sig = memoKey + "|" + (desk.boardKey || "");
    const byId = {};
    ((board && board.rows) || []).forEach((r) => { byId[r.id] = r; });
    if (ai) byId.aimeta = ai;
    const ranked = (r) => r && r.ready && r.trades >= 5;
    if (stratBody.children.length && (!old || old._sig !== sig)) {
      if (old) old.remove();
      const tr = el("tr", "pickable ai-strat-row");
      tr.dataset.aiRow = "1";
      tr._sig = sig;
      tr.tabIndex = 0;
      tr.setAttribute("role", "button");
      const h = ai ? stratHealth(ai) : { lane: "unread", label: "Unread" };
      const sp = (v) => signedPercent(v);
      const vals = ["AI Ensemble Meta · AI desk", "", ai ? String(ai.trades) : "—", ai && ai.trades ? Math.round(ai.winRate * 100) + "%" : "—", ai ? formatFactor(ai.profitFactor) : "—", ai ? sp(ai.total) : "—", ai ? sp(ai.hold) : "—", ai && ai.trades ? sp(ai.worst) : "—", ""];
      vals.forEach((v, i) => tr.appendChild(el("td", i === 5 && ai ? (ai.total > 0 ? "up" : ai.total < 0 ? "down" : "") : "", v)));
      const call = ai ? ai.call : "WAIT";
      tr.children[1].appendChild(el("span", "call-pill " + call.toLowerCase(), call));
      tr.children[8].appendChild(el("span", "call-pill health-" + h.lane, h.label));
      const toggle = () => { stratOpen = !stratOpen; paintStrategies(); };
      tr.addEventListener("click", toggle);
      tr.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } });
      let ref = null;
      if (ranked(ai)) ref = Array.from(stratBody.children).find((x) => { const r = byId[x.dataset.strategy]; return ranked(r) && r.total < ai.total; }) || null;
      stratBody.insertBefore(tr, ref);
      const best = $id("strat-best");
      const top = board && byId[board.best];
      if (best && ranked(ai) && (!top || ai.total > top.total)) best.textContent = "Best on this market's history so far: AI Ensemble Meta, " + sp(ai.total) + " over " + ai.trades + " trades (AI history window only). Past closed bars, not a forecast.";
    }
    const data = Array.from(stratBody.children).map((tr) => tr.dataset.strategy || "aimeta");
    columns("strat-board", ["AI Win Prob", "Meta Filter"], 0, (id) => {
      if (!(id in stratMemo.per)) stratMemo.per[id] = rows.length ? strategyAi(byId[id], bars, rows) : null;
      const m = stratMemo.per[id];
      return m ? [pct(m.prob), { text: m.passed + "/" + m.seen + " PASS", cls: m.passed * 2 >= m.seen ? "up" : "down" }] : [UNREAD, UNREAD];
    }, { data });
    const s = get(key);
    once(stratPanel.body, [sig, stratOpen, s], () => {
      const rank = ranked(ai) ? 1 + board.rows.filter((r) => ranked(r) && r.total > ai.total).length : 0;
      const out = [el("p", "ai-line " + (isRead(s) ? tone(s.hmm_regime) : "unread"), "Now · " + summary(s))];
      out.push(el("p", "muted ai-note", (ai ? (rank ? "Rank " + rank + ". " : "Unranked until 5 trades. ") : UNREAD + " · no AI history for " + key + ". ") +
        "Replay of stored out-of-sample AI rows: enter next open on Edge Fire + not bear + GBM ≥ 58 + meta PASS; exit at 1.5 ATR stop, 3 ATR target, HMM bear, or 10 bars. No fees. Review only. AI Win Prob and Meta Filter average the AI read before each row's recent entries."));
      if (ai && stratOpen) out.push(ai.log.length ? table(["In", "Out", "Entry", "Exit", "Result", "Why"], ai.log.slice().reverse().map((t) => [t.entryDate, t.exitDate, price(t.entry), price(t.exit), { text: signedPercent(t.pct), cls: t.pct > 0 ? "up" : "down" }, t.why])) : el("p", "muted", "No closed trades in the AI history yet."));
      else if (ai) out.push(el("p", "muted ai-note", "Click the AI Ensemble Meta row for its trade log."));
      return out;
    });
  }
  after("renderStrategies", () => { if (on("strategies")) paintStrategies(); });

  // ---------- product scan ----------
  const psLine = line("ai-ps");
  place($id("ps-winners"), "afterend", psLine);
  function paintProduct() {
    Object.keys(PIN_PAGES).filter((k) => PIN_PAGES[k] === "productscan").forEach(paintPins);
    const s = get(openSym());
    setLine(psLine, "Each chip adds AI Score (0–100) · HMM Regime, read in batches while this page is open." + (available() ? "" : " " + UNREAD + " · " + offReason()), available() ? s : null);
  }

  // ---------- squeeze ----------
  const sqLine = line("ai-squeeze");
  place($id("sq-note"), "afterend", sqLine);
  wrap("renderSqueeze", (orig) => function () {
    safe(() => { if (desk.sq && desk.sq.rows) desk.sq.rows = rankSqueeze(desk.sq.rows, get); })();
    const out = orig.apply(this, arguments);
    safe(paintSqueezeCols)();
    return out;
  });
  function paintSqueezeCols() {
    columns("sq-body", ["LSTM Breakout Prob %"], 1, (k) => {
      const s = get(k);
      const p = isRead(s) ? num(s.lstm_breakout_prob) : null;
      return [p === null ? UNREAD : { text: pct(p) + (p >= 60 ? " release" : p < 40 ? " fakeout risk" : ""), cls: p >= 60 ? "up" : p < 40 ? "down" : "" }];
    }, { page: "squeeze", cap: 25 });
  }
  let sqOrder = "";
  function paintSqueeze() {
    const rows = (desk.sq && desk.sq.rows) || [];
    const order = rankSqueeze(rows, get).map((r) => r.symbol).join(",");
    if (rows.length && order !== rows.map((r) => r.symbol).join(",") && order !== sqOrder) { sqOrder = order; renderSqueeze(); }
    paintSqueezeCols();
    const s = get(openSym());
    setLine(sqLine, "Order: Edge Fire, then LSTM Breakout Prob (≥ 60% release, 40–59% or unread, < 40% fakeout risk), then score. Open market: " + (isRead(s) && num(s.lstm_breakout_prob) !== null ? pct(s.lstm_breakout_prob) : UNREAD), s);
  }

  // ---------- rank board & scout ----------
  const spy = () => get("SPY");
  swapRender("renderScorecardCard", () => desk.sc, "result", (r) => Object.assign({}, r, { day: cautionBias(r.day, spy()) }));
  swapRender("renderScorecard", () => desk.sc, "result", (r) => Object.assign({}, r, { day: cautionBias(r.day, spy()) }));
  swapRender("renderScoutSheet", () => desk.scout, "result", (r) => Object.assign({}, r, { stance: cautionBias(r.stance, spy()), nightRule: cautionNight(r.nightRule, spy()) }));
  const alignLines = {};
  ["sc-day", "sc-tide", "scout-stance", "scout-night", "scout-tide"].forEach((id) => { alignLines[id] = place($id(id), "beforeend", line("ai-" + id)); });
  function paintAlign() {
    const s = spy();
    const sc = (desk.sc && desk.sc.result) || {};
    const so = (desk.scout && desk.scout.result) || {};
    setLine(alignLines["sc-day"], alignment("bias", sc.day, s), s);
    setLine(alignLines["sc-tide"], alignment("tide", sc.tide, s), s);
    setLine(alignLines["scout-stance"], alignment("bias", so.stance, s), s);
    setLine(alignLines["scout-night"], alignment("night", so.nightRule, s), s);
    setLine(alignLines["scout-tide"], alignment("tide", so.tide, s), s);
  }
  after("renderScorecard", paintAlign);
  after("renderScoutSheet", paintAlign);
  let lastSpy = "";
  function syncSpy() {
    const s = spy();
    const now = isRead(s) ? s.hmm_regime + day(s.bar_date) : "";
    if (now === lastSpy) return;
    lastSpy = now;
    syncInternals();
    if (desk.sc && desk.sc.result) renderScorecard();
    if (desk.scout && desk.scout.result) renderScoutSheet();
  }

  // ---------- fibs ----------
  const fibLine = line("ai-fibs");
  place($id("fibs-signal"), "afterend", fibLine);
  function fibConfirm(s, call) {
    if (!isRead(s)) return UNREAD;
    if (call === "BUY") return { text: metaPass(s) ? "Confirmed · " + metaText(s) : "Not confirmed · " + metaText(s), cls: metaPass(s) ? "up" : "down" };
    if (call === "SELL") return { text: metaPass(s) ? "Conflicts · long " + metaText(s) : "Long side " + metaText(s), cls: "warn" };
    return { text: "Meta " + metaText(s), cls: "" };
  }
  function paintFibs() {
    const fs = root.PaperFibs && root.PaperFibs.state;
    const key = sym((fs && fs.last && fs.last.symbol) || ($id("fibs-symbol") && $id("fibs-symbol").value) || toolSym());
    if (key && key !== openSym()) want([key]);
    const s = get(key);
    const sigNode = $id("fibs-signal");
    const c = fibConfirm(s, sigNode && sigNode.dataset.call);
    setLine(fibLine, "AI meta-label confirmation · " + key + " · " + (isRead(s) ? c.text + " (daily closed bar)" : unreadLine(s)), s);
    const body = $id("fibs-entry-body");
    if (body) columns("fibs-entry-body", ["AI Meta"], 0, (call) => [fibConfirm(s, call)], { at: 5, data: Array.from(body.children).map((tr) => (tr.children[1] ? tr.children[1].textContent.trim() : "")) });
  }

  // ---------- cycle ----------
  const cycLine = line("ai-cycle");
  place($id("cycle-open"), "beforeend", cycLine);
  function paintCycle() {
    const key = toolSym();
    if (key !== openSym()) want([key]);
    const s = get(key);
    const o = desk.cycle && desk.cycle.open;
    const stage = o && o.ready ? o.label || o.stage : "stage waiting";
    setLine(cycLine, stage + " ↔ " + (isRead(s) ? "HMM " + s.hmm_regime + " · next-bar transition: " + probMap(s.hmm_transitions) : unreadLine(s)), s);
    ["cycle-def-body", "cycle-risk-body", "cycle-scan-body"].forEach((id) => columns(id, ["HMM", "Transition B/C/Br"], 1, (k) => {
      const r = get(k);
      if (!isRead(r)) return [UNREAD, UNREAD];
      const t = r.hmm_transitions || {};
      return [cRegime(r), REGIMES.map((g) => (num(t[g]) === null ? "—" : Math.round(t[g]))).join("/") + "%"];
    }, { page: "cycle", cap: 10 }));
  }
  after("renderCycleDesk", () => { if (on("cycle")) paintCycle(); });

  // ---------- quants & range print ----------
  function toolKpis(anchorId, id) {
    const a = $id(anchorId);
    const host = el("div", "", null, id);
    if (a) place(a.closest(".qvs-kpis") || a.parentNode, "afterend", host);
    return () => {
      const shown = a ? a.textContent.trim() : "";
      return /^[A-Z0-9^][A-Z0-9.\-=^]*$/.test(shown) ? shown : toolSym();
    };
  }
  const qKey = toolKpis("qvs-symbol", "ai-quants");
  const rKey = toolKpis("rp-symbol", "ai-range");
  function paintQuants() {
    const key = qKey();
    if (key !== openSym()) want([key]);
    const s = get(key);
    kpis($id("ai-quants"), [["AI feature · RVOL", featText(s, "rvol")], ["AI feature · Volume Z", featText(s, "volz")], ["AI feature · CVD slope", featText(s, "cvd", 3)], ["AI regime", isRead(s) ? s.hmm_regime : UNREAD, isRead(s) ? tone(s.hmm_regime) : ""]]);
  }
  function paintRange() {
    const key = rKey();
    if (key !== openSym()) want([key]);
    const s = get(key);
    const ok = isRead(s);
    kpis($id("ai-range"), [["HMM regime", ok ? s.hmm_regime : UNREAD, ok ? tone(s.hmm_regime) : ""], ["AI coil state", ok && s.coil_state ? s.coil_state + (num(s.coil_ratio) !== null ? " · " + fixed(s.coil_ratio) : "") : UNREAD], ["PPO stop", ok && num(s.ppo_stop_atr_mult) !== null ? mult(s.ppo_stop_atr_mult) + " ATR" : UNREAD]]);
  }

  // ---------- forecaster ----------
  const fcLine = line("ai-forecast");
  place($id("forecast-case"), "beforeend", fcLine);
  wrap("renderForecast", (orig) => function () {
    const box = desk.forecast;
    if (!box) return orig.apply(this, arguments);
    const { open, board, note } = box;
    try {
      if (open && open.ready) {
        box.open = blendForecast(open, get(open.symbol || toolSym()));
        if (box.open !== open && note) box.note = note.replace("conf " + open.confidence + "/100", "conf " + box.open.confidence + "/100");
      }
      if (board && board.rows && board.rows.some((r) => isRead(get(r.symbol)))) {
        const rows = board.rows.map((r) => {
          const b = blendForecast(r.read, get(r.symbol));
          return b && b.aiBlended ? Object.assign({}, r, { confidence: b.confidence, nearBase: b.near.base, nearBull: b.near.bull, nearBear: b.near.bear, read: b }) : r;
        }).sort((a, b) => b.confidence - a.confidence || b.deskScore - a.deskScore || a.symbol.localeCompare(b.symbol));
        box.board = Object.assign({}, board, { rows });
      }
    } catch (e) { console.error("ext_ai", e); box.open = open; box.board = board; }
    try { return orig.apply(this, arguments); } finally { box.open = open; box.board = board; box.note = note; safe(paintForecastCols)(); }
  });
  function paintForecastCols() {
    const box = desk.forecast || {};
    const key = sym((box.open && box.open.symbol) || toolSym());
    if (on("forecast") && key !== openSym()) want([key]);
    const s = get(key);
    const b = box.open ? blendForecast(box.open, s) : null;
    setLine(fcLine, (b && b.aiBlended ? b.confidenceWhy.split(" · ")[0] + ". " : (isRead(s) ? "LSTM " + signed(s.lstm_seq_score) + ". " : unreadLine(s) + ". Desk forecast unchanged. ")) + FORECAST_RULE, s);
    columns("forecast-rank-body", ["LSTM"], 1, (k) => { const r = get(k); const v = isRead(r) ? num(r.lstm_seq_score) : null; return [v === null ? UNREAD : { text: signed(v), cls: v > 0 ? "up" : v < 0 ? "down" : "" }]; }, { page: "forecast", cap: 12 });
  }

  // ---------- internals ----------
  let intBase = null, intOut = null;
  function syncInternals() {
    const box = desk.int;
    if (!box || !box.result) return;
    if (box.result !== intOut) intBase = box.result;
    intOut = box.result = blendInternals(intBase, spy());
    renderInternals();
  }
  const intLine = line("ai-internals");
  place($id("int-head"), "afterend", intLine);
  wrap("renderInternals", (orig) => function () {
    const box = desk.int;
    if (box && box.result && box.result !== intOut) {
      intBase = box.result;
      try { intOut = box.result = blendInternals(intBase, spy()); } catch (e) { intOut = null; }
      want(["SPY"]);
    }
    const out = orig.apply(this, arguments);
    safe(paintInternals)();
    return out;
  });
  function paintInternals() {
    const s = spy();
    const name = "HMM Broad Market Regime";
    setLine(intLine, name + " (weight 10) · " + (isRead(s) ? "SPY " + s.hmm_regime + (intBase && intOut ? " · score " + intBase.score + " → " + intOut.score + " of 100" : "") : UNREAD + " · excluded from the score"), s);
  }

  // ---------- timeframes ----------
  const frPanel = panel("ai-frames", "LSTM Seq");
  const frAnchor = document.querySelector('[data-dock-page="frames"] .frames-layout');
  place(frAnchor, "afterend", frPanel.box);
  function paintFrames() {
    const key = openSym();
    frames(key);
    const hit = frameCache.get(key);
    const rows = hit ? hit.rows : [];
    const body = FRAMES.map((f) => {
      const r = rows.find((x) => String(x.frame || "").toLowerCase() === f.toLowerCase());
      const v = r && String(r.status || "").toUpperCase() === "LOCKED" ? num(r.lstm_seq_score) : null;
      return [f, v === null ? { text: UNREAD, cls: "unread" } : { text: signed(v), cls: v > 0 ? "up" : v < 0 ? "down" : "" }, (r && r.reason) || (v === null ? (available() ? (hit && hit.error) || (r ? r.status || "" : "No read") : offReason()) : "Closed bars")];
    });
    once(frPanel.body, [key, body], () => [el("p", "muted ai-note", (key || "—") + " · LSTM sequence score, -100 to +100."), table(["Timeframe", "LSTM Seq", "Note"], body)]);
  }

  // ---------- big4 & desk pool ----------
  function readingRows(hostId, rows) {
    const host = $id(hostId);
    if (!host) return;
    rows.forEach(([k, v], i) => {
      let row = host.querySelector('[data-ai-read="' + i + '"]');
      if (!row) {
        row = el("div");
        row.dataset.aiRead = i;
        row.append(el("dt", "", k), el("dd"));
        host.appendChild(row);
      }
      setText(row.lastChild, v, v.indexOf(UNREAD) === 0 ? "ai-unread" : "");
    });
  }
  function paintReadings() {
    const s = get(openSym());
    const sh = num(s.recommended_shares);
    readingRows("readings", [
      ["AI Meta-Label", isRead(s) ? metaText(s) + " · " + shortRegime(s.hmm_regime) + " · GBM " + pct(s.gbm_win_prob) : UNREAD],
      ["PPO Risk Size Hint", isRead(s) && num(s.ppo_size_multiplier) !== null ? mult(s.ppo_size_multiplier) + (sh === null ? "" : " · ~" + Math.round(sh * 10000) / 10000 + " sh") + " · stop " + mult(s.ppo_stop_atr_mult) + " ATR" : UNREAD],
    ]);
  }
  after("renderReadings", paintReadings);
  function paintPool() {
    const s = get(openSym());
    readingRows("dp-tape", [["AI feature · Big Print", featText(s, "big")], ["AI feature · Iceberg Proxy", featText(s, "ice")]]);
  }
  after("renderDeskPoolTape", paintPool);

  // ---------- lean book ----------
  const leanLine = line("ai-lean");
  place($id("lean-open"), "beforeend", leanLine);
  function paintLean() {
    const key = toolSym();
    if (key !== openSym()) want([key]);
    const s = get(key);
    setLine(leanLine, "AI read · " + key + " · " + summary(s), s);
    columns("lean-scan-body", ["AI Prob", "HMM"], 1, (k) => [cProb(get(k)), cRegime(get(k))], { page: "leanbook", cap: 12 });
  }
  after("renderLeanBook", () => { if (on("leanbook")) paintLean(); });

  // ---------- latch desk ----------
  const LATCH_AI_KEY = "paperTraderAiLatch";
  let latchOn = false;
  try { latchOn = localStorage.getItem(LATCH_AI_KEY) === "1"; } catch (e) { latchOn = false; }
  const latchCheck = el("input", "", null, "latch-mode-aimeta");
  latchCheck.type = "checkbox";
  latchCheck.checked = latchOn;
  const latchLabel = el("label", "confirm");
  latchLabel.append(latchCheck, document.createTextNode(" AI Meta Latch"));
  place($id("latch-modes"), "beforeend", latchLabel);
  latchCheck.addEventListener("change", () => {
    latchOn = latchCheck.checked;
    try { localStorage.setItem(LATCH_AI_KEY, latchOn ? "1" : "0"); } catch (e) { /* session only */ }
    latchNote = "";
    renderLatchDesk();
  });
  const latchPanel = panel("ai-latch", "AI Meta Latch");
  const latchLine = line("ai-latch-line");
  const latchBuy = button("AI Meta Latch buy", () => aiOrder(openSym(), "latch", "you"), "buy", "ai-latch-buy");
  const latchHelp = el("p", "muted ai-note");
  latchPanel.body.append(latchLine, latchBuy, latchHelp);
  place($id("latch-modes"), "afterend", latchPanel.box);
  let latchNote = "";
  function latchDetail(s) {
    if (!isRead(s)) return unreadLine(s);
    return "Edge Fire " + (s.edge_fire === true ? "✓" : "✕") + " · " + shortRegime(s.hmm_regime) + (regimeOf(s.hmm_regime) === BULL ? " ✓" : " ✕") + " · GBM " + pct(s.gbm_win_prob) + (s.gbm_win_prob >= GBM_STRONG ? " ✓" : " ✕") + " · Meta " + metaText(s);
  }
  function paintLatch() {
    const key = openSym();
    const s = get(key);
    const box = ensureLatchState();
    const mode = box.runMode || "semi";
    const ready = latchOk(s);
    setText(latchLine, (latchOn ? (ready ? "LATCHED · " : "Waiting · ") : "Off · ") + key + " · " + latchDetail(s), "ai-line " + (!isRead(s) ? "unread" : latchOn && ready ? "up" : "warn"));
    const block = orderBlock(key, "latch");
    latchBuy.hidden = !latchOn || mode === "manual";
    latchBuy.disabled = !!block;
    latchBuy.title = block;
    setText(latchHelp, [latchNote, latchOn ? orderNote : "", "Needs Edge Fire + BULL_TREND + GBM ≥ 65 + meta PASS, with the other AI gates clear. Semi: press buy, then Yes. Full: Latch Arm + Auto opens the Yes sheet. While this mode is checked, automatic latch buys go only through the AI order path."].filter(Boolean).join(" "));
    const body = $id("latch-mode-body");
    if (body) {
      let tr = body.querySelector("tr[data-ai-row]");
      if (!tr) { tr = el("tr"); tr.dataset.aiRow = "1"; for (let i = 0; i < 4; i += 1) tr.appendChild(el("td")); body.appendChild(tr); }
      ["AI Meta Latch", !latchOn ? "Off" : !isRead(s) ? UNREAD : ready ? "On" : "Off", isRead(s) ? pct(s.gbm_win_prob) : "—", latchDetail(s)].forEach((v, i) => setText(tr.children[i], v));
    }
    if (latchOn) columns("latch-scan-body", ["AI Meta Latch"], 1, (k) => { const r = get(k); return [!isRead(r) ? UNREAD : latchOk(r) ? { text: "LATCHED " + pct(r.gbm_win_prob), cls: "up" } : "Wait " + pct(r.gbm_win_prob)]; }, { page: "latchdesk", cap: 12 });
    else if (body && $id("latch-scan-body").closest("table").querySelector("thead tr")._ai) columns("latch-scan-body", ["AI Meta Latch"], 1, () => ["Off"], { cap: 0 });
  }
  after("renderLatchDesk", paintLatch);
  after("syncLatchControlsFromState", () => { if (latchPanel.box.isConnected) paintLatch(); });
  wrap("latchAutoTrade", (orig) => async function () {
    if (!latchOn) return orig.apply(this, arguments);
    const box = ensureLatchState();
    if (!box.arm || box.runMode === "manual" || !desk.auto || !desk.paper || desk.paper.paper !== true || tripped()) return "";
    if (confirmWait) return "Waiting for your answer on the open warning.";
    const key = openSym();
    await refreshStatus(false);
    if (orderBlock(key, "latch")) return "";
    const tag = key + "|latch|aimeta|" + day(get(key).bar_date);
    if (box.acted[tag]) return "";
    if (box.runMode === "semi") {
      box.acted[tag] = Date.now();
      saveLatchSettings();
      latchNote = "Semi: AI Meta Latch ready on " + key + ". Press AI Meta Latch buy and confirm Yes.";
      paintLatch();
      return latchNote;
    }
    const blocked = phoneBuyReason(key) || internalsGate(key) || "";
    if (blocked) { latchNote = "AI Meta Latch skipped: " + blocked; paintLatch(); return latchNote; }
    box.acted[tag] = Date.now();
    saveLatchSettings();
    latchNote = "";
    return aiOrder(key, "latch", "auto");
  });

  // ---------- journal ----------
  const STAMP_HEAD = ["HMM Regime", "GBM Win Prob", "Meta Conf", "PPO Size", "Feature Hash"];
  function stampCells(obj) {
    const st = stampOf(obj);
    if (!st) return STAMP_KEYS.map(() => UNREAD);
    const hash = st.feature_hash ? String(st.feature_hash) : "";
    return [
      st.hmm_regime ? { text: String(st.hmm_regime), cls: tone(st.hmm_regime) } : UNREAD,
      num(st.gbm_win_prob) === null ? UNREAD : pct(st.gbm_win_prob),
      num(st.meta_confidence) === null ? UNREAD : pct(st.meta_confidence),
      num(st.ppo_size_mult) === null ? UNREAD : mult(st.ppo_size_mult),
      hash ? hash.slice(0, 12) : UNREAD,
    ];
  }
  function stampTable(id, list) {
    const body = $id(id);
    if (!body) return;
    const data = Array.from(body.children).map((tr, i) => list[i] || null);
    columns(id, STAMP_HEAD, 0, stampCells, { data });
    Array.from(body.children).forEach((tr, i) => { const st = stampOf(list[i]); if (st && st.feature_hash && tr._ai) tr._ai[4].title = String(st.feature_hash); });
  }
  let journalTrades = [];
  after("fillTrades", (body, trades) => { if (body && body.id === "journal-body") { journalTrades = trades || []; stampTable("journal-body", journalTrades); } });
  function paintJournal() {
    const p = desk.paper;
    const book = p ? currentBook(p) : null;
    stampTable("fills-body", root.PaperJournal ? root.PaperJournal.rows() : (book && book.fills) || []);
    if (p && !journalTrades.length) journalTrades = (p.trades || []).concat((p.book && p.book.option_closed) || []);
    stampTable("journal-body", journalTrades);
  }
  after("renderBook", paintJournal);
  after("paintFillRows", paintJournal);

  // ---------- backtest ----------
  const bt = panel("ai-backtest", "AI Walk-Forward Comparison");
  const btPage = document.querySelector('[data-dock-page="backtest"]');
  if (btPage) btPage.appendChild(bt.box);
  const btRow = el("div", "ai-row");
  const btStart = el("input", "", null, "ai-bt-start"), btEnd = el("input", "", null, "ai-bt-end");
  btStart.type = btEnd.type = "date";
  const lab = (t, i) => { const l = el("label", "ai-field", t); l.appendChild(i); return l; };
  const btRun = button("Run for open ticker", () => runBacktest({ symbol: openSym(), start: btStart.value || null, end: btEnd.value || null }), "", "ai-bt-run");
  const btXrp = button("Run XRP-USD 2025–2026 Audit", () => runBacktest({ symbol: "XRP-USD", start: "2025-01-01", end: "2026-12-01", preset: "xrp" }), "quiet", "ai-bt-xrp");
  btRow.append(lab("Start", btStart), lab("End", btEnd), btRun, btXrp);
  const btProg = el("progress", "ai-progress", null, "ai-bt-progress");
  btProg.max = 100; btProg.value = 0; btProg.hidden = true;
  const btNote = el("p", "muted ai-note", UNREAD + " · no walk-forward report loaded.", "ai-bt-note");
  btNote.setAttribute("role", "status");
  const btOut = el("div", "ai-bt-out", null, "ai-bt-out");
  bt.body.append(btRow, btProg, btNote, btOut);
  let btBusy = false, btSaved = false, btReport = null;
  const COLORS = ["#9aa6b2", "#3ddc97", "#5b9dff", "#e2b15a", "#ff6b7a", "#c084fc", "#67e8f9", "#fb923c", "#f472b6"];

  function btLock(b) { btBusy = b; btRun.disabled = btXrp.disabled = b || !available(); btProg.hidden = !b; }
  function progressPct(p) {
    if (p && typeof p === "object") p = p.pct != null ? p.pct : p.percent != null ? p.percent : p.total ? (p.done / p.total) * 100 : null;
    const n = num(p);
    return n === null ? null : clamp(n <= 1 ? n * 100 : n, 0, 100);
  }
  async function loadSaved() {
    if (btSaved || btBusy || btReport || !available()) return;
    btSaved = true;
    try {
      const d = await api("backtest/saved");
      const r = d.report || d;
      if (btBusy || btReport) return;
      if (Array.isArray(r.modes) && r.modes.length) { showReport(r); setText(btNote, "Saved report loaded."); }
      else setText(btNote, UNREAD + " · " + (d.detail || d.reason || d.error || "no saved walk-forward report."));
    } catch (e) { if (!btBusy && !btReport) setText(btNote, UNREAD + " · " + e.message); }
  }
  async function runBacktest(body) {
    if (btBusy) return;
    if (!body.symbol) { setText(btNote, "Open a market first."); return; }
    if (body.start && body.end && body.start >= body.end) { setText(btNote, "Start must be before End."); return; }
    btLock(true);
    btProg.value = 0;
    setText(btNote, "Starting walk-forward for " + body.symbol + "…");
    try {
      let d = await api("backtest", body);
      const job = d.job;
      const began = Date.now();
      let misses = 0;
      while (d.status !== "done" && d.status !== "error") {
        if (job == null) throw new Error(d.error || d.detail || "No job was started.");
        if (Date.now() - began > 20 * 60000) throw new Error("The walk-forward run took too long.");
        await new Promise((r) => setTimeout(r, 1500));
        try { d = await api("backtest?job=" + encodeURIComponent(job)); misses = 0; } catch (e) { if (++misses > 3) throw e; continue; }
        const p = progressPct(d.progress);
        if (p === null) btProg.removeAttribute("value"); else btProg.value = p;
        setText(btNote, "Running " + body.symbol + (p === null ? "…" : " · " + Math.round(p) + "%"));
      }
      if (d.status === "error" || !d.report) throw new Error(d.error || "No report returned.");
      showReport(d.report);
      setText(btNote, "Walk-forward finished for " + (d.report.symbol || body.symbol) + ".");
    } catch (e) { setText(btNote, "Walk-forward failed: " + e.message); } finally { btLock(false); }
  }
  function curveOf(m) { return (Array.isArray(m.curve) ? m.curve : []).map((c) => (Array.isArray(c) ? [Date.parse(c[0]), num(c[1])] : [Date.parse(c && c.date), num(c && c.equity)])).filter((c) => Number.isFinite(c[0]) && c[1] !== null); }
  function drawCurves(canvas, modes) {
    const W = 900, H = 280, L = 70, R = 12, T = 12, B = 26;
    canvas.width = W; canvas.height = H;
    const ctx = canvas.getContext("2d");
    const curves = modes.map(curveOf);
    const all = [].concat(...curves);
    if (!all.length) return false;
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
    all.forEach(([x, y]) => { x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); });
    if (x1 === x0) x1 = x0 + 1;
    if (y1 === y0) y1 = y0 + 1;
    const X = (x) => L + ((x - x0) / (x1 - x0)) * (W - L - R), Y = (y) => T + ((y1 - y) / (y1 - y0)) * (H - T - B);
    ctx.font = "12px Segoe UI, sans-serif";
    ctx.strokeStyle = "#2c3644"; ctx.fillStyle = "#93a0ae";
    for (let i = 0; i <= 4; i += 1) {
      const v = y0 + ((y1 - y0) * i) / 4;
      ctx.beginPath(); ctx.moveTo(L, Y(v)); ctx.lineTo(W - R, Y(v)); ctx.stroke();
      ctx.fillText(Math.round(v).toLocaleString("en-US"), 4, Y(v) + 4);
    }
    ctx.fillText(new Date(x0).toISOString().slice(0, 10), L, H - 6);
    ctx.textAlign = "right";
    ctx.fillText(new Date(x1).toISOString().slice(0, 10), W - R, H - 6);
    curves.forEach((c, i) => {
      ctx.strokeStyle = COLORS[i % COLORS.length]; ctx.lineWidth = 1.8;
      ctx.beginPath();
      c.forEach(([x, y], k) => (k ? ctx.lineTo(X(x), Y(y)) : ctx.moveTo(X(x), Y(y))));
      ctx.stroke();
    });
    return true;
  }
  function showReport(r) {
    btReport = r;
    const modes = Array.isArray(r.modes) ? r.modes : [];
    // The walk-forward backtester reports win_rate and max_dd in percent.
    const ws = 1, ds = 1;
    const pc = (v, k) => (num(v) === null ? "—" : (v * k).toFixed(1) + "%");
    const cnt = (v) => (num(v) === null ? "—" : String(v));
    const pnl = (v) => ({ text: money(v), cls: v > 0 ? "up" : v < 0 ? "down" : "" });
    const out = [el("p", "ai-line", [r.symbol, [r.start, r.end].filter(Boolean).join(" → "), r.generated_at ? "generated " + String(r.generated_at).slice(0, 10) : ""].filter(Boolean).join(" · "))];
    const cmp = table(["Mode", "Trades", "Win rate", "Net P/L", "Max DD", "Profit factor", "Sharpe", "Latency", "Losses prevented", "Blocked HMM", "Blocked GBM", "Blocked meta"],
      modes.map((m) => [m.label || m.id, cnt(m.trades), m.trades ? pc(m.win_rate, ws) : "—", pnl(m.net_pnl), pc(m.max_dd, ds), fixed(m.profit_factor), fixed(m.sharpe), num(m.latency_ms) === null ? "—" : fixed(m.latency_ms, m.latency_ms < 1 ? 2 : 1) + " ms", cnt(m.losses_prevented), cnt(m.blocked_hmm), cnt(m.blocked_gbm), cnt(m.blocked_meta)]), "ai-cmp");
    out.push(cmp);
    const canvas = el("canvas", "ai-curve");
    canvas.setAttribute("aria-label", "Equity curves");
    if (drawCurves(canvas, modes)) {
      const legend = el("div", "ai-legend");
      modes.forEach((m, i) => { const it = el("span"); const sw = el("i"); sw.style.background = COLORS[i % COLORS.length]; it.append(sw, document.createTextNode(m.label || m.id)); legend.appendChild(it); });
      out.push(el("h4", "", "Equity curves"), legend, canvas);
    } else out.push(el("p", "muted", "No equity curve in this report."));
    const notes = Array.isArray(r.notes) ? r.notes : r.notes ? [r.notes] : [];
    if (notes.length) { const ul = el("ul", "safe-list"); notes.forEach((n) => ul.appendChild(el("li", "", String(n)))); out.push(el("h4", "", "Notes"), ul); }
    if (modes.length) {
      const pick = el("select", "", null, "ai-bt-mode");
      modes.forEach((m, i) => { const o = el("option", "", m.label || m.id); o.value = i; pick.appendChild(o); });
      const list = el("div");
      const show = () => {
        const t = modes[Number(pick.value)].trade_list || [];
        list.replaceChildren(t.length ? table(["Entered", "Exited", "Entry", "Exit", "P/L", "Why"], t.map((x) => [x.entry_date, x.exit_date, price(x.entry), price(x.exit), pnl(x.pnl), x.reason || ""])) : el("p", "muted", "No trades in this mode."));
      };
      const aiIdx = modes.findIndex((m) => /(^|_)ai/i.test(String(m.id || "")));
      pick.value = String(aiIdx >= 0 && (modes[aiIdx].trade_list || []).length ? aiIdx : 0);
      pick.addEventListener("change", show);
      show();
      out.push(el("h4", "", "Trade list"), lab("Mode", pick), list);
    }
    btOut.replaceChildren(...out);
  }
  function paintBacktest() {
    setText(btRun, "Run for " + (openSym() || "open ticker"));
    btRun.disabled = btXrp.disabled = btBusy || !available();
    if (!available() && !btReport) setText(btNote, UNREAD + " · " + offReason());
    loadSaved();
  }

  // ---------- signals ----------
  const hp = panel("ai-health", "AI Model Health, Latency & PSI Drift");
  const hpBody = el("div");
  hp.body.append(hpBody, trainButton("ai-train-signals"));
  place($id("desk-green-final"), "afterend", hp.box);
  function ratio(v) { const n = num(v); return n === null ? "—" : (n <= 1 ? n * 100 : n).toFixed(1) + "%"; }
  function countOf(v) { return Array.isArray(v) ? String(v.length) : num(v) !== null ? String(v) : v && typeof v === "object" ? String(Object.keys(v).length) : "—"; }
  function paintHealth() {
    const s = get(openSym());
    const h = health();
    const ms0 = num(h.latency_ms) !== null ? num(h.latency_ms) : num(s.latency_ms);
    const ms = !isRead(s) && !ms0 ? null : ms0;
    const psi = num(h.psi) !== null ? num(h.psi) : num(s.psi);
    const st = modelState();
    const auc = num(h.wf_auc);
    const chk = (name, ok, text) => [name, ok === null ? { text: UNREAD, cls: "unread" } : { text: ok ? "GREEN" : "RED", cls: ok ? "up" : "down" }, text];
    const backends = h.backends && typeof h.backends === "object" ? Object.keys(h.backends).map((k) => k + ": " + h.backends[k]).join(" · ") : "";
    const rows = [
      chk("Model state", available() && status ? st === "READY" : null, st + (s.model_version ? " · " + s.model_version : "")),
      chk("Inference latency", ms === null ? null : ms < LATENCY_MAX, (ms === null ? "—" : fixed(ms, 1) + " ms") + " · target under 50 ms"),
      chk("PSI drift", psi === null ? null : psi <= PSI_MAX, (psi === null ? "—" : fixed(psi, 3)) + " · above 0.25 switches to shadow advisory only"),
      chk("Walk-forward AUC", auc === null ? null : auc > 0.5, fixed(auc, 3) + " · accuracy " + ratio(h.wf_accuracy) + " vs base rate " + ratio(h.base_rate)),
      chk("Training data", num(h.samples) === null ? null : num(h.samples) > 0, countOf(h.samples) + " samples · age " + (num(h.age_hours) === null ? "—" : fixed(h.age_hours, 1) + " h") + (h.trained_at ? " · trained " + h.trained_at : "")),
      chk("Features", h.features_kept == null || (num(h.samples) === null && countOf(h.features_kept) === "0") ? null : Number(countOf(h.features_kept)) > 0, countOf(h.features_kept) + " kept · " + countOf(h.features_pruned) + " pruned"),
      chk("Closed-bar read", isRead(s) ? true : null, isRead(s) ? day(s.bar_date) + (s.feature_hash ? " · " + String(s.feature_hash).slice(0, 12) : "") : why(s)),
    ];
    once(hpBody, [openSym(), rows, backends, trainNote], () => [el("p", "muted ai-note", (openSym() || "—") + (backends ? " · " + backends : "") + (trainNote ? " · " + trainNote : "")), table(["Check", "State", "Detail"], rows)]);
  }

  // ---------- alerts & tools home ----------
  const alertLine = line("ai-alerts");
  place($id("alert-note"), "afterend", alertLine);
  const toolsLine = line("ai-tools");
  place($id("tools-ticker-boxes"), "afterend", toolsLine);
  function paintAlerts() { const s = get(openSym()); setLine(alertLine, "AI alerts for HMM regime shifts and PSI drift (above 0.25) land in this log. Now: " + (openSym() || "—") + " · " + (isRead(s) ? s.hmm_regime + " · PSI " + fixed(s.psi != null ? s.psi : health().psi, 3) : UNREAD), s); }
  function paintTools() { const s = get(openSym()); setLine(toolsLine, "AI · " + (openSym() || "—") + " · " + summary(s), s); }

  // ---------- scheduling ----------
  const PAGES = {
    chart: paintChartLine, markets: paintMarkets, trade: paintTrade,
    "dock:home": paintTools, "dock:f401k": paint401k, "dock:optionsdesk": paintOptions, "dock:study": paintStudy,
    "dock:strategies": paintStrategies, "dock:productscan": paintProduct, "dock:squeeze": paintSqueeze,
    "dock:scorecard": () => { want(["SPY"]); paintAlign(); }, "dock:scout": () => { want(["SPY"]); paintAlign(); },
    "dock:fibs": paintFibs, "dock:cycle": paintCycle, "dock:quants": paintQuants, "dock:rangeprint": paintRange,
    "dock:forecast": paintForecastCols, "dock:internals": () => { want(["SPY"]); paintInternals(); },
    "dock:frames": paintFrames, "dock:readings": paintReadings, "dock:deskpool": paintPool, "dock:leanbook": paintLean,
    "dock:latchdesk": paintLatch, "dock:journal": paintJournal, "dock:backtest": paintBacktest, "dock:signals": paintHealth, "dock:alerts": paintAlerts,
  };
  let paintTimer = 0;
  function paintAll() {
    safe(paintHeader)();
    setText(killLine, killText());
    if (modalSym && confirmWait) safe(fillCard)(modalCard, modalSym);
    const fn = PAGES[view()];
    if (fn) safe(fn)();
  }
  function schedule() { if (!paintTimer) paintTimer = setTimeout(() => { paintTimer = 0; paintAll(); }, 80); }
  onChange(() => {
    safe(syncSpy)();
    safe(reboostFires)();
    if (on("forecast") && desk.forecast && (desk.forecast.open || desk.forecast.board)) safe(renderForecast)();
    schedule();
  });
  after("showDock", schedule);
  after("showPhoneTab", schedule);
  after("render", () => { if (openSym() && openSym() !== statusSym) refreshStatus(true); schedule(); });

  // Pages drawn by self-contained modules: repaint only when new foreign nodes arrive.
  if (typeof MutationObserver !== "undefined") {
    ["opt-desk-board", "opt-best-body", "fibs-entry-body", "fibs-signal", "qvs-symbol", "rp-symbol"].forEach((id) => {
      const n = $id(id);
      if (!n) return;
      new MutationObserver((records) => {
        if (records.some((r) => r.target === n)) schedule();
      }).observe(n, { childList: true });
    });
  }

  // One slow heartbeat. It only touches the network when a read is due.
  setInterval(() => {
    if (document.hidden || !openSym()) return;
    const due = modelState() === "TRAINING" && trainPolls < 40 ? 6000 : 60000;
    if (openSym() !== statusSym || Date.now() - statusAt >= due) refreshStatus(false);
    else if (Array.from(cache.values()).some((c) => c.signal.model_state === "TRAINING" && c.tries < MAX_TRAIN_POLLS)) schedule();
  }, 3000);

  safe(paintHeader)();
  safe(paintTrade)();
  safe(paintReadings)();
  safe(paintPool)();
  safe(paintAlign)();
  if (desk.picks && desk.picks.length) pinRows.set("today", desk.picks.filter((r) => r && r.symbol));
  if (desk.fires && desk.fires.length) pinRows.set("fire-five", desk.fires.filter((r) => r && r.symbol));
  if (usesAi()) safe(rerunStudy)();
  if (openSym()) refreshStatus(true);
  schedule();
})(typeof window !== "undefined" ? window : globalThis);
