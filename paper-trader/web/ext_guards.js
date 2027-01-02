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
  const button = (cls, text, onClick) => {
    const b = el("button", cls, text);
    b.type = "button";
    b.addEventListener("click", onClick);
    return b;
  };

  let data = null;
  let busy = false;
  let timer = 0;
  let turn = 0;
  let appliedList = "";
  const toggles = [];
  const roots = [];

  function toggle(id) {
    const b = button("guard-kill", "Master Kill Switch…", flip);
    b.id = id;
    b.disabled = true;
    b.setAttribute("role", "switch");
    b.setAttribute("aria-checked", "false");
    b.title = "Stops all new buys until you turn it off. Open positions are kept and sells still work.";
    toggles.push(b);
    return b;
  }

  // Home panel
  const panel = el("section", "guard-panel");
  panel.id = "guard-panel";
  panel.setAttribute("aria-label", "Master Kill Switch and monthly update");
  const killCard = el("div", "guard-card");
  const killText = el("p", "muted", "Reading the switch…");
  const hoursText = el("p", "muted");
  killCard.append(el("h3", "", "Master Kill Switch"), toggle("guard-kill-home"), killText, hoursText);
  const monthCard = el("div", "guard-card");
  const monthBtn = button("", "Update Once a Month", () => monthly(false));
  monthBtn.id = "guard-monthly";
  monthBtn.disabled = true;
  const forceBtn = button("quiet", "Force update now", () => {
    if (window.confirm("Run the monthly update again before 28 days have passed?")) monthly(true);
  });
  forceBtn.id = "guard-force";
  forceBtn.hidden = true;
  const monthRow = el("div", "guard-row");
  monthRow.append(monthBtn, forceBtn);
  const monthText = el("p", "muted", "");
  const monthNote = el("p", "guard-note", "");
  monthNote.setAttribute("role", "status");
  const report = el("div", "guard-report");
  monthCard.append(el("h3", "", "Monthly update"), monthRow, monthText, monthNote, report);
  panel.append(killCard, monthCard);
  const home = document.querySelector(".home-pages");
  if (home) { home.insertAdjacentElement("afterend", panel); roots.push(panel); }

  // Nav, visible on every other page
  const navKill = byId("nav-kill");
  if (navKill) {
    const b = toggle("guard-kill-nav");
    b.classList.add("nav-kill");
    navKill.insertAdjacentElement("beforebegin", b);
    navKill.parentElement.classList.add("guard-nav");
    roots.push(b);
  }

  // Options page
  const signals = document.querySelector(".opt-signal-row");
  const optText = el("span", "muted");
  if (signals) {
    const row = el("div", "guard-row guard-opt");
    row.append(toggle("guard-kill-opt"), optText);
    signals.insertAdjacentElement("beforebegin", row);
    roots.push(row);
  }

  function hours() {
    return "Options Auto buy hours: Mon–Fri 7:30 AM – 2:00 PM MT · " + (data.options_open ? "open" : "closed") + " now (" + data.denver + ")";
  }

  function applyList() {
    const box = byId("opt-best-list");
    const list = data.monthly_report && data.monthly_report.option_watchlist;
    if (!box || !list || !list.length) return;
    const next = list.join(",");
    // Only reorder the built-in list. A list the user typed stays as typed.
    if (next !== appliedList && (box.value === box.defaultValue || box.value === appliedList)) {
      box.value = next;
      appliedList = next;
    }
  }

  function paint() {
    const on = !!data.master_kill_switch;
    toggles.forEach((b) => {
      b.textContent = "Master Kill Switch: " + (on ? "ON" : "OFF");
      b.setAttribute("aria-checked", String(on));
      b.disabled = busy;
    });
    killCard.classList.toggle("guard-on", on);
    if (busy !== "kill") {
      killText.textContent = data.unreadable
        ? "The saved switch could not be read, so buys are halted. Turn it off to repair it."
        : on
          ? "All new buys are halted" + (data.master_kill_since ? " since " + data.master_kill_since.slice(0, 10) : "") + " and stay halted until you turn this off. Sells still work."
          : "New buys are allowed. Turn this on to halt them until you turn it off. Open positions are kept." +
            (data.daily_kill_switch_date ? " The daily kill switch is on for today." : "");
      if (killText.dataset.extra && on) killText.textContent += " " + killText.dataset.extra;
    }
    hoursText.textContent = hours();
    optText.textContent = on ? "New option buys are halted." : hours();

    const m = data.monthly || {};
    const job = data.job || {};
    const running = job.status === "running";
    monthBtn.disabled = running || busy === "month";
    monthBtn.textContent = running ? "Updating…" : "Update Once a Month";
    if (running || m.due) forceBtn.hidden = true;
    monthText.textContent = running
      ? (job.step || "Starting") + (job.total ? " · " + job.done + " of " + job.total : "")
      : m.last
        ? "Last update " + m.last + " · " + (m.due ? "due now" : "next due " + m.next)
        : "Never run. Refits strategy settings, re-ranks the options watchlist, and retrains AI models.";
    if (!monthNote.dataset.skip) monthNote.textContent = running ? "" : job.message || "";
    const r = data.monthly_report;
    const lines = [];
    if (r) {
      lines.push(r.refit + " markets refit · " + r.changed.length + " changed strategy" + (r.failed.length ? " · " + r.failed.length + " unread" : ""));
      lines.push("Top of options watchlist: " + r.option_watchlist.slice(0, 6).join(", "));
      if (r.retraining.length) lines.push("AI retraining queued: " + r.retraining.join(", "));
      r.changed.slice(0, 4).forEach((c) => lines.push(c.symbol + ": " + c.from + " → " + c.to));
    }
    report.replaceChildren(...lines.map((t) => el("p", "muted", t)));
    applyList();
  }

  function accept(next) {
    data = next;
    paint();
    clearTimeout(timer);
    timer = setTimeout(load, data.job && data.job.status === "running" ? 1500 : 30000);
  }

  async function load() {
    if (state.offline) { roots.forEach((n) => n.classList.add("guard-hidden")); return; }
    if (busy) return;
    if (document.hidden && data && !(data.job && data.job.status === "running")) {
      timer = setTimeout(load, 30000);
      return;
    }
    const mine = turn;
    try {
      const next = await getJSON("/api/guards/status");
      if (!busy && mine === turn) accept(next);
    } catch (error) {
      if (mine !== turn) return;
      if (!data) killText.textContent = "The Master Kill Switch could not be read: " + error.message;
      clearTimeout(timer);
      timer = setTimeout(load, 10000);
    }
  }

  async function flip() {
    if (!data || busy) return;
    const on = !data.master_kill_switch;
    if (!on && !window.confirm("Turn the Master Kill Switch off and allow new buys again?")) return;
    busy = "kill";
    turn++;
    paint();
    let next = data;
    try {
      next = await post("/api/guards/master-kill", { enabled: on, confirmed: true });
      killText.dataset.extra = next.canceled ? "Canceled " + next.canceled + " waiting " + (next.canceled === 1 ? "entry." : "entries.") : "";
    } catch (error) {
      window.alert("The Master Kill Switch did not change: " + error.message);
    }
    busy = false;
    accept(next);
    if (window.PaperExec) window.PaperExec.refresh();
    if (typeof refreshBuyRefusal === "function") refreshBuyRefusal();
  }

  async function monthly(force) {
    if (!data || busy) return;
    busy = "month";
    turn++;
    delete monthNote.dataset.skip;
    monthNote.textContent = "";
    paint();
    let next = data;
    try {
      next = await post("/api/guards/monthly-update", { force: force });
      if (next.status === "skipped") {
        monthNote.dataset.skip = "1";
        monthNote.textContent = next.message;
        forceBtn.hidden = false;
      }
    } catch (error) {
      monthNote.dataset.skip = "1";
      monthNote.textContent = error.message;
    }
    busy = false;
    accept(next);
  }

  setTimeout(load, 600);
  window.PaperGuards = { refresh: load };
})();
