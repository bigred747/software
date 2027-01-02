/**
 * QuantBridge v2.1.6 — Web Worker offload with main-thread fallback.
 * Keeps charts at 60fps during Press Scan / Booster cycles.
 */
(function (root) {
  "use strict";

  const STORE_KEY = "paper_trader_quant_v216";
  let worker = null;
  let workerFailed = false;
  let seq = 0;
  const pending = new Map();

  function tryStartWorker() {
    if (worker || workerFailed || typeof Worker === "undefined") return worker;
    try {
      // Prefer same-folder relative URL (computer desk + phone relative paths).
      const url = (function () {
        if (typeof document === "undefined") return "quant.worker.js";
        const scripts = document.getElementsByTagName("script");
        for (let i = scripts.length - 1; i >= 0; i -= 1) {
          const src = scripts[i].src || "";
          if (/quant_bridge\.js/.test(src)) {
            return src.replace(/quant_bridge\.js(?:\?.*)?$/, "quant.worker.js");
          }
        }
        return "quant.worker.js";
      })();
      worker = new Worker(url);
      worker.onmessage = function (event) {
        const msg = event.data || {};
        const wait = pending.get(msg.id);
        if (!wait) return;
        pending.delete(msg.id);
        if (msg.ok) wait.resolve(msg.result);
        else wait.reject(new Error(msg.error || "quant worker failed"));
      };
      worker.onerror = function () {
        // Fall back permanently if worker cannot load (file:// / CSP).
        workerFailed = true;
        if (worker && typeof worker.terminate === "function") worker.terminate();
        worker = null;
        pending.forEach(function (wait) {
          wait.reject(new Error("quant worker unavailable"));
        });
        pending.clear();
      };
    } catch (error) {
      workerFailed = true;
      worker = null;
    }
    return worker;
  }

  function callWorker(type, payload) {
    return new Promise(function (resolve, reject) {
      const w = tryStartWorker();
      if (!w) {
        reject(new Error("no worker"));
        return;
      }
      const id = ++seq;
      pending.set(id, { resolve: resolve, reject: reject });
      try {
        w.postMessage(Object.assign({ id: id, type: type }, payload || {}));
      } catch (error) {
        pending.delete(id);
        reject(error);
      }
      setTimeout(function () {
        if (!pending.has(id)) return;
        pending.delete(id);
        reject(new Error("quant worker timeout"));
      }, 8000);
    });
  }

  function syncEvaluate(bars) {
    const fp = root.firstPrinciplesEngine;
    if (fp && typeof fp.evaluateClosedBars === "function") return fp.evaluateClosedBars(bars);
    return {
      ok: false,
      entropy: null,
      kalmanDirection: "FLAT",
      kalmanVelocity: 0,
      detail: "No feed — never invent",
    };
  }

  function syncSize(input) {
    const qg = root.futureProofQuantGuard;
    if (qg && typeof qg.sizePaperPosition === "function") return qg.sizePaperPosition(input);
    return { allowed: false, sizeUnits: 0, effectiveRiskPct: 0, reason: "Sizer missing · fail closed" };
  }

  function QuantBridge() {
    this.workerReady = false;
    tryStartWorker();
  }

  QuantBridge.prototype.evaluateClosedBars = function (bars) {
    const self = this;
    return callWorker("evaluateClosedBars", { bars: bars || [] })
      .then(function (result) {
        self.workerReady = true;
        if (root.firstPrinciplesEngine) root.firstPrinciplesEngine.last = result;
        return result;
      })
      .catch(function () {
        self.workerReady = false;
        return syncEvaluate(bars);
      });
  };

  QuantBridge.prototype.sizePaperPosition = function (input) {
    const self = this;
    // Only the page guard knows the breaker and recovery memory.
    const guard = root.futureProofQuantGuard;
    if (guard && typeof guard.sizePaperPosition === "function") {
      return Promise.resolve().then(function () {
        return syncSize(input);
      });
    }
    return callWorker("sizePaperPosition", { input: input || {} })
      .then(function (result) {
        self.workerReady = true;
        return result;
      })
      .catch(function () {
        self.workerReady = false;
        return syncSize(input);
      });
  };

  QuantBridge.prototype.persistChampion = function (champion, challenger, pruned) {
    const payload = {
      at: Date.now(),
      champion: champion || null,
      challenger: challenger || null,
      pruned: Array.isArray(pruned) ? pruned : [],
    };
    try {
      if (typeof localStorage !== "undefined") {
        localStorage.setItem(STORE_KEY, JSON.stringify(payload));
      }
    } catch (error) {
      /* quota */
    }
    if (typeof indexedDB === "undefined") return Promise.resolve(payload);
    return new Promise(function (resolve) {
      try {
        const req = indexedDB.open("paper_trader_desk_v216", 1);
        req.onupgradeneeded = function () {
          const db = req.result;
          if (!db.objectStoreNames.contains("quant")) db.createObjectStore("quant");
        };
        req.onsuccess = function () {
          const db = req.result;
          try {
            const tx = db.transaction("quant", "readwrite");
            tx.objectStore("quant").put(payload, "champion");
            tx.oncomplete = function () {
              resolve(payload);
            };
            tx.onerror = function () {
              resolve(payload);
            };
          } catch (error) {
            resolve(payload);
          }
        };
        req.onerror = function () {
          resolve(payload);
        };
      } catch (error) {
        resolve(payload);
      }
    });
  };

  QuantBridge.prototype.hydrateChampion = function () {
    let fromLs = null;
    try {
      if (typeof localStorage !== "undefined") {
        fromLs = JSON.parse(localStorage.getItem(STORE_KEY) || "null");
      }
    } catch (error) {
      fromLs = null;
    }
    const apply = function (payload) {
      if (!payload || !payload.champion) return null;
      const qg = root.futureProofQuantGuard;
      if (qg && typeof qg.setWalkForward === "function") {
        qg.setWalkForward(payload.champion, payload.challenger || null);
      }
      return payload;
    };
    if (fromLs) apply(fromLs);
    if (typeof indexedDB === "undefined") return Promise.resolve(fromLs);
    return new Promise(function (resolve) {
      try {
        const req = indexedDB.open("paper_trader_desk_v216", 1);
        req.onupgradeneeded = function () {
          const db = req.result;
          if (!db.objectStoreNames.contains("quant")) db.createObjectStore("quant");
          if (!db.objectStoreNames.contains("desk")) db.createObjectStore("desk");
        };
        req.onsuccess = function () {
          const db = req.result;
          try {
            const tx = db.transaction("quant", "readonly");
            const get = tx.objectStore("quant").get("champion");
            get.onsuccess = function () {
              const payload = get.result || fromLs;
              resolve(apply(payload));
            };
            get.onerror = function () {
              resolve(apply(fromLs));
            };
          } catch (error) {
            resolve(apply(fromLs));
          }
        };
        req.onerror = function () {
          resolve(apply(fromLs));
        };
      } catch (error) {
        resolve(apply(fromLs));
      }
    });
  };

  root.QuantBridge = QuantBridge;
  root.quantBridge = new QuantBridge();
})(typeof window !== "undefined" ? window : globalThis);
