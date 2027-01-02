"""Broker adapters for guarded execution. Tokens are never logged or returned."""

from __future__ import annotations

import json
import urllib.parse
from datetime import datetime, timezone

from paper_trader import execution_guard as guard
from paper_trader import market_calendar, schwab_client, schwab_orders


class BrokerError(ValueError):
    """The broker answered with an error."""


class BrokerUnknown(BrokerError):
    """The request may have reached the broker. Never resend automatically."""


class PaperBrokerAdapter:
    """Fills only against a real two-sided quote while the session is open."""

    mode = "PAPER"

    def submit(self, order: dict, quote: dict, now: datetime | None = None) -> dict:
        underlying = order.get("underlying") or order.get("symbol")
        market = market_calendar.market_for(underlying, option=order.get("asset") == "option")
        session = market_calendar.check_session(market, now)
        if not session["open"]:
            raise ValueError(session["detail"] + ". No paper fill.")
        buy = str(order.get("side")).lower() == "buy"
        price = guard._pos((quote or {}).get("ask" if buy else "bid"))
        if not price:
            raise ValueError("No real bid or ask. No paper fill.")
        if int(order.get("qty") or 0) < 1:
            raise ValueError("Quantity is under 1. No paper fill.")
        limit = guard._pos(order.get("limit"))
        if str(order.get("kind")) == "limit":
            if not limit:
                raise ValueError("A limit price is required.")
            if (buy and price > limit) or (not buy and price < limit):
                return {"status": "WORKING", "order_id": "", "fill_price": None}
        return {"status": "FILLED", "order_id": "", "fill_price": price}


def option_payload(occ: str, side: str, qty: int, limit: float) -> dict:
    if len(occ) != 21 or not guard.parse_occ(occ):
        raise ValueError("Option symbol must be 21-character OCC.")
    if not guard._pos(limit):
        raise ValueError("Option orders must be LIMIT orders.")
    return {
        "orderType": "LIMIT", "session": "NORMAL", "duration": "DAY", "orderStrategyType": "SINGLE",
        "complexOrderStrategyType": "NONE", "price": f"{float(limit):.2f}",
        "orderLegCollection": [{
            "instruction": "BUY_TO_OPEN" if side == "buy" else "SELL_TO_CLOSE",
            "quantity": int(qty), "instrument": {"symbol": occ, "assetType": "OPTION"},
        }],
    }


