import { rateLimit, requireViewer, audit } from "../../../lib/auth.js";
import { jsonResponse, securityHeaders } from "../../../lib/security.js";
import {
  authorizeUrl,
  connectionStatus,
  credentialsReady,
  disconnect,
  finishOAuth,
  publicSchwabStatus,
} from "../../../lib/schwab.js";

const MAX_BODY = 8_000;

export async function OPTIONS(request) {
  return new Response(null, { status: 204, headers: securityHeaders(request) });
}

function scrubError(error) {
  const message = String((error && error.message) || "Schwab request failed.");
  if (/access_token|refresh_token|client_secret|bearer\s+|code=/i.test(message)) {
    return "Schwab request failed. Try Connect again with a fresh redirect URL.";
  }
  return message.slice(0, 220);
}

export async function GET(request) {
  try {
    const url = new URL(request.url);
    const viewer = await requireViewer(request, {
      method: "GET",
      path: url.pathname,
      bodyText: "",
    });
    rateLimit(`schwab-get:${viewer.ownerSub}`, 40, 60 * 60 * 1000);
    const status = await connectionStatus(viewer.ownerSub);
    return jsonResponse(request, 200, {
      ok: true,
      ...publicSchwabStatus(status),
      authorize_url: credentialsReady() || appKeyPresent() ? authorizeUrlSafe() : "",
    });
  } catch (error) {
    return jsonResponse(request, error.status || 500, {
      ok: false,
      connected: false,
      credentials: false,
      market_data: false,
      live_trading: false,
      paper_only: true,
      error: scrubError(error),
    });
  }
}

function appKeyPresent() {
  return !!String(process.env.SCHWAB_APP_KEY || "").trim();
}

function authorizeUrlSafe() {
  try {
    return authorizeUrl();
  } catch (_error) {
    return "";
  }
}

export async function POST(request) {
  try {
    const url = new URL(request.url);
    const text = await request.text();
    if (text.length > MAX_BODY) {
      return jsonResponse(request, 413, {
        ok: false,
        connected: false,
        live_trading: false,
        paper_only: true,
        error: "Schwab request is too large.",
      });
    }
    const viewer = await requireViewer(request, {
      method: "POST",
      path: url.pathname,
      bodyText: text,
    });
    const body = text ? JSON.parse(text) : {};
    const action = String(body.action || "finish").toLowerCase();
    if (action === "disconnect") {
      rateLimit(`schwab-disconnect:${viewer.ownerSub}`, 20, 60 * 60 * 1000);
      const status = await disconnect(viewer.ownerSub);
      await audit(viewer.ownerSub, "schwab.disconnect", true, "");
      return jsonResponse(request, 200, { ok: true, ...publicSchwabStatus(status) });
    }
    if (action === "connect" || action === "authorize") {
      rateLimit(`schwab-connect:${viewer.ownerSub}`, 20, 60 * 60 * 1000);
      return jsonResponse(request, 200, {
        ok: true,
        authorize_url: authorizeUrl(body.state),
        callback: "https://127.0.0.1",
        credentials: credentialsReady(),
        live_trading: false,
        paper_only: true,
      });
    }
    // finish OAuth — tight limit; codes are single-use and sensitive.
    rateLimit(`schwab-finish:${viewer.ownerSub}`, 8, 60 * 60 * 1000);
    const redirect = String(body.redirect || body.code || "");
    const status = await finishOAuth(viewer.ownerSub, redirect);
    await audit(viewer.ownerSub, "schwab.finish", true, status.connected ? "connected" : "incomplete");
    return jsonResponse(request, 200, { ok: true, ...publicSchwabStatus(status) });
  } catch (error) {
    try {
      await audit(null, "schwab.error", false, scrubError(error));
    } catch (_auditError) {
      /* ignore */
    }
    return jsonResponse(request, error.status || (error instanceof SyntaxError ? 400 : 500), {
      ok: false,
      connected: false,
      credentials: false,
      market_data: false,
      live_trading: false,
      paper_only: true,
      error: scrubError(error),
    });
  }
}
