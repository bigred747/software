(function () {
  "use strict";
  if (typeof state === "undefined" || typeof paintFillRows !== "function") return;
  const body = document.getElementById("fills-body");
  const closedBody = document.getElementById("journal-body");
  if (!body) return;
  const SIZE = 50;
  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  };
  const button = (text, fn) => {
    const b = el("button", "quiet", text);
    b.type = "button";
    b.addEventListener("click", fn);
    return b;
  };
  const active = () => document.visibilityState === "visible" && document.body.dataset.tools === "journal";

  function pager(id, move) {
    const bar = el("div", "jr-pager");
    bar.id = id;
    const prev = button("Prev", () => move(-1));
    const next = button("Next", () => move(1));
    const label = el("span", "muted");
    bar.append(prev, label, next);
    return {
      bar,
      set(offset, total) {
        prev.disabled = offset <= 0;
        next.disabled = offset + SIZE >= total;
        label.textContent = total ? (offset + 1) + "–" + Math.min(total, offset + SIZE) + " of " + total : "0 rows";
      },
    };
  }

  const wrap = body.closest(".table-wrap");
  const head = wrap.previousElementSibling;
  const box = el("div", "jr-tools");
  box.id = "jr-tools";
  const stats = el("div", "jr-stats");
  stats.id = "jr-stats";
  const bar = el("div", "jr-bar");
  const search = el("input");
  search.type = "search";
  search.id = "jr-search";
  search.placeholder = "Search market, side, or reason";
  search.setAttribute("aria-label", "Search fills");
  search.maxLength = 80;
  const filter = el("select");
  filter.id = "jr-filter";
  filter.setAttribute("aria-label", "Filter journal rows");
  [["fills", "Fills"], ["refused", "Refused"], ["all", "Fills and refused"]].forEach(([v, t]) => {
    const o = el("option", "", t);
    o.value = v;
    filter.appendChild(o);
  });
  bar.append(search, filter);
  box.append(stats, bar);
  wrap.insertAdjacentElement("beforebegin", box);
  const nav = pager("jr-pager", (d) => { offset = Math.max(0, offset + d * SIZE); load(false); });
  wrap.insertAdjacentElement("afterend", nav.bar);

  let offset = 0, q = "", rows = [], book = null, bookStamp = "", shown = "", flight = null, timer = 0, wait = 0;
  const pages = new Map();

  function paintStats(s) {
    if (!s) { stats.replaceChildren(); return; }
    const val = (v, f) => (v == null ? "—" : f(v));
    const cells = [
      ["Win rate", val(s.win_rate, (v) => v.toFixed(1) + "%"), s.trades + " closed trades"],
      ["Net P&L", moneyText(s.net_pnl), "Closed trades in every market"],
      ["Profit factor", val(s.profit_factor, (v) => v.toFixed(2)), "Gains divided by losses"],
      ["Avg R", val(s.avg_r, (v) => v.toFixed(2) + "R"), s.r_trades + " trades with a recorded stop risk"],
    ];
    const stamp = JSON.stringify(cells);
    if (sameStamp(stats, stamp)) return;
    stats.replaceChildren(...cells.map(([k, v, tip]) => {
      const c = el("div", "jr-stat");
      c.title = tip;
      c.append(el("span", "muted tiny", k), el("strong", "", v));
      return c;
    }));
  }

  function paint(data) {
    paintStats(data.summary);
    nav.set(data.offset, data.total);
    const stamp = JSON.stringify([data.rows, q, filter.value]);
    if (stamp === shown && body.childElementCount) return;
    shown = stamp;
    rows = data.rows;
    paintFillRows(body, rows, q || filter.value !== "fills" ? "No matching rows." : "");
  }

  function local() {
    const all = ((book && book.fills) || []).filter((r) => !q || [r.symbol, r.label, r.side, r.reason, r.process].join(" ").toLowerCase().includes(q));
    if (offset >= all.length) offset = Math.max(0, Math.floor((all.length - 1) / SIZE) * SIZE);
    return { rows: all.slice(offset, offset + SIZE), total: all.length, offset, summary: null };
  }

  function cancel() {
    if (flight) flight.abort();
    flight = null;
  }

  async function load(fresh) {
    const key = "limit=" + SIZE + "&offset=" + offset + "&filter=" + filter.value + "&q=" + encodeURIComponent(q);
    filter.hidden = !!state.offline;
    if (state.offline) { paint(local()); return; }
    cancel();
    if (pages.has(key)) paint(pages.get(key));
    else if (!rows.length && !q && filter.value === "fills") paint(local());
    const mine = flight = new AbortController();
    try {
      const data = await getJSON("/api/journal?" + key + (fresh ? "&fresh=1" : ""), { signal: mine.signal });
      if (mine !== flight) return;
      if (offset > 0 && offset >= data.total) { offset = 0; load(false); return; }
      if (pages.size > 20) pages.clear();
      pages.set(key, data);
      paint(data);
    } catch (error) {
      if (mine === flight && !pages.has(key)) paint(local());
    } finally {
      if (mine === flight) flight = null;
    }
  }

  search.addEventListener("input", () => {
    clearTimeout(wait);
    wait = setTimeout(() => { q = search.value.trim().toLowerCase(); offset = 0; load(false); }, 300);
  });
  filter.addEventListener("change", () => { offset = 0; load(false); });

  function sync(next) {
    book = next;
    const fills = next.fills || [];
    const stamp = JSON.stringify([fills.length, fills[0] || null, (next.rejections || [])[0] || null]);
    const changed = stamp !== bookStamp;
    if (changed) pages.clear();
    bookStamp = stamp;
    if (!rows.length || state.offline) paint(local());
    if (active() && (changed || !flight)) load(changed);
  }

  // Closed trades: same 50-row pages.
  if (closedBody && typeof window.fillTrades === "function") {
    const draw = window.fillTrades;
    let trades = [], at = 0;
    const cnav = pager("jr-closed-pager", (d) => { at = Math.max(0, at + d * SIZE); show(); });
    closedBody.closest(".table-wrap").insertAdjacentElement("afterend", cnav.bar);
    const show = () => {
      if (at >= trades.length) at = 0;
      cnav.set(at, trades.length);
      cnav.bar.hidden = trades.length <= SIZE;
      return draw(closedBody, trades.slice(at, at + SIZE));
    };
    window.fillTrades = function (node, list) {
      if (node !== closedBody) return draw(node, list);
      trades = list || [];
      return show();
    };
  }

  function follow() {
    if (active()) {
      if (!timer) {
        timer = setInterval(() => { if (active() && !flight && !state.offline) load(false); }, 15000);
        if (book) load(false);
      }
    } else {
      clearInterval(timer);
      timer = 0;
      cancel();
    }
  }
  new MutationObserver(follow).observe(document.body, { attributes: true, attributeFilter: ["data-tools"] });
  document.addEventListener("visibilitychange", follow);

  window.PaperJournal = {
    sync,
    rows: () => rows,
    nodes: [head, box, nav.bar].filter(Boolean),
    refresh: () => { pages.clear(); if (active()) load(true); },
  };
  follow();
})();
