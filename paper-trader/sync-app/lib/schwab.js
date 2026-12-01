import { sealBook, openBook } from "./vault.js";
import { sql } from "./db.js";

const AUTH_URL = "https://api.schwabapi.com/v1/oauth/authorize";
const TOKEN_URL = "https://api.schwabapi.com/v1/oauth/token";
const QUOTE_URL = "https://api.schwabapi.com/marketdata/v1/quotes";
const CALLBACK = "https://127.0.0.1";
const BREADTH = {
  TICK: "$TICK",
  ADD: "$ADD",
  TRIN: "$TRIN",
  VOLD: "$VOLD",
};

function appKey() {
  return String(process.env.SCHWAB_APP_KEY || "").trim();
}

function appSecret() {
  return String(process.env.SCHWAB_APP_SECRET || "").trim();
}

export function credentialsReady() {
  return !!(appKey() && appSecret());
}

export function authorizeUrl(state) {
  if (!appKey()) {
    const error = new Error("SCHWAB_APP_KEY is not set on Paper Desk Sync yet.");
    error.status = 503;
    throw error;
  }
  const query = new URLSearchParams({
    client_id: appKey(),
    redirect_uri: CALLBACK,
    response_type: "code",
    state: String(state || Math.random().toString(36).slice(2)),
  });
  return `${AUTH_URL}?${query.toString()}`;
}

const MAX_PASTE = 4000;
const MAX_CODE = 2048;

function cleanPaste(raw) {
  let text = String(raw || "").trim();
  if (text.length > MAX_PASTE) text = text.slice(0, MAX_PASTE);
  if (text.length >= 2 && text[0] === text[text.length - 1] && (text[0] === "'" || text[0] === '"')) {
    text = text.slice(1, -1).trim();
  }
  return text.split(/\s+/).join("");
}

function assertSafeRedirectHost(parsed) {
  const host = String(parsed.hostname || "").toLowerCase();
  if (host !== "127.0.0.1" && host !== "localhost") {
    const error = new Error("Redirect must be the Schwab callback on https://127.0.0.1 — not another site.");
    error.status = 400;
    throw error;
  }
  if (parsed.protocol && parsed.protocol !== "https:" && parsed.protocol !== "http:") {
    const error = new Error("Redirect URL protocol is not allowed.");
    error.status = 400;
    throw error;
  }
}

function publicSchwabError(message) {
  const text = String(message || "Schwab request failed.").replace(/[\u0000-\u001f]/g, " ").slice(0, 220);
  // Never echo tokens, secrets, or raw authorization codes in API errors.
  if (/access_token|refresh_token|client_secret|bearer\s+[a-z0-9._-]+|code=[^\s&]+/i.test(text)) {
    return "Schwab request failed. Try Connect again with a fresh redirect URL.";
  }
  return text;
}

