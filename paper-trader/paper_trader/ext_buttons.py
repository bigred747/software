"""Relay for the Master 401k "Test webhook" button.

The desk page may only talk to its own server, so the server sends the test.
Only Discord webhook addresses are accepted. The address is never stored or logged.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

ROUTE = "/api/ext/buttons/webhook-test"
_DISCORD = re.compile(
    r"https://(?:(?:ptb|canary)\.)?discord(?:app)?\.com/api/(?:v\d+/)?webhooks/\d+/[A-Za-z0-9_\-]+"
)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _send(url: str, content: str) -> int:
    request = urllib.request.Request(
        url,
        data=json.dumps({"content": content, "allowed_mentions": {"parse": []}}).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "PaperTrader/2.2 webhook-test"},
        method="POST",
    )
    opener = urllib.request.build_opener(_NoRedirect)
    with opener.open(request, timeout=6) as response:
        return int(response.status)


def handle(desk, method, path, query, body):
    if path != ROUTE or method != "POST":
        return None
    url = str(body.get("url") or "").strip()
    content = str(body.get("content") or "").strip()[:500]
    if not _DISCORD.fullmatch(url):
        return {"ok": False, "why": "Enter a Discord webhook address (https://discord.com/api/webhooks/...)"}
    if not content:
        raise ValueError("The webhook test message is empty")
    try:
        status = _send(url, content)
    except urllib.error.HTTPError as exc:
        return {"ok": False, "why": f"HTTP {exc.code}"}
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return {"ok": False, "why": f"Discord did not answer ({exc.__class__.__name__})"}
    ok = 200 <= status < 300
    return {"ok": ok, "why": "Discord webhook accepted" if ok else f"HTTP {status}"}
