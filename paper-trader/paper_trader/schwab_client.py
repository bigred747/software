"""Rate-limit-aware Charles Schwab REST client.

Quotes, candles, option chains, account balances, and order cancel/replace.
Tokens are never logged. Paper stays the default. A missing field stays unread.
"""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

from paper_trader.options_engine import parse_schwab_chain
from paper_trader.schwab_auth import _bearer_get, ensure_session, load_store, refresh_access, refresh_token_health
from paper_trader.schwab_orders import account_hash

Transport = Callable[[str, str, str, bytes | None], tuple[int, str, str]]

QUOTES_URL = "https://api.schwabapi.com/marketdata/v1/quotes"
HISTORY_URL = "https://api.schwabapi.com/marketdata/v1/pricehistory"
CHAINS_URL = "https://api.schwabapi.com/marketdata/v1/chains"
ACCOUNT_URL = "https://api.schwabapi.com/trader/v1/accounts/{hash}"
ORDERS_URL = "https://api.schwabapi.com/trader/v1/accounts/{hash}/orders"

_LOCK = threading.Lock()
_LAST_CALL = 0.0
MIN_INTERVAL_SEC = 0.12
ACCESS_TTL_SEC = 30 * 60
ALERT_24H = 24 * 3600
ALERT_6H = 6 * 3600
_ALERTED: set[str] = set()


def _pace() -> None:
    global _LAST_CALL
    with _LOCK:
        wait = MIN_INTERVAL_SEC - (time.time() - _LAST_CALL)
        if wait > 0:
            time.sleep(wait)
        _LAST_CALL = time.time()


def _token() -> str:
    store = ensure_session()
    token = str(store.get("access_token") or "")
    if not token:
        raise ValueError("Schwab is not connected.")
    return token


def _get(url: str, token: str | None = None, transport: Transport | None = None) -> tuple[int, str, int]:
    access = token or ("test-token" if transport is not None else _token())
    started = time.time()
    if transport is None:
        _pace()
        code, body = _bearer_get(url, access)
        if code == 401:
            try:
                access = str(refresh_access().get("access_token") or "")
            except ValueError:
                access = ""
            if access:
                _pace()
                code, body = _bearer_get(url, access)
    else:
        code, body, _location = transport("GET", url, access, None)
    latency = max(0, int((time.time() - started) * 1000))
    return code, body, latency


def _json_body(body: str) -> Any:
    if not str(body or "").strip():
        return None
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return None


