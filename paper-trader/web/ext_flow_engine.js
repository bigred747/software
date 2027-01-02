/* Order blocks and Rung Desk (multi-timeframe ATR trailing zones). Pure closed-bar math. Paper only. */
(function (root) {
  "use strict";

  const OB_DEFAULTS = { periods: 5, threshold: 0, useWicks: false, showCloud: true, showBullChannel: true, showBearChannel: true };
  const TRAIL_DEFAULTS = { atrPeriod: 28, atrFactor: 5, trailType: "modified", firstTrade: "long", fib1: 61.8, fib2: 78.6, fib3: 88.6 };
  const FRAMES = ["1m", "5m", "15m", "30m", "1h", "4h", "1D", "1W", "1M", "1Q"];
  const MINUTES = { "1m": 1, "5m": 5, "15m": 15, "30m": 30, "39m": 39, "1h": 60, "78m": 78, "195m": 195, "4h": 240 };

  const RULES = {
    id: "rungdesk",
    name: "Rung Desk",
    rungs: [1, 2, 3, 4, 5],
    minReady: 3,
    minFrames: 6,
    enterShare: 0.6,
    exitShare: 0.4,
    minBars: 120,
    warm: 90,
  };

  function num(value, fallback, lo, hi) {
    const n = value === "" || value == null ? NaN : Number(value);
    return Number.isFinite(n) ? Math.min(hi, Math.max(lo, n)) : fallback;
  }
  function flag(value, fallback) {
    return typeof value === "boolean" ? value : fallback;
  }

  function obSettings(raw) {
    const o = raw || {};
    return {
      periods: Math.round(num(o.periods, OB_DEFAULTS.periods, 1, 50)),
      threshold: num(o.threshold, OB_DEFAULTS.threshold, 0, 100),
      useWicks: flag(o.useWicks, OB_DEFAULTS.useWicks),
      showCloud: flag(o.showCloud, OB_DEFAULTS.showCloud),
      showBullChannel: flag(o.showBullChannel, OB_DEFAULTS.showBullChannel),
      showBearChannel: flag(o.showBearChannel, OB_DEFAULTS.showBearChannel),
    };
  }

  function trailSettings(raw) {
    const o = raw || {};
    let fibs = [num(o.fib1, 61.8, 1, 99), num(o.fib2, 78.6, 1, 99), num(o.fib3, 88.6, 1, 99)];
    if (!(fibs[0] < fibs[1] && fibs[1] < fibs[2])) fibs = [61.8, 78.6, 88.6];
    return {
      atrPeriod: Math.round(num(o.atrPeriod, TRAIL_DEFAULTS.atrPeriod, 2, 200)),
      atrFactor: num(o.atrFactor, TRAIL_DEFAULTS.atrFactor, 0.5, 20),
      trailType: o.trailType === "unmodified" ? "unmodified" : "modified",
      firstTrade: o.firstTrade === "short" ? "short" : "long",
      fib1: fibs[0], fib2: fibs[1], fib3: fibs[2],
    };
  }

  function closedOnly(bars, forming) {
    const list = Array.isArray(bars) ? bars : [];
    return forming && list.length ? list.slice(0, -1) : list;
  }

  /* ---------- Order blocks ---------- */

  // A block at index b is confirmed on the close of bar b + periods.
  function orderBlocks(bars, options) {
    const cfg = obSettings(options);
    const list = closedOnly(bars, options && options.forming);
    const n = cfg.periods;
    const blocks = [];
    const bull = new Array(list.length).fill(null);
    const bear = new Array(list.length).fill(null);
    let up = 0;
    let down = 0;
    let lastBull = null;
    let lastBear = null;
    for (let i = 0; i < list.length; i += 1) {
      const bar = list[i];
      up = bar.close > bar.open ? up + 1 : 0;
      down = bar.close < bar.open ? down + 1 : 0;
      const b = i - n;
      if (b >= 0) {
        const ob = list[b];
        const move = ob.close !== 0 ? (Math.abs(ob.close - list[i].close) / ob.close) * 100 : NaN;
        const relevant = move >= cfg.threshold;
        let block = null;
        if (relevant && ob.close < ob.open && up === n) {
          const high = cfg.useWicks ? ob.high : ob.open;
          block = { side: "bull", high, low: ob.low };
        } else if (relevant && ob.close > ob.open && down === n) {
          const low = cfg.useWicks ? ob.low : ob.open;
          block = { side: "bear", high: ob.high, low };
        }
        if (block) {
          block.avg = (block.high + block.low) / 2;
          block.index = b;
          block.confirmIndex = i;
          block.date = ob.date;
          block.confirmDate = list[i].date;
          block.move = move;
          blocks.push(block);
          if (block.side === "bull") lastBull = block;
          else lastBear = block;
        }
      }
      if (lastBull) bull[i] = { high: lastBull.high, low: lastBull.low, avg: lastBull.avg, cloud: i > 0 && bull[i - 1] != null && bull[i - 1].high === lastBull.high };
      if (lastBear) bear[i] = { high: lastBear.high, low: lastBear.low, avg: lastBear.avg, cloud: i > 0 && bear[i - 1] != null && bear[i - 1].high === lastBear.high };
    }
    return { settings: cfg, count: list.length, blocks, bull, bear };
  }

  // Blocks confirmed after `seenDate` (the last closed bar already checked). With no prior check,
  // only a block confirmed on the newest closed bar counts as new.
  function newBlocks(result, seenDate, bars) {
    const blocks = (result && result.blocks) || [];
    if (!seenDate) return blocks.filter((block) => block.confirmIndex === result.count - 1);
    const list = bars || [];
    let seen = -1;
    for (let i = result.count - 1; i >= 0; i -= 1) {
      if (list[i] && String(list[i].date) <= String(seenDate)) { seen = i; break; }
    }
    if (seen < 0) return blocks.filter((block) => block.confirmIndex === result.count - 1);
    return blocks.filter((block) => block.confirmIndex > seen);
  }

  /* ---------- ATR trail ---------- */

  function trueRanges(list, cfg) {
    const p = cfg.atrPeriod;
    const out = new Array(list.length).fill(null);
    let sum = 0;
    for (let i = 0; i < list.length; i += 1) {
      const bar = list[i];
      const range = bar.high - bar.low;
      sum += range;
      if (i >= p) sum -= list[i - p].high - list[i - p].low;
      if (i === 0) {
        if (cfg.trailType === "unmodified") out[i] = range;
        continue;
      }
      const prev = list[i - 1];
      if (cfg.trailType === "unmodified") {
        out[i] = Math.max(range, Math.abs(bar.high - prev.close), Math.abs(bar.low - prev.close));
        continue;
      }
      if (i < p - 1) continue;
      const hiLo = Math.min(range, (1.5 * sum) / p);
      const hRef = bar.low <= prev.high ? bar.high - prev.close : bar.high - prev.close - 0.5 * (bar.low - prev.high);
      const lRef = bar.high >= prev.low ? prev.close - bar.low : prev.close - bar.low - 0.5 * (prev.low - bar.high);
      out[i] = Math.max(hiLo, hRef, lRef);
    }
    return out;
  }

  // Wilder average seeded with the first defined true range, so the trail starts on the first bar
  // where the true range is defined.
  function wilder(values, p) {
    const out = new Array(values.length).fill(null);
    let avg = null;
    for (let i = 0; i < values.length; i += 1) {
      if (values[i] == null) continue;
      avg = avg == null ? values[i] : avg + (values[i] - avg) / p;
      out[i] = avg;
    }
    return out;
  }

  function zoneOf(dir, close, f1, f2, f3) {
    if (dir > 0) {
      if (close > f1) return 1;
      if (close > f2) return 2;
      if (close > f3) return 3;
      return 4;
    }
    if (close < f1) return 1;
    if (close < f2) return 2;
    if (close < f3) return 3;
    return 4;
  }

  function atrTrail(bars, options) {
    const cfg = trailSettings(options);
    const list = closedOnly(bars, options && options.forming);
    const atr = wilder(trueRanges(list, cfg), cfg.atrPeriod);
    const rows = new Array(list.length).fill(null);
    let prev = null;
    for (let i = 0; i < list.length; i += 1) {
      if (atr[i] == null || i < cfg.atrPeriod - 1) continue;
      const bar = list[i];
      const loss = cfg.atrFactor * atr[i];
      let dir;
      let trail;
      let ex;
      let flip = false;
      if (!prev) {
        dir = cfg.firstTrade === "short" ? -1 : 1;
        trail = dir > 0 ? bar.close - loss : bar.close + loss;
        ex = dir > 0 ? bar.high : bar.low;
      } else if (prev.dir > 0) {
        if (bar.close > prev.trail) { dir = 1; trail = Math.max(prev.trail, bar.close - loss); ex = Math.max(prev.ex, bar.high); }
        else { dir = -1; trail = bar.close + loss; ex = bar.low; flip = true; }
      } else if (bar.close < prev.trail) {
        dir = -1; trail = Math.min(prev.trail, bar.close + loss); ex = Math.min(prev.ex, bar.low);
      } else { dir = 1; trail = bar.close - loss; ex = bar.high; flip = true; }
      const f1 = ex + ((trail - ex) * cfg.fib1) / 100;
      const f2 = ex + ((trail - ex) * cfg.fib2) / 100;
      const f3 = ex + ((trail - ex) * cfg.fib3) / 100;
      prev = { dir, trail, ex, f1, f2, f3, flip, zone: zoneOf(dir, bar.close, f1, f2, f3) };
      rows[i] = prev;
    }
    return { settings: cfg, rows, last: prev };
  }

  /* ---------- Forming bars per timeframe ---------- */

  function clock(zone, now) {
    const parts = new Intl.DateTimeFormat("en-CA", { timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(now || new Date());
    const pick = (type) => (parts.find((part) => part.type === type) || {}).value || "";
    return pick("year") + "-" + pick("month") + "-" + pick("day") + " " + pick("hour") + ":" + pick("minute");
  }
  function stamp(text) {
    const s = String(text || "");
    return Date.parse(s.slice(0, 10) + "T" + (s.length >= 16 ? s.slice(11, 16) : "00:00") + ":00Z");
  }

  // True while the newest bar of `frame` has not finished. Feed stamps for weeks and months can sit
  // one day before the period starts, so weekly and monthly periods are measured from the stamp.
  function isForming(bars, frame, crypto, now) {
    const list = bars || [];
    if (!list.length) return false;
    const last = String(list[list.length - 1].date || "");
    const at = clock(crypto ? "UTC" : "America/New_York", now);
    const today = at.slice(0, 10);
    const DAY = 86400000;
    if (frame === "1Q") {
      const q = today.slice(0, 4) + "-Q" + Math.ceil(Number(today.slice(5, 7)) / 3);
      return last >= q;
    }
    if (MINUTES[frame]) {
      if (last.length < 16) return last >= today;
      const age = (stamp(at) - stamp(last)) / 60000;
      return age < MINUTES[frame];
    }
    if (frame === "1W") return stamp(today) - stamp(last) < 7 * DAY;
    if (frame === "1M") {
      // A stamp on the last day of a month opens the following month.
      const shifted = new Date(stamp(last) + DAY).toISOString().slice(0, 7);
      return shifted >= today.slice(0, 7);
    }
    return last.slice(0, 10) >= today;
  }

  function frameLabel(frame, row) {
    return row ? frame + ": ZONE " + row.zone : frame + ": —";
  }

  function frameBoard(barsById, options) {
    const o = options || {};
    const rows = FRAMES.map((frame) => {
      const bars = (barsById && barsById[frame]) || [];
      const forming = isForming(bars, frame, !!o.crypto, o.now);
      const read = atrTrail(bars, Object.assign({}, o.settings || {}, { forming }));
      const row = read.last;
      return { frame, ready: !!row, dir: row ? row.dir : 0, zone: row ? row.zone : 0, trail: row ? row.trail : null, label: frameLabel(frame, row), count: read.rows.length };
    });
    const ready = rows.filter((row) => row.ready).length;
    const longs = rows.filter((row) => row.dir > 0).length;
    const day = rows.find((row) => row.frame === "1D");
    let verdict = "UNREAD";
    if (ready >= RULES.minFrames && day.ready) {
      const share = longs / ready;
      if (day.dir < 0 || day.zone >= 3 || share < RULES.exitShare) verdict = "EXIT";
      else verdict = share >= RULES.enterShare ? "BUY" : "HOLD";
    }
    return { rows, ready, longs, shorts: ready - longs, verdict };
  }

  // The live call on the Strategies board comes from the ten real timeframes.
  function tenFrameCall(baseCall, verdict) {
    const holding = baseCall === "HOLD" || baseCall === "SELL";
    if (verdict === "UNREAD") return baseCall === "BUY" ? "WAIT" : baseCall;
    if (holding) return verdict === "EXIT" ? "SELL" : "HOLD";
    return verdict === "BUY" ? "BUY" : "WAIT";
  }

  /* ---------- Rung Desk strategy ---------- */

  // Each rung groups `size` consecutive closed bars. A rung bar joins the vote on the base bar
  // that completes it and holds until the next rung bar completes.
  function rungSeries(list, size, settings) {
    const groups = [];
    for (let start = 0; start + size <= list.length; start += size) {
      let high = -Infinity;
      let low = Infinity;
      for (let k = start; k < start + size; k += 1) {
        if (list[k].high > high) high = list[k].high;
        if (list[k].low < low) low = list[k].low;
      }
      groups.push({ open: list[start].open, high, low, close: list[start + size - 1].close });
    }
    const rows = atrTrail(groups, settings).rows;
    const out = new Array(list.length).fill(null);
    let held = null;
    for (let i = 0; i < list.length; i += 1) {
      if ((i + 1) % size === 0) held = rows[(i + 1) / size - 1];
      out[i] = held;
    }
    return out;
  }

  function rungPlan(bars, options) {
    const list = closedOnly(bars, options && options.forming);
    const count = list.length;
    if (count < RULES.minBars) return { ready: false, why: "Needs at least " + RULES.minBars + " bars." };
    const series = RULES.rungs.map((size) => rungSeries(list, size, TRAIL_DEFAULTS));
    const votes = new Array(count);
    const enter = new Array(count).fill(false);
    const exit = new Array(count).fill(false);
    for (let i = 0; i < count; i += 1) {
      let ready = 0;
      let longs = 0;
      for (let r = 0; r < series.length; r += 1) {
        const row = series[r][i];
        if (!row) continue;
        ready += 1;
        if (row.dir > 0) longs += 1;
      }
      const base = series[0][i];
      votes[i] = { ready, longs };
      if (!base || ready < RULES.minReady) continue;
      const share = longs / ready;
      enter[i] = base.dir > 0 && base.zone <= 2 && share >= RULES.enterShare;
      exit[i] = base.dir < 0 || base.zone >= 3 || share < RULES.exitShare;
    }
    return { ready: true, warm: RULES.warm, enter, exit, votes, base: series[0], last: votes[count - 1] };
  }

  const api = { OB_DEFAULTS, TRAIL_DEFAULTS, FRAMES, RULES, obSettings, trailSettings, orderBlocks, newBlocks, trueRanges, atrTrail, zoneOf, isForming, frameLabel, frameBoard, tenFrameCall, rungSeries, rungPlan };
  root.PaperFlow = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
