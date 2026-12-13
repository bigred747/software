/* Keeps the desk's browser settings (pins, chosen market, strategy picks, Auto switches) on disk beside the
   journal, so a new browser profile, a new port or a new bot copy opens with the same desk.
   Loaded first: it restores any missing key from the desk BEFORE app.js reads localStorage.
   Secrets (tokens, keys, session) are never mirrored. */
(function (root) {
  "use strict";

  const WANTED = /^(paper|fibs|f401k|options)/i;
  const SECRET = /token|secret|password|passphrase|session|csrf|apikey|api_key|client_?id|schwab|probe/i;
  const CACHE = /learn|product_scan|internals|breaker|book_v1/i;
  const MAX_VALUE = 20000;
  const MIN_GAP_MS = 8000;

  function wanted(key) {
    return typeof key === "string" && key.length > 0 && key.length <= 120 && WANTED.test(key) && !SECRET.test(key) && !CACHE.test(key);
  }

  function create(env) {
    const storage = env.storage;
    const pending = {};
    const removed = new Set();
    const sent = {};
    let send = null;
    let timer = null;
    let quiet = false;

    function queue(key, value) {
      if (quiet || !wanted(key)) return;
      if (value === null) {
        delete pending[key];
        if (key in sent) {
          removed.add(key);
          schedule();
        }
      } else if (String(value).length <= MAX_VALUE) {
        removed.delete(key);
        if (sent[key] === String(value)) delete pending[key];
        else {
          pending[key] = String(value);
          schedule();
        }
      }
    }

    function schedule() {
      if (!send || timer !== null) return;
      timer = env.setTimeout(flush, env.delay === undefined ? MIN_GAP_MS : env.delay);
    }

    function flush() {
      timer = null;
      if (!send) return Promise.resolve(false);
      const changes = Object.assign({}, pending);
      const gone = Array.from(removed);
      if (!Object.keys(changes).length && !gone.length) return Promise.resolve(true);
      for (const key of Object.keys(changes)) delete pending[key];
      removed.clear();
      return Promise.resolve(send({ prefs: changes, remove: gone })).then(
        () => {
          Object.assign(sent, changes);
          gone.forEach((key) => delete sent[key]);
          return true;
        },
        () => {
          for (const key of Object.keys(changes)) if (!(key in pending)) pending[key] = changes[key];
          gone.forEach((key) => removed.add(key));
          return false;
        }
      );
    }

    function restore(rows) {
      let count = 0;
      if (!rows || typeof rows !== "object") return count;
      quiet = true;
      try {
        for (const key of Object.keys(rows)) {
          if (!wanted(key) || typeof rows[key] !== "string") continue;
          const have = storage.getItem(key);
          if (have !== null) {
            if (have === rows[key]) sent[key] = have;
            continue;
          }
          try {
            storage.setItem(key, rows[key]);
            sent[key] = rows[key];
            count += 1;
          } catch (error) {
            /* storage full or blocked: skip the key */
          }
        }
      } finally {
        quiet = false;
      }
      return count;
    }

    function localKeys() {
      const keys = [];
      for (let index = 0; index < storage.length; index += 1) {
        const key = storage.key(index);
        if (wanted(key)) keys.push(key);
      }
      return keys;
    }

    function attach(sender) {
      send = sender;
      for (const key of localKeys()) {
        const value = storage.getItem(key);
        if (value !== null && value.length <= MAX_VALUE && sent[key] !== value) pending[key] = value;
      }
      schedule();
    }

    return { wanted, queue, restore, attach, flush, localKeys, pendingKeys: () => Object.keys(pending) };
  }

  function install() {
    if (typeof root.localStorage === "undefined" || typeof root.XMLHttpRequest === "undefined") return null;
    const web = /^https?:$/.test((root.location && root.location.protocol) || "");
    if (!web) return null;
    let storage;
    try {
      storage = root.localStorage;
      storage.length;
    } catch (error) {
      return null;
    }
    const prefs = create({
      storage,
      setTimeout: root.setTimeout.bind(root),
    });
    try {
      const request = new root.XMLHttpRequest();
      request.open("GET", "/api/prefs", false);
      request.send();
      if (request.status === 200) prefs.restore((JSON.parse(request.responseText) || {}).prefs);
    } catch (error) {
      /* offline or an older desk: nothing to restore */
    }
    const proto = Object.getPrototypeOf(storage);
    const set = proto.setItem;
    const remove = proto.removeItem;
    proto.setItem = function (key, value) {
      const result = set.call(this, key, value);
      if (this === storage) prefs.queue(String(key), String(value));
      return result;
    };
    proto.removeItem = function (key) {
      const result = remove.call(this, key);
      if (this === storage) prefs.queue(String(key), null);
      return result;
    };
    return prefs;
  }

  const api = { create, wanted, install };
  root.PaperPrefsModule = api;
  root.PaperPrefs = install();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