export function extractCode(raw) {
  let text = cleanPaste(raw);
  if (!text) {
    const error = new Error("Paste the full redirect URL from the browser address bar after you sign in.");
    error.status = 400;
    throw error;
  }
  if (text.includes("://") || text.startsWith("?") || text.startsWith("code=")) {
    if (!text.includes("://") && !text.startsWith("?")) text = `?${text}`;
    const parsed = new URL(text.includes("://") ? text : `https://127.0.0.1${text}`);
    if (text.includes("://")) assertSafeRedirectHost(parsed);
    const params = new URLSearchParams(parsed.search || String(parsed.hash || "").replace(/^#/, ""));
    if (params.get("error")) {
      const error = new Error(
        publicSchwabError(`Schwab returned an error: ${params.get("error_description") || params.get("error")}`),
      );
      error.status = 400;
      throw error;
    }
    const code = String(params.get("code") || "").trim();
    if (!code || code.length > MAX_CODE) {
      const error = new Error("No code= was found in that URL. Finish sign-in, then copy the whole address bar.");
      error.status = 400;
      throw error;
    }
    return code;
  }
  if (text.length > MAX_CODE || /[<>\s]/.test(text)) {
    const error = new Error("That paste does not look like a Schwab code. Paste the full https://127.0.0.1/?code=... URL.");
    error.status = 400;
    throw error;
  }
  try {
    return decodeURIComponent(text);
  } catch (_error) {
    return text;
  }
}

async function tokenRequest(form) {
  if (!credentialsReady()) {
    const error = new Error("Schwab App Key and App Secret are not set on Paper Desk Sync yet.");
    error.status = 503;
    throw error;
  }
  const basic = Buffer.from(`${appKey()}:${appSecret()}`, "utf8").toString("base64");
  const response = await fetch(TOKEN_URL, {
    method: "POST",
    headers: {
      Authorization: `Basic ${basic}`,
      "Content-Type": "application/x-www-form-urlencoded",
      Accept: "application/json",
    },
    body: new URLSearchParams(form).toString(),
  });
  const text = await response.text();
  let payload = {};
  try {
    payload = text ? JSON.parse(text) : {};
  } catch (_error) {
    payload = {};
  }
  if (!response.ok || !payload.access_token) {
    const message = publicSchwabError(payload.error_description || payload.error || response.statusText || "token failed");
    const error = new Error(
      /invalid_grant|expired|used/i.test(message)
        ? "That Schwab code was already used or expired. Open Schwab again and paste a fresh URL."
        : `Schwab token request failed: ${message}`,
    );
    error.status = 400;
    throw error;
  }
  return {
    access_token: String(payload.access_token || ""),
    refresh_token: payload.refresh_token ? String(payload.refresh_token) : "",
    token_type: String(payload.token_type || "Bearer"),
    expires_in: Number(payload.expires_in) || 1800,
  };
}

function applyToken(store, payload) {
  const next = { ...(store || {}) };
  const expiresIn = Number(payload.expires_in) || 1800;
  next.access_token = String(payload.access_token || "");
  if (payload.refresh_token) next.refresh_token = String(payload.refresh_token);
  next.token_type = String(payload.token_type || "Bearer");
  next.expires_at = Math.floor(Date.now() / 1000) + Math.max(60, expiresIn);
  next.last_error = "";
  return next;
}

async function loadStore(ownerSub) {
  const rows = await sql("select payload from schwab_tokens_v1 where owner_sub = $1", [ownerSub]);
  if (!rows.length) {
    return {
      access_token: "",
      refresh_token: "",
      token_type: "Bearer",
      expires_at: 0,
      market_data: false,
      live_trading: false,
      last_error: "",
    };
  }
  try {
    return openBook(ownerSub, rows[0].payload);
  } catch (_error) {
    return {
      access_token: "",
      refresh_token: "",
      token_type: "Bearer",
      expires_at: 0,
      market_data: false,
      live_trading: false,
      last_error: "Vault unreadable",
    };
  }
}

async function saveStore(ownerSub, store) {
  const sealed = sealBook(ownerSub, store);
  await sql(
    `insert into schwab_tokens_v1 (owner_sub, payload, updated_at)
     values ($1, $2::jsonb, now())
     on conflict (owner_sub) do update
     set payload = excluded.payload, updated_at = now()`,
    [ownerSub, JSON.stringify(sealed)],
  );
  return store;
}

export async function finishOAuth(ownerSub, rawRedirect) {
  const code = extractCode(rawRedirect);
  const payload = await tokenRequest({
    grant_type: "authorization_code",
    code,
    redirect_uri: CALLBACK,
  });
  const store = applyToken(await loadStore(ownerSub), payload);
  store.market_data = true;
  store.live_trading = false;
  await saveStore(ownerSub, store);
  return publicSchwabStatus(statusFor(store));
}

async function ensureSession(ownerSub) {
  let store = await loadStore(ownerSub);
  if (!store.access_token && !store.refresh_token) return store;
  const expiresAt = Number(store.expires_at) || 0;
  if (store.access_token && expiresAt > Math.floor(Date.now() / 1000) + 60) return store;
  if (!store.refresh_token) {
    store.access_token = "";
    store.last_error = "Session expired. Connect to Schwab again.";
    await saveStore(ownerSub, store);
    return store;
  }
  try {
    const payload = await tokenRequest({
      grant_type: "refresh_token",
      refresh_token: store.refresh_token,
    });
    store = applyToken(store, payload);
    await saveStore(ownerSub, store);
    return store;
  } catch (error) {
    store.access_token = "";
    store.refresh_token = "";
    store.expires_at = 0;
    store.last_error = error.message || "Refresh failed";
    store.market_data = false;
    await saveStore(ownerSub, store);
    return store;
  }
}

function statusFor(store) {
  const connected = !!(store && store.access_token);
  return {
    connected,
    credentials: credentialsReady(),
    market_data: !!(store && store.market_data && connected),
    // Hard lock — sync bridge never places broker orders.
    live_trading: false,
    paper_only: true,
    detail: connected
      ? "connected · Market Data only · Live locked · paper only"
      : store && store.last_error
        ? publicSchwabError(store.last_error)
        : "not connected",
    callback: CALLBACK,
  };
}

/** Public API shape only — never return sealed vault or raw tokens. */
export function publicSchwabStatus(storeOrStatus) {
  const status = storeOrStatus && storeOrStatus.connected != null ? storeOrStatus : statusFor(storeOrStatus);
  return {
    connected: !!status.connected,
    credentials: !!status.credentials,
    market_data: !!status.market_data,
    live_trading: false,
    paper_only: true,
    detail: publicSchwabError(status.detail || "not connected"),
    callback: CALLBACK,
  };
}

export async function connectionStatus(ownerSub) {
  const store = await ensureSession(ownerSub);
  return publicSchwabStatus(statusFor(store));
}

export async function disconnect(ownerSub) {
  await saveStore(ownerSub, {
    access_token: "",
    refresh_token: "",
    token_type: "Bearer",
    expires_at: 0,
    market_data: false,
    live_trading: false,
    last_error: "",
  });
  return publicSchwabStatus(statusFor(await loadStore(ownerSub)));
}

function finiteNumber(value) {
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

function quoteLastAndChange(entry) {
  const quote = entry && typeof entry === "object" ? entry.quote || entry : null;
  if (!quote || typeof quote !== "object") return [null, null];
  let last = null;
  for (const key of ["lastPrice", "mark", "closePrice", "regularMarketLastPrice"]) {
    last = finiteNumber(quote[key]);
    if (last != null) break;
  }
  let change = null;
  for (const key of ["netChange", "markChange", "regularMarketNetChange"]) {
    change = finiteNumber(quote[key]);
    if (change != null) break;
  }
  return [last, change];
}

export async function fetchBreadth(ownerSub) {
  const store = await ensureSession(ownerSub);
  const values = { TICK: null, ADD: null, TRIN: null, VOLD: null, VIX: null };
  const changes = { TICK: null, ADD: null, TRIN: null, VOLD: null, VIX: null };
  const tones = {};
  const status = statusFor(store);
  const publicStatus = publicSchwabStatus(status);
  if (!status.connected || !store.access_token) {
    return {
      values,
      changes,
      tones,
      note: "Connect Schwab and Save the redirect code first. TICK · ADD · TRIN · VOLD stay No feed until then.",
      schwab: publicStatus,
      will_not_invent: true,
      paper_only: true,
    };
  }
  // Fixed allowlist only — never interpolate visitor-controlled symbols (SSRF / quote abuse).
  const symbols = Object.values(BREADTH).join(",");
  const url = `${QUOTE_URL}?${new URLSearchParams({ symbols, fields: "quote,reference" }).toString()}`;
  const response = await fetch(url, {
    headers: {
      Authorization: `Bearer ${store.access_token}`,
      Accept: "application/json",
    },
  });
  const text = await response.text();
  let payload = {};
  try {
    payload = text ? JSON.parse(text) : {};
  } catch (_error) {
    payload = {};
  }
  if (!response.ok || !payload || typeof payload !== "object") {
    return {
      values,
      changes,
      tones,
      note: "Schwab quotes did not answer for $TICK/$ADD/$TRIN/$VOLD (check Market Data entitlement).",
      schwab: publicStatus,
      will_not_invent: true,
      paper_only: true,
    };
  }
  const lower = {};
  for (const [key, value] of Object.entries(payload)) lower[String(key).toUpperCase()] = value;
  for (const [key, symbol] of Object.entries(BREADTH)) {
    const entry = lower[symbol.toUpperCase()] || lower[symbol.replace(/^\$/, "").toUpperCase()];
    if (!entry) continue;
    const [last, change] = quoteLastAndChange(entry);
    if (last == null) continue;
    values[key] = last;
    changes[key] = change;
    if (key === "TRIN") tones[key] = last < 1 ? "bull" : last > 1 ? "bear" : "mixed";
    else if (key === "TICK" || key === "ADD" || key === "VOLD") tones[key] = last > 0 ? "bull" : last < 0 ? "bear" : "mixed";
  }
  const filled = ["TICK", "ADD", "TRIN", "VOLD"].filter((key) => values[key] != null).length;
  return {
    values,
    changes,
    tones,
    note:
      filled > 0
        ? `Schwab Market Data · ${filled}/4 NYSE boxes live · Live locked`
        : "Schwab connected, but $TICK/$ADD/$TRIN/$VOLD were empty (entitlement or closed session).",
    schwab: publicStatus,
    will_not_invent: true,
    paper_only: true,
  };
}
