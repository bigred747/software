/* Button and connection repairs: pop-out windows, stale hook checks, entropy bar, webhook relay. */
(function () {
  "use strict";
  if (typeof document === "undefined" || typeof state === "undefined") return;

  const served = /^https?:$/.test(location.protocol) && !globalThis.PAPER_CATALOG;
  const say = (text) => {
    if (typeof setStatus === "function") setStatus(text);
  };

  // Pop-out windows inherit the desk's policy, which drops style="" attributes.
  // Setting the same text through element.style is allowed.
  function restoreStyles(root) {
    if (!root || !root.querySelectorAll) return;
    const nodes = Array.from(root.querySelectorAll("[style]"));
    if (root.hasAttribute && root.hasAttribute("style")) nodes.push(root);
    nodes.forEach((node) => {
      const text = node.getAttribute("style");
      if (text && node.style && !node.style.cssText) node.style.cssText = text;
    });
  }

  function watchOpen(run) {
    const native = window.open;
    let opened = null;
    window.open = function () {
      opened = native.apply(window, arguments);
      return opened;
    };
    try {
      run();
    } finally {
      window.open = native;
    }
    return opened;
  }

  function paintStudiesHead() {
    const win = state.studiesWin;
    if (!win || win.closed || !state.paper) return;
    try {
      const symbol = state.paper.symbol || "Chart";
      const head = win.document.getElementById("studies-head");
      if (head) head.textContent = symbol + " · TMO · Squeeze · CCI · Waves";
      win.document.title = symbol + " · Studies";
    } catch (error) {
      /* The window navigated away. */
    }
  }

  if (typeof openStudiesWindow === "function") {
    const original = openStudiesWindow;
    window.openStudiesWindow = function (focus) {
      const win = watchOpen(() => original(focus));
      if (!win) return;
      try {
        restoreStyles(win.document);
        const canvas = focus ? win.document.getElementById(focus) : null;
        const box = canvas && canvas.parentElement;
        if (box) {
          box.style.outline = "2px solid #67e8f9";
          box.style.outlineOffset = "4px";
          canvas.setAttribute("aria-current", "true");
          box.scrollIntoView({ block: "start" });
        }
        win.focus();
      } catch (error) {
        /* The window still shows the studies. */
      }
    };
  }

  if (typeof redrawStudies === "function") {
    const original = redrawStudies;
    window.redrawStudies = function () {
      const result = original.apply(this, arguments);
      paintStudiesHead();
      return result;
    };
  }

  if (typeof openBrief === "function") {
    const original = openBrief;
    window.openBrief = function () {
      if (!state.market) {
        say("Open a market first, then open the brief.");
        return;
      }
      const win = watchOpen(() => original());
      if (!win) return;
      try {
        restoreStyles(win.document);
        const article = win.document.querySelector("article");
        if (article && !win.document.getElementById("back")) {
          const back = win.document.createElement("button");
          back.id = "back";
          back.type = "button";
          back.textContent = "Back";
          back.addEventListener("click", () => win.close());
          article.appendChild(back);
        }
        win.focus();
      } catch (error) {
        /* The window still shows the brief. */
      }
    };
  }

  // Hook checks were painted before the index tape answered and then stayed stale.
  let lastChecks = null;
  let lastTape = "";
  if (typeof withHooks === "function") {
    const original = withHooks;
    window.withHooks = function (items) {
      if (Array.isArray(items)) lastChecks = items;
      return original.apply(this, arguments);
    };
  }
  if (typeof refreshIndexTape === "function" && typeof paintSignals === "function") {
    const original = refreshIndexTape;
    window.refreshIndexTape = async function () {
      const result = await original.apply(this, arguments);
      const live = Array.from(document.querySelectorAll("#index-tape .index-chip-last"))
        .filter((node) => node.textContent && node.textContent !== "—").length;
      const stamp = String(live);
      if (lastChecks && stamp !== lastTape) {
        lastTape = stamp;
        try {
          paintSignals(withHooks(lastChecks));
        } catch (error) {
          lastTape = "";
        }
      }
      return result;
    };
  }

  // Without its width the entropy bar always looks full.
  function fixBars() {
    document.querySelectorAll(".dtp-bar-fill[style]").forEach((bar) => {
      if (!bar.style.cssText) bar.style.cssText = bar.getAttribute("style");
    });
  }
  const Panel = window.DeskToolsPanel;
  if (Panel && Panel.prototype && typeof Panel.prototype.render === "function") {
    const original = Panel.prototype.render;
    Panel.prototype.render = function () {
      const result = original.apply(this, arguments);
      fixBars();
      return result;
    };
  }
  fixBars();

  if (served) {
    window.PaperDeskWebhookRelay = async function (url, content) {
      try {
        const response = await fetch("/api/ext/buttons/webhook-test", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ url: url, content: content }),
        });
        const payload = await response.json();
        if (!response.ok) return { ok: false, why: payload.error || "HTTP " + response.status };
        return { ok: !!payload.ok, why: payload.why || "" };
      } catch (error) {
        return { ok: false, why: (error && error.message) || "The desk did not answer." };
      }
    };
  }
})();
