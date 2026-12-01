import { rateLimit, requireViewer } from "../../../lib/auth.js";
import { jsonResponse, securityHeaders } from "../../../lib/security.js";
import { fetchBreadth } from "../../../lib/schwab.js";

export async function OPTIONS(request) {
  return new Response(null, { status: 204, headers: securityHeaders(request) });
}

export async function GET(request) {
  try {
    const url = new URL(request.url);
    const viewer = await requireViewer(request, {
      method: "GET",
      path: url.pathname,
      bodyText: "",
    });
    // Quotes cost entitlement — keep modest.
    rateLimit(`breadth:${viewer.ownerSub}`, 24, 60 * 60 * 1000);
    const payload = await fetchBreadth(viewer.ownerSub);
    return jsonResponse(request, 200, {
      ok: true,
      will_not_invent: true,
      paper_only: true,
      ...payload,
    });
  } catch (error) {
    const message = String((error && error.message) || "Breadth feed failed.").slice(0, 220);
    return jsonResponse(request, error.status || 500, {
      ok: false,
      error: /access_token|refresh_token|bearer\s+/i.test(message)
        ? "Breadth feed failed."
        : message,
      values: { TICK: null, ADD: null, TRIN: null, VOLD: null, VIX: null },
      changes: { TICK: null, ADD: null, TRIN: null, VOLD: null, VIX: null },
      tones: {},
      note: "TICK/ADD/TRIN/VOLD stay No feed — will not invent.",
      will_not_invent: true,
      paper_only: true,
    });
  }
}
