/* Master 401k · Long-Term & Dividend Master Watchlist. Watch only; no orders. */
(function (root) {
  "use strict";

  const ROWS = [
    ["VOO", "Vanguard S&P 500 ETF", "core", 0.03, 1.2, "Quarterly", "Core U.S. large-cap benchmark"],
    ["VTI", "Vanguard Total Stock Market ETF", "core", 0.03, 1.2, "Quarterly", "Total U.S. market (large/mid/small cap)"],
    ["VXUS", "Vanguard Total International Stock ETF", "core", 0.05, 2.9, "Quarterly", "Global diversification outside U.S."],
    ["BND", "Vanguard Total Bond Market ETF", "core", 0.03, 4.3, "Monthly", "Investment-grade bond stability anchor"],
    ["QQQM", "Invesco NASDAQ 100 ETF", "growth", 0.15, 0.5, "Quarterly", "Lower-fee Nasdaq 100 tech & innovation growth"],
    ["SCHG", "Schwab U.S. Large-Cap Growth ETF", "growth", 0.04, 0.4, "Quarterly", "Ultra-low-cost broad U.S. growth"],
    ["SCHA", "Schwab U.S. Small-Cap ETF", "growth", 0.03, 1.3, "Quarterly", "U.S. small-cap long-term upside"],
    ["SCHD", "Schwab U.S. Dividend Equity ETF", "divgrowth", 0.06, 3.5, "Quarterly", "Quality cash-flow & dividend growth screen"],
    ["VIG", "Vanguard Dividend Appreciation ETF", "divgrowth", 0.05, 1.7, "Quarterly", "Companies with 10+ consecutive years of dividend hikes"],
    ["DGRO", "iShares Core Dividend Growth ETF", "divgrowth", 0.08, 2.2, "Quarterly", "Broad 5+ year dividend growers with payout ratio filter"],
    ["VYM", "Vanguard High Dividend Yield ETF", "highyield", 0.06, 2.8, "Quarterly", "500+ U.S. above-average dividend payers"],
    ["VYMI", "Vanguard International High Dividend Yield ETF", "highyield", 0.17, 4.4, "Quarterly", "High-yield developed & emerging international stocks"],
    ["JEPI", "JPMorgan Equity Premium Income ETF", "income", 0.35, 7.5, "Monthly", "S&P 500 defensive stocks + covered calls (shelters ordinary-income payouts in 401k)"],
    ["JEPQ", "JPMorgan Nasdaq Equity Premium Income ETF", "income", 0.35, 9.5, "Monthly", "Nasdaq 100 + covered calls (best held in tax-deferred 401k/IRA)"],
  ];
  const SHELTERED = ["JEPI", "JEPQ", "BND"];
  const ETFS = ROWS.map((r) => ({
    ticker: r[0], name: r[1], category: r[2], expense: r[3], ref_yield: r[4], ref_freq: r[5], note: r[6],
    sheltered: SHELTERED.indexOf(r[0]) >= 0,
  }));
  const CATS = [
    ["all", "All (14)"], ["core", "Core"], ["growth", "Growth"], ["divgrowth", "Dividend Growth"],
    ["highyield", "High-Yield"], ["income", "401k Monthly Income"],
  ];
  const OVERLAPS = [
    ["VOO", "VTI", "~85% overlap by weight"],
    ["VIG", "DGRO", "~70% overlap by weight"],
    ["QQQM", "SCHG", "high overlap in mega-cap growth"],
    ["VXUS", "VYMI", "VXUS already holds most VYMI names"],
  ];
  const PERIODS = { Weekly: 52, Monthly: 12, Quarterly: 4, Semiannual: 2, Annual: 1 };
  const FIELDS = [
    ["amount", "Starting $", 10000, 0, 100000000, 500],
    ["monthly", "Monthly add $", 500, 0, 1000000, 50],
    ["years", "Years", 20, 1, 60, 1],
    ["growth", "Assumed price growth %/yr", 5, -10, 20, 0.5],
  ];
  const KEY = "paperTraderK401Watch";

  function defaults() {
    const projection = {};
    FIELDS.forEach((f) => { projection[f[0]] = f[2]; });
    return { etfs: ETFS, paused: [], drip_off: [], filter: "all", banner_dismissed: false, alerts_on: true, projection, market: {}, alerts: [], bot: null };
  }

  /* One fund, stepped monthly. Dividends accrue monthly and pay on the fund's schedule. */
  function projectFund(start, monthly, years, growthPct, yieldPct, expensePct, freq, drip) {
    const months = Math.round(years * 12);
    const g = Math.pow(1 + (growthPct - expensePct) / 100, 1 / 12) - 1;
    const y = yieldPct / 100 / 12;
    const every = Math.max(1, Math.round(12 / (PERIODS[freq] || 4)));
    let value = start, cash = 0, owed = 0, lastYear = 0;
    for (let m = 1; m <= months; m += 1) {
      const div = value * y;
      owed += div;
      if (m > months - 12) lastYear += div;
      value = value * (1 + g) + monthly;
      if (m % every === 0 || m === months) {
        if (drip) value += owed; else cash += owed;
        owed = 0;
      }
    }
    return { value, cash, total: value + cash, income: lastYear };
  }

  function yieldOf(etf, m) {
    return m && m.ttm_yield != null ? m.ttm_yield : etf.ref_yield;
  }

  function project(st, force) {
    const on = st.etfs.filter((e) => st.paused.indexOf(e.ticker) < 0);
    const p = st.projection;
    const out = { value: 0, cash: 0, total: 0, income: 0, put: 0, count: on.length, yield: 0, expense: 0 };
    if (!on.length) return out;
    out.put = p.amount + p.monthly * Math.round(p.years * 12);
    on.forEach((e) => {
      const m = st.market[e.ticker] || {};
      const y = yieldOf(e, m);
      const drip = force == null ? st.drip_off.indexOf(e.ticker) < 0 : force;
      const r = projectFund(p.amount / on.length, p.monthly / on.length, p.years, p.growth, y, e.expense, m.frequency || e.ref_freq, drip);
      ["value", "cash", "total", "income"].forEach((k) => { out[k] += r[k]; });
      out.yield += y / on.length;
      out.expense += e.expense / on.length;
    });
    return out;
  }

  root.PaperK401Watch = { ETFS, OVERLAPS, projectFund, project, defaults };

  const doc = root.document;
  if (!doc) return;
  const page = doc.querySelector('[data-dock-page="f401k"]');
  if (!page || doc.getElementById("k401w")) return;

  let st = defaults();
  let online = false;
  let loaded = false;
  let message = "";
  let timer = 0;
  let chain = Promise.resolve();
  let pending = 0;
  let painted = "";

  function el(tag, cls, text, attrs) {
    const node = doc.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    Object.keys(attrs || {}).forEach((k) => node.setAttribute(k, attrs[k]));
    return node;
  }
  function add(parent) {
    for (let i = 1; i < arguments.length; i += 1) if (arguments[i]) parent.appendChild(arguments[i]);
    return parent;
  }
  function btn(text, cls, fn, attrs) {
    const b = el("button", cls, text, Object.assign({ type: "button" }, attrs || {}));
    b.addEventListener("click", fn);
    return b;
  }
  const usd = (n, d) => (n < 0 ? "-$" : "$") + Math.abs(n).toLocaleString("en-US", { minimumFractionDigits: d || 0, maximumFractionDigits: d || 0 });
  const signed = (n) => (n == null ? "unread" : (n > 0 ? "+" : "") + n.toFixed(2) + "%");
  const tone = (n) => (n == null ? "k401w-muted" : n >= 0 ? "k401w-up" : "k401w-down");
  const catName = (c) => (CATS.find((x) => x[0] === c) || [c, c])[1];

  function remember() {
    try {
      root.localStorage.setItem(KEY, JSON.stringify({
        paused: st.paused, drip_off: st.drip_off, filter: st.filter,
        banner_dismissed: st.banner_dismissed, alerts_on: st.alerts_on, projection: st.projection,
      }));
    } catch (error) { /* storage blocked */ }
  }
  function recall() {
    try {
      const saved = JSON.parse(root.localStorage.getItem(KEY) || "{}") || {};
      const base = defaults();
      ["paused", "drip_off"].forEach((k) => { if (Array.isArray(saved[k])) base[k] = saved[k]; });
      if (CATS.some((c) => c[0] === saved.filter)) base.filter = saved.filter;
      base.banner_dismissed = !!saved.banner_dismissed;
      FIELDS.forEach((f) => {
        const v = saved.projection && saved.projection[f[0]];
        if (typeof v === "number" && v >= f[3] && v <= f[4]) base.projection[f[0]] = v;
      });
      st = base;
    } catch (error) { st = defaults(); }
  }

  async function api(action, body) {
    const res = await root.fetch("/api/k401-watch" + (action ? "/" + action : ""), body
      ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
      : { cache: "no-store" });
    const data = await res.json();
    if (!res.ok || !data || !data.ok) {
      const err = new Error((data && data.error) || "Desk did not answer");
      err.desk = res.status === 400;
      throw err;
    }
    return data;
  }

  function accept(data) {
    st = data;
    online = true;
    remember();
  }

  function schedule() {
    clearTimeout(timer);
    if (!online) return;
    timer = setTimeout(() => {
      if (page.classList.contains("on")) load();
    }, st.refreshing ? 2500 : 120000);
  }

  function send(action, body, done) {
    pending += 1;
    chain = chain.then(() => api(action, body)).then((data) => {
      pending -= 1;
      if (!pending) accept(data);
      message = done ? done(data) : "";
    }).catch((err) => {
      pending -= 1;
      message = "Not saved: " + err.message;
      return api("").then((d) => { if (!pending) accept(d); }).catch(() => { online = false; });
    }).then(() => { if (!pending) paint(); schedule(); });
  }

  function load() {
    if (!/^https?:$/.test(root.location.protocol)) { recall(); loaded = true; paint(); return; }
    chain = chain.then(() => api("")).then((data) => {
      if (!pending) accept(data);
      if (!loaded) message = "";
    }).catch(() => {
      if (!loaded) recall();
      if (online) message = "Lost contact with the desk. Showing the last read.";
      else online = false;
    }).then(() => { loaded = true; if (!pending) paint(); schedule(); });
  }

  function toggled(list, tickers, include) {
    const rest = list.filter((t) => tickers.indexOf(t) < 0);
    return include ? rest.concat(tickers) : rest;
  }

  function change(body) {
    const who = body.ticker ? [body.ticker] : st.etfs.map((e) => e.ticker);
    if ("watch" in body) st.paused = toggled(st.paused, who, !body.watch);
    if ("drip" in body) st.drip_off = toggled(st.drip_off, who, !body.drip);
    ["filter", "banner_dismissed", "alerts_on"].forEach((k) => { if (k in body) st[k] = body[k]; });
    if (body.projection) Object.assign(st.projection, body.projection);
    remember();
    paint();
    if (online) send("update", body);
  }

  /* ---------- static frame ---------- */
  const label = el("p", "k401w-limit", "", { id: "f401k-limit-label" });
  const cfg = page.querySelector(".f401k-config");
  if (cfg) cfg.parentNode.insertBefore(label, cfg);
  if (root.PaperF401k && PaperF401k.paintLimitLabel) {
    PaperF401k.pushProfileToDom(PaperF401k.readProfile());
    PaperF401k.paintLimitLabel();
    ["f401k_tax_year", "f401k_age"].forEach((id) => {
      const f = doc.getElementById(id);
      if (f) f.addEventListener("change", PaperF401k.paintLimitLabel);
    });
  }

  const box = el("section", "k401w", null, { id: "k401w", "aria-label": "Long-Term and Dividend Master Watchlist" });
  const anchor = doc.getElementById("f401k-metrics");
  if (anchor && anchor.parentNode === page) page.insertBefore(box, anchor.nextSibling); else page.appendChild(box);

  const banner = el("div", "k401w-banner", null, { role: "note" });
  add(banner, el("span", null, "Buying ETFs inside a workplace 401(k) needs a self-directed brokerage account (SDBA) window, such as Fidelity BrokerageLink or Schwab PCRA. Check that your plan offers one."),
    btn("Dismiss", "quiet", () => change({ banner_dismissed: true })));

  const syncBtn = btn("Sync to Bot", "", () => send("sync", {}, (d) =>
    "Synced " + d.bot.symbols.length + " ETFs to the bot's watch list. Your own pins are unchanged." +
    (d.bot.running ? "" : " The background bot is not running now; it will pick these up when it starts.")));
  const resetBtn = btn("Reset to 14-ETF Master List", "quiet", () => {
    Object.assign(st, { paused: [], drip_off: [], filter: "all" });
    remember();
    message = "All 14 ETFs are watched again with DRIP on.";
    paint();
    if (online) send("reset", {}, () => "All 14 ETFs are watched again with DRIP on and synced to the bot.");
  });
  const refreshBtn = btn("Refresh prices", "quiet", () => send("refresh", {}));
  const dripAll = btn("DRIP: On", "quiet", () => change({ drip: st.drip_off.length > 0 }));
  const alertsBtn = btn("Alerts: On", "quiet", () => change({ alerts_on: !st.alerts_on }));
  const showBanner = btn("SDBA note", "quiet", () => change({ banner_dismissed: false }));
  const status = el("p", "muted k401w-status", "Loading watchlist…", { role: "status" });

  const pills = el("div", "k401w-pills", null, { role: "group", "aria-label": "Filter by category" });
  const pillBtns = CATS.map((c) => {
    const b = btn(c[1], "k401w-pill", () => change({ filter: c[0] }), { "data-k401w-cat": c[0] });
    pills.appendChild(b);
    return b;
  });
  const guard = el("div", "k401w-guard");

  const heads = ["Watch", "ETF", "Category", "Expense", "Yield / Freq", "Price", "52w range", "Trend / Signal", "DRIP"];
  const table = el("table", "k401w-table");
  const hr = el("tr");
  heads.forEach((h) => hr.appendChild(el("th", null, h, { scope: "col" })));
  const tbody = el("tbody");
  add(table, add(el("thead"), hr), tbody);

  const inputs = {};
  const form = el("div", "strat-orb-inputs k401w-form");
  FIELDS.forEach((f) => {
    const input = el("input", null, null, { type: "number", min: f[3], max: f[4], step: f[5], "data-k401w-proj": f[0] });
    input.addEventListener("change", () => {
      const v = Number(input.value);
      if (input.value === "" || !Number.isFinite(v) || v < f[3] || v > f[4]) {
        message = f[1] + " must be between " + f[3].toLocaleString("en-US") + " and " + f[4].toLocaleString("en-US") + ".";
        input.value = st.projection[f[0]];
        paint();
        return;
      }
      message = "";
      const projection = {};
      projection[f[0]] = v;
      change({ projection });
    });
    inputs[f[0]] = input;
    form.appendChild(add(el("label", null, f[1]), input));
  });
  const metrics = el("div", "f401k-metrics k401w-metrics");
  const projNote = el("p", "muted");
  const alertList = el("ul", "k401w-alerts");

  add(box,
    el("h3", "journal-check-head", "Long-Term & Dividend Master Watchlist"),
    banner,
    add(el("div", "study-actions k401w-actions"), syncBtn, resetBtn, refreshBtn, dripAll, alertsBtn, showBanner),
    status, pills, guard,
    add(el("div", "table-wrap k401w-wrap"), table),
    el("p", "muted k401w-foot", "“~ ref” yields and frequencies are approximate reference values from the built-in list. “TTM” is dividends paid over the last 12 months ÷ price. Ex-dividend dates come only from a data provider; an upcoming date needs a connected Schwab account. Watch only, no orders."),
    el("h3", "journal-check-head", "DRIP projection"),
    form, metrics, projNote,
    el("h3", "journal-check-head", "Recent watchlist alerts"),
    alertList);
  box.hidden = true;

  /* ---------- painting ---------- */
  function cell(i) {
    const td = el("td", null, null, { "data-label": heads[i] });
    const inner = el("div");
    for (let k = 1; k < arguments.length; k += 1) if (arguments[k]) inner.appendChild(arguments[k]);
    td.appendChild(inner);
    return td;
  }
  const line = (text, cls) => el("div", "k401w-sub " + (cls || ""), text);

  function exLine(m) {
    if (m.next_ex) return line("Ex-div " + m.next_ex + " (upcoming)", "k401w-up");
    if (m.last_ex) return line("Last ex-div " + m.last_ex);
    return line("Ex-div unread");
  }

  function row(e) {
    const m = st.market[e.ticker] || {};
    const on = st.paused.indexOf(e.ticker) < 0;
    const drip = st.drip_off.indexOf(e.ticker) < 0;
    const tr = el("tr", on ? "" : "k401w-paused", null, { "data-k401w-etf": e.ticker });
    const hasTtm = m.ttm_yield != null;
    const rule = st.bot && st.bot.scored ? st.bot.scored[e.ticker] : null;
    return add(tr,
      cell(0, btn(on ? "Watching" : "Paused", "k401w-tog" + (on ? " on" : ""), () => change({ ticker: e.ticker, watch: !on }),
        { "aria-pressed": String(on), "aria-label": (on ? "Pause " : "Watch ") + e.ticker, "data-k401w-key": "w" + e.ticker, title: on ? "Click to pause" : "Click to watch" })),
      cell(1, el("strong", null, e.ticker), line(e.name), line(e.note, "k401w-note")),
      cell(2, el("span", "k401w-badge c-" + e.category, catName(e.category)),
        e.sheltered ? el("span", "k401w-badge shield", "401k Tax-Sheltered Ideal") : null),
      cell(3, el("span", null, e.expense.toFixed(2) + "%")),
      cell(4, el("strong", null, hasTtm ? m.ttm_yield.toFixed(2) + "% TTM" : "~" + e.ref_yield.toFixed(1) + "% ref"),
        line((m.frequency || e.ref_freq + " (ref)") + (hasTtm ? " · ~" + e.ref_yield.toFixed(1) + "% ref" : "")), exLine(m)),
      cell(5, el("strong", null, m.price != null ? usd(m.price, 2) : "unread"),
        m.price != null ? line(signed(m.change_pct) + " 24h", tone(m.change_pct)) : null,
        m.stale ? line("Stale · last good read", "k401w-warn") : null),
      cell(6, m.from_high_pct != null ? line(signed(m.from_high_pct) + " from high") : line("unread"),
        m.from_low_pct != null ? line(signed(m.from_low_pct) + " from low") : null),
      cell(7, el("strong", "k401w-" + (m.tone || "muted"), m.signal || "Unread"),
        m.sma200 != null ? line("200 SMA " + usd(m.sma200, 2) + " (" + signed(m.vs_sma_pct) + ")") : line("200 SMA unread"),
        rule ? line("Bot: " + rule) : null),
      cell(8, btn(drip ? "On" : "Off", "k401w-tog" + (drip ? " on" : ""), () => change({ ticker: e.ticker, drip: !drip }),
        { "aria-pressed": String(drip), "aria-label": "DRIP for " + e.ticker, "data-k401w-key": "d" + e.ticker })));
  }

  function metric(name, value) {
    return add(el("div"), el("span", null, name), el("strong", null, value));
  }

  function paint() {
    const sig = JSON.stringify([st, online, message]);
    if (sig === painted) return;
    painted = sig;
    box.hidden = false;
    const focused = doc.activeElement && doc.activeElement.getAttribute && doc.activeElement.getAttribute("data-k401w-key");
    banner.hidden = st.banner_dismissed;
    showBanner.hidden = !st.banner_dismissed;
    syncBtn.disabled = !online;
    refreshBtn.disabled = !online || !!st.refreshing;
    alertsBtn.hidden = !online;
    alertsBtn.textContent = "Alerts: " + (st.alerts_on ? "On" : "Off");
    alertsBtn.setAttribute("aria-pressed", String(st.alerts_on));
    const off = st.drip_off.length;
    dripAll.textContent = "DRIP all: " + (off === 0 ? "On" : off === st.etfs.length ? "Off" : "Mixed");
    dripAll.setAttribute("aria-pressed", String(off === 0));

    const count = st.etfs.length - st.paused.length;
    let text;
    if (online) {
      const when = st.refreshing ? "Reading prices…" : st.refreshed ? "Prices read " + new Date(st.refreshed * 1000).toLocaleString() : "Prices unread";
      text = count + " of 14 watched · " + when + " · Bot list: " + st.bot.symbols.length + (st.bot.running ? " (bot running)" : " (bot idle)");
    } else {
      text = count + " of 14 watched · Offline copy: live prices, alerts and bot sync need the desktop app. Settings stay on this device.";
    }
    status.textContent = message ? message + " · " + text : text;

    pillBtns.forEach((b) => {
      const sel = b.getAttribute("data-k401w-cat") === st.filter;
      b.classList.toggle("on", sel);
      b.setAttribute("aria-pressed", String(sel));
    });

    const pairs = OVERLAPS.filter((p) => st.paused.indexOf(p[0]) < 0 && st.paused.indexOf(p[1]) < 0);
    guard.textContent = "";
    guard.hidden = !pairs.length;
    if (pairs.length) {
      add(guard, el("strong", null, "Overlap guardrail: "), el("span", null, pairs.map((p) => p[0] + " + " + p[1] + " (" + p[2] + ")").join(" · ")));
    }

    tbody.textContent = "";
    st.etfs.filter((e) => st.filter === "all" || e.category === st.filter).forEach((e) => tbody.appendChild(row(e)));
    if (focused) {
      const again = tbody.querySelector('[data-k401w-key="' + focused + '"]');
      if (again) again.focus({ preventScroll: true });
    }

    FIELDS.forEach((f) => {
      const input = inputs[f[0]];
      if (doc.activeElement !== input) input.value = st.projection[f[0]];
    });
    const r = project(st);
    metrics.textContent = "";
    if (r.count) {
      const gain = project(st, true).total - project(st, false).total;
      add(metrics, metric("Projected total", usd(r.total)), metric("Invested value", usd(r.value)),
        metric("Cash dividends kept", usd(r.cash)), metric("You put in", usd(r.put)),
        metric("Final-year dividends", usd(r.income)), metric("Avg yield / expense", r.yield.toFixed(2) + "% / " + r.expense.toFixed(2) + "%"),
        metric("DRIP all on vs all off", (gain >= 0 ? "+" : "") + usd(gain)));
      projNote.textContent = "Equal split across " + r.count + " watched ETFs. Uses TTM yield where read, otherwise the approximate reference yield. " +
        "Price grows at your assumed rate minus each expense ratio; dividends are added on top. With DRIP off, dividends sit as cash earning 0%. Illustration only, not a forecast.";
    } else {
      projNote.textContent = "Watch at least one ETF to see a projection.";
    }

    alertList.textContent = "";
    (st.alerts || []).forEach((a) => alertList.appendChild(el("li", null, new Date(a.at * 1000).toLocaleDateString() + " · " + a.text)));
    if (!alertList.firstChild) alertList.appendChild(el("li", "muted", online ? "No alerts yet." : "Alerts run on the desktop app."));
  }

  function maybeOpen() {
    if (page.classList.contains("on")) load();
    else clearTimeout(timer);
  }
  new MutationObserver(maybeOpen).observe(page, { attributes: true, attributeFilter: ["class"] });
  maybeOpen();
})(typeof globalThis !== "undefined" ? globalThis : window);