def _num(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:
        return None
    return number


def token_countdown(store: dict[str, Any] | None = None) -> dict[str, Any]:
    """Access-token and 7-day refresh countdown. Never returns a token value."""
    data = store if store is not None else load_store()
    refresh = refresh_token_health(data)
    now = int(time.time())
    expires_at = int(data.get("expires_at") or 0)
    access_left = max(0, expires_at - now) if data.get("access_token") and expires_at else 0
    if access_left > ACCESS_TTL_SEC * 2:
        access_left = 0
    remaining = int(refresh.get("remaining_sec") or 0)
    alert = ""
    if refresh.get("has_refresh") and remaining <= ALERT_6H:
        alert = "6h"
    elif refresh.get("has_refresh") and remaining <= ALERT_24H:
        alert = "24h"
    return {
        "access_remaining_sec": access_left,
        "access_ttl_sec": ACCESS_TTL_SEC,
        "refresh_remaining_sec": remaining,
        "refresh_level": refresh.get("level"),
        "refresh_detail": refresh.get("detail"),
        "alert": alert,
        "reauth_required": refresh.get("level") in {"expired", "missing"},
    }


def maybe_token_alert(countdown: dict[str, Any] | None = None) -> str:
    """Queue one critical alert at 24 hours and again at 6 hours. Returns the level fired."""
    snap = countdown or token_countdown()
    level = str(snap.get("alert") or "")
    if level not in {"24h", "6h"} or level in _ALERTED:
        return ""
    _ALERTED.add(level)
    try:
        from paper_trader import alert_dispatcher

        hours = "6" if level == "6h" else "24"
        alert_dispatcher.enqueue(
            "risk",
            {
                "title": "Schwab re-auth required",
                "text": f"Schwab refresh token has about {hours} hours left. Press Connect and sign in again.",
                "tone": "risk",
            },
        )
    except Exception:
        return level
    return level


def _quote_seconds(row: dict) -> float | None:
    stamps = [v / 1000.0 for v in (_num(row.get("quoteTime")), _num(row.get("tradeTime"))) if v and v > 0]
    return max(stamps) if stamps else None


def quote(symbol: str, token: str | None = None, transport: Transport | None = None) -> dict[str, Any]:
    text = str(symbol or "").upper()
    url = QUOTES_URL + "?" + urllib.parse.urlencode({"symbols": text, "fields": "quote"})
    code, body, latency = _get(url, token, transport)
    payload = _json_body(body)
    quote_row: dict[str, Any] = {}
    if isinstance(payload, dict):
        entry = payload.get(text) if isinstance(payload.get(text), dict) else None
        if entry is None and isinstance(payload.get("quotes"), dict):
            entry = payload["quotes"].get(text)
        if isinstance(entry, dict):
            quote_row = entry.get("quote") if isinstance(entry.get("quote"), dict) else entry
    bid = _num(quote_row.get("bidPrice") if quote_row else None)
    ask = _num(quote_row.get("askPrice") if quote_row else None)
    last = _num(quote_row.get("lastPrice") if quote_row else None)
    volume = _num(quote_row.get("totalVolume") if quote_row else None)
    return {
        "ok": 200 <= code < 300 and last is not None,
        "http": code,
        "latency_ms": latency,
        "symbol": text,
        "last": last,
        "bid": bid,
        "ask": ask,
        "volume": volume,
        "quote_time": _quote_seconds(quote_row),
        "spread_status": "measured" if bid and ask and ask >= bid else "unread",
    }


def price_history(symbol: str, token: str | None = None, transport: Transport | None = None) -> dict[str, Any]:
    text = str(symbol or "").upper()
    url = HISTORY_URL + "?" + urllib.parse.urlencode(
        {
            "symbol": text,
            "periodType": "month",
            "period": 1,
            "frequencyType": "daily",
            "frequency": 1,
        }
    )
    code, body, latency = _get(url, token, transport)
    payload = _json_body(body)
    candles = payload.get("candles") if isinstance(payload, dict) else None
    count = len(candles) if isinstance(candles, list) else 0
    return {"ok": 200 <= code < 300 and count > 0, "http": code, "latency_ms": latency, "symbol": text, "candles": count}


def option_chain(symbol: str, token: str | None = None, transport: Transport | None = None) -> dict[str, Any]:
    text = str(symbol or "").upper()
    url = CHAINS_URL + "?" + urllib.parse.urlencode(
        {
            "symbol": text,
            "contractType": "ALL",
            "strikeCount": 12,
            "includeUnderlyingQuote": "true",
        }
    )
    code, body, latency = _get(url, token, transport)
    payload = _json_body(body)
    contracts = parse_schwab_chain(payload, text) if isinstance(payload, dict) else []
    spot = None
    if isinstance(payload, dict):
        spot = _num(payload.get("underlyingPrice"))
    return {
        "ok": 200 <= code < 300 and bool(contracts),
        "http": code,
        "latency_ms": latency,
        "symbol": text,
        "spot": spot,
        "contracts": contracts,
        "detail": "" if contracts else "Schwab option chain is unread.",
    }


def account_snapshot(token: str | None = None, transport: Transport | None = None) -> dict[str, Any]:
    access = token or ("test-token" if transport is not None else _token())
    hashed = os.environ.get("SCHWAB_ACCOUNT_HASH", "").strip() or account_hash(access, transport)
    url = ACCOUNT_URL.format(hash=hashed) + "?fields=positions"
    code, body, latency = _get(url, access, transport)
    payload = _json_body(body)
    account = payload.get("securitiesAccount") if isinstance(payload, dict) else None
    balances = {}
    if isinstance(account, dict):
        raw = account.get("currentBalances")
        if isinstance(raw, dict):
            balances = raw
    positions = account.get("positions") if isinstance(account, dict) else None
    return {
        "ok": 200 <= code < 300 and isinstance(account, dict),
        "http": code,
        "latency_ms": latency,
        "equity": _num(balances.get("liquidationValue") or balances.get("equity")),
        "buying_power": _num(balances.get("buyingPower") or balances.get("buyingPowerNonMarginableTrade")),
        "cash": _num(balances.get("cashBalance") or balances.get("availableFunds")),
        "account_type": str(account.get("type") or "") if isinstance(account, dict) else "",
        "positions": len(positions) if isinstance(positions, list) else 0,
        "position_rows": positions if isinstance(positions, list) else [],
    }


def list_working_orders(token: str | None = None, transport: Transport | None = None) -> dict[str, Any]:
    access = token or ("test-token" if transport is not None else _token())
    hashed = account_hash(access, transport)
    url = ORDERS_URL.format(hash=hashed) + "?" + urllib.parse.urlencode({
        "status": "WORKING",
        "fromEnteredTime": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - 59 * 86400)),
        "toEnteredTime": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() + 60)),
    })
    code, body, latency = _get(url, access, transport)
    payload = _json_body(body)
    rows = payload if isinstance(payload, list) else []
    ids = []
    for row in rows:
        if isinstance(row, dict) and row.get("orderId") is not None:
            ids.append(str(row.get("orderId")))
    return {"ok": 200 <= code < 300, "http": code, "latency_ms": latency, "order_ids": ids, "count": len(ids)}


