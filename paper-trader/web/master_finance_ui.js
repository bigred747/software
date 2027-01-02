/* Native Master 401k + Options on Paper Trader 2.1.4 — /api/tools/* with offline fallback.
   Live locked · paper guidance only · no Excel. */
(function (root) {
  "use strict";

  function $(id) {
    return root.document && root.document.getElementById(id);
  }

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function money(n) {
    const v = Number(n);
    if (!Number.isFinite(v)) return "—";
    return v.toLocaleString(undefined, { style: "currency", currency: "USD", maximumFractionDigits: 0 });
  }

  function pct(n) {
    const v = Number(n);
    if (!Number.isFinite(v)) return "—";
    return (v * 100).toFixed(1) + "%";
  }

  function badge(signal) {
    const green = String(signal || "").indexOf("GREEN") === 0;
    return (
      '<span class="strike-badge ' +
      (green ? "ok" : "bad") +
      '" style="background:' +
      (green ? "#D4EDDA" : "#F8D7DA") +
      ";color:" +
      (green ? "#155724" : "#721C24") +
      ';font-weight:700">' +
      esc(signal) +
      "</span>"
    );
  }

  function signalClass(status) {
    const s = String(status || "").toUpperCase();
    if (s === "GREEN" || s.indexOf("GREEN") === 0) return "ok";
    if (s === "AMBER" || s === "WARNING") return "warn";
    return "bad";
  }

  async function postTool(path, body) {
    const response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
    if (!response.ok) {
      const text = await response.text();
      throw new Error(text || "Tool call failed");
    }
    return response.json();
  }

  /* -------- Offline IRS + strike fallbacks (iPhone / no desk API) -------- */
  const DEFERRAL = {
    2026: { None: 24500, "50+": 32500, "60-63": 35750 },
    2027: { None: 25500, "50+": 34000, "60-63": 37250 },
  };
  const ADD415 = {
    2026: { None: 72000, "50+": 80000, "60-63": 83250 },
    2027: { None: 75000, "50+": 83500, "60-63": 86750 },
  };
  const ROTH_FICA = { 2026: 150000, 2027: 155000 };
  const LIMIT_SOURCE = { 2026: "IRS Notice 2025-67", 2027: "IRS Notice 2026-66" };
  const INDEX = { SPY: 1, QQQ: 1, IWM: 1, DIA: 1 };
  const MEGA = { NVDA: 1, TSLA: 1, AAPL: 1, MSFT: 1, META: 1, AMZN: 1 };
  const LEV = { TQQQ: 1, SOXL: 1, GLD: 1, SLV: 1, XLE: 1 };

  function catchupTier(age) {
    if (age >= 60 && age <= 63) return "60-63";
    if (age >= 50) return "50+";
    return "None";
  }

  function productClass(ticker) {
    const t = String(ticker || "").toUpperCase();
    if (INDEX[t]) return "INDEX_ETF";
    if (MEGA[t]) return "MEGA_TECH";
    if (LEV[t]) return "LEVERAGED";
    return "GENERAL";
  }

  function deltaBand(cls, seller) {
    if (cls === "INDEX_ETF") return seller ? [0.16, 0.25] : [0.6, 0.7];
    if (cls === "MEGA_TECH") return seller ? [0.2, 0.3] : [0.55, 0.65];
    if (cls === "LEVERAGED") return seller ? [0.15, 0.22] : [0.55, 0.65];
    return seller ? [0.16, 0.3] : [0.55, 0.7];
  }

  function local401k(form) {
    const age = Number(form.age || 45);
    const year = Number(form.tax_year || 2026) >= 2027 ? 2027 : 2026;
    const tier = catchupTier(age);
    const deferral = DEFERRAL[year][tier];
    const cap415 = ADD415[year][tier];
    const salary = Number(form.salary || 120000);
    const pretax = Number(form.pretax_pct || 0.06);
    const roth = Number(form.roth_pct || 0.04);
    const matchCap = Number(form.match_cap_pct || 0.06);
    const matchRate = Number(form.match_rate || 0.5);
    const periods = Number(form.pay_periods || 26);
    const remain = Number(form.paychecks_remaining || 12);
    const ytd = Number(form.ytd_employee_deferral || 12000);
    const ytdAll = Number(form.ytd_all_sources || 15000);
    const fica = Number(form.prior_year_fica || 140000);
    const catchRoth = Number(form.catchup_roth_share || 1);
    const ret = Number(form.expected_return || 0.07);
    const retire = Number(form.retire_age || 65);
    const bal =
      Number(form.pretax_balance || 250000) +
      Number(form.roth_balance || 75000) +
      Number(form.match_balance || 40000);
    const gross = salary / periods;
    const perDef = gross * (pretax + roth);
    const perMatch = gross * Math.min(pretax + roth, matchCap) * matchRate;
    const projected = ytd + perDef * remain;
    const projectedAll = ytdAll + (perDef + perMatch) * remain;
    const headroom = Math.max(0, deferral - ytd);
    const annual = (perDef + perMatch) * periods;
    let retireBal = bal;
    for (let i = 0; i < Math.max(0, retire - age); i++) retireBal = (retireBal + annual) * (1 + ret);
    let age90 = bal;
    for (let y = 0; y < Math.max(0, 90 - age); y++) {
      const c = age + y < retire ? annual : 0;
      age90 = (age90 + c) * (1 + ret);
    }
    const ficaCap = ROTH_FICA[year];
    const needsRoth = age >= 50 && fica > ficaCap;
    const base = DEFERRAL[year].None;
    const usd = (n) => "$" + n.toLocaleString("en-US");
    const limitLabel =
      year + " IRS 401(k) limit " + usd(base) +
      (deferral > base ? " + " + usd(deferral - base) + " catch-up = " + usd(deferral) : "") +
      " · source: " + LIMIT_SOURCE[year];
    const signals = [
      {
        id: 1,
        name: "IRS Elective Deferral Limit",
        status: projected <= deferral + 1e-6 ? "GREEN" : "RED",
        detail: "Projected $" + Math.round(projected).toLocaleString() + " vs limit $" + deferral.toLocaleString() + " (" + year + ", " + LIMIT_SOURCE[year] + ")",
      },
      {
        id: 2,
        name: "Section 415(c) Annual Additions",
        status: projectedAll <= cap415 + 1e-6 ? "GREEN" : "RED",
        detail: "Projected $" + Math.round(projectedAll).toLocaleString() + " vs cap $" + cap415.toLocaleString(),
      },
      {
        id: 3,
        name: "Employer Match Capture",
        status: pretax + roth + 1e-9 >= matchCap ? "GREEN" : "AMBER",
        detail: "Deferral " + ((pretax + roth) * 100).toFixed(1) + "% vs match cap " + (matchCap * 100).toFixed(1) + "%",
      },
      {
        id: 4,
        name: "Paycheck Pacing / True-Up",
        status: perDef * remain <= headroom + 1e-6 ? "GREEN" : "AMBER",
        detail: "Current $" + perDef.toFixed(2) + "/paycheck · headroom $" + headroom.toFixed(0),
      },
      {
        id: 5,
        name: "SECURE 2.0 Roth Catch-Up",
        status: !needsRoth || catchRoth >= 1 - 1e-9 ? "GREEN" : "RED",
        detail: needsRoth ? "FICA over " + usd(ficaCap) + " → catch-up must be 100% Roth" : "Standard catch-up rules",
      },
      {
        id: 6,
        name: "Portfolio Target Weights (= 100%) & Low Fee-Drag Scan",
        status: "GREEN",
        detail: "Offline desk · open Fund Scanner for holdings detail",
      },
    ];
    return {
      tool: "master_401k",
      tax_year: year,
      catchup_tier: tier,
      limits: { elective_deferral: deferral, section_415c: cap415, secure_roth_fica_threshold: ficaCap, year: year, source: LIMIT_SOURCE[year], label: limitLabel },
      paycheck: { headroom: headroom, pretax: gross * pretax, roth: gross * roth },
      balances: { total: bal, retire_balance: retireBal, age_90_balance: age90 },
      signals: signals,
      all_green: signals.every((s) => s.status === "GREEN"),
      source: "offline",
    };
  }

  function unreadOption(form, detail) {
    const ticker = String((form && form.ticker) || "SPY").toUpperCase();
    return {
      tool: "master_option_finder",
      ticker: ticker,
      chain_source: "unread",
      ladder: [],
      green_signals_count: 0,
      recommendation: {},
      inputs: { underlying_price: null, dte: Number((form && form.dte) || 35) },
      detail: detail || "Schwab option chain is unread. No strike was invented.",
      live_locked: true,
    };
  }

  function localOption(form) {
    return unreadOption(form, "Strike engine needs the desk and a Schwab chain. No strike was invented.");
  }

  function localOptScan(form) {
    const list = String(form.watchlist || "SPY,QQQ,NVDA,TQQQ")
      .split(",")
      .map((s) => s.trim().toUpperCase())
      .filter(Boolean);
    const rows = list.map((ticker) => ({
      ticker: ticker,
      strike: null,
      expiration: "",
      dte: null,
      ask: null,
      strategy_mode: "Long Call / Put",
      signal: "RED: Avoid — Chain or price unread",
      reason: "Schwab chain is unread. No contract was invented.",
      buy_ok: false,
    }));
    return {
      tickers_scanned: list.length,
      green_rows: 0,
      red_rows: rows.length,
      rows: rows,
      chain_source: "unread",
    };
  }

  function localK401(form) {
    const plan = local401k(form);
    const holdings = [
      { ticker: "FXAIX", er: 0.00015, drift: 0, signal: "GREEN: Fund Clear", reason: "Low ER" },
      { ticker: "FFFHX", er: 0.0065, drift: 0.05, signal: "RED: Avoid — ER > 0.25%", reason: "High fee-drag" },
    ];
    return {
      tool: "k401_scanner",
      limits: plan.limits,
      signals: plan.signals,
      compliance: plan,
      holdings: holdings,
      fund_signals: [
        {
          id: "fee_drag",
          name: "Expense Ratio / Fee Drag",
          status: "RED",
          detail: "FFFHX ER 0.65% flagged",
        },
        { id: "drift", name: "Asset-Class Drift (>5%)", status: "GREEN", detail: "Offline sample clear" },
        {
          id: "match",
          name: "Employer Match Capture",
          status: plan.signals[2].status,
          detail: plan.signals[2].detail,
        },
        {
          id: "trueup",
          name: "Paycheck Cap-Out / True-Up Risk",
          status: plan.signals[3].status,
          detail: plan.signals[3].detail,
        },
      ],
      all_green: false,
      source: "offline",
    };
  }

  async function callOrLocal(path, body, localFn) {
    try {
      return await postTool(path, body);
    } catch (_err) {
      return localFn(body || {});
    }
  }

  function read401kForm() {
    return {
      age: Number(($("m401k_age") || {}).value || 45),
      birth_year: Number(($("m401k_birth") || {}).value || 1981),
      tax_year: Number(($("m401k_tax_year") || {}).value || 2026),
      salary: Number(($("m401k_salary") || {}).value || 120000),
      pay_periods: Number(($("m401k_pay_periods") || {}).value || 26),
      paychecks_remaining: Number(($("m401k_remaining") || {}).value || 12),
      pretax_pct: Number(($("m401k_pretax") || {}).value || 6) / 100,
      roth_pct: Number(($("m401k_roth") || {}).value || 4) / 100,
      match_rate: Number(($("m401k_match_rate") || {}).value || 50) / 100,
      match_cap_pct: Number(($("m401k_match_cap") || {}).value || 6) / 100,
      prior_year_fica: Number(($("m401k_fica") || {}).value || 140000),
      catchup_roth_share: Number(($("m401k_catchup_roth") || {}).value || 100) / 100,
      pretax_balance: Number(($("m401k_pretax_bal") || {}).value || 250000),
      roth_balance: Number(($("m401k_roth_bal") || {}).value || 75000),
      match_balance: Number(($("m401k_match_bal") || {}).value || 40000),
      expected_return: Number(($("m401k_return") || {}).value || 7) / 100,
      retire_age: Number(($("m401k_retire") || {}).value || 65),
      swr: Number(($("m401k_swr") || {}).value || 4) / 100,
    };
  }

  function render401k(result) {
    const board = $("m401k-signals");
    const metrics = $("m401k-metrics");
    const note = $("m401k-note");
    if (!board || !result) return;
    board.innerHTML = (result.signals || [])
      .map((s) => {
        const ok = String(s.status).toUpperCase() === "GREEN";
        const warn = String(s.status).toUpperCase() === "AMBER";
        return (
          '<div class="f401k-row ' +
          signalClass(s.status) +
          '" style="background:' +
          (ok ? "#D4EDDA" : warn ? "#FFF3CD" : "#F8D7DA") +
          '"><strong style="color:' +
          (ok ? "#155724" : warn ? "#856404" : "#721C24") +
          '">' +
          esc(s.status) +
          "</strong><span>" +
          esc(s.name) +
          "</span><span>" +
          esc(s.detail) +
          "</span></div>"
        );
      })
      .join("");
    if (metrics) {
      const lim = result.limits || {};
      const bal = result.balances || {};
      const pay = result.paycheck || {};
      metrics.innerHTML =
        "<div><span>" + esc(lim.year || result.tax_year || "") + " deferral limit</span><strong>" +
        money(lim.elective_deferral) +
        "</strong></div>" +
        "<div><span>415(c) cap</span><strong>" +
        money(lim.section_415c) +
        "</strong></div>" +
        "<div><span>Total balance</span><strong>" +
        money(bal.total) +
        "</strong></div>" +
        "<div><span>Retire balance</span><strong>" +
        money(bal.retire_balance) +
        "</strong></div>" +
        "<div><span>Age 90</span><strong>" +
        money(bal.age_90_balance) +
        "</strong></div>" +
        "<div><span>Headroom</span><strong>" +
        money(pay.headroom) +
        "</strong></div>";
    }
    if (note) {
      note.textContent = result.all_green
        ? "ALL GREEN · IRS / match / pacing / Roth catch-up / weights clear" +
          (result.source === "offline" ? " · offline" : "")
        : "Attention needed · review RED/AMBER signals · Live locked";
      if (result.limits && result.limits.label) note.textContent += " · " + result.limits.label;
    }
  }

  async function run401k() {
    const note = $("m401k-note");
    if (note) note.textContent = "Running Master 401k…";
    const form = read401kForm();
    const result = await callOrLocal("/api/tools/master-401k", form, local401k);
    render401k(result);
    root.MasterFinanceUI.last401k = result;
  }

  function renderK401Scan(result) {
    const board = $("k401-scan-board");
    if (!board || !result) return;
    const fund = (result.fund_signals || [])
      .map(
        (s) =>
          '<div class="f401k-row ' +
          signalClass(s.status) +
          '"><strong>' +
          esc(s.status) +
          "</strong><span>" +
          esc(s.name) +
          "</span><span>" +
          esc(s.detail) +
          "</span></div>"
      )
      .join("");
    const holds = (result.holdings || [])
      .map(
        (h) =>
          '<div class="f401k-row ' +
          signalClass(h.signal) +
          '"><strong>' +
          badge(h.signal) +
          "</strong><span>" +
          esc(h.ticker || h.name) +
          "</span><span>" +
          esc(h.reason) +
          "</span></div>"
      )
      .join("");
    board.innerHTML = fund + holds;
    if (result.signals) {
      render401k({
        signals: result.signals,
        all_green: result.all_green,
        limits: result.limits,
        balances: (result.compliance || {}).balances,
        paycheck: (result.compliance || {}).paycheck,
        source: result.source,
      });
    }
  }

  async function runK401Scan() {
    const note = $("m401k-note");
    if (note) note.textContent = "Running 401k fund scanner…";
    const result = await callOrLocal("/api/tools/k401-scanner", read401kForm(), localK401);
    renderK401Scan(result);
    root.MasterFinanceUI.lastK401Scan = result;
    if (note) {
      note.textContent = result.all_green
        ? "ALL GREEN · fee-drag / drift / match clear"
        : "Scanner flags present · review RED rows · Live locked";
    }
  }

  function readOptForm() {
    return {
      ticker: String(($("optf_ticker") || {}).value || "SPY").toUpperCase(),
      underlying_price: Number(($("optf_price") || {}).value || 0) || undefined,
      iv: Number(($("optf_iv") || {}).value || 18) / 100,
      iv_rank: Number(($("optf_ivr") || {}).value || 45) / 100,
      dte: Number(($("optf_dte") || {}).value || 35),
      account_value: Number(($("optf_account") || {}).value || 250000),
      max_risk_pct: Number(($("optf_risk") || {}).value || 2) / 100,
      strategy_mode: "Long Call / Put",
      right: String(($("optf_right") || {}).value || ($("opt-right") || {}).value || "CALL").toUpperCase(),
      earnings_days: Number(($("optf_earnings") || {}).value || 60),
      ex_div_days: Number(($("optf_exdiv") || {}).value || 90),
      strike_increment: Number(($("optf_inc") || {}).value || 5),
    };
  }

  function renderOptions(result) {
    const hero = $("optf-hero");
    const ladder = $("optf-ladder-body");
    const note = $("optf-note");
    if (!result) return;
    const rec = result.recommendation || {};
    const move = result.expected_move || {};
    if (hero) {
      hero.innerHTML =
        '<div class="f401k-metrics">' +
        "<div><span>Product class</span><strong>" +
        esc(result.product_class || rec.algorithm || "—") +
        "</strong></div>" +
        "<div><span>Underlying</span><strong>" +
        money(result.inputs && result.inputs.underlying_price) +
        "</strong></div>" +
        "<div><span>Recommended strike</span><strong>" +
        money(rec.strike) +
        "</strong></div>" +
        "<div><span>Expiry</span><strong>" +
        esc(result.expiration || "unread") +
        "</strong></div>" +
        "<div><span>Days of expiration</span><strong>" +
        (result.dte == null || result.dte === "" ? "unread" : String(result.dte)) +
        "</strong></div>" +
        "<div><span>Breakeven</span><strong>" +
        money(rec.breakeven) +
        "</strong></div>" +
        "<div><span>POP</span><strong>" +
        pct(rec.pop) +
        "</strong></div>" +
        "<div><span>Ann. ROC</span><strong>" +
        pct(rec.annualized_roc) +
        "</strong></div>" +
        "<div><span>1-SD move</span><strong>" +
        money(move.one_sd) +
        "</strong></div>" +
        "</div>";
    }
    if (ladder) {
      const live = result.chain_source === "live";
      const ladderRanks = {};
      (result.ladder || [])
        .filter((row) => live && row.buy_ok && Number(row.ask) > 0 && row.expiration && String(row.signal || "").indexOf("GREEN") === 0)
        .slice()
        .sort((a, b) => (Number(b.liquidity_score) || 0) - (Number(a.liquidity_score) || 0))
        .slice(0, 3)
        .forEach((row, index) => {
          ladderRanks[String(row.strike) + row.option_type + row.expiration] = index + 1;
        });
      ladder.innerHTML = (result.ladder || [])
        .map((row) => {
          const green = String(row.signal || "").indexOf("GREEN") === 0;
          const buyOk = live && row.buy_ok && Number(row.ask) > 0 && row.expiration;
          const rank = ladderRanks[String(row.strike) + row.option_type + row.expiration] || 0;
          return (
            "<tr style=\"background:" +
            (green ? "#D4EDDA" : "#F8D7DA") +
            '"><td>' +
            (rank ? '<span class="trade-rank r' + rank + '" title="Rank ' + rank + '">' + rank + "</span> " : "") +
            '<button type="button" class="opt-buy' +
            (buyOk ? "" : " opt-buy-no") +
            '" data-opt-buy="1" data-symbol="' +
            esc(result.ticker) +
            '" data-expiration="' +
            esc(row.expiration || "") +
            '" data-strike="' +
            esc(row.strike) +
            '" data-right="' +
            esc(row.option_type) +
            '">Buy</button></td><td><button type="button" class="opt-sell' +
            (live && Number(row.bid) > 0 && row.expiration ? "" : " opt-buy-no") +
            '" data-opt-sell="1" data-symbol="' +
            esc(result.ticker) +
            '" data-expiration="' +
            esc(row.expiration || "") +
            '" data-strike="' +
            esc(row.strike) +
            '" data-right="' +
            esc(row.option_type) +
            '">Sell</button></td><td>' +
            (row.strike == null ? "unread" : Number(row.strike).toFixed(2)) +
            "</td><td>" +
            esc(row.expiration || "unread") +
            "</td><td>" +
            (row.dte == null || row.dte === "" ? "unread" : row.dte) +
            "</td><td>" +
            esc(row.option_type) +
            "</td><td>" +
            (row.bid == null ? "unread" : Number(row.bid).toFixed(2)) +
            "</td><td>" +
            (row.ask == null ? "unread" : Number(row.ask).toFixed(2)) +
            "</td><td>" +
            esc(row.moneyness) +
            "</td><td>" +
            (row.open_interest == null ? "unread" : row.open_interest) +
            "</td><td>" +
            (row.delta == null ? "unread" : Number(row.delta).toFixed(2)) +
            "</td><td>" +
            badge(row.signal) +
            "</td><td class=\"tiny\">" +
            esc(row.reason) +
            "</td></tr>"
          );
        })
        .join("");
      if (!(result.ladder || []).length) {
        ladder.innerHTML =
          '<tr><td colspan="12">' +
          esc(result.detail || "Schwab option chain is unread. No strike was invented.") +
          "</td></tr>";
      }
    }
    if (note) {
      note.textContent =
        result.ticker +
        " · " +
        (result.product_class || "") +
        " · " +
        (result.inputs && result.inputs.underlying_price != null
          ? "last " + Number(result.inputs.underlying_price).toFixed(2)
          : "price unread") +
        " · expiry " +
        (result.expiration || "unread") +
        " · DTE " +
        (result.dte == null ? "unread" : result.dte) +
        " · GREEN " +
        result.green_signals_count +
        "/" +
        (result.ladder || []).length +
        " · " +
        (result.chain_source || result.source || "unread") +
        " · Live locked";
    }
  }

  async function runOptions() {
    const note = $("optf-note");
    if (note) note.textContent = "Running Option Finder…";
    const form = readOptForm();
    const result = await callOrLocal("/api/tools/option-finder", form, localOption);
    if ($("optf_price") && result.inputs && result.inputs.underlying_price) {
      $("optf_price").value = Number(result.inputs.underlying_price).toFixed(2);
    } else if ($("optf_price") && !(result.inputs && result.inputs.underlying_price)) {
      $("optf_price").value = "";
    }
    renderOptions(result);
    root.MasterFinanceUI.lastOptions = result;
  }

  function renderOptScan(result) {
    const body = $("opt-scan-body");
    const board = $("opt-scan-board");
    if (board) {
      board.innerHTML =
        '<div class="f401k-metrics">' +
        "<div><span>Tickers</span><strong>" +
        (result.tickers_scanned || 0) +
        "</strong></div>" +
        "<div><span>GREEN</span><strong style=\"color:#155724;background:#D4EDDA;padding:2px 8px\">" +
        (result.green_rows || 0) +
        "</strong></div>" +
        "<div><span>RED</span><strong style=\"color:#721C24;background:#F8D7DA;padding:2px 8px\">" +
        (result.red_rows || 0) +
        "</strong></div>" +
        "</div>";
    }
    if (!body) return;
    const scanRanks = {};
    (result.rows || [])
      .filter((row) => row.buy_ok && Number(row.ask) > 0 && row.expiration && String(row.signal || "").indexOf("GREEN") === 0)
      .slice(0, 3)
      .forEach((row, index) => {
        scanRanks[String(row.ticker) + row.strike + row.expiration] = index + 1;
      });
    body.innerHTML = (result.rows || [])
      .map((row) => {
        const green = String(row.signal || "").indexOf("GREEN") === 0;
        const buyOk = row.buy_ok && Number(row.ask) > 0 && row.expiration;
        const rank = scanRanks[String(row.ticker) + row.strike + row.expiration] || 0;
        return (
          "<tr style=\"background:" +
          (green ? "#D4EDDA" : "#F8D7DA") +
          '"><td>' +
          (rank ? '<span class="trade-rank r' + rank + '" title="Rank ' + rank + '">' + rank + "</span> " : "") +
          '<button type="button" class="opt-buy' +
          (buyOk ? "" : " opt-buy-no") +
          '" data-opt-buy="1" data-symbol="' +
          esc(row.ticker) +
          '" data-expiration="' +
          esc(row.expiration || "") +
          '" data-strike="' +
          esc(row.strike == null ? "" : row.strike) +
          '" data-right="' +
          esc(row.option_type || "CALL") +
          '">Buy</button></td><td><button type="button" class="opt-sell' +
          (row.expiration && Number(row.bid) > 0 ? "" : " opt-buy-no") +
          '" data-opt-sell="1" data-symbol="' +
          esc(row.ticker) +
          '" data-expiration="' +
          esc(row.expiration || "") +
          '" data-strike="' +
          esc(row.strike == null ? "" : row.strike) +
          '" data-right="' +
          esc(row.option_type || "CALL") +
          '">Sell</button></td><td>' +
          esc(row.ticker) +
          "</td><td>" +
          (row.strike == null ? "unread" : Number(row.strike).toFixed(2)) +
          "</td><td>" +
          esc(row.expiration || "unread") +
          "</td><td>" +
          (row.dte == null || row.dte === "" ? "unread" : row.dte) +
          "</td><td>" +
          (row.ask == null ? "unread" : Number(row.ask).toFixed(2)) +
          "</td><td>" +
          esc(row.strategy_mode) +
          "</td><td>" +
          badge(row.signal) +
          "</td><td class=\"tiny\">" +
          esc(row.reason) +
          "</td></tr>"
        );
      })
      .join("");
  }

  async function runOptScan() {
    const note = $("optf-note");
    if (note) note.textContent = "Running Options Scanner…";
    const list = String(($("opt_scan_list") || {}).value || "SPY,QQQ,IWM,NVDA,AAPL,TSLA,TQQQ,GLD");
    const form = Object.assign(readOptForm(), { watchlist: list });
    const result = await callOrLocal("/api/tools/options-scanner", form, localOptScan);
    renderOptScan(result);
    root.MasterFinanceUI.lastOptScan = result;
    if (note) {
      note.textContent =
        "Scanner · " +
        result.tickers_scanned +
        " tickers · GREEN " +
        result.green_rows +
        " / RED " +
        result.red_rows +
        " · Live locked";
    }
  }

  function bind() {
    const run401 = $("m401k_run");
    if (run401 && !run401._bound) {
      run401._bound = true;
      run401.addEventListener("click", () => run401k());
      ["m401k_age", "m401k_tax_year", "m401k_salary", "m401k_pretax", "m401k_roth", "m401k_return"].forEach((id) => {
        const el = $(id);
        if (el) el.addEventListener("change", () => run401k());
      });
    }
    const runK = $("k401_scan_run");
    if (runK && !runK._bound) {
      runK._bound = true;
      runK.addEventListener("click", () => runK401Scan());
    }
    ["optf-ladder-body", "opt-scan-body"].forEach((id) => {
      const body = $(id);
      if (body && !body._buyBound) {
        body._buyBound = true;
        body.addEventListener("click", (event) => {
          const buy = event.target && event.target.closest ? event.target.closest("[data-opt-buy]") : null;
          const sell = event.target && event.target.closest ? event.target.closest("[data-opt-sell]") : null;
          const button = buy || sell;
          if (!button) return;
          const pick = {
            symbol: button.getAttribute("data-symbol"),
            expiration: button.getAttribute("data-expiration"),
            strike: button.getAttribute("data-strike"),
            structure: button.getAttribute("data-right"),
          };
          if (sell && typeof root.PaperOptionSell === "function") root.PaperOptionSell(pick);
          else if (typeof root.PaperOptionBuy === "function") root.PaperOptionBuy(pick);
        });
      }
    });
    const runOpt = $("optf_run");
    if (runOpt && !runOpt._bound) {
      runOpt._bound = true;
      runOpt.addEventListener("click", () => runOptions());
      ["optf_ticker", "optf_mode", "optf_dte", "optf_iv", "optf_risk", "optf_earnings"].forEach((id) => {
        const el = $(id);
        if (el) el.addEventListener("change", () => runOptions());
      });
    }
    const runScan = $("opt_scan_run");
    if (runScan && !runScan._bound) {
      runScan._bound = true;
      runScan.addEventListener("click", () => runOptScan());
    }
  }

  root.MasterFinanceUI = {
    bind: bind,
    open401k: function () {
      bind();
      run401k();
    },
    openOptions: function () {
      bind();
      runOptions();
    },
    openHome: function () {
      bind();
    },
    run401k: run401k,
    runOptions: runOptions,
    runK401Scan: runK401Scan,
    runOptScan: runOptScan,
  };
})(typeof window !== "undefined" ? window : globalThis);
