"""Phase B — Shadow Schwab read path.

Read-only probes against Schwab Trader API (quotes · account numbers · market hours).
Never places orders. Never unlocks Live. Polling-based “stream health” for the desk panel.
"""

from __future__ import annotations

import json
import time
import urllib.parse
from typing import Any

from paper_trader.schwab_auth import (
    _bearer_get,
    connection_status,
    ensure_session,
    fetch_breadth_quotes,
    refresh_token_health,
)

# Read-only shadow symbols — equities/ETF/index. Futures contract roots are Phase C paper sim.
SHADOW_QUOTE_SYMBOLS = ("SPY", "QQQ", "IWM", "$SPX", "$DJI", "$VIX")

ACCOUNTS_URL = "https://api.schwabapi.com/trader/v1/accounts/accountNumbers"
MARKETS_URL = (
    "https://api.schwabapi.com/marketdata/v1/markets?"
    + urllib.parse.urlencode({"markets": "equity,option,future,bond,forex"})
)


def _ms() -> int:
    return int(time.time() * 1000)


def _probe_quotes(token: str) -> dict[str, Any]:
    symbols = ",".join(SHADOW_QUOTE_SYMBOLS)
    url = (
        "https://api.schwabapi.com/marketdata/v1/quotes?"
        + urllib.parse.urlencode({"symbols": symbols, "fields": "quote,reference"})
    )
    started = _ms()
    code, body = _bearer_get(url, token)
    latency = max(0, _ms() - started)
    painted: list[str] = []
    invalid: list[str] = []
    if 200 <= code < 300 and body.strip():
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict):
            nested = payload.get("quotes") if isinstance(payload.get("quotes"), dict) else payload
            if isinstance(nested, dict):
                for key, entry in nested.items():
                    name = str(key).upper()
                    if name in {"ERRORS", "INVALIDSYMBOLS", "PRIVATE", "PUBLIC", "QUOTES"}:
                        continue
                    if isinstance(entry, dict) and (entry.get("errors") or entry.get("invalidSymbols")):
                        invalid.append(name)
                        continue
                    quote = entry.get("quote") if isinstance(entry, dict) else None
                    if isinstance(quote, dict) and (
                        quote.get("lastPrice") is not None or quote.get("mark") is not None
                    ):
                        painted.append(name)
                    elif isinstance(entry, dict) and entry.get("lastPrice") is not None:
                        painted.append(name)
            bad = payload.get("invalidSymbols")
            if isinstance(bad, list):
                invalid.extend(str(x).upper() for x in bad)
    return {
        "ok": bool(painted) and 200 <= code < 300,
        "http": code,
        "latency_ms": latency,
        "symbols_ok": painted,
        "symbols_invalid": sorted(set(invalid)),
        "detail": (
            f"quotes {len(painted)}/{len(SHADOW_QUOTE_SYMBOLS)} · {latency} ms"
            if painted
            else f"quote probe HTTP {code} · {latency} ms"
        ),
    }


def _probe_accounts(token: str) -> dict[str, Any]:
    """Read-only accountNumbers. Never requests positions for trading — count only."""
    started = _ms()
    try:
        code, body = _bearer_get(ACCOUNTS_URL, token)
    except ValueError as exc:
        return {
            "ok": False,
            "http": 0,
            "latency_ms": max(0, _ms() - started),
            "account_count": 0,
            "detail": str(exc),
        }
    latency = max(0, _ms() - started)
    count = 0
    if 200 <= code < 300 and body.strip():
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, list):
            count = len(payload)
        elif isinstance(payload, dict):
            # Some payloads wrap a list.
            for key in ("accounts", "accountNumbers", "securitiesAccount"):
                rows = payload.get(key)
                if isinstance(rows, list):
                    count = len(rows)
                    break
            if count == 0 and payload.get("hashValue"):
                count = 1
    return {
        "ok": 200 <= code < 300,
        "http": code,
        "latency_ms": latency,
        "account_count": count,
        "detail": (
            f"accountNumbers ok · {count} account(s) · {latency} ms · read-only"
            if 200 <= code < 300
            else f"accountNumbers HTTP {code} · {latency} ms (entitlement may block — still Live locked)"
        ),
    }


