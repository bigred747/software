"""Schwab live equity orders. Used only after the operator turns Live Trading on.

Paper stays the default. A restart clears the live arm. Tokens are never logged.
Crypto, missing quotes, and unconfirmed orders are refused.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any, Callable

from paper_trader.schwab_auth import _bearer_get, ensure_session

ACCOUNTS_URL = "https://api.schwabapi.com/trader/v1/accounts/accountNumbers"
Transport = Callable[[str, str, str, bytes | None], tuple[int, str, str]]


def _bearer_send(method: str, url: str, token: str, body: bytes | None = None) -> tuple[int, str, str]:
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "Accept-Encoding": "identity",
    }
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            text = response.read().decode("utf-8", errors="ignore")
            location = str(response.headers.get("Location") or "")
            return int(response.status), text, location
    except urllib.error.HTTPError as exc:
        text = exc.read().decode("utf-8", errors="ignore")
        return int(exc.code), text, ""
    except urllib.error.URLError as exc:
        raise ValueError("Could not reach Schwab for the live order.") from exc


def _token() -> str:
    store = ensure_session()
    token = str(store.get("access_token") or "")
    if not token:
        raise ValueError("Schwab is not connected. Live order was not sent.")
    return token


def account_hash(token: str | None = None, transport: Transport | None = None) -> str:
    configured = os.environ.get("SCHWAB_ACCOUNT_HASH", "").strip()
    if configured and transport is None:
        return configured
    access = token or _token()
    send = transport or _bearer_send
    if transport is None:
        code, body = _bearer_get(ACCOUNTS_URL, access)
        location = ""
    else:
        code, body, location = send("GET", ACCOUNTS_URL, access, None)
    del location
    if code < 200 or code >= 300:
        raise ValueError("Schwab account list did not answer. Live order was not sent.")
    try:
        payload = json.loads(body) if body.strip() else []
    except json.JSONDecodeError as exc:
        raise ValueError("Schwab account list was unreadable. Live order was not sent.") from exc
    rows = payload if isinstance(payload, list) else []
    for row in rows:
        if isinstance(row, dict) and row.get("hashValue"):
            return str(row["hashValue"])
    raise ValueError("Schwab returned no account hash. Live order was not sent.")


def position_quantity(symbol: str, token: str | None = None, transport: Transport | None = None) -> float:
    access = token or _token()
    hashed = account_hash(access, transport)
    url = f"https://api.schwabapi.com/trader/v1/accounts/{hashed}?fields=positions"
    send = transport or _bearer_send
    if transport is None:
        code, body = _bearer_get(url, access)
    else:
        code, body, _location = send("GET", url, access, None)
    if code < 200 or code >= 300:
        raise ValueError("Schwab positions did not answer. Live sell was not sent.")
    try:
        payload = json.loads(body) if body.strip() else {}
    except json.JSONDecodeError as exc:
        raise ValueError("Schwab positions were unreadable. Live sell was not sent.") from exc
    account = payload.get("securitiesAccount") if isinstance(payload, dict) else None
    positions = account.get("positions") if isinstance(account, dict) else None
    want = str(symbol or "").upper()
    if not isinstance(positions, list):
        return 0.0
    for row in positions:
        if not isinstance(row, dict):
            continue
        instrument = row.get("instrument") if isinstance(row.get("instrument"), dict) else {}
        if str(instrument.get("symbol") or "").upper() != want:
            continue
        try:
            return float(row.get("longQuantity") or 0)
        except (TypeError, ValueError):
            return 0.0
    return 0.0


def order_payload(symbol: str, side: str, quantity: int, kind: str, limit: float, stop: float) -> dict[str, Any]:
    instruction = "BUY" if side == "buy" else "SELL"
    order_type = {
        "market": "MARKET",
        "limit": "LIMIT",
        "stop": "STOP",
        "stop_limit": "STOP_LIMIT",
    }.get(kind, "MARKET")
    payload: dict[str, Any] = {
        "orderType": order_type,
        "session": "NORMAL",
        "duration": "DAY",
        "orderStrategyType": "SINGLE",
        "orderLegCollection": [
            {
                "instruction": instruction,
                "quantity": int(quantity),
                "instrument": {"symbol": str(symbol).upper(), "assetType": "EQUITY"},
            }
        ],
    }
    if order_type in {"LIMIT", "STOP_LIMIT"}:
        payload["price"] = f"{float(limit):.2f}"
    if order_type in {"STOP", "STOP_LIMIT"}:
        payload["stopPrice"] = f"{float(stop):.2f}"
    return payload


def place_equity_order(
    symbol: str,
    side: str,
    quantity: int,
    *,
    kind: str = "market",
    limit: float = 0,
    stop: float = 0,
    confirmed: bool = False,
    transport: Transport | None = None,
) -> dict[str, Any]:
    if not confirmed:
        raise ValueError("Confirm first. A live order needs the second warning.")
    text = str(symbol or "").upper()
    if text.endswith("-USD") or text.endswith("-USDT") or text.endswith("-USDC"):
        raise ValueError("Live Schwab orders are for stocks and ETFs. Crypto stays paper.")
    from paper_trader.session_guard import future_symbol

    if future_symbol(text) or text.startswith("/") or text.endswith("=F"):
        raise ValueError("Futures stay paper. A live order for this root could buy an unrelated stock.")
    if int(quantity) < 1:
        raise ValueError("Live order quantity is under 1 share. Nothing was sent.")
    if side not in {"buy", "sell"}:
        raise ValueError("Live order side must be buy or sell.")
    token = _token() if transport is None else "test-token"
    hashed = account_hash(token, transport)
    url = f"https://api.schwabapi.com/trader/v1/accounts/{hashed}/orders"
    body = json.dumps(order_payload(text, side, int(quantity), kind, limit, stop)).encode("utf-8")
    send = transport or _bearer_send
    code, response, location = send("POST", url, token, body)
    if code < 200 or code >= 300:
        detail = response.strip().replace("\n", " ")[:180]
        raise ValueError("Schwab refused the live order." + (f" {detail}" if detail else ""))
    order_id = location.rstrip("/").split("/")[-1] if location else ""
    return {
        "ok": True,
        "live": True,
        "paper": False,
        "symbol": text,
        "side": side,
        "quantity": int(quantity),
        "kind": kind,
        "order_id": order_id,
        "http": code,
        "note": "Live Schwab order submitted. Check the broker for the fill.",
    }
