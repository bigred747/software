/* Notifications and kill switch. The operator ebook link opens the PDF. Paper only. Live locked. */
(function () {
  "use strict";

  function $(id) {
    return document.getElementById(id);
  }

  function note(text) {
    const node = $("alert-note");
    if (node) node.textContent = text;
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

  function paintChannels(channels) {
    const node = $("alert-channels");
    if (!node || !channels) return;
    const bits = ["Discord", "Telegram", "Webhook"].map(function (name) {
      const key = name.toLowerCase();
      return name + (channels[key] ? " on" : " off");
    });
    node.textContent = bits.join(" · ") + " · Shadow paper default";
  }

  function paintAlerts(rows) {
    const body = $("alert-log");
    if (!body) return;
    body.replaceChildren();
    (rows || []).slice().reverse().forEach(function (row) {
      const tr = document.createElement("tr");
      [row.event || "", row.title || "", row.text || ""].forEach(function (value) {
        const td = document.createElement("td");
        td.textContent = value;
        tr.appendChild(td);
      });
      body.appendChild(tr);
    });
  }

  async function refresh() {
    try {
      const payload = await getJson("/api/alerts");
      paintChannels(payload.channels);
      paintAlerts(payload.alerts);
      return (payload.alerts || []).length;
    } catch (err) {
      note(err.message || "Alerts stay on this computer. The desk did not answer.");
      return null;
    }
  }

  async function refreshNow() {
    note("Refreshing alerts…");
    const count = await refresh();
    if (count == null) return;
    note((count ? count + (count === 1 ? " alert" : " alerts") : "No alerts yet") + " · refreshed " + new Date().toLocaleTimeString());
  }

  async function sendTest() {
    note("Sending a paper test alert. No order is placed.");
    try {
      const payload = await getJson("/api/alerts/test", { confirmed: true });
      const delivered = payload.delivered || {};
      note("Test alert queued. " + ((delivered.delivery && delivered.delivery.local) || "local"));
      await refresh();
    } catch (err) {
      note(err.message || "Test alert did not queue.");
    }
  }

  async function killNow() {
    note("Kill switch sells the open paper position and stops new paper buys.");
    try {
      await getJson("/api/paper/halt", { confirmed: true });
      note("Kill switch is on. Paper buys stay stopped for this Denver day. Live is turned off.");
    } catch (err) {
      note(err.message || "Kill switch did not answer.");
    }
  }

  function bind() {
    const test = $("alert-test");
    const kill = $("desk-kill");
    const refreshBtn = $("alert-refresh");
    if (test) test.addEventListener("click", sendTest);
    if (kill) kill.addEventListener("click", killNow);
    if (refreshBtn) refreshBtn.addEventListener("click", refreshNow);
    document.querySelectorAll('[data-dock="alerts"], [data-open-dock="alerts"]').forEach(function (node) {
      node.addEventListener("click", function () { refresh(); });
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", bind);
  else bind();
})();
