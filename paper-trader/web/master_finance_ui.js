/* Native Master 401k + Options Finder UI — wired to /api/tools/* (Paper Trader 2.1.4 pattern).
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

  function signalClass(status) {
    const s = String(status || "").toUpperCase();
    if (s === "GREEN") return "ok";
    if (s === "AMBER" || s === "WARNING") return "warn";
    return "bad";
  }

  /* ---------------- Master 401k ---------------- */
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
    if (metrics) {
      const lim = result.limits || {};
      const bal = result.balances || {};
      const pay = result.paycheck || {};
      metrics.innerHTML =
        "<div><span>Deferral limit</span><strong>" +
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
        ? "ALL GREEN · IRS / match / pacing / Roth catch-up / weights clear"
        : "Attention needed · review RED/AMBER signals above · Live locked";
    }
  }

  async function run401k() {
    const note = $("m401k-note");
    if (note) note.textContent = "Running Master 401k planner…";
    try {
      const result = await postTool("/api/tools/master-401k", read401kForm());
      render401k(result);
      root.MasterFinanceUI.last401k = result;
    } catch (err) {
      if (note) note.textContent = "401k tool failed: " + (err && err.message ? err.message : "unknown");
    }
  }

  /* ---------------- Options Finder ---------------- */
  function readOptForm() {
    return {
      ticker: String(($("optf_ticker") || {}).value || "SPY").toUpperCase(),
      underlying_price: Number(($("optf_price") || {}).value || 0) || undefined,
      iv: Number(($("optf_iv") || {}).value || 18) / 100,
      iv_rank: Number(($("optf_ivr") || {}).value || 45) / 100,
      dte: Number(($("optf_dte") || {}).value || 35),
      account_value: Number(($("optf_account") || {}).value || 250000),
      max_risk_pct: Number(($("optf_risk") || {}).value || 2) / 100,
      strategy_mode: String(($("optf_mode") || {}).value || "Cash-Secured Put"),
      earnings_days: Number(($("optf_earnings") || {}).value || 60),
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
        "<div><span>Recommended strike</span><strong>" +
        money(rec.strike) +
        "</strong></div>" +
        "<div><span>Breakeven</span><strong>" +
        money(rec.breakeven) +
        "</strong></div>" +
        "<div><span>POP</span><strong>" +
        pct(rec.pop) +
        "</strong></div>" +
        "<div><span>Max profit</span><strong>" +
        money(rec.max_profit) +
        "</strong></div>" +
        "<div><span>Max loss</span><strong>" +
        money(rec.max_loss) +
        "</strong></div>" +
        "<div><span>Ann. ROC</span><strong>" +
        pct(rec.annualized_roc) +
        "</strong></div>" +
        "<div><span>1-SD move</span><strong>" +
        money(move.one_sd) +
        "</strong></div>" +
        "<div><span>Bounds</span><strong>" +
        money(move.lower) +
        " – " +
        money(move.upper) +
        "</strong></div>" +
        "</div>";
    }
    if (ladder) {
      ladder.innerHTML = (result.ladder || [])
        .map((row) => {
          const green = String(row.signal || "").indexOf("GREEN") === 0;
          const badge =
            '<span class="strike-badge ' +
            (green ? "ok" : "bad") +
            '">' +
            esc(row.signal) +
            "</span>";
          return (
            "<tr class=\"" +
            (green ? "go" : "") +
            '"><td>' +
            Number(row.strike).toFixed(2) +
            "</td><td>" +
            esc(row.option_type) +
            "</td><td>" +
            esc(row.moneyness) +
            "</td><td>" +
            Number(row.mid).toFixed(2) +
            "</td><td>" +
            pct(row.spread_pct) +
            "</td><td>" +
            row.open_interest +
            "</td><td>" +
            Number(row.delta).toFixed(2) +
            "</td><td>" +
            pct(row.annualized_roc) +
            "</td><td>" +
            badge +
            "</td><td class=\"tiny\">" +
            esc(row.reason) +
            "</td></tr>"
          );
        })
        .join("");
    }
    if (note) {
      note.textContent =
        result.ticker +
        " · " +
        result.strategy_mode +
        " · GREEN " +
        result.green_signals_count +
        "/" +
        (result.ladder || []).length +
        " · source " +
        (result.chain_source || "fallback") +
        " · Live locked";
    }
  }

  async function runOptions() {
    const note = $("optf-note");
    if (note) note.textContent = "Running Option Finder…";
    try {
      const result = await postTool("/api/tools/option-finder", readOptForm());
      // Keep price field in sync when market filled it
      if ($("optf_price") && result.inputs && result.inputs.underlying_price) {
        $("optf_price").value = Number(result.inputs.underlying_price).toFixed(2);
      }
      renderOptions(result);
      root.MasterFinanceUI.lastOptions = result;
    } catch (err) {
      if (note) note.textContent = "Option Finder failed: " + (err && err.message ? err.message : "unknown");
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
    const runOpt = $("optf_run");
    if (runOpt && !runOpt._bound) {
      runOpt._bound = true;
      runOpt.addEventListener("click", () => runOptions());
      ["optf_ticker", "optf_mode", "optf_dte", "optf_iv", "optf_risk", "optf_earnings"].forEach((id) => {
        const el = $(id);
        if (el) el.addEventListener("change", () => runOptions());
      });
    }
  }

  function open401k() {
    bind();
    run401k();
  }

  function openOptions() {
    bind();
    runOptions();
  }

  root.MasterFinanceUI = {
    bind: bind,
    open401k: open401k,
    openOptions: openOptions,
    run401k: run401k,
    runOptions: runOptions,
  };
})(typeof window !== "undefined" ? window : globalThis);
