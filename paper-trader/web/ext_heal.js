/* Self-Healing & Diagnostics. Works inside Tools and alone on ext_heal.html. */
(function () {
  "use strict";
  if (window.PaperHeal) return;
  window.PaperHeal = { ready: true };

  const ICONS = { ok: "🟢", warn: "🟡", fail: "🔴" };
  const standalone = document.getElementById("heal-standalone-root");
  const local = /^https?:$/.test(location.protocol) && /^(127\.0\.0\.1|localhost)$/.test(location.hostname) && !globalThis.PAPER_CATALOG;
  const pageErrors = [];
  let toolsDead = false;

  function el(tag, props, kids) {
    const node = document.createElement(tag);
    Object.entries(props || {}).forEach(([key, value]) => {
      if (key === "class") node.className = value;
      else if (key === "text") node.textContent = value;
      else if (key === "onclick") node.addEventListener("click", value);
      else node.setAttribute(key, value);
    });
    (kids || []).forEach((kid) => node.appendChild(kid));
    return node;
  }
  const row = (status, name, detail) => ({ status, icon: ICONS[status], name, detail });
  const wait = (ms) => new Promise((done) => setTimeout(done, ms));

  async function api(path, body) {
    const options = body === undefined ? { cache: "no-store" } : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    };
    const response = await fetch(path, options);
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || "The desk answered " + response.status);
    return data;
  }

  /* ---- checks and repairs inside the open page ---- */
  function checkTools(out) {
    const ids = ["open-tools", "view-study", "tools-index", "tools-ticker-boxes"];
    const missing = ids.filter((id) => !document.getElementById(id));
    out.push(missing.length ? row("fail", "Tools elements", "Missing: " + missing.join(", ")) : row("ok", "Tools elements", "All present"));
    const fns = ["showDock", "hideTools", "backFromToolPage", "showPhoneTab"].filter((fn) => typeof window[fn] !== "function");
    out.push(fns.length ? row("fail", "Tools handlers", "Not loaded: " + fns.join(", ")) : row("ok", "Tools handlers", "All loaded"));
    if (toolsDead) {
      toolsDead = false;
      out.push(row("ok", "Tools button", "It had stopped responding. A backup click handler is now active"));
    }
    const modules = { PaperFibs: "Fibs", PaperOptionsDesk: "Options", MasterFinanceUI: "Master 401k", VolumeSpikeUI: "Volume Spikes", RangePrintUI: "Range Print", DeskToolsPanel: "Desk tools" };
    const absent = Object.keys(modules).filter((key) => !window[key]).map((key) => modules[key]);
    out.push(absent.length ? row("fail", "Tools modules", "Not loaded: " + absent.join(", ")) : row("ok", "Tools modules", "All loaded"));
    const index = document.getElementById("tools-index");
    if (index) {
      const restored = [];
      document.querySelectorAll(".dock-tab[data-dock]").forEach((tab) => {
        const name = tab.dataset.dock;
        if (name === "home" || name === "heal" || index.querySelector('[data-open-dock="' + CSS.escape(name) + '"]')) return;
        index.appendChild(el("button", { type: "button", "data-open-dock": name, text: tab.textContent.trim() }));
        restored.push(tab.textContent.trim());
      });
      out.push(row("ok", "Tools index", restored.length ? "Restored: " + restored.join(", ") : index.childElementCount + " entries present"));
    }
    if (typeof window.refreshStickyToolBoxes === "function") {
      try { window.refreshStickyToolBoxes(); out.push(row("ok", "Tools boxes", "Refreshed")); }
      catch (error) { out.push(row("fail", "Tools boxes", error.message)); }
    }
  }

  function checkChart(out, asked) {
    const ids = ["candles", "layers", "layers-toggle", "frame-bar"];
    const missing = ids.filter((id) => !document.getElementById(id));
    out.push(missing.length ? row("fail", "Chart elements", "Missing: " + missing.join(", ")) : row("ok", "Chart elements", "All present"));
    const modules = ["PaperFrames", "PaperEngine", "PaperStudy"].filter((key) => !window[key]);
    if (modules.length) out.push(row("fail", "Chart modules", "Not loaded: " + modules.join(", ")));
    if (typeof LAYERS === "undefined" || typeof state === "undefined" || typeof window.paintLayers !== "function") {
      out.push(row("fail", "Chart layers", "Layer code did not load"));
      return;
    }
    try {
      let fixed = "";
      try {
        const saved = JSON.parse(localStorage.getItem(LAYERS_KEY) || "{}");
        if (!saved || typeof saved !== "object") throw new Error("bad");
      } catch (error) {
        localStorage.removeItem(LAYERS_KEY);
        state.layers = window.readLayers();
        fixed = "Unreadable layer settings were reset. ";
      }
      if (!state.layers) state.layers = window.readLayers();
      const off = LAYERS.filter(([id, , , on]) => on && !state.layers[id]);
      if (asked && off.length) {
        localStorage.setItem(LAYERS_KEY + ".bak", JSON.stringify(state.layers));
        off.forEach(([id]) => { state.layers[id] = true; });
        localStorage.setItem(LAYERS_KEY, JSON.stringify(state.layers));
        fixed += "Turned back on: " + off.map(([, name]) => name).join(", ") + ". ";
      }
      const panel = document.getElementById("layers");
      if (panel && panel.childElementCount !== LAYERS.length) {
        panel.replaceChildren();
        fixed += "Rebuilt the layer buttons. ";
      }
      window.paintLayers();
      if (asked && typeof window.paintLayersOpen === "function") window.paintLayersOpen(true);
      if (typeof window.drawCandles === "function") window.drawCandles();
      const count = LAYERS.filter(([id]) => state.layers[id]).length;
      out.push(row("ok", "Chart layers", fixed + count + " of " + LAYERS.length + " layers on. Chart redrawn"));
    } catch (error) {
      out.push(row("fail", "Chart layers", error.message));
    }
  }

  async function checkPage(text) {
    const out = [];
    const started = performance.now();
    await wait(50);
    const lag = Math.max(0, performance.now() - started - 50);
    out.push(row(lag < 250 ? "ok" : "warn", "Page responsiveness", "Timer delay " + Math.round(lag) + " ms"));
    if (local) {
      try {
        const t0 = performance.now();
        await api("/api/health");
        const ms = performance.now() - t0;
        out.push(row(ms < 500 ? "ok" : "warn", "Desk response time", Math.round(ms) + " ms"));
      } catch (error) {
        out.push(row("fail", "Desk response time", error.message));
      }
    }
    try {
      if (window.caches) {
        const keys = await caches.keys();
        if (keys.length) {
          await Promise.all(keys.map((key) => caches.delete(key)));
          out.push(row("ok", "Browser cache", "Cleared " + keys.length + " caches"));
        }
      }
    } catch (error) { /* Storage may be blocked. */ }
    if (standalone) {
      out.push(row("ok", "Standalone page", "Checking the desk files. Use the panel inside Tools to also repair the open page"));
      return out;
    }
    const tools = /tool|dock|tab|button/i.test(text);
    const chart = /chart|layer|candle|graph|timeframe|overlay/i.test(text);
    if (tools || !chart) checkTools(out);
    if (chart || !tools) checkChart(out, chart);
    if (pageErrors.length) out.push(row("warn", "Recent page errors", pageErrors.slice(-3).join(" | ")));
    return out;
  }

  /* ---- panel ---- */
  function buildPanel(host) {
    const input = el("textarea", { id: "heal-text", maxlength: "8000", placeholder: "One problem per line, for example:\nTools button doesn't work\nChart is missing layers\nBot is sluggish" });
    const target = el("select", { "aria-label": "File for an AI proposal" });
    const targetBox = el("label", { class: "heal-muted", hidden: "" }, [document.createTextNode("File for an AI proposal "), target]);
    const fix = el("button", { id: "heal-fix", type: "button", class: "heal-primary", text: "Fix & Verify" });
    const note = el("p", { class: "heal-muted", role: "status" });
    const llm = el("p", { class: "heal-muted" });
    const steps = el("ul", { class: "heal-list", id: "heal-steps" });
    const stepsCard = el("section", { class: "heal-card", hidden: "" }, [el("h3", { text: "Steps" }), steps]);
    const proposals = el("section", { class: "heal-card", hidden: "" });
    const dog = el("p", { class: "heal-muted" });
    const stop = el("button", { type: "button", text: "Stop watchdog", hidden: "" });
    const feed = el("ul", { class: "heal-list heal-feed", id: "heal-feed" });
    const feedCard = el("section", { class: "heal-card" }, [el("h3", { text: "Health signals" }), dog, el("div", { class: "heal-row" }, [stop]), feed]);
    const actions = el("div", { class: "heal-row" }, [fix]);
    if (local && !standalone) actions.appendChild(el("a", { href: "/ext_heal.html", target: "_blank", rel: "noopener", text: "Open standalone page" }));
    const panel = el("div", { class: "heal-panel" }, [
      el("section", { class: "heal-card" }, [el("label", { for: "heal-text", text: "What is wrong?" }), input, targetBox, actions, note, llm]),
      stepsCard, proposals, feedCard,
    ]);
    host.appendChild(panel);

    let online = local;
    let shownProposals = "";
    let shownFeed = "";

    function paintSteps(list) {
      stepsCard.hidden = false;
      steps.replaceChildren(...list.map((item) => el("li", { class: "heal-" + item.status, text: (ICONS[item.status] || "") + " " + item.name + ": " + item.detail })));
    }

    async function runJob(path, body, before) {
      fix.disabled = true;
      note.textContent = "Working…";
      try {
        const { job } = await api(path, body);
        for (;;) {
          await wait(700);
          const now = await api("/api/heal/job?id=" + encodeURIComponent(job));
          if (!now.done) continue;
          paintSteps((before || []).concat(now.result.steps || []));
          note.textContent = now.result.ok ? "Finished." : "Finished with problems. See the red steps.";
          break;
        }
      } catch (error) {
        paintSteps((before || []).concat([row("fail", "Healer", error.message)]));
        note.textContent = "";
      } finally {
        fix.disabled = false;
        refresh();
      }
    }

    function paintProposals(list) {
      const key = list.map((item) => item.id).join(",");
      if (key === shownProposals) return;
      shownProposals = key;
      proposals.hidden = !list.length;
      proposals.replaceChildren(el("h3", { text: "Proposed AI patches" }));
      list.forEach((item) => {
        const diff = el("pre", { class: "heal-diff" });
        String(item.diff).split("\n").forEach((line) => {
          const kind = line.startsWith("@@") ? "heal-hunk" : line.startsWith("+") ? "heal-add" : line.startsWith("-") ? "heal-del" : "";
          diff.appendChild(el("span", { class: kind, text: line }));
        });
        const agree = el("input", { type: "checkbox" });
        const approve = el("button", { type: "button", class: "heal-primary", text: "Approve & apply", disabled: "" });
        agree.addEventListener("change", () => { approve.disabled = !agree.checked; });
        approve.addEventListener("click", () => {
          approve.disabled = true;
          runJob("/api/heal/approve", { id: item.id, digest: item.digest, approved: agree.checked });
        });
        const reject = el("button", { type: "button", text: "Reject", onclick: async () => {
          try { paintSteps((await api("/api/heal/reject", { id: item.id })).steps); } catch (error) { note.textContent = error.message; }
          refresh();
        } });
        proposals.append(
          el("p", { text: item.target + " · " + item.summary + (item.source === "watchdog" ? " (from the watchdog)" : "") }),
          diff,
          el("label", { class: "heal-row" }, [agree, document.createTextNode("I reviewed this diff and want to apply it")]),
          el("div", { class: "heal-row" }, [approve, reject]),
        );
      });
    }

    async function refresh() {
      if (!local) return;
      try {
        const data = await api("/api/heal/status");
        online = true;
        feedCard.hidden = false;
        llm.textContent = data.llm.detail;
        targetBox.hidden = !data.llm.configured;
        if (!target.childElementCount) {
          target.appendChild(el("option", { value: "", text: "Choose automatically" }));
          data.targets.forEach((name) => target.appendChild(el("option", { value: name, text: name })));
        }
        const w = data.watchdog;
        dog.textContent = w.detail + (w.running && w.memory != null ? " · RAM " + Math.round(w.memory) + "%" : "");
        stop.hidden = !w.running;
        const lines = data.signals.slice().reverse();
        const key = lines.join("\n") || "-";
        if (key !== shownFeed) {
          shownFeed = key;
          feed.replaceChildren(...(lines.length ? lines : ["No health signals yet."]).map((line) => el("li", { text: line })));
        }
        paintProposals(data.proposals);
      } catch (error) {
        if (!shownFeed) goOffline();
        else dog.textContent = "Lost contact with the desk. Retrying…";
      }
    }

    function goOffline() {
      online = false;
      feedCard.hidden = true;
      llm.textContent = "Server repairs and the watchdog run on the computer desk. Here, only this page is checked.";
    }

    fix.addEventListener("click", async () => {
      const text = input.value.trim();
      if (!text) { note.textContent = "Describe the problem first."; input.focus(); return; }
      fix.disabled = true;
      note.textContent = "Checking this page…";
      const found = await checkPage(text);
      paintSteps(found);
      if (!online) await refresh();
      if (online) return runJob("/api/heal/fix", { text, target: target.value, client: found });
      fix.disabled = false;
      note.textContent = "Finished checking this page.";
    });
    stop.addEventListener("click", async () => {
      if (!window.confirm("Stop the watchdog? The desk it started will close too.")) return;
      try { await api("/api/heal/watchdog/stop", { confirmed: true }); dog.textContent = "Stopping the watchdog…"; }
      catch (error) { dog.textContent = error.message; }
    });

    if (local) {
      refresh();
      setInterval(() => { if (!document.hidden && panel.offsetParent !== null) refresh(); }, 5000);
    } else goOffline();
    return refresh;
  }

  if (standalone) { buildPanel(standalone); return; }

  /* ---- inside the desk ---- */
  window.addEventListener("error", (event) => { pageErrors.push(String(event.message || "Script error").slice(0, 200)); pageErrors.splice(0, pageErrors.length - 10); });
  window.addEventListener("unhandledrejection", (event) => { pageErrors.push(String((event.reason && event.reason.message) || event.reason).slice(0, 200)); pageErrors.splice(0, pageErrors.length - 10); });

  function openPage(name) {
    try {
      if (typeof window.showDock === "function") { window.showDock(name); if (document.body.dataset.tools === name) return; }
    } catch (error) { /* Fall through to the direct switch. */ }
    document.body.dataset.tools = name;
    document.body.dataset.tab = "study";
    document.querySelectorAll(".dock-tab").forEach((tab) => tab.classList.toggle("on", tab.dataset.dock === name));
    document.querySelectorAll(".dock-page").forEach((page) => page.classList.toggle("on", page.dataset.dockPage === name));
  }

  // Backup for the Tools button: acts only when the desk's own handler did nothing.
  let before;
  let rescue = false;
  const TOOLS = '#open-tools, .tabbar [data-tab="study"], [data-desk-page="study"]';
  window.addEventListener("click", (event) => {
    if (event.target.closest && event.target.closest(TOOLS)) before = document.body.dataset.tools || "";
  }, true);
  window.addEventListener("click", (event) => {
    if (!event.target.closest || !event.target.closest(TOOLS) || before === undefined) return;
    const was = before;
    before = undefined;
    if ((document.body.dataset.tools || "") !== was) return;
    if (!event.target.closest("#open-tools") && was) return;
    if (!rescue) { rescue = true; toolsDead = true; }
    if (was === "home") delete document.body.dataset.tools;
    else openPage("home");
  });

  function mount() {
    const tabs = document.querySelector(".dock-tabs");
    const home = document.querySelector('[data-dock-page="home"]');
    if (local && (!tabs || !home || typeof window.showDock !== "function")) {
      document.body.appendChild(el("div", { class: "heal-rescue" }, [el("a", { href: "/ext_heal.html", text: "Open Self-Healing & Diagnostics" })]));
    }
    if (!tabs || !home) return;
    const tab = el("button", { type: "button", class: "dock-tab", "data-dock": "heal", text: "Self-Healing" });
    const entry = el("button", { type: "button", id: "heal-open", text: "Self-Healing & Diagnostics" });
    const back = el("button", { type: "button", class: "dock-back quiet", text: "Back", onclick: () => openPage("home") });
    const page = el("div", { class: "dock-page", "data-dock-page": "heal" }, [
      el("div", { class: "dock-page-head" }, [back, el("h2", { text: "Self-Healing & Diagnostics" })]),
    ]);
    tabs.appendChild(tab);
    const index = document.getElementById("tools-index");
    (index || home).appendChild(entry);
    home.parentNode.appendChild(page);
    let refresh = null;
    const open = () => {
      openPage("heal");
      if (refresh) refresh(); else refresh = buildPanel(page);
    };
    // The desk's late boot can re-show Tools home underneath an open page.
    new MutationObserver(() => {
      if (page.classList.contains("on") && !refresh) refresh = buildPanel(page);
      if (document.body.dataset.tools !== "heal" || page.classList.contains("on")) return;
      document.querySelectorAll(".dock-tab").forEach((item) => item.classList.toggle("on", item === tab));
      document.querySelectorAll(".dock-page").forEach((item) => item.classList.toggle("on", item === page));
    }).observe(page, { attributes: true, attributeFilter: ["class"] });
    tab.addEventListener("click", open);
    entry.addEventListener("click", open);
    if (location.hash === "#heal") setTimeout(open, 500);
  }
  mount();
})();
