"""Schwab live broker adapter conforming to the paper OMS interface.

Only transmits when ExecutionControl mode is LIVE_ARMED. Never sends unbounded
market orders — limit / stop / stop_limit only. client_order_id idempotency is
enforced locally before any network call. Tokens are never logged.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

from paper_trader.clock import utc_iso
from paper_trader.oms import Order, new_client_order_id
from paper_trader.session_auth import env_secret

# Schwab Trader API base (orders). Overridable for sandbox.
SCHWAB_API = "https://api.schwabapi.com/trader/v1"


@dataclass
class AdapterResult:
    ok: bool
    client_order_id: str
    venue_order_id: str = ""
    state: str = ""
    filled_qty: float = 0.0
    avg_price: float = 0.0
    raw: dict[str, Any] = field(default_factory=dict)
    error: str = ""


class SchwabAdapter:
    """Production-shaped router. Network calls require LIVE_ARMED + access token."""

    def __init__(self, *, access_token: str = "", account_hash: str = "", dry_run: bool = True) -> None:
        self.access_token = access_token or env_secret("SCHWAB_ACCESS_TOKEN")
        self.account_hash = account_hash or env_secret("SCHWAB_ACCOUNT_HASH")
        self.dry_run = dry_run
        self._seen: set[str] = set()
        self._orders: dict[str, dict[str, Any]] = {}

    def configure(self, *, access_token: str, account_hash: str, dry_run: bool | None = None) -> None:
        self.access_token = access_token
        self.account_hash = account_hash
        if dry_run is not None:
            self.dry_run = dry_run

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _redacted_log(self, payload: dict[str, Any]) -> dict[str, Any]:
        safe = dict(payload)
        for key in list(safe):
            low = key.lower()
            if "token" in low or "auth" in low or "secret" in low or "key" in low:
                safe[key] = "***"
        return safe

    def submit(self, order: Order | dict[str, Any], *, live_armed: bool) -> AdapterResult:
        ticket = order.to_ticket() if isinstance(order, Order) else dict(order)
        cid = str(ticket.get("client_order_id") or ticket.get("id") or new_client_order_id())
        if cid in self._seen:
            existing = self._orders.get(cid) or {}
            return AdapterResult(
                ok=False,
                client_order_id=cid,
                venue_order_id=str(existing.get("venue_order_id") or ""),
                state=str(existing.get("state") or "REJECTED"),
                error="duplicate_client_order_id",
            )
        if not live_armed:
            return AdapterResult(ok=False, client_order_id=cid, error="not_live_armed", state="REJECTED")
        kind = str(ticket.get("kind") or "limit")
        if kind == "market":
            return AdapterResult(
                ok=False,
                client_order_id=cid,
                error="unbounded_market_forbidden — use limit/stop_limit",
                state="REJECTED",
            )
        if not self.access_token or not self.account_hash:
            return AdapterResult(ok=False, client_order_id=cid, error="missing_schwab_credentials", state="REJECTED")

        body = self._schwab_order_body(ticket)
        self._seen.add(cid)
        if self.dry_run or env_secret("SCHWAB_ORDER_DRY_RUN", "true").lower() != "false":
            venue_id = f"DRY-{cid[:8]}"
            row = {"venue_order_id": venue_id, "state": "OPEN", "body": self._redacted_log(body), "at": utc_iso()}
            self._orders[cid] = row
            return AdapterResult(ok=True, client_order_id=cid, venue_order_id=venue_id, state="OPEN", raw=row)

        url = f"{SCHWAB_API}/accounts/{self.account_hash}/orders"
        request = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers=self._headers(),
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as resp:
                # Schwab returns Location header with order id on 201.
                location = resp.headers.get("Location") or ""
                venue_id = location.rstrip("/").split("/")[-1] if location else ""
                row = {"venue_order_id": venue_id, "state": "OPEN", "at": utc_iso()}
                self._orders[cid] = row
                return AdapterResult(ok=True, client_order_id=cid, venue_order_id=venue_id, state="OPEN", raw=row)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:400]
            return AdapterResult(ok=False, client_order_id=cid, error=f"http_{exc.code}:{detail}", state="REJECTED")
        except urllib.error.URLError as exc:
            return AdapterResult(ok=False, client_order_id=cid, error=f"network:{exc.reason}", state="REJECTED")

    def cancel(self, client_order_id: str, *, live_armed: bool) -> AdapterResult:
        row = self._orders.get(client_order_id)
        if not row:
            return AdapterResult(ok=False, client_order_id=client_order_id, error="not_found", state="UNKNOWN")
        if not live_armed:
            return AdapterResult(ok=False, client_order_id=client_order_id, error="not_live_armed")
        if self.dry_run or env_secret("SCHWAB_ORDER_DRY_RUN", "true").lower() != "false":
            row["state"] = "CANCELED"
            return AdapterResult(ok=True, client_order_id=client_order_id, venue_order_id=row.get("venue_order_id", ""), state="CANCELED")
        venue = row.get("venue_order_id") or ""
        url = f"{SCHWAB_API}/accounts/{self.account_hash}/orders/{venue}"
        request = urllib.request.Request(url, headers=self._headers(), method="DELETE")
        try:
            urllib.request.urlopen(request, timeout=20)
            row["state"] = "CANCELED"
            return AdapterResult(ok=True, client_order_id=client_order_id, venue_order_id=venue, state="CANCELED")
        except urllib.error.HTTPError as exc:
            return AdapterResult(ok=False, client_order_id=client_order_id, error=f"http_{exc.code}", state="UNKNOWN")

    def positions(self) -> list[dict[str, Any]]:
        """Broker position sync for RECOVERING → READY. Dry-run returns local cache empty."""
        if not self.access_token or not self.account_hash:
            return []
        if self.dry_run or env_secret("SCHWAB_ORDER_DRY_RUN", "true").lower() != "false":
            return []
        url = f"{SCHWAB_API}/accounts/{self.account_hash}/positions"
        request = urllib.request.Request(url, headers=self._headers(), method="GET")
        try:
            with urllib.request.urlopen(request, timeout=20) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            if isinstance(payload, list):
                return payload
            if isinstance(payload, dict):
                return list(payload.get("securitiesAccount", {}).get("positions") or [])
        except (urllib.error.URLError, urllib.error.HTTPError, ValueError):
            return []
        return []

    def reconcile_open_orders(self) -> list[dict[str, Any]]:
        return [dict(row, client_order_id=cid) for cid, row in self._orders.items() if row.get("state") in {"OPEN", "PARTIALLY_FILLED"}]

    @staticmethod
    def _schwab_order_body(ticket: dict[str, Any]) -> dict[str, Any]:
        side = str(ticket.get("side") or "buy").upper()
        kind = str(ticket.get("kind") or "limit")
        qty = int(max(1, round(float(ticket.get("qty") or ticket.get("remaining_qty") or 1))))
        instruction = "BUY" if side == "BUY" else "SELL"
        order_type = {
            "limit": "LIMIT",
            "stop": "STOP",
            "stop_limit": "STOP_LIMIT",
        }.get(kind, "LIMIT")
        leg = {
            "instruction": instruction,
            "quantity": qty,
            "instrument": {"symbol": str(ticket.get("symbol") or ""), "assetType": "EQUITY"},
        }
        body: dict[str, Any] = {
            "session": "NORMAL",
            "duration": "DAY" if str(ticket.get("tif") or "DAY").upper() == "DAY" else "GOOD_TILL_CANCEL",
            "orderType": order_type,
            "orderStrategyType": "SINGLE",
            "orderLegCollection": [leg],
            "complexOrderStrategyType": "NONE",
        }
        if order_type in {"LIMIT", "STOP_LIMIT"}:
            body["price"] = float(ticket.get("limit") or 0)
        if order_type in {"STOP", "STOP_LIMIT"}:
            body["stopPrice"] = float(ticket.get("stop") or 0)
        # Idempotency hint for local + venue correlation.
        body["taxLotMethod"] = "FIFO"
        body["requestedDestination"] = "AUTO"
        body["clientOrderId"] = str(ticket.get("client_order_id") or "")
        return body
