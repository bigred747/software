(function () {
  "use strict";
  if (typeof state === "undefined" || typeof getJSON !== "function") return;
  const byId = (id) => document.getElementById(id);
  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  };
  const symbol = () => (state.paper && state.paper.symbol) || "";
  const money = (v) => (v == null ? "—" : moneyText(Number(v)));
  let data = null;
  let tab = "all";
  let lastSymbol = "";

  function table(heads, rows, empty) {
    const wrap = el("div", "table-wrap");
    const t = el("table");
    const head = el("tr");
    heads.forEach((h) => head.appendChild(el("th", "", h)));
    t.appendChild(el("thead")).appendChild(head);
    const body = t.appendChild(el("tbody"));
    if (!rows.length) {
      const cell = body.appendChild(el("tr")).appendChild(el("td", "muted", empty));
      cell.colSpan = heads.length;
    }
    rows.forEach((r) => {
      const tr = body.appendChild(el("tr"));
      r.forEach((c) => tr.appendChild(el("td", "", c == null ? "—" : String(c))));
    });
    wrap.appendChild(t);
    return wrap;
  }

  function sessionText(s) {
    return s.label + (s.open ? " OPEN" : " CLOSED") + " · " + s.reason + " · " + s.denver;
  }

  const badge = el("span", "cmd-pill exec-badge", "Exchange session…");
  badge.id = "exec-session";
  const anchor = byId("cmd-session");
  if (anchor) anchor.insertAdjacentElement("afterend", badge);

  const ticketLine = el("p", "muted tiny exec-ticket");
  const units = el("input");
  units.type = "checkbox";
  units.id = "exec-whole";
  const unitsLabel = el("label", "confirm exec-units");
  unitsLabel.append(units, " Whole units for stocks, ETFs, and futures");
  const send = byId("send");
  if (send) {
    send.insertAdjacentElement("beforebegin", unitsLabel);
    send.insertAdjacentElement("beforebegin", ticketLine);
  }
  units.addEventListener("change", async () => {
    try {
      await post("/api/exec/prefs", { whole_units: units.checked });
      refreshBuyRefusal();
    } catch (error) {
      units.checked = !units.checked;
      ticketLine.textContent = error.message;
    }
  });

  // Journal sections
  const wrapOf = (id) => (byId(id) ? byId(id).closest(".table-wrap") : null);
  const sections = {
    positions: [wrapOf("positions-body")],
    working: [wrapOf("journal-working-body")],
    fills: [wrapOf("fills-body")],
  };
  ["working", "fills"].forEach((k) => {
    let node = sections[k][0] && sections[k][0].previousElementSibling;
    while (node && (node.tagName === "P" || node.tagName === "H2")) {
      sections[k].push(node);
      if (node.tagName === "H2") break;
      node = node.previousElementSibling;
    }
  });
  const refused = el("section", "exec-panel");
  refused.id = "exec-refused";
  const extra = el("section", "exec-panel");
  extra.id = "exec-extra";
  sections.refused = [refused];
  const tabs = el("div", "exec-tabs");
  tabs.setAttribute("role", "tablist");
  const names = { all: "All", fills: "Fills", working: "Working Orders", positions: "Positions", refused: "Blocked / Refused Log" };
  const buttons = {};
  function show(next) {
    tab = next;
    if (window.PaperJournal) window.PaperJournal.nodes.forEach((n) => { if (!sections.fills.includes(n)) sections.fills.push(n); });
    Object.keys(sections).forEach((k) => sections[k].forEach((n) => n && n.classList.toggle("exec-hidden", next !== "all" && next !== k)));
    Object.keys(buttons).forEach((k) => buttons[k].setAttribute("aria-selected", String(k === next)));
    if (next === "refused") load();
  }
  Object.keys(names).forEach((k) => {
    const b = el("button", "quiet", names[k]);
    b.type = "button";
    b.setAttribute("role", "tab");
    b.dataset.execTab = k;
    b.addEventListener("click", () => show(k));
    buttons[k] = b;
    tabs.appendChild(b);
  });
  if (sections.positions[0] && sections.fills[0]) {
    sections.positions[0].insertAdjacentElement("beforebegin", tabs);
    sections.fills[0].insertAdjacentElement("afterend", refused);
    refused.insertAdjacentElement("afterend", extra);
    buttons.all.setAttribute("aria-selected", "true");
  }

  let dirty = false;
  let refusedAt = 0;
  function step(text, by, off) {
    const b = el("button", "quiet", text);
    b.type = "button";
    b.disabled = off;
    b.addEventListener("click", () => { refusedAt = Math.max(0, refusedAt + by); paint(); });
    return b;
  }
  const clear = el("button", "", "Clear log");
  clear.type = "button";
  clear.id = "exec-clear";
  const clearNote = el("span", "exec-clear-note");
  clearNote.setAttribute("role", "status");
  const clearBar = el("div", "exec-clear-bar");
  clearBar.append(clear, clearNote);
  const refusedBody = el("div");
  refused.append(el("h2", "", "Blocked / Refused Log"),
    el("p", "muted", "Orders the desk stopped. None of these filled or changed your account."),
    clearBar, refusedBody);
  let clearing = false;
  let turn = 0;
  let shownRows = "";

  async function clearLog() {
    if (clearing) return;
    clearing = true;
    turn++;
    clear.disabled = true;
    clear.textContent = "Clearing…";
    clearNote.textContent = "";
    const stop = new AbortController();
    const limit = setTimeout(() => stop.abort(), 20000);
    try {
      const out = await getJSON("/api/exec/rejections/clear", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: "{}", signal: stop.signal,
      });
      if (!out || !out.ok) throw new Error((out && out.error) || "The desk did not confirm it.");
      turn++;
      data = Object.assign({}, data, { rejections: out.rejections || [] });
      refusedAt = 0;
      clearNote.textContent = "Log cleared.";
      if (window.PaperJournal) window.PaperJournal.refresh();
    } catch (error) {
      clearNote.textContent = "Could not clear the log: " +
        (error.name === "AbortError" ? "the desk took too long to answer. Try again." : error.message);
    } finally {
      clearTimeout(limit);
      clearing = false;
      clear.textContent = "Clear log";
      paint();
    }
  }
  clear.addEventListener("click", clearLog);

  new MutationObserver(() => { if (dirty && document.body.dataset.tools === "journal") paint(); })
    .observe(document.body, { attributes: true, attributeFilter: ["data-tools"] });

  function paint() {
    if (!data) return;
    const s = data.session;
    badge.textContent = sessionText(s);
    badge.title = s.hours_denver || "";
    badge.classList.toggle("exec-open", !!s.open);
    units.checked = !!data.whole_units;
    ticketLine.textContent = sessionText(s) + (s.hours_denver ? " · hours " + s.hours_denver : "") +
      (data.kill ? " · " + data.kill : "") + (data.mode === "LIVE" ? " · LIVE orders armed" : "");
    const rows = data.rejections || [];
    buttons.refused.textContent = names.refused + " (" + rows.length + ")";
    clear.disabled = clearing || !rows.length;
    dirty = document.body.dataset.tools !== "journal";
    if (dirty) return;
    if (refusedAt >= rows.length) refusedAt = 0;
    const stamp = JSON.stringify([refusedAt, rows]);
    if (stamp !== shownRows) {
      shownRows = stamp;
      refusedBody.replaceChildren(
        table(["Time (Denver)", "Market", "Side", "From", "Times", "Why"],
          rows.slice(refusedAt, refusedAt + 50).map((r) => [denverStamp(r.at), r.symbol, String(r.side || "").toUpperCase(),
            (r.mode === "LIVE" ? "LIVE " : "") + (r.source || ""), r.count || 1, r.reason]),
          "No blocked orders."),
        ...(rows.length > 50 ? [step("Prev", -50, refusedAt <= 0), step("Next", 50, refusedAt + 50 >= rows.length)] : [])
      );
    }
    const parts = [];
    if (data.mode === "LIVE" || data.live_account || (data.live_working || []).length || (data.live_fills || []).length) {
      const acct = data.live_account || {};
      parts.push(el("h2", "", "Schwab live account"),
        el("p", "muted", data.live_error ? "Schwab unread: " + data.live_error
          : acct.at ? "Synced " + denverStamp(acct.at) + " · equity " + money(acct.equity) : "Waiting for the first sync."),
        table(["Market", "Qty", "Avg price", "Value", "Open P/L", "Day P/L"],
          (acct.positions || []).map((p) => [p.symbol, p.qty, money(p.avg_price), money(p.market_value), money(p.open_pnl), money(p.day_pnl)]), "No live positions."),
        el("h3", "", "Live working orders"),
        table(["Id", "Market", "Side", "Qty", "Limit", "Status"],
          (data.live_working || []).map((o) => [o.order_id || "—", o.symbol, o.side, o.qty, o.limit || "—", o.status]), "No live working orders."),
        el("h3", "", "Live fills"),
        table(["Time (Denver)", "Market", "Side", "Qty", "Price"],
          (data.live_fills || []).map((o) => [denverStamp(o.at), o.symbol, o.side, o.qty, o.price]), "No confirmed live fills."));
    }
    const more = el("details", "exec-sessions");
    more.open = !!(extra.querySelector("details") || {}).open;
    more.append(el("summary", "", "Exchange sessions (Denver time)"),
      table(["Market", "Now", "Detail", "Hours"],
        (data.sessions || []).map((r) => [r.label, r.open ? "Open" : "Closed", r.reason, r.hours_denver || "—"]), ""));
    parts.push(more);
    extra.replaceChildren(...parts);
  }

  let loading = false;
  async function load() {
    if (state.offline) {
      [badge, ticketLine, unitsLabel, tabs, refused, extra].forEach((n) => n.classList.add("exec-hidden"));
      return;
    }
    if (loading) return;
    if (clearing) return;
    loading = true;
    lastSymbol = symbol();
    const mine = turn;
    try {
      const next = await getJSON("/api/exec/status?symbol=" + encodeURIComponent(lastSymbol));
      if (mine !== turn && data) next.rejections = data.rejections;
      data = next;
      paint();
    } catch (error) {
      badge.textContent = "Exchange session unread";
    } finally {
      loading = false;
    }
  }

  if (send) send.addEventListener("click", () => setTimeout(load, 4000));
  setInterval(() => {
    if (document.hidden) return;
    if (symbol() !== lastSymbol) load();
  }, 3000);
  setInterval(() => { if (!document.hidden) load(); }, 30000);
  setTimeout(load, 1500);
  window.PaperExec = { refresh: load, show, current: () => tab };
})();