class SchwabLiveBrokerAdapter:
    mode = "LIVE"

    def __init__(self, transport=None, armed=None):
        self.transport = transport
        if armed is None:
            from paper_trader.schwab_auth import live_armed as armed
        self.armed = armed
        self._hash = ""

    def _token(self) -> str:
        # ensure_session refreshes the access token before it expires.
        return "test-token" if self.transport else schwab_client._token()

    def account(self) -> str:
        if not self._hash:
            self._hash = schwab_orders.account_hash(self._token(), self.transport)
        return self._hash

    def token_status(self) -> dict:
        snap = schwab_client.token_countdown()
        schwab_client.maybe_token_alert(snap)
        left = int(snap.get("refresh_remaining_sec") or 0)
        return {"refresh_remaining_sec": left, "six_day_warning": left <= 24 * 3600,
                "reauth_required": bool(snap.get("reauth_required")), "detail": snap.get("refresh_detail") or ""}

    def quote(self, symbol: str) -> dict:
        return schwab_client.quote(symbol, transport=self.transport)

    def _get(self, url: str):
        code, body, _ = schwab_client._get(url, None, self.transport)
        if not 200 <= code < 300:
            raise BrokerError(f"Schwab answered HTTP {code}.")
        return schwab_client._json_body(body)

    def submit(self, order: dict, confirmed: bool = False) -> dict:
        guard.require_live_mode()
        if not self.armed():
            raise ValueError("Live Trading is not armed. Nothing was sent.")
        if confirmed is not True:
            raise ValueError("Confirm first. A live order needs the second warning.")
        qty = guard.whole_units(order.get("qty"))
        if qty < 1:
            raise ValueError("Live quantity is under 1. Nothing was sent.")
        side = str(order.get("side")).lower()
        if side not in {"buy", "sell"}:
            raise ValueError("Live order side must be buy or sell.")
        if order.get("asset") == "option":
            if str(order.get("kind")).lower() != "limit":
                raise ValueError("Live option orders must be LIMIT orders.")
            payload = option_payload(str(order["symbol"]), side, qty, order.get("limit"))
        else:
            symbol = str(order["symbol"]).upper()
            if market_calendar.market_for(symbol) != "US_EQUITY":
                raise ValueError(f"{symbol} stays paper. Live Schwab orders here cover US stocks, ETFs, and options.")
            payload = schwab_orders.order_payload(symbol, side, qty, str(order.get("kind") or "limit"),
                                                  float(order.get("limit") or 0), float(order.get("stop") or 0))
            if str(order.get("tif") or "").upper() == "GTC":
                payload["duration"] = "GOOD_TILL_CANCEL"
        url = schwab_client.ORDERS_URL.format(hash=self.account())
        send = self.transport or schwab_orders._bearer_send
        try:
            code, text, location = send("POST", url, self._token(), json.dumps(payload).encode())
        except Exception as exc:
            raise BrokerUnknown("Schwab did not answer. Check the broker before sending again.") from exc
        if code >= 500:
            raise BrokerUnknown(f"Schwab answered HTTP {code}. Check the broker before sending again.")
        if not 200 <= code < 300:
            raise BrokerError("Schwab refused the live order. " + str(text).strip().replace("\n", " ")[:160])
        order_id = location.rstrip("/").split("/")[-1] if location else ""
        return {"status": "SUBMITTED", "order_id": order_id, "fill_price": None}

    def order(self, order_id: str) -> dict:
        url = schwab_client.ORDERS_URL.format(hash=self.account()) + "/" + urllib.parse.quote(str(order_id))
        return parse_order(self._get(url) or {})

    def positions(self) -> dict:
        payload = self._get(schwab_client.ACCOUNT_URL.format(hash=self.account()) + "?fields=positions")
        account = payload.get("securitiesAccount") if isinstance(payload, dict) else None
        if not isinstance(account, dict):
            raise BrokerError("Schwab account was unreadable.")
        rows = []
        for row in account.get("positions") or []:
            inst = row.get("instrument") or {}
            qty = float(row.get("longQuantity") or 0) - float(row.get("shortQuantity") or 0)
            if not qty:
                continue
            rows.append({
                "symbol": str(inst.get("symbol") or ""), "asset": str(inst.get("assetType") or ""),
                "qty": qty, "avg_price": row.get("averagePrice"), "market_value": row.get("marketValue"),
                "open_pnl": row.get("longOpenProfitLoss"), "day_pnl": row.get("currentDayProfitLoss"),
            })
        bal = account.get("currentBalances") or {}
        return {"positions": rows, "equity": bal.get("liquidationValue") or bal.get("equity"),
                "cash": bal.get("cashBalance") or bal.get("availableFunds"),
                "buying_power": bal.get("buyingPower") or bal.get("cashAvailableForTrading"),
                "at": int(datetime.now(timezone.utc).timestamp())}


TERMINAL = {"FILLED", "CANCELED", "REJECTED", "EXPIRED", "REPLACED"}


def parse_order(raw: dict) -> dict:
    status = str(raw.get("status") or "UNKNOWN").upper()
    total = cost = 0.0
    for act in raw.get("orderActivityCollection") or []:
        for leg in act.get("executionLegs") or []:
            q, p = guard._pos(leg.get("quantity")), guard._pos(leg.get("price"))
            if q and p and str(act.get("executionType") or "FILL").upper() == "FILL":
                total += q
                cost += q * p
    return {"status": status, "terminal": status in TERMINAL, "filled_qty": total,
            "fill_price": round(cost / total, 6) if total else None,
            "detail": str(raw.get("statusDescription") or "")[:200]}
