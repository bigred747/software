/* Paper Trader · F401k Tools tab. Paper math + optional closed daily bars only.
   Live trading stays HARD-LOCKED. Not tax advice. Not a forecast. Guidance only. */
(function (root) {
  "use strict";

  const PROFILE_KEY = "paperTraderF401kProfile";
  const LEDGER_KEY = "paperTraderF401kLedger";
  const GROWTH_SYMBOLS = ["VOO", "QQQM", "SCHG", "SMH", "AVUV"];
  const RETIRE_SLEEVE = [
    { sym: "AOD", pct: 10 },
    { sym: "JEPI", pct: 15 },
    { sym: "JEPQ", pct: 10 },
    { sym: "SCHD", pct: 15 },
    { sym: "O", pct: 10 },
    { sym: "VOO", pct: 22 },
    { sym: "QQQM", pct: 13 },
    { sym: "SGOV", pct: 5 },
  ];

  const DEFAULT_PROFILE = {
    balance: 185000,
    age: 65,
    years_growth: 3,
    years_retire: 20,
    monthly_draw: 1450,
    reinvest_pct: 20,
    tax_year: 2027,
    filing_status: "Single",
    pay_periods: 26,
    current_salary: 85000,
    raise_pct: 5,
    current_401k: 24000,
    current_fed_withheld: 6200,
    current_co_withheld: 2200,
    desired_refund: 600,
    webhook_url: "",
    chk_1: false,
    chk_2: false,
    chk_3: false,
    chk_4: false,
  };

  const FED = {
    2026: {
      Single: {
        brackets: [
          [0, 12200, 0.1],
          [12200, 49400, 0.12],
          [49400, 105700, 0.22],
          [105700, 201775, 0.24],
          [201775, 256225, 0.32],
          [256225, 641975, 0.35],
          [641975, Infinity, 0.37],
        ],
        std: 15750,
        senior_bonus: 2000,
      },
      MFJ: {
        brackets: [
          [0, 24400, 0.1],
          [24400, 98800, 0.12],
          [98800, 211400, 0.22],
          [211400, 403550, 0.24],
          [403550, 512450, 0.32],
          [512450, 768700, 0.35],
          [768700, Infinity, 0.37],
        ],
        std: 31500,
        senior_bonus: 1600,
      },
    },
    2027: {
      Single: {
        brackets: [
          [0, 12550, 0.1],
          [12550, 50800, 0.12],
          [50800, 108600, 0.22],
          [108600, 207350, 0.24],
          [207350, 263250, 0.32],
          [263250, 659050, 0.35],
          [659050, Infinity, 0.37],
        ],
        std: 16150,
        senior_bonus: 2050,
      },
      MFJ: {
        brackets: [
          [0, 25100, 0.1],
          [25100, 101600, 0.12],
          [101600, 217200, 0.22],
          [217200, 414700, 0.24],
          [414700, 526500, 0.32],
          [526500, 789800, 0.35],
          [789800, Infinity, 0.37],
        ],
        std: 32300,
        senior_bonus: 1650,
      },
    },
  };

  const CO_TAX = {
    2026: { mode: "flat", rate: 0.044 },
    2027: {
      mode: "grad",
      brackets: [
        [0, 52000, 0.04],
        [52000, 105000, 0.045],
        [105000, 210000, 0.048],
        [210000, Infinity, 0.049],
      ],
    },
  };

  // Keep in step with tools/master_401k_planner.py and master_finance_ui.js.
  const DEFERRAL_LIMIT = { 2026: 24500, 2027: 25500 };
  const CATCH_UP_50 = { 2026: 8000, 2027: 8500 };
  const CATCH_UP_60_63 = { 2026: 11250, 2027: 11750 };
  const LIMIT_SOURCE = { 2026: "IRS Notice 2025-67", 2027: "IRS Notice 2026-66" };

  const engineState = { profile: null, last: null, bound: false };

  function $(id) {
    return root.document && root.document.getElementById(id);
  }

  function money(n) {
    if (n == null || !Number.isFinite(n)) return "—";
    return "$" + Math.round(n).toLocaleString("en-US");
  }

  function pct(n, digits) {
    if (n == null || !Number.isFinite(n)) return "—";
    return (digits != null ? n.toFixed(digits) : String(Math.round(n * 1000) / 10)) + "%";
  }

  function num(v, fallback) {
    const x = Number(v);
    return Number.isFinite(x) ? x : fallback;
  }

  function readProfile() {
    const base = Object.assign({}, DEFAULT_PROFILE);
    try {
      const saved = JSON.parse(localStorage.getItem(PROFILE_KEY) || "{}");
      if (saved && typeof saved === "object") {
        Object.keys(base).forEach((key) => {
          if (saved[key] !== undefined) base[key] = saved[key];
        });
      }
    } catch (error) {
      /* defaults */
    }
    base.balance = num(base.balance, DEFAULT_PROFILE.balance);
    base.age = Math.max(18, Math.min(100, Math.round(num(base.age, DEFAULT_PROFILE.age))));
    base.tax_year = base.tax_year === 2026 ? 2026 : 2027;
    base.filing_status = base.filing_status === "MFJ" ? "MFJ" : "Single";
    base.pay_periods = Math.max(1, Math.round(num(base.pay_periods, 26)));
    [1, 2, 3, 4].forEach((i) => {
      base["chk_" + i] = !!base["chk_" + i];
    });
    engineState.profile = base;
    return base;
  }

  function saveProfile(profile) {
    try {
      localStorage.setItem(PROFILE_KEY, JSON.stringify(profile || readProfile()));
    } catch (error) {
      /* page still runs */
    }
  }

  function profileFromDom() {
    const p = readProfile();
    const map = {
      f401k_balance: "balance",
      f401k_age: "age",
      f401k_years_growth: "years_growth",
      f401k_years_retire: "years_retire",
      f401k_monthly_draw: "monthly_draw",
      f401k_reinvest_pct: "reinvest_pct",
      f401k_tax_year: "tax_year",
      f401k_filing_status: "filing_status",
      f401k_pay_periods: "pay_periods",
      f401k_current_salary: "current_salary",
      f401k_raise_pct: "raise_pct",
      f401k_current_401k: "current_401k",
      f401k_current_fed_withheld: "current_fed_withheld",
      f401k_current_co_withheld: "current_co_withheld",
      f401k_desired_refund: "desired_refund",
      f401k_webhook_url: "webhook_url",
    };
    Object.keys(map).forEach((id) => {
      const el = $(id);
      if (!el) return;
      const key = map[id];
      if (el.type === "number" || el.type === "range") p[key] = num(el.value, p[key]);
      else if (key === "tax_year") p[key] = Number(el.value) === 2026 ? 2026 : 2027;
      else if (key === "filing_status") p[key] = String(el.value).toUpperCase() === "MFJ" ? "MFJ" : "Single";
      else p[key] = el.value;
    });
    [1, 2, 3, 4].forEach((i) => {
      const box = $("f401k_chk_" + i) || $("chk_" + i);
      if (box && box.type === "checkbox") p["chk_" + i] = !!box.checked;
    });
    engineState.profile = p;
    return p;
  }

  function pushProfileToDom(profile) {
    const p = profile || readProfile();
    const map = {
      f401k_balance: "balance",
      f401k_age: "age",
      f401k_years_growth: "years_growth",
      f401k_years_retire: "years_retire",
      f401k_monthly_draw: "monthly_draw",
      f401k_reinvest_pct: "reinvest_pct",
      f401k_tax_year: "tax_year",
      f401k_filing_status: "filing_status",
      f401k_pay_periods: "pay_periods",
      f401k_current_salary: "current_salary",
      f401k_raise_pct: "raise_pct",
      f401k_current_401k: "current_401k",
      f401k_current_fed_withheld: "current_fed_withheld",
      f401k_current_co_withheld: "current_co_withheld",
      f401k_desired_refund: "desired_refund",
      f401k_webhook_url: "webhook_url",
    };
    Object.keys(map).forEach((id) => {
      const el = $(id);
      if (!el) return;
      el.value = p[map[id]];
    });
    [1, 2, 3, 4].forEach((i) => {
      const box = $("f401k_chk_" + i) || $("chk_" + i);
      if (box && box.type === "checkbox") box.checked = !!p["chk_" + i];
    });
  }

  function federalTax(taxable, year, status) {
    const table = FED[year] && FED[year][status];
    if (!table || !(taxable > 0)) return 0;
    let tax = 0;
    table.brackets.forEach((row) => {
      const [lo, hi, rate] = row;
      if (taxable <= lo) return;
      const amount = Math.min(taxable, hi) - lo;
      if (amount > 0) tax += amount * rate;
    });
    return Math.max(0, tax);
  }

  function coloradoTax(taxable, year) {
    if (!(taxable > 0)) return 0;
    const row = CO_TAX[year] || CO_TAX[2027];
    if (row.mode === "flat") return taxable * row.rate;
    let tax = 0;
    let prev = 0;
    row.brackets.forEach(([lo, hi, rate]) => {
      const chunk = Math.max(0, Math.min(taxable, hi) - Math.max(prev, lo));
      tax += chunk * rate;
      prev = hi;
    });
    return tax;
  }

  function standardDeduction(profile) {
    const year = profile.tax_year;
    const status = profile.filing_status;
    const table = FED[year] && FED[year][status];
    if (!table) return 0;
    let ded = table.std;
    if (profile.age >= 65) {
      ded += status === "MFJ" ? table.senior_bonus * 2 : table.senior_bonus;
    }
    return ded;
  }

  function deferralCeiling(profile) {
    const year = DEFERRAL_LIMIT[profile.tax_year] ? profile.tax_year : 2027;
    let limit = DEFERRAL_LIMIT[year];
    if (profile.age >= 60 && profile.age <= 63) limit += CATCH_UP_60_63[year] || 0;
    else if (profile.age >= 50) limit += CATCH_UP_50[year] || 0;
    return limit;
  }

  function deferralLimitLabel(profile) {
    const year = DEFERRAL_LIMIT[profile.tax_year] ? profile.tax_year : 2027;
    const extra = deferralCeiling(profile) - DEFERRAL_LIMIT[year];
    return (
      year + " IRS 401(k) limit " + money(DEFERRAL_LIMIT[year]) +
      (extra ? " + " + money(extra) + " catch-up = " + money(DEFERRAL_LIMIT[year] + extra) : "") +
      " · source: " + LIMIT_SOURCE[year]
    );
  }

  function paintLimitLabel() {
    const el = $("f401k-limit-label");
    if (el) el.textContent = deferralLimitLabel(profileFromDom());
  }

  function salaryProjection(profile, years) {
    const periods = profile.pay_periods;
    const span = years == null ? 1 : years;
    const gross = profile.current_salary * Math.pow(1 + profile.raise_pct / 100, span);
    const perPeriod = gross / periods;
    return { gross, perPeriod, periods, years: span };
  }

  function raiseDeferralMath(profile) {
    const ceiling = deferralCeiling(profile);
    const periods = profile.pay_periods;
    const yearGross = salaryProjection(profile, 1).gross;
    const perPayCap = ceiling / periods;
    const currentPerPay = profile.current_401k / periods;
    const raiseHeadroom = Math.max(0, perPayCap - currentPerPay);
    const maxByYearEnd = Math.min(ceiling, profile.current_401k + raiseHeadroom * periods);
    return {
      ceiling,
      perPayCap,
      currentPerPay,
      raiseHeadroom,
      suggestedAnnual: Math.round(maxByYearEnd),
      yearGross: Math.round(yearGross),
    };
  }

  function withholdingPlan(profile) {
    const ded = standardDeduction(profile);
    const proj = salaryProjection(profile);
    const deferralMax = deferralCeiling(profile);
    const deferral = Math.min(Math.max(0, profile.current_401k), deferralMax);
    const taxable = Math.max(0, proj.gross - deferral - ded);
    const fed = federalTax(taxable, profile.tax_year, profile.filing_status);
    const co = coloradoTax(taxable, profile.tax_year);
    const projectedRefund = profile.current_fed_withheld + profile.current_co_withheld - (fed + co);
    const gap = profile.desired_refund - projectedRefund;
    const perPeriodFedAdj = gap / profile.pay_periods;
    return {
      ded,
      deferral,
      deferralMax,
      taxable,
      fed,
      co,
      totalTax: fed + co,
      projectedRefund,
      gap,
      perPeriodFedAdj,
      gross: proj.gross,
    };
  }

  function closedDaily(bars) {
    if (!bars || !bars.length) return [];
    if (root.PaperFrames && typeof PaperFrames.closedBars === "function") {
      return PaperFrames.closedBars(bars, false);
    }
    return bars.length > 1 ? bars.slice(0, -1) : bars;
  }

  function closesFromBars(bars) {
    return closedDaily(bars).map((b) => b.close).filter((c) => c > 0);
  }

  function sma(closes, len) {
    if (closes.length < len) return null;
    let sum = 0;
    for (let i = closes.length - len; i < closes.length; i += 1) sum += closes[i];
    return sum / len;
  }

  function rsi(closes, len) {
    if (closes.length < len + 1) return null;
    let gain = 0;
    let loss = 0;
    for (let i = closes.length - len; i < closes.length; i += 1) {
      const diff = closes[i] - closes[i - 1];
      if (diff >= 0) gain += diff;
      else loss -= diff;
    }
    if (loss === 0) return 100;
    const rs = gain / loss;
    return 100 - 100 / (1 + rs);
  }

  function atrPct(bars, len) {
    const list = closedDaily(bars);
    if (list.length < len + 1) return null;
    const trs = [];
    for (let i = 1; i < list.length; i += 1) {
      const cur = list[i];
      const prev = list[i - 1];
      const tr = Math.max(cur.high - cur.low, Math.abs(cur.high - prev.close), Math.abs(cur.low - prev.close));
      trs.push(tr);
    }
    if (trs.length < len) return null;
    let sum = 0;
    for (let i = trs.length - len; i < trs.length; i += 1) sum += trs[i];
    const atr = sum / len;
    const last = list[list.length - 1].close;
    return last > 0 ? (atr / last) * 100 : null;
  }

  function velocityScore(closes) {
    if (closes.length < 21) return null;
    const c = closes[closes.length - 1];
    const c5 = closes[closes.length - 6];
    const c20 = closes[closes.length - 21];
    if (!(c > 0 && c5 > 0 && c20 > 0)) return null;
    const r5 = c / c5 - 1;
    const r20 = c / c20 - 1;
    return r5 * 0.6 + r20 * 0.4;
  }

  function lightFromSignal(row) {
    if (!row || row.call === "WAIT") return "warn";
    if (row.light === "green") return "ok";
    if (row.light === "red") return "bad";
    return "warn";
  }

  function signalForSymbol(sym, bars) {
    const closes = closesFromBars(bars);
    if (closes.length < 210) {
      return {
        sym,
        call: "WAIT",
        light: "amber",
        why: "Need closed daily bars (≈210). Desk will not invent prices.",
        price: null,
      };
    }
    const price = closes[closes.length - 1];
    const s50 = sma(closes, 50);
    const s200 = sma(closes, 200);
    const r = rsi(closes, 14);
    const atrp = atrPct(bars, 14);
    const vel = velocityScore(closes);
    let light = "amber";
    let call = "WAIT";
    const trendUp = s50 > s200 && price > s50;
    const trendDown = s50 < s200 && price < s50;
    if (trendUp && r != null && r >= 45 && r <= 70 && vel != null && vel > 0) {
      light = "green";
      call = "ADD";
    } else if (trendDown || (r != null && r > 78) || (vel != null && vel < -0.08)) {
      light = "red";
      call = "TRIM";
    } else if (trendUp) {
      light = "amber";
      call = "HOLD";
    }
    return {
      sym,
      call,
      light,
      price,
      s50,
      s200,
      rsi: r,
      atrPct: atrp,
      velocity: vel,
      vol: atrp != null ? atrp : 20,
      why:
        call +
        " · SMA50/200 " +
        (trendUp ? "up" : trendDown ? "down" : "mixed") +
        " · RSI " +
        (r != null ? Math.round(r) : "—") +
        " · ATR% " +
        (atrp != null ? atrp.toFixed(2) : "—"),
    };
  }

  async function fetchBars(sym) {
    const fn = typeof root.fetchFrameBars === "function" ? root.fetchFrameBars : null;
    if (!fn) return null;
    try {
      const bars = await fn(sym, "1D");
      return bars && bars.length ? bars : null;
    } catch (error) {
      return null;
    }
  }

  function invVolAllocate(rows, budget) {
    const ready = rows.filter((r) => r.call !== "WAIT" && r.price > 0 && r.vol > 0);
    if (!ready.length) return [];
    const invSum = ready.reduce((s, r) => s + 1 / r.vol, 0);
    const alloc = ready
      .map((r) => {
        const w = 1 / r.vol / invSum;
        const dollars = budget * w;
        const shares = Math.floor(dollars / r.price);
        return { sym: r.sym, weight: w, dollars, shares, price: r.price };
      })
      .sort((a, b) => b.weight - a.weight);
    return alloc.slice(0, 3);
  }

  function loadLedger() {
    try {
      const raw = JSON.parse(localStorage.getItem(LEDGER_KEY) || "[]");
      return Array.isArray(raw) ? raw.slice(-12) : [];
    } catch (error) {
      return [];
    }
  }

  function saveLedger(rows) {
    try {
      localStorage.setItem(LEDGER_KEY, JSON.stringify((rows || []).slice(-12)));
    } catch (error) {
      /* ok */
    }
  }

  function ratchetLedger(profile, growthValue, retireValue) {
    const ledger = loadLedger();
    const total = growthValue + retireValue;
    const equityPct = total > 0 ? (growthValue + retireValue * 0.8) / total : 0.8;
    const target = 0.8;
    const floor = ledger.length ? Math.max(...ledger.map((r) => r.floor || 0)) : target * 0.95;
    const nextFloor = Math.max(floor, Math.min(target, equityPct));
    const row = {
      at: new Date().toISOString().slice(0, 10),
      total: Math.round(total),
      growth: Math.round(growthValue),
      retire: Math.round(retireValue),
      equityPct: Math.round(equityPct * 1000) / 10,
      target: 80,
      floor: Math.round(nextFloor * 1000) / 10,
      action: equityPct < nextFloor - 0.02 ? "Raise cash sleeve" : equityPct > target + 0.03 ? "Trim to 80/20" : "Hold ratchet",
    };
    const merged = ledger.filter((r) => r.at !== row.at).concat([row]).slice(-12);
    saveLedger(merged);
    return merged;
  }

  function mulberry32(seed) {
    let t = seed >>> 0;
    return function rand() {
      t += 0x6d2b79f5;
      let r = Math.imul(t ^ (t >>> 15), 1 | t);
      r ^= r + Math.imul(r ^ (r >>> 7), 61 | r);
      return ((r ^ (r >>> 14)) >>> 0) / 4294967296;
    };
  }

  function monteCarloRetire(profile, startBalance) {
    const paths = 200;
    const months = profile.years_retire * 12;
    const draw = profile.monthly_draw;
    const reinvest = profile.reinvest_pct / 100;
    const mu = 0.005;
    const sigma = 0.035;
    const rand = mulberry32(42);
    let success = 0;
    let medianEnd = 0;
    const ends = [];
    for (let p = 0; p < paths; p += 1) {
      let bal = startBalance;
      for (let m = 0; m < months; m += 1) {
        const shock = mu + sigma * (Math.sqrt(-2 * Math.log(rand() + 1e-9)) * Math.cos(2 * Math.PI * rand()));
        bal = bal * (1 + shock) - draw + bal * reinvest * 0.01;
        if (bal < 0) {
          bal = 0;
          break;
        }
      }
      if (bal > 0) success += 1;
      ends.push(bal);
    }
    ends.sort((a, b) => a - b);
    medianEnd = ends[Math.floor(ends.length / 2)] || 0;
    return {
      paths,
      successPct: Math.round((success / paths) * 1000) / 10,
      medianEnd: Math.round(medianEnd),
      note: "Light Monte Carlo on paper assumptions only · seed 42 · not a forecast",
    };
  }

  function masterLights(parts) {
    const vals = parts.map((p) => p.light);
    if (vals.every((v) => v === "green")) return { light: "green", label: "All paper checks green" };
    if (vals.some((v) => v === "red")) return { light: "red", label: "At least one red — slow down" };
    return { light: "amber", label: "Mixed — paper guidance only" };
  }

  function paintBoard(el, rows) {
    if (!el) return;
    el.className = "f401k-board";
    el.innerHTML = rows
      .map(
        (r) =>
          '<div class="f401k-row ' +
          lightFromSignal(r) +
          '"><span>' +
          escapeHtml(r.title) +
          '</span><span>' +
          escapeHtml(r.status) +
          '</span><span class="muted">' +
          escapeHtml(r.detail || "") +
          "</span></div>"
      )
      .join("");
  }

  function paintMetrics(el, tiles) {
    if (!el) return;
    el.className = "f401k-metrics";
    el.innerHTML = tiles
      .map((t) => "<div><span class=\"muted\">" + escapeHtml(t.label) + "</span><strong>" + escapeHtml(t.value) + "</strong></div>")
      .join("");
  }

  function escapeHtml(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function ledgerCsv(rows) {
    const header = ["date", "total", "growth", "retire", "equity_pct", "target_pct", "floor_pct", "action"];
    const lines = [header.join(",")];
    (rows || []).forEach((r) => {
      lines.push([r.at, r.total, r.growth, r.retire, r.equityPct, r.target, r.floor, JSON.stringify(r.action || "")].join(","));
    });
    return lines.join("\n");
  }

  function downloadCsv(name, text) {
    const blob = new Blob([text], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = root.document.createElement("a");
    a.href = url;
    a.download = name;
    a.click();
    URL.revokeObjectURL(url);
  }

  async function runF401kEngine() {
    const profile = profileFromDom();
    saveProfile(profile);
    const tax = withholdingPlan(profile);
    const deferralRaise = raiseDeferralMath(profile);
    const growthSignals = [];
    for (let i = 0; i < GROWTH_SYMBOLS.length; i += 1) {
      const sym = GROWTH_SYMBOLS[i];
      const bars = await fetchBars(sym);
      growthSignals.push(bars ? signalForSymbol(sym, bars) : { sym, call: "WAIT", light: "amber", why: "No bars", price: null, vol: 20 });
    }
    const retireSignals = [];
    for (let j = 0; j < RETIRE_SLEEVE.length; j += 1) {
      const row = RETIRE_SLEEVE[j];
      const bars = await fetchBars(row.sym);
      retireSignals.push(
        bars
          ? Object.assign(signalForSymbol(row.sym, bars), { sleevePct: row.pct })
          : { sym: row.sym, sleevePct: row.pct, call: "WAIT", light: "amber", why: "No bars", price: null, vol: 15 }
      );
    }
    const growthBudget = profile.balance * (profile.years_growth > 0 ? 0.55 : 0.35);
    const top3 = invVolAllocate(growthSignals, growthBudget);
    const retireValue = profile.balance - growthBudget;
    const ledger = ratchetLedger(profile, growthBudget, retireValue);
    const mc = monteCarloRetire(profile, profile.balance);
    const allGreen = growthSignals.every((g) => g.light === "green");
    const master = masterLights([
      { light: allGreen ? "green" : growthSignals.some((g) => g.light === "red") ? "red" : "amber" },
      { light: tax.gap > -500 && tax.gap < 1500 ? "green" : "amber" },
      { light: mc.successPct >= 70 ? "green" : mc.successPct >= 50 ? "amber" : "red" },
    ]);

    const result = {
      profile,
      tax,
      deferralRaise,
      growthSignals,
      retireSignals,
      top3,
      ledger,
      mc,
      master,
    };
    engineState.last = result;

    paintBoard($("f401k-board"), [
      { title: "Live desk", status: "LOCKED", detail: "Paper F401k tools only — no broker routing" },
      { title: "Master", status: master.label, detail: "Process lights from growth · tax · Monte Carlo" },
      { title: "Bars feed", status: growthSignals.some((g) => g.call !== "WAIT") ? "Closed daily OK" : "WAIT", detail: "Fails closed when fetchFrameBars has no history" },
      { title: "80/20 ratchet", status: ledger.length ? ledger[ledger.length - 1].action : "—", detail: "12-month paper ledger in localStorage" },
    ]);

    paintMetrics($("f401k-metrics"), [
      { label: "Paper balance", value: money(profile.balance) },
      { label: "Growth sleeve (model)", value: money(growthBudget) },
      { label: "Retire sleeve (model)", value: money(retireValue) },
      { label: "MC success", value: mc.successPct.toFixed(1) + "%" },
      { label: "Projected refund", value: money(tax.projectedRefund) },
      { label: "Deferral room", value: money(tax.deferralMax - tax.deferral) },
    ]);

    const growthEl = $("f401k-growth");
    if (growthEl) {
      growthEl.innerHTML =
        "<p class=\"muted\">Growth basket · paper signals on closed dailies. Not a forecast.</p><div class=\"table-wrap\"><table><thead><tr><th>Symbol</th><th>Signal</th><th>Light</th><th>Last</th><th>RSI</th><th>ATR%</th></tr></thead><tbody>" +
        growthSignals
          .map(
            (g) =>
              "<tr><td>" +
              g.sym +
              "</td><td>" +
              g.call +
              "</td><td>" +
              g.light +
              "</td><td>" +
              (g.price != null ? g.price.toFixed(2) : "—") +
              "</td><td>" +
              (g.rsi != null ? Math.round(g.rsi) : "—") +
              "</td><td>" +
              (g.atrPct != null ? g.atrPct.toFixed(2) : "—") +
              "</td></tr>"
          )
          .join("") +
        "</tbody></table></div>" +
        (top3.length
          ? "<p><strong>Top-3 inv-vol (whole shares)</strong>: " +
            top3.map((t) => t.sym + " × " + t.shares + " @ ~" + t.price.toFixed(2)).join(" · ") +
            "</p>"
          : "<p class=\"muted\">Top-3 allocation waiting on green closed-bar signals.</p>");
    }

    const retireEl = $("f401k-retire");
    if (retireEl) {
      retireEl.innerHTML =
        "<p class=\"muted\">Fidelity-style income sleeve weights (paper). Live locked.</p><div class=\"table-wrap\"><table><thead><tr><th>Symbol</th><th>Weight</th><th>Signal</th><th>Light</th></tr></thead><tbody>" +
        retireSignals
          .map(
            (r) =>
              "<tr><td>" +
              r.sym +
              "</td><td>" +
              r.sleevePct +
              "%</td><td>" +
              r.call +
              "</td><td>" +
              r.light +
              "</td></tr>"
          )
          .join("") +
        "</tbody></table></div>";
    }

    const taxEl = $("f401k-tax");
    if (taxEl) {
      taxEl.innerHTML =
        "<p class=\"muted\">Federal " +
        profile.tax_year +
        " " +
        profile.filing_status +
        " · Colorado " +
        (CO_TAX[profile.tax_year].mode === "flat" ? "flat" : "graduated") +
        ". Illustration only — not tax advice.</p>" +
        "<ul>" +
        "<li>Standard deduction (incl. senior): " +
        money(tax.ded) +
        "</li>" +
        "<li>401(k) deferral vs ceiling: " +
        money(tax.deferral) +
        " / " +
        money(tax.deferralMax) +
        " (" +
        deferralLimitLabel(profile) +
        ")</li>" +
        "<li>Raise path (" +
        profile.raise_pct +
        "%): per-pay headroom " +
        money(deferralRaise.raiseHeadroom) +
        " · suggested annual " +
        money(deferralRaise.suggestedAnnual) +
        "</li>" +
        "<li>Estimated taxable wages: " +
        money(tax.taxable) +
        "</li>" +
        "<li>Est. federal: " +
        money(tax.fed) +
        " · Colorado: " +
        money(tax.co) +
        "</li>" +
        "<li>Refund gap vs desired " +
        money(profile.desired_refund) +
        ": " +
        money(tax.gap) +
        " (per-pay fed tweak ≈ " +
        money(tax.perPeriodFedAdj) +
        ")</li>" +
        "</ul>";
    }

    const forecastEl = $("f401k-forecast");
    if (forecastEl) {
      forecastEl.innerHTML =
        "<p><strong>Monte Carlo</strong> · " +
        mc.paths +
        " paths · median ending " +
        money(mc.medianEnd) +
        " · success " +
        mc.successPct.toFixed(1) +
        "%" +
        "</p>" +
        "<p class=\"muted\">" +
        mc.note +
        "</p>";
    }

    const checkEl = $("f401k-check");
    if (checkEl) {
      const items = [
        { id: 1, text: "Review deferral vs IRS ceiling" },
        { id: 2, text: "Confirm filing status & tax year" },
        { id: 3, text: "Re-read growth WAIT rows before paper rebalance" },
        { id: 4, text: "Export ratchet ledger CSV for your records" },
      ];
      checkEl.innerHTML = items
        .map(
          (it) =>
            '<label><input type="checkbox" id="f401k_chk_' +
            it.id +
            '" ' +
            (profile["chk_" + it.id] ? "checked" : "") +
            "> " +
            escapeHtml(it.text) +
            "</label>"
        )
        .join("<br>");
    }

    const noteEl = $("f401k-note");
    if (noteEl) {
      noteEl.textContent =
        "Paper Trader F401k desk · optional Discord webhook posts summary text only when you save a URL. Live trading stays locked. This is planning math on closed bars — not a forecast or tax filing.";
    }

    return result;
  }

  function renderF401kToolsTab() {
    pushProfileToDom(readProfile());
    return runF401kEngine();
  }

  async function testWebhook(profile) {
    const url = String((profile && profile.webhook_url) || "").trim();
    if (!url) return { ok: false, why: "No webhook URL saved" };
    const body = {
      content:
        "Paper Trader F401k · paper ping · balance " +
        money(profile.balance) +
        " · Live locked · not a forecast · " +
        new Date().toISOString(),
    };
    // The computer desk blocks outside requests from the page, so its server relays the test.
    if (typeof root.PaperDeskWebhookRelay === "function") return root.PaperDeskWebhookRelay(url, body.content);
    try {
      const res = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      return { ok: res.ok, why: res.ok ? "Discord webhook accepted" : "HTTP " + res.status };
    } catch (error) {
      return { ok: false, why: error.message || "Network blocked" };
    }
  }

  function bindF401kUi() {
    if (engineState.bound) return;
    engineState.bound = true;
    pushProfileToDom(readProfile());
    paintLimitLabel();
    ["f401k_tax_year", "f401k_age"].forEach((id) => {
      const el = $(id);
      if (el) el.addEventListener("change", paintLimitLabel);
    });

    const saveBtn = $("f401k_save") || $("f401k-save");
    if (saveBtn) {
      saveBtn.addEventListener("click", () => {
        saveProfile(profileFromDom());
        runF401kEngine();
      });
    }

    const runBtn = $("f401k_run") || $("f401k-run");
    if (runBtn) runBtn.addEventListener("click", () => runF401kEngine());

    const hookBtn = $("f401k_webhook_test") || $("f401k-webhook-test");
    if (hookBtn) {
      hookBtn.addEventListener("click", async () => {
        const p = profileFromDom();
        saveProfile(p);
        const out = await testWebhook(p);
        const note = $("f401k-note");
        if (note) note.textContent = out.ok ? out.why : "Webhook test: " + out.why;
      });
    }

    const csvBtn = $("f401k_ledger_csv") || $("f401k-ledger-csv");
    if (csvBtn) {
      csvBtn.addEventListener("click", () => {
        downloadCsv("paper-f401k-ratchet-ledger.csv", ledgerCsv(loadLedger()));
      });
    }

    root.document.addEventListener("change", (ev) => {
      const t = ev.target;
      if (!t || !t.id) return;
      if (/^f401k_chk_[1-4]$/.test(t.id) || /^chk_[1-4]$/.test(t.id)) {
        const p = profileFromDom();
        saveProfile(p);
      }
    });
  }

  root.PaperF401k = {
    PROFILE_KEY,
    LEDGER_KEY,
    GROWTH_SYMBOLS,
    RETIRE_SLEEVE,
    DEFAULT_PROFILE,
    readProfile,
    saveProfile,
    profileFromDom,
    pushProfileToDom,
    federalTax,
    coloradoTax,
    standardDeduction,
    deferralCeiling,
    deferralLimitLabel,
    paintLimitLabel,
    withholdingPlan,
    raiseDeferralMath,
    signalForSymbol,
    invVolAllocate,
    monteCarloRetire,
    ratchetLedger,
    ledgerCsv,
    renderF401kToolsTab,
    bindF401kUi,
    runF401kEngine,
    testWebhook,
    state: engineState,
  };
})(typeof globalThis !== "undefined" ? globalThis : window);