"""Broker balance readout. Missing keys or a failed call stay unread.

Paper uses the desk's real paper equity. This module never invents a 25,000
balance, and it never sends an order.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, Callable

Transport = Callable[[str, dict[str, str]], tuple[int, str]]


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _blank(provider: str, error: str) -> dict[str, Any]:
    return {
        "provider": provider,
        "connected": False,
        "accountEquity": None,
        "buyingPower": None,
        "cashBalance": None,
        "startOfDayEquity": None,
        "currency": "USD",
        "syncedAt": _now(),
        "error": error,
        "paper_only": True,
        "live_locked": True,
    }


def _ok(provider: str, equity: float | None, buying: float | None, cash: float | None, start: float | None, currency: str = "USD") -> dict[str, Any]:
    return {
        "provider": provider,
        "connected": True,
        "accountEquity": equity,
        "buyingPower": buying,
        "cashBalance": cash,
        "startOfDayEquity": start,
        "currency": currency or "USD",
        "syncedAt": _now(),
        "paper_only": provider == "PAPER",
        "live_locked": True,
    }


def _get(url: str, headers: dict[str, str], transport: Transport | None) -> tuple[int, str]:
    if transport is not None:
        return transport(url, headers)
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            return int(response.status), response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace") if exc.fp else ""
        return int(exc.code), body
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return 0, str(exc)


def _json(text: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def _float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:
        return None
    return number


def paper_balance(equity: float | None, cash: float | None, start: float | None) -> dict[str, Any]:
    if equity is None:
        return _blank("PAPER", "Paper equity is unread.")
    return _ok("PAPER", equity, cash, cash, start if start is not None else equity)


def broker_balance(provider: str, *, paper: dict[str, Any] | None = None, transport: Transport | None = None) -> dict[str, Any]:
    name = str(provider or "PAPER").strip().upper() or "PAPER"
    if name == "PAPER":
        paper = paper or {}
        return paper_balance(_float(paper.get("equity")), _float(paper.get("cash")), _float(paper.get("start")))

    if name == "SCHWAB":
        try:
            from paper_trader.schwab_auth import connection_status
            from paper_trader.schwab_client import account_snapshot

            if not connection_status().get("connected"):
                return _blank("SCHWAB", "Schwab is not connected. Balance stays unread.")
            snap = account_snapshot()
        except Exception as exc:
            return _blank("SCHWAB", str(exc) or "Schwab balance is unread.")
        if not snap.get("ok"):
            return _blank("SCHWAB", "Schwab balance is unread.")
        equity = _float(snap.get("equity"))
        cash = _float(snap.get("cash"))
        buying = _float(snap.get("buying_power"))
        if equity is None and cash is None:
            return _blank("SCHWAB", "Schwab balance fields are unread.")
        return _ok("SCHWAB", equity, buying, cash, equity)

    if name == "ALPACA":
        key = os.environ.get("ALPACA_API_KEY", "").strip()
        secret = os.environ.get("ALPACA_SECRET_KEY", "").strip()
        base = os.environ.get("ALPACA_BASE_URL", "").strip() or "https://api.alpaca.markets"
        if not key or not secret:
            return _blank("ALPACA", "ALPACA_API_KEY or ALPACA_SECRET_KEY is missing. Balance stays unread.")
        code, body = _get(
            base.rstrip("/") + "/v2/account",
            {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret},
            transport,
        )
        data = _json(body)
        if code < 200 or code >= 300 or not isinstance(data, dict):
            return _blank("ALPACA", f"Alpaca balance unread · HTTP {code}")
        equity = _float(data.get("equity"))
        return _ok(
            "ALPACA",
            equity,
            _float(data.get("options_buying_power") or data.get("buying_power")),
            _float(data.get("cash")),
            _float(data.get("last_equity") or data.get("equity")),
            str(data.get("currency") or "USD"),
        )

    if name == "TRADIER":
        token = os.environ.get("TRADIER_ACCESS_TOKEN", "").strip()
        account = os.environ.get("TRADIER_ACCOUNT_ID", "").strip()
        base = os.environ.get("TRADIER_BASE_URL", "").strip() or "https://api.tradier.com"
        if not token or not account:
            return _blank("TRADIER", "TRADIER_ACCESS_TOKEN or TRADIER_ACCOUNT_ID is missing. Balance stays unread.")
        code, body = _get(
            base.rstrip("/") + f"/v1/accounts/{account}/balances",
            {"Authorization": f"Bearer {token}", "Accept": "application/json"},
            transport,
        )
        data = _json(body)
        bal = data.get("balances") if isinstance(data, dict) else None
        if code < 200 or code >= 300 or not isinstance(bal, dict):
            return _blank("TRADIER", f"Tradier balance unread · HTTP {code}")
        equity = _float(bal.get("total_equity"))
        return _ok(
            "TRADIER",
            equity,
            _float(bal.get("option_buying_power") or bal.get("cash_available")),
            _float(bal.get("total_cash")),
            equity,
        )

    if name == "IBKR":
        gateway = os.environ.get("IBKR_GATEWAY_URL", "").strip() or "https://localhost:5000"
        account = os.environ.get("IBKR_ACCOUNT_ID", "").strip()
        if not account:
            return _blank("IBKR", "IBKR_ACCOUNT_ID is missing. Balance stays unread.")
        code, body = _get(gateway.rstrip("/") + f"/v1/api/portfolio/{account}/summary", {}, transport)
        data = _json(body)
        if code < 200 or code >= 300 or not isinstance(data, dict):
            return _blank("IBKR", f"IBKR balance unread · HTTP {code}")
        net = data.get("netliquidation") if isinstance(data.get("netliquidation"), dict) else {}
        buy = data.get("buyingpower") if isinstance(data.get("buyingpower"), dict) else {}
        cash = data.get("totalcashvalue") if isinstance(data.get("totalcashvalue"), dict) else {}
        equity = _float(net.get("amount"))
        return _ok("IBKR", equity, _float(buy.get("amount")), _float(cash.get("amount")), equity, str(net.get("currency") or "USD"))

    if name == "COINBASE":
        bearer = os.environ.get("COINBASE_BEARER_TOKEN", "").strip()
        if not bearer:
            return _blank("COINBASE", "COINBASE_BEARER_TOKEN is missing. Balance stays unread.")
        code, body = _get(
            "https://api.coinbase.com/api/v3/brokerage/accounts",
            {"Authorization": f"Bearer {bearer}", "Content-Type": "application/json"},
            transport,
        )
        data = _json(body)
        if code < 200 or code >= 300 or not isinstance(data, dict):
            return _blank("COINBASE", f"Coinbase balance unread · HTTP {code}")
        usd = None
        for row in data.get("accounts") or []:
            if isinstance(row, dict) and str(row.get("currency") or "") == "USD":
                usd = row
                break
        available = None
        if isinstance(usd, dict):
            bag = usd.get("available_balance")
            if isinstance(bag, dict):
                available = _float(bag.get("value"))
        if available is None:
            return _blank("COINBASE", "Coinbase USD balance is unread.")
        return _ok("COINBASE", available, available, available, available)

    return _blank(name, "Unknown broker. Balance stays unread.")