def _probe_markets(token: str) -> dict[str, Any]:
    started = _ms()
    try:
        code, body = _bearer_get(MARKETS_URL, token)
    except ValueError as exc:
        return {
            "ok": False,
            "http": 0,
            "latency_ms": max(0, _ms() - started),
            "sessions": {},
            "detail": str(exc),
        }
    latency = max(0, _ms() - started)
    sessions: dict[str, str] = {}
    if 200 <= code < 300 and body.strip():
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict):
            for market, info in payload.items():
                if not isinstance(info, dict):
                    continue
                # Flatten first product session open flag when present.
                open_flag = info.get("isOpen")
                if open_flag is None and isinstance(info.get(market), dict):
                    open_flag = info[market].get("isOpen")
                if open_flag is None:
                    for value in info.values():
                        if isinstance(value, dict) and "isOpen" in value:
                            open_flag = value.get("isOpen")
                            break
                if open_flag is not None:
                    sessions[str(market)] = "open" if open_flag else "closed"
    return {
        "ok": 200 <= code < 300,
        "http": code,
        "latency_ms": latency,
        "sessions": sessions,
        "detail": (
            "sessions " + ", ".join(f"{k}={v}" for k, v in sorted(sessions.items())[:6])
            if sessions
            else f"markets HTTP {code} · {latency} ms"
        ),
    }


def shadow_snapshot(path=None) -> dict[str, Any]:
    """Full Phase B shadow read + stream health. Paper only · Live locked."""
    status = connection_status(path)
    refresh = status.get("refresh") or refresh_token_health()
    out: dict[str, Any] = {
        "phase": "B",
        "mode": "shadow_read",
        "live_locked": True,
        "paper_only": True,
        "orders": False,
        "websocket": False,
        "transport": "https_poll",
        "connected": bool(status.get("connected")),
        "credentials": bool(status.get("credentials")),
        "market_data": bool(status.get("market_data")),
        "refresh": refresh,
        "as_of": int(time.time()),
        "quotes": {"ok": False, "detail": "not connected"},
        "accounts": {"ok": False, "detail": "not connected"},
        "markets": {"ok": False, "detail": "not connected"},
        "breadth": {"ok": False, "keys": [], "detail": "not connected"},
        "stream": {
            "state": "idle",
            "detail": "Shadow stream idle until Schwab is connected (HTTPS poll · no WebSocket yet).",
            "healthy": False,
            "last_ok_at": 0,
            "poll_ms": None,
        },
        "detail": "Connect Schwab to run the shadow read path. Live locked · no orders.",
    }
    if not status.get("credentials"):
        out["detail"] = "Schwab keys missing · shadow read idle · Live locked"
        out["stream"]["state"] = "blocked"
        out["stream"]["detail"] = "Keys missing — shadow probes cannot run."
        return out
    if not status.get("connected"):
        out["detail"] = "Keys ready · not connected · press Connect then Shadow / Test"
        out["stream"]["state"] = "armed"
        out["stream"]["detail"] = "OAuth ready — Connect to start shadow HTTPS polls."
        return out

    store = ensure_session(path)
    token = str(store.get("access_token") or "")
    if not token:
        out["detail"] = "Session expired · Connect again · Live locked"
        out["stream"]["state"] = "expired"
        out["stream"]["detail"] = "Access token missing after ensure_session."
        return out

    quotes = _probe_quotes(token)
    accounts = _probe_accounts(token)
    markets = _probe_markets(token)
    breadth_rows = fetch_breadth_quotes(path)
    breadth_keys = [key for key in ("TICK", "ADD", "TRIN", "VOLD") if key in breadth_rows]
    breadth = {
        "ok": bool(breadth_keys),
        "keys": breadth_keys,
        "detail": (
            "NYSE " + "+".join(breadth_keys)
            if breadth_keys
            else "TICK/ADD/TRIN/VOLD still No feed (entitlement)"
        ),
    }

    latencies = [
        int(part.get("latency_ms") or 0)
        for part in (quotes, accounts, markets)
        if isinstance(part.get("latency_ms"), int)
    ]
    poll_ms = max(latencies) if latencies else None
    healthy = bool(quotes.get("ok")) and bool(status.get("connected"))
    stream_state = "healthy" if healthy else "degraded"
    out.update(
        {
            "quotes": quotes,
            "accounts": accounts,
            "markets": markets,
            "breadth": breadth,
            "stream": {
                "state": stream_state,
                "detail": (
                    f"Shadow HTTPS poll {stream_state} · max {poll_ms} ms · "
                    "no WebSocket · no orders · Live locked"
                ),
                "healthy": healthy,
                "last_ok_at": int(time.time()) if healthy else 0,
                "poll_ms": poll_ms,
            },
            "detail": (
                f"Shadow read · quotes {'ok' if quotes.get('ok') else 'fail'} · "
                f"accounts {'ok' if accounts.get('ok') else 'fail'} · "
                f"breadth {breadth.get('detail')} · Live locked"
            ),
        }
    )
    return out
