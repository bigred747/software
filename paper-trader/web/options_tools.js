/* Command-bar session pills and Options Tools. Shadow paper stays the default. */
(function () {
  "use strict";

  function $(id) {
    return document.getElementById(id);
  }

  function num(id) {
    const node = $(id);
    const value = node ? Number(node.value) : NaN;
    return Number.isFinite(value) ? value : 0;
  }

  async function getJson(url, body) {
    const response = await fetch(url, body ? {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    } : undefined);
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.error || "The desk did not answer.");
    return payload;
  }

  function hours(seconds) {
    const total = Math.max(0, Number(seconds) || 0);
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    return h + "h " + m + "m";
  }

  function paintCommand(payload) {
    const session = payload.session || {};
    const token = payload.token || {};
    const sessionNode = $("cmd-session");
    if (sessionNode) {
      sessionNode.textContent = session.pill || session.label || "SESSION";
      sessionNode.className = "cmd-pill " + (session.phase === "core" ? "core" : session.orders_open ? "limit" : "closed");
    }
    const tokenNode = $("cmd-token");
    if (tokenNode) {
      tokenNode.textContent = "Token " + hours(token.refresh_remaining_sec) + (token.alert ? " · re-auth " + token.alert : "");
      tokenNode.className = "cmd-pill " + (token.alert || token.reauth_required ? "closed" : "core");
    }
    const latency = $("cmd-latency");
    if (latency) latency.textContent = payload.latency_ms == null ? "— ms" : payload.latency_ms + " ms";
    const equity = $("cmd-equity");
    if (equity) equity.textContent = "Equity " + Number(payload.equity || 0).toFixed(2);
    const pnl = $("cmd-pnl");
    if (pnl) pnl.textContent = "Day " + Number(payload.daily_pnl || 0).toFixed(2);
    const dd = $("cmd-dd");
    if (dd) dd.textContent = "DD " + (Number(payload.drawdown_pct || 0) * 100).toFixed(2) + "%";
    const mode = $("cmd-mode");
    if (mode) mode.textContent = (payload.mode || "SHADOW PAPER") + " · Auto-trade stays off until you turn it on";
    const live = $("cmd-live");
    if (live) live.textContent = payload.live ? "LIVE SCHWAB" : "SHADOW PAPER";
  }

  async function refreshCommand() {
    try {
      paintCommand(await getJson("/api/desk/command"));
    } catch (err) {
      const sessionNode = $("cmd-session");
      if (sessionNode) sessionNode.textContent = "SESSION UNREAD";
    }
  }

  function cell(value) {
    const td = document.createElement("td");
    td.textContent = value == null || value === "" ? "unread" : String(value);
    return td;
  }

  async function scanBest() {
    const note = $("opt-best-note");
    const body = $("opt-best-body");
    if (note) note.textContent = "Reading the Schwab chain. Missing fields stay unread.";
    const symbols = ($("opt-best-list") && $("opt-best-list").value) || "SPY";
    const style = ($("opt-style") && $("opt-style").value) || "AUTO";
    const right = ($("opt-right") && $("opt-right").value) || "CALL";
    try {
      const payload = await getJson("/api/options/scan?symbols=" + encodeURIComponent(symbols) + "&style=" + encodeURIComponent(style) + "&right=" + encodeURIComponent(right));
      if (body) body.replaceChildren();
      (payload.rows || []).forEach(function (row) {
        const tr = document.createElement("tr");
        const pick = row.ok ? (row.structure || "") : (row.reason || "unread");
        [row.symbol, pick, row.expiration, row.dte, row.strike, row.limit, row.iv, row.expected_move, row.max_contracts].forEach(function (value) {
          tr.appendChild(cell(row.ok || value === row.symbol || value === pick ? value : null));
        });
        const action = document.createElement("td");
        const stage = document.createElement("button");
        stage.type = "button";
        stage.textContent = "Stage Order";
        stage.disabled = !row.ok;
        stage.addEventListener("click", function () {
          if (note) note.textContent = "Staged " + row.symbol + " " + (row.structure || "") + " at limit " + row.limit + ". Shadow paper stays the default. Send stays on Trade.";
        });
        const alertBtn = document.createElement("button");
        alertBtn.type = "button";
        alertBtn.className = "quiet";
        alertBtn.textContent = "Send Alert";
        alertBtn.addEventListener("click", function () {
          getJson("/api/alerts/test", { confirmed: true }).then(function () {
            if (note) note.textContent = "Alert queued for " + row.symbol + ". No order was sent.";
          }).catch(function (err) {
            if (note) note.textContent = err.message;
          });
        });
        action.appendChild(stage);
        action.appendChild(alertBtn);
        tr.appendChild(action);
        if (body) body.appendChild(tr);
      });
      const picked = (payload.rows || []).some(function (row) { return row.ok; });
      if (note) note.textContent = picked ? "Best contracts use the Schwab chain. Stage does not send an order." : "Schwab option chain is unread. No contract was invented.";
    } catch (err) {
      if (note) note.textContent = err.message || "Best-contract scan did not answer.";
    }
  }

  async function loadChain() {
    const note = $("opt-chain-note");
    const body = $("opt-chain-body");
    const symbol = ($("opt-chain-symbol") && $("opt-chain-symbol").value) || "SPY";
    if (note) note.textContent = "Loading " + symbol + " chain.";
    try {
      const payload = await getJson("/api/options/chain?symbol=" + encodeURIComponent(symbol));
      if (body) body.replaceChildren();
      const rows = (payload.contracts || []).slice(0, 40);
      rows.forEach(function (row) {
        const tr = document.createElement("tr");
        [row.right, row.expiration, row.strike, row.bid, row.ask, row.delta, row.gamma, row.theta, row.vega, row.iv, row.open_interest].forEach(function (value) {
          tr.appendChild(cell(value));
        });
        if (body) body.appendChild(tr);
      });
      if (note) note.textContent = payload.ok ? rows.length + " contracts. Top rows only." : (payload.detail || "Chain unread.");
    } catch (err) {
      if (note) note.textContent = err.message || "Chain unread.";
    }
  }

  function drawPayoff(spot, strike, premium, wing) {
    const canvas = $("tool-payoff");
    if (!canvas || !canvas.getContext) return;
    const ctx = canvas.getContext("2d");
    const w = canvas.width;
    const h = canvas.height;
    ctx.fillStyle = "#0b0e14";
    ctx.fillRect(0, 0, w, h);
    ctx.strokeStyle = "#3dd68c";
    ctx.beginPath();
    for (let i = 0; i <= 40; i += 1) {
      const px = spot * (0.8 + (0.4 * i) / 40);
      const longCall = Math.max(0, px - strike) - premium;
      const shortCall = premium - Math.max(0, px - wing);
      const pnl = wing > strike ? longCall + Math.max(-premium, shortCall) : longCall;
      const x = (i / 40) * w;
      const y = h / 2 - pnl * 8;
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.stroke();
  }

  function runTools() {
    const spot = num("tool-spot");
    const strike = num("tool-strike");
    const premium = num("tool-premium");
    const wing = num("tool-wing");
    const dte = num("tool-dte");
    const iv = num("tool-iv") / 100;
    const move = num("tool-move") / 100;
    const days = num("tool-days");
    const ivShift = num("tool-ivshift") / 100;
    const equity = num("tool-equity");
    const stop = num("tool-stop");
    drawPayoff(spot, strike, premium, wing);
    const shiftedSpot = spot * (1 + move);
    const left = Math.max(0, dte - days);
    const shiftedIv = Math.max(0.01, iv + ivShift);
    const intrinsic = Math.max(0, shiftedSpot - strike);
    const timeValue = Math.max(0, premium - Math.max(0, spot - strike)) * Math.sqrt(left / Math.max(dte, 1));
    const greeks = $("tool-greeks");
    if (greeks) {
      greeks.textContent = "Entered-value model · spot " + shiftedSpot.toFixed(2) + " · DTE left " + left.toFixed(0) + " · IV " + (shiftedIv * 100).toFixed(1) + "% · modeled premium " + (intrinsic + timeValue).toFixed(2) + ". Schwab greeks stay on the chain.";
    }
    const riskCash = equity * 0.01;
    const per = stop * 100;
    const contracts = per > 0 ? Math.floor(riskCash / per) : 0;
    const size = $("tool-size");
    if (size) size.textContent = "Contract sizer · 1% of equity " + riskCash.toFixed(2) + " · stop " + stop.toFixed(2) + " · max contracts " + contracts + ".";
    const move1 = spot * iv * Math.sqrt(Math.max(dte, 0) / 365);
    const cone = $("tool-move-note");
    if (cone) {
      cone.textContent = "Expected move · 1-SD " + move1.toFixed(2) + " · 2-SD " + (move1 * 2).toFixed(2) + " · call breakeven " + (strike + premium).toFixed(2) + ".";
    }
    const note = $("tool-note");
    if (note) note.textContent = "Tools used the entered numbers. No order was sent.";
  }

  function bindLive() {
    const button = $("cmd-live");
    const modal = $("live-modal");
    const next = $("live-modal-next");
    const cancel = $("live-modal-cancel");
    if (!button || !modal) return;
    let step = 0;
    button.addEventListener("click", function () {
      if (button.textContent === "LIVE SCHWAB") {
        getJson("/api/schwab/live-trading", { enabled: false, confirmed: true }).then(refreshCommand);
        return;
      }
      step = 1;
      modal.hidden = false;
      const copy = $("live-modal-copy");
      if (copy) copy.textContent = "Paper stays the default. Continue only if you want the second confirmation.";
    });
    if (cancel) cancel.addEventListener("click", function () {
      modal.hidden = true;
      step = 0;
    });
    if (next) next.addEventListener("click", function () {
      if (step === 1) {
        step = 2;
        const copy = $("live-modal-copy");
        if (copy) copy.textContent = "Confirm LIVE SCHWAB. The next confirmed Send places a real stock or ETF order. A restart returns to shadow paper.";
        next.textContent = "Confirm live orders";
        return;
      }
      getJson("/api/schwab/live-trading", { enabled: true, confirmed: true }).then(function () {
        modal.hidden = true;
        step = 0;
        next.textContent = "Continue";
        refreshCommand();
      }).catch(function (err) {
        const copy = $("live-modal-copy");
        if (copy) copy.textContent = err.message || "Live stayed off.";
      });
    });
  }

  function bind() {
    const best = $("opt-best-run");
    const chain = $("opt-chain-run");
    const tools = $("tool-run");
    if (best) best.addEventListener("click", scanBest);
    if (chain) chain.addEventListener("click", loadChain);
    if (tools) tools.addEventListener("click", runTools);
    bindLive();
    refreshCommand();
    setInterval(refreshCommand, 15000);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", bind);
  else bind();
})();