def _send(method: str, url: str, token: str, body: bytes | None, transport: Transport | None) -> tuple[int, str, str]:
    if transport is not None:
        return transport(method, url, token, body)
    code, text, location = _send_once(method, url, token, body)
    if code == 401:
        try:
            fresh = str(refresh_access().get("access_token") or "")
        except ValueError:
            fresh = ""
        if fresh:
            code, text, location = _send_once(method, url, fresh, body)
    return code, text, location


def _send_once(method: str, url: str, token: str, body: bytes | None) -> tuple[int, str, str]:
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "Accept-Encoding": "identity",
    }
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        _pace()
        with urllib.request.urlopen(request, timeout=20) as response:
            text = response.read().decode("utf-8", errors="ignore")
            return int(response.status), text, str(response.headers.get("Location") or "")
    except urllib.error.HTTPError as exc:
        return int(exc.code), exc.read().decode("utf-8", errors="ignore"), ""
    except urllib.error.URLError as exc:
        raise ValueError("Could not reach Schwab.") from exc


def cancel_order(order_id: str, token: str | None = None, transport: Transport | None = None) -> dict[str, Any]:
    access = token or ("test-token" if transport is not None else _token())
    hashed = account_hash(access, transport)
    url = ORDERS_URL.format(hash=hashed) + "/" + str(order_id)
    code, body, _location = _send("DELETE", url, access, None, transport)
    if code < 200 or code >= 300:
        raise ValueError("Schwab refused the cancel." + ((" " + body.strip()[:120]) if body.strip() else ""))
    return {"ok": True, "order_id": str(order_id), "state": "CANCELED", "http": code}


def replace_order(
    order_id: str,
    payload: dict[str, Any],
    token: str | None = None,
    transport: Transport | None = None,
) -> dict[str, Any]:
    access = token or ("test-token" if transport is not None else _token())
    hashed = account_hash(access, transport)
    url = ORDERS_URL.format(hash=hashed) + "/" + str(order_id)
    code, body, location = _send("PUT", url, access, json.dumps(payload).encode("utf-8"), transport)
    if code < 200 or code >= 300:
        raise ValueError("Schwab refused the replace." + ((" " + body.strip()[:120]) if body.strip() else ""))
    new_id = location.rstrip("/").split("/")[-1] if location else str(order_id)
    return {"ok": True, "order_id": new_id, "state": "SUBMITTED", "http": code}


def cancel_working_orders(token: str | None = None, transport: Transport | None = None) -> dict[str, Any]:
    listed = list_working_orders(token, transport)
    canceled = []
    errors = []
    for order_id in listed.get("order_ids") or []:
        try:
            cancel_order(order_id, token, transport)
            canceled.append(order_id)
        except ValueError as exc:
            errors.append(str(exc))
    return {"ok": not errors, "canceled": canceled, "errors": errors, "seen": listed.get("count") or 0}


def reconcile_snapshot() -> dict[str, Any]:
    """Read Schwab positions and working orders. Never places an order."""
    try:
        account = account_snapshot()
        working = list_working_orders()
    except ValueError as exc:
        return {"ok": False, "detail": str(exc), "positions": 0, "working": 0, "paper_default": True}
    return {
        "ok": bool(account.get("ok")),
        "positions": account.get("positions") or 0,
        "working": working.get("count") or 0,
        "equity": account.get("equity"),
        "buying_power": account.get("buying_power"),
        "paper_default": True,
        "detail": "Schwab positions and working orders were read. Nothing was sent.",
    }
