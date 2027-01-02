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
    const after = payload.after_hours || {};
    const afterButton = $("cmd-after-hours");
    if (afterButton) {
      afterButton.textContent = after.enabled ? "AFTER HOURS ON" : "AFTER HOURS";
      afterButton.setAttribute("aria-pressed", after.enabled ? "true" : "false");
      if (after.detail) afterButton.title = after.detail;
    }
    paintNightFutures(after);
  }

  async function paintNightFutures(after) {
    const box = $("night-futures");
    const note = $("night-futures-note");
    const rows = $("night-futures-rows");
    if (!box || !note || !rows) return;
    if (!after || !after.enabled) {
      box.hidden = true;
      rows.replaceChildren();
      return;
    }
    box.hidden = false;
    try {
      const payload = await getJson("/api/night-futures");
      note.textContent = payload.detail || "Night futures";
      rows.replaceChildren();
      (payload.rows || []).slice(0, 8).forEach(function (row) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "quiet";
        if (row.rank >= 1 && row.rank <= 3) {
          const badge = document.createElement("span");
          badge.className = "trade-rank r" + row.rank;
          badge.textContent = String(row.rank);
          button.appendChild(badge);
        }
        const label = document.createElement("span");
        const pct = row.change_pct == null ? "" : " · " + (row.change_pct > 0 ? "+" : "") + Number(row.change_pct).toFixed(2) + "%";
        label.textContent = row.symbol + " · GREEN · " + (row.price == null ? "unread" : row.price) + pct;
        button.appendChild(label);
        button.addEventListener("click", function () {
          if (typeof chooseSymbol === "function") chooseSymbol(row.symbol);
        });
        rows.appendChild(button);
      });
    } catch (err) {
      note.textContent = err.message || "Night futures unread.";
      rows.replaceChildren();
    }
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
      const rankedRows = (payload.rows || []).slice().sort(function (a, b) {
        const as = a && a.ok && a.score != null ? Number(a.score) : -1;
        const bs = b && b.ok && b.score != null ? Number(b.score) : -1;
        return bs - as;
      });
      let bestRank = 0;
      rankedRows.forEach(function (row) {
        if (row && row.ok && row.score != null && bestRank < 3) {
          bestRank += 1;
          row.rank = bestRank;
        }
      });
      rankedRows.forEach(function (row) {
        const tr = document.createElement("tr");
        const pick = row.ok ? (row.structure || "") : (row.reason || "unread");
        const signal = document.createElement("td");
        signal.className = row.ok ? "opt-green" : "opt-unread";
        signal.textContent = row.ok ? "GREEN" : "UNREAD";
        tr.appendChild(cell(row.symbol));
        tr.appendChild(signal);
        const action = document.createElement("td");
        action.className = "opt-trade-cell";
        const buyOk = !!(row.ok && (row.structure === "CALL" || row.structure === "PUT") && row.expiration && Number(row.strike) > 0);
        const stage = document.createElement("button");
        stage.type = "button";
        stage.className = buyOk ? "opt-buy" : "opt-buy opt-buy-no";
        stage.textContent = "Buy";
        stage.addEventListener("click", function () {
          placeOption(row, "buy");
        });
        if (row.rank >= 1 && row.rank <= 3) {
          const badge = document.createElement("span");
          badge.className = "trade-rank r" + row.rank;
          badge.textContent = String(row.rank);
          badge.title = "Rank " + row.rank;
          action.appendChild(badge);
        }
        const sell = document.createElement("button");
        sell.type = "button";
        sell.className = buyOk ? "opt-sell" : "opt-sell opt-buy-no";
        sell.textContent = "Sell";
        sell.addEventListener("click", function () {
          placeOption(row, "sell");
        });
        const alertBtn = document.createElement("button");
        alertBtn.type = "button";
        alertBtn.className = "quiet";
        alertBtn.textContent = "Send Alert";
        alertBtn.disabled = !row.ok;
        alertBtn.addEventListener("click", function () {
          getJson("/api/alerts/options", row).then(function () {
            if (note) note.textContent = "Alert queued for " + row.symbol + " with score, volume, open interest, and greeks. No order was sent.";
          }).catch(function (err) {
            if (note) note.textContent = err.message;
          });
        });
        action.appendChild(stage);
        action.appendChild(sell);
        action.appendChild(alertBtn);
        tr.appendChild(action);
        [row.score, pick, row.expiration, row.dte, row.strike, row.limit, row.volume, row.open_interest, row.delta, row.gamma, row.theta, row.vega, row.expected_move, row.max_contracts, row.stop, row.tp1, row.tp2].forEach(function (value) {
          tr.appendChild(cell(row.ok || value === pick ? value : null));
        });
        if (row.ok) tr.className = "best-strike";
        if (body) body.appendChild(tr);
      });
      const picked = (payload.rows || []).some(function (row) { return row.ok; });
      if (note) note.textContent = picked ? "Best contracts use the Schwab chain. Each Buy writes a paper option row into Journal." : "Schwab option chain is unread. No contract was invented.";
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
      const style = ($("opt-style") && $("opt-style").value) || "AUTO";
      const payload = await getJson("/api/options/chain?symbol=" + encodeURIComponent(symbol) + "&style=" + encodeURIComponent(style));
      if (body) body.replaceChildren();
      const want = ($("opt-right") && $("opt-right").value) || "";
      const rows = (payload.contracts || []).filter(function (row) {
        return !want || String(row.right || "").toUpperCase() === String(want).toUpperCase();
      }).slice(0, 40);
      rows.forEach(function (row, index) {
        const tr = document.createElement("tr");
        if (index === 0 && row.score != null) tr.className = "best-strike";
        [row.score, row.right, row.expiration, row.dte, row.strike, row.bid, row.ask, row.volume, row.open_interest, row.delta, row.gamma, row.theta, row.vega, row.iv].forEach(function (value) {
          tr.appendChild(cell(value));
        });
        if (body) body.appendChild(tr);
      });
      rows.forEach(function (row) {
        const tr = body && body.children[rows.indexOf(row)];
        if (!tr) return;
        const action = document.createElement("td");
        action.className = "opt-trade-cell";
        const symbol = ($("opt-chain-symbol") && $("opt-chain-symbol").value) || row.symbol || "SPY";
        const pick = {
          symbol: String(symbol).toUpperCase(),
          expiration: row.expiration,
          strike: row.strike,
          structure: String(row.right || "").toUpperCase(),
          stop: row.stop,
          tp1: row.tp1,
        };
        const buyOk = (pick.structure === "CALL" || pick.structure === "PUT") && pick.expiration && Number(pick.strike) > 0 && Number(row.ask) > 0;
        const buy = document.createElement("button");
        buy.type = "button";
        buy.className = buyOk ? "opt-buy" : "opt-buy opt-buy-no";
        buy.textContent = "Buy";
        buy.addEventListener("click", function () { placeOption(pick, "buy"); });
        if (rows.indexOf(row) < 3 && row.score != null && Number(row.ask) > 0) {
          const badge = document.createElement("span");
          badge.className = "trade-rank r" + (rows.indexOf(row) + 1);
          badge.textContent = String(rows.indexOf(row) + 1);
          badge.title = "Rank " + (rows.indexOf(row) + 1);
          action.appendChild(badge);
        }
        const sell = document.createElement("button");
        sell.type = "button";
        sell.className = Number(row.bid) > 0 ? "opt-sell" : "opt-sell opt-buy-no";
        sell.textContent = "Sell";
        sell.addEventListener("click", function () { placeOption(pick, "sell"); });
        const sellCell = document.createElement("td");
        sellCell.className = "opt-trade-cell";
        sellCell.appendChild(sell);
        action.appendChild(buy);
        tr.insertBefore(sellCell, tr.firstChild);
        tr.insertBefore(action, tr.firstChild);
      });
      if (note) note.textContent = payload.ok ? rows.length + " contracts. The top score is highlighted. Confirm, then Buy." : (payload.detail || "Chain unread.");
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
    const delta0 = num("tool-delta");
    const gamma0 = num("tool-gamma");
    const theta0 = num("tool-theta");
    const vega0 = num("tool-vega");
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
      const modeled = intrinsic + timeValue * (shiftedIv / Math.max(iv, 0.01));
      const delta1 = Math.max(-1, Math.min(1, delta0 + gamma0 * (shiftedSpot - spot)));
      greeks.textContent = "Entered-value model · price " + modeled.toFixed(2) + " · Δ " + delta1.toFixed(3) + " · Γ " + gamma0.toFixed(3) + " · Θ " + (theta0 * Math.sqrt(Math.max(left, 0) / Math.max(dte, 1))).toFixed(3) + " · Vega " + (vega0 * (left / Math.max(dte, 1))).toFixed(3) + ". These are the entered greeks shifted by the sliders. Schwab greeks stay on the chain.";
    }
    const riskCash = equity * 0.01;
    const per = stop * 100;
    const contracts = per > 0 ? Math.floor(riskCash / per) : 0;
    const size = $("tool-size");
    if (size) size.textContent = "Contract sizer · 1% of equity " + riskCash.toFixed(2) + " · stop " + stop.toFixed(2) + " · max contracts " + contracts + ".";
    const move1 = spot * iv * Math.sqrt(Math.max(dte, 0) / 365);
    const cone = $("tool-move-note");
    if (cone) {
      const pop = Math.max(0, Math.min(100, Math.abs(delta0) * 100));
      cone.textContent = "Expected move · 1-SD " + move1.toFixed(2) + " · 2-SD " + (move1 * 2).toFixed(2) + " · call breakeven " + (strike + premium).toFixed(2) + " · PoP estimate from entered delta " + pop.toFixed(0) + "%. This PoP is not a Schwab probability.";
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

  function optionConfirmed() {
    const box = $("opt-confirm");
    return !!(box && box.checked);
  }

  function recordOptionFills(payload) {
    if (!window.dailyTradeLedger || typeof dailyTradeLedger.recordFill !== "function") return;
    (payload && payload.fills ? payload.fills : []).forEach(function (fill) {
      if (!fill || fill.asset !== "option" || !(Number(fill.price) > 0)) return;
      dailyTradeLedger.recordFill({
        ticker: fill.label || fill.symbol,
        side: fill.side,
        price: fill.price,
        at: fill.at,
        qty: fill.qty,
        pnl: fill.pnl,
        reason: fill.reason || "option",
        strategy: "options",
      });
    });
  }

  async function refreshJournal(payload) {
    try {
      const paper = await getJson("/api/paper");
      recordOptionFills(paper && paper.book ? paper.book : payload);
      try {
        const book = await getJson("/api/learn");
        if (typeof state !== "undefined" && state) state.learnBook = book;
      } catch (learnErr) {
        /* The option fill is already saved. The next learn read picks up the lesson. */
      }
      if (typeof render === "function") render(paper);
      if (typeof refreshDailyLedgerPanel === "function") refreshDailyLedgerPanel();
    } catch (err) {
      /* Journal refresh is best-effort after the option fill is already saved. */
    }
  }

  async function placeOption(row, side) {
    const note = $("opt-trade-note");
    if (!optionConfirmed()) {
      if (note) note.textContent = "Confirm first. Every paper option buy or sell needs the second warning.";
      return;
    }
    if (side !== "buy" && side !== "sell") {
      if (note) note.textContent = "Side must be buy or sell.";
      return;
    }
    if (note) note.textContent = "Sending paper option " + side + " for " + row.symbol + ". Live stays locked.";
    try {
      const payload = await getJson("/api/options/order", {
        confirmed: true,
        symbol: row.symbol,
        expiration: row.expiration,
        strike: row.strike,
        right: row.structure,
        side: side,
        contracts: 1,
        kind: "market",
        source: "manual",
        stop: row.stop,
        tp1: row.tp1,
      });
      if (note) note.textContent = payload.detail || "Paper option order saved in Journal.";
      await refreshJournal(payload);
    } catch (err) {
      if (note) note.textContent = err.message || "Paper option order refused.";
      await refreshJournal();
    }
  }

  function watchSymbols() {
    const raw = ($("opt-best-list") && $("opt-best-list").value) || "";
    return raw.split(",").map(function (part) { return part.trim().toUpperCase(); }).filter(Boolean);
  }

  let autoRunning = false;
  async function runOptionAuto() {
    if (autoRunning) return;
    autoRunning = true;
    try { await runOptionAutoPass(); } finally { autoRunning = false; }
  }

  async function runOptionAutoPass() {
    const note = $("opt-trade-note");
    const buy = $("opt-auto-buy");
    const sell = $("opt-auto-sell");
    const buyOn = !!(buy && buy.getAttribute("aria-pressed") === "true");
    const sellOn = !!(sell && sell.getAttribute("aria-pressed") === "true");
    if (!buyOn && !sellOn) {
      if (note) note.textContent = "Turn Options Auto buy or Options Auto sell on first.";
      return;
    }
    if (!optionConfirmed()) {
      if (note) note.textContent = "Confirm first. Options Auto still asks the second warning.";
      return;
    }
    if (note) note.textContent = "Options Auto is reading Schwab chains. Missing chains stay unread.";
    try {
      const payload = await getJson("/api/options/auto", {
        confirmed: true,
        buy: buyOn,
        sell: sellOn,
        symbols: watchSymbols(),
        style: ($("opt-style") && $("opt-style").value) || "AUTO",
        right: ($("opt-right") && $("opt-right").value) || "CALL",
      });
      if (note) note.textContent = payload.detail || "Options Auto pass finished.";
      await refreshJournal(payload);
    } catch (err) {
      if (note) note.textContent = err.message || "Options Auto did not answer.";
    }
  }

  function paintOptionSignals() {
    const buyOn = !!($("opt-auto-buy") && $("opt-auto-buy").getAttribute("aria-pressed") === "true");
    const manual = optionConfirmed();
    const buySig = $("opt-sig-auto-buy");
    const manSig = $("opt-sig-manual");
    if (buySig) {
      buySig.textContent = buyOn ? "GREEN AUTO BUY" : "AUTO BUY OFF";
      buySig.className = "opt-signal " + (buyOn ? "on" : "off");
    }
    if (manSig) {
      manSig.textContent = manual ? "MANUAL GREEN" : "MANUAL WAIT";
      manSig.className = "opt-signal " + (manual ? "on" : "off");
    }
  }

  function toggleAuto(id) {
    const button = $(id);
    if (!button) return;
    const on = button.getAttribute("aria-pressed") !== "true";
    button.setAttribute("aria-pressed", on ? "true" : "false");
    paintOptionSignals();
    const note = $("opt-trade-note");
    if (note) note.textContent = button.textContent + (on ? " on. Confirm, then Run Options Auto once, or leave it on for the next pass." : " off.");
  }

  async function readBrokerBalance() {
    const note = $("broker-balance-note");
    const provider = ($("broker-provider") && $("broker-provider").value) || "PAPER";
    if (note) note.textContent = "Reading " + provider + " balance.";
    try {
      const payload = await getJson("/api/broker/balance?provider=" + encodeURIComponent(provider));
      if (!payload.connected) {
        if (note) note.textContent = (payload.error || "Balance unread.") + " Nothing was invented.";
        return;
      }
      const equity = payload.accountEquity == null ? "unread" : payload.accountEquity;
      const cash = payload.cashBalance == null ? "unread" : payload.cashBalance;
      const buying = payload.buyingPower == null ? "unread" : payload.buyingPower;
      if (note) note.textContent = provider + " · equity " + equity + " · cash " + cash + " · buying power " + buying + " · " + (payload.currency || "USD");
    } catch (err) {
      if (note) note.textContent = err.message || "Balance unread.";
    }
  }

  function bind() {
    const best = $("opt-best-run");
    const chain = $("opt-chain-run");
    const tools = $("tool-run");
    if (best) best.addEventListener("click", scanBest);
    if (chain) chain.addEventListener("click", loadChain);
    if (tools) tools.addEventListener("click", runTools);
    const autoBuy = $("opt-auto-buy");
    const autoSell = $("opt-auto-sell");
    const autoPass = $("opt-auto-pass");
    const balance = $("broker-balance-run");
    if (autoBuy) autoBuy.addEventListener("click", function () { toggleAuto("opt-auto-buy"); });
    if (autoSell) autoSell.addEventListener("click", function () { toggleAuto("opt-auto-sell"); });
    if (autoPass) autoPass.addEventListener("click", runOptionAuto);
    if (balance) balance.addEventListener("click", readBrokerBalance);
    const confirm = $("opt-confirm");
    if (confirm) confirm.addEventListener("change", paintOptionSignals);
    paintOptionSignals();
    setInterval(function () {
      const buy = $("opt-auto-buy");
      const sell = $("opt-auto-sell");
      const buyOn = !!(buy && buy.getAttribute("aria-pressed") === "true");
      const sellOn = !!(sell && sell.getAttribute("aria-pressed") === "true");
      if ((buyOn || sellOn) && optionConfirmed()) runOptionAuto();
    }, 60000);
    [["tool-move", "tool-move-num"], ["tool-days", "tool-days-num"], ["tool-ivshift", "tool-ivshift-num"]].forEach(function (pair) {
      const slider = $(pair[0]);
      const box = $(pair[1]);
      if (!slider || !box) return;
      slider.addEventListener("input", function () {
        box.value = slider.value;
        runTools();
      });
      box.addEventListener("input", function () {
        slider.value = box.value;
        runTools();
      });
    });
    bindLive();
    const afterHours = $("cmd-after-hours");
    if (afterHours) {
      afterHours.addEventListener("click", function () {
        const next = afterHours.getAttribute("aria-pressed") !== "true";
        getJson("/api/after-hours", { enabled: next }).then(function () {
          refreshCommand();
        }).catch(function (err) {
          afterHours.title = err.message || "After hours did not switch.";
        });
      });
    }
    refreshCommand();
    setInterval(function () { if (!document.hidden) refreshCommand(); }, 15000);
  }

  window.PaperOptionBuy = function (row) {
    placeOption(row || {}, "buy");
  };

  window.PaperOptionSell = function (row) {
    placeOption(row || {}, "sell");
  };

  async function placeStructure(row) {
    const note = $("opt-trade-note");
    const side = String((row && row.side) || "buy").toLowerCase();
    const structure = String((row && row.structure) || "");
    const symbol = String((row && row.symbol) || "SPY").toUpperCase();
    if (!optionConfirmed()) {
      if (note) note.textContent = "Confirm first. Every paper option buy or sell needs the second warning.";
      return;
    }
    if (structure === "CALL_BUTTERFLY" && side !== "buy") {
      if (note) note.textContent = "Butterflies are buy only. Selling a butterfly is off.";
      return;
    }
    if (note) note.textContent = "Choosing the best expiration and strike for " + symbol + " " + structure + ".";
    try {
      const payload = await getJson("/api/options/order", {
        confirmed: true,
        symbol: symbol,
        structure: structure,
        side: side,
        contracts: 1,
        kind: "market",
        source: "manual",
      });
      const pick = payload.pick || {};
      const when = pick.expiration ? " · expiry " + pick.expiration + " · strike " + (pick.strike || "") : "";
      if (note) note.textContent = (payload.detail || "Paper option order saved in Journal.") + when;
      await refreshJournal(payload);
    } catch (err) {
      if (note) note.textContent = err.message || "Paper option order refused.";
      await refreshJournal();
    }
  }

  window.PaperOptionStructure = function (row) {
    placeStructure(row || {});
  };

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", bind);
  else bind();
})();
