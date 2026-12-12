"""Paper Order Management System with explicit state machine and EventLog recovery.

States: PENDING_NEW → OPEN → PARTIALLY_FILLED → FILLED
                  ↘ REJECTED
        OPEN|PARTIALLY_FILLED → CANCEL_PENDING → CANCELED | FILLED (race)
        Any → UNKNOWN → RECONCILE

Idempotency: unique client_order_id. Duplicate NEW with same id is rejected.
Live broker submission is never performed here — paper MatchingSimulator only.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from paper_trader.clock import next_session_day, session_day, utc_iso
from paper_trader.event_log import EventLog
from paper_trader.matching import MatchResult, apply_partial, match_bar_path, match_on_print, slip_price
from paper_trader.model import Bar
from paper_trader.risk_gate import RiskGate
from paper_trader.sizing import size_shares

TERMINAL = frozenset({"FILLED", "REJECTED", "CANCELED"})
OPENISH = frozenset({"PENDING_NEW", "OPEN", "PARTIALLY_FILLED", "CANCEL_PENDING", "UNKNOWN"})


def new_client_order_id() -> str:
    return str(uuid.uuid4())


@dataclass
class Order:
    client_order_id: str
    side: str
    kind: str
    qty: float
    state: str = "PENDING_NEW"
    tif: str = "DAY"
    limit: float = 0.0
    stop: float = 0.0
    filled_qty: float = 0.0
    remaining_qty: float = 0.0
    avg_price: float = 0.0
    fill_policy: str = "next_open"
    signal_bar: str = ""
    execute_on_or_after: str = ""
    day: str = ""
    triggered: bool = False
    reserved_qty: float = 0.0
    symbol: str = ""
    reason: str = ""
    source: str = ""

    def to_ticket(self) -> dict[str, Any]:
        return {
            "id": self.client_order_id,
            "client_order_id": self.client_order_id,
            "side": self.side,
            "kind": self.kind,
            "tif": self.tif,
            "limit": self.limit,
            "stop": self.stop,
            "qty": self.qty,
            "filled_qty": self.filled_qty,
            "remaining_qty": self.remaining_qty if self.remaining_qty or self.qty else self.qty,
            "state": self.state,
            "fill_policy": self.fill_policy,
            "signal_bar": self.signal_bar,
            "execute_on_or_after": self.execute_on_or_after,
            "day": self.day,
            "triggered": self.triggered,
            "symbol": self.symbol,
            "source": self.source,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Order":
        qty = float(raw.get("qty") or 0)
        filled = float(raw.get("filled_qty") or 0)
        remaining = float(raw.get("remaining_qty") or max(0.0, qty - filled))
        return cls(
            client_order_id=str(raw.get("client_order_id") or raw.get("id") or ""),
            side=str(raw.get("side") or ""),
            kind=str(raw.get("kind") or "market"),
            qty=qty,
            state=str(raw.get("state") or "OPEN"),
            tif=str(raw.get("tif") or "DAY"),
            limit=float(raw.get("limit") or 0),
            stop=float(raw.get("stop") or 0),
            filled_qty=filled,
            remaining_qty=remaining,
            avg_price=float(raw.get("avg_price") or 0),
            fill_policy=str(raw.get("fill_policy") or "next_open"),
            signal_bar=str(raw.get("signal_bar") or ""),
            execute_on_or_after=str(raw.get("execute_on_or_after") or ""),
            day=str(raw.get("day") or ""),
            triggered=bool(raw.get("triggered")),
            reserved_qty=float(raw.get("reserved_qty") or remaining or qty),
            symbol=str(raw.get("symbol") or ""),
            reason=str(raw.get("reason") or ""),
            source=str(raw.get("source") or ""),
        )


@dataclass
class Position:
    symbol: str = ""
    shares: float = 0.0
    cash: float = 0.0
    avg_price: float = 0.0
    cost: float = 0.0


@dataclass
class OmsSnapshot:
    mode: str
    orders: list[Order] = field(default_factory=list)
    position: Position = field(default_factory=Position)
    fills: list[dict[str, Any]] = field(default_factory=list)


class PaperOms:
    """Paper-only OMS. Boots RECOVERING → READY after EventLog replay."""

    def __init__(
        self,
        log_path: Path,
        *,
        risk: RiskGate | None = None,
        slip_bps: float = 5.0,
        fee_bps: float = 5.0,
        starting_cash: float = 10_000.0,
    ) -> None:
        self.log = EventLog(log_path)
        self.risk = risk or RiskGate()
        self.slip_bps = float(slip_bps)
        self.fee_bps = float(fee_bps)
        self.mode = "RECOVERING"
        self.orders: dict[str, Order] = {}
        self.seen_ids: set[str] = set()
        self.position = Position(cash=float(starting_cash))
        self.fills: list[dict[str, Any]] = []
        self._recover()

    def _recover(self) -> None:
        self.mode = "RECOVERING"
        self.log.append("BOOT", {"mode": "RECOVERING"})
        self.orders.clear()
        self.seen_ids.clear()
        self.fills.clear()
        cash = self.position.cash
        symbol = self.position.symbol
        shares = 0.0
        avg = 0.0
        cost = 0.0
        for event in self.log.read_all():
            cid = event.client_order_id
            payload = event.payload
            if event.type == "ORDER_NEW":
                order = Order.from_dict(payload)
                self.orders[order.client_order_id] = order
                self.seen_ids.add(order.client_order_id)
            elif event.type == "ORDER_ACK" and cid in self.orders:
                self.orders[cid].state = str(payload.get("state") or "OPEN")
            elif event.type == "ORDER_REJECT" and cid in self.orders:
                self.orders[cid].state = "REJECTED"
                self.orders[cid].reserved_qty = 0.0
            elif event.type in {"PARTIAL", "FILL"} and cid in self.orders:
                order = self.orders[cid]
                fill_qty = float(payload.get("filled_qty") or payload.get("qty") or 0)
                price = float(payload.get("price") or 0)
                fee_rate = self.fee_bps / 10_000.0
                if order.side == "buy" and fill_qty > 0:
                    notional = fill_qty * price
                    fee = notional * fee_rate
                    cash -= notional + fee
                    new_shares = shares + fill_qty
                    cost = cost + notional + fee
                    avg = (cost / new_shares) if new_shares else 0.0
                    shares = new_shares
                    symbol = str(payload.get("symbol") or order.symbol or symbol)
                elif order.side == "sell" and fill_qty > 0 and shares > 0:
                    notional = fill_qty * price
                    fee = notional * fee_rate
                    cash += notional - fee
                    shares = max(0.0, shares - fill_qty)
                    if shares <= 1e-12:
                        shares = 0.0
                        avg = 0.0
                        cost = 0.0
                order.filled_qty = float(payload.get("cum_filled") or order.filled_qty + fill_qty)
                order.remaining_qty = max(0.0, order.qty - order.filled_qty) if order.qty else 0.0
                order.state = str(payload.get("state") or ("FILLED" if order.remaining_qty <= 1e-12 else "PARTIALLY_FILLED"))
                order.reserved_qty = order.remaining_qty
                if order.avg_price <= 0:
                    order.avg_price = price
                else:
                    order.avg_price = (order.avg_price + price) / 2.0
                note = dict(payload)
                note["client_order_id"] = cid
                self.fills.append(note)
            elif event.type == "CANCEL_ACK" and cid in self.orders:
                self.orders[cid].state = "CANCELED"
                self.orders[cid].reserved_qty = 0.0
            elif event.type == "POSITION_SNAP":
                cash = float(payload.get("cash") or cash)
                shares = float(payload.get("shares") or shares)
                avg = float(payload.get("avg_price") or avg)
                cost = float(payload.get("cost") or cost)
                symbol = str(payload.get("symbol") or symbol)
            elif event.type == "RECONCILE":
                # Explicit reconcile payload may restore open orders list.
                for raw in payload.get("orders") or []:
                    if isinstance(raw, dict) and raw.get("client_order_id"):
                        order = Order.from_dict(raw)
                        self.orders[order.client_order_id] = order
                        self.seen_ids.add(order.client_order_id)
        self.position = Position(symbol=symbol, shares=shares, cash=cash, avg_price=avg, cost=cost)
        self.mode = "READY"
        self.log.append("MODE", {"mode": "READY"})
        self.log.append(
            "RECONCILE",
            {
                "orders": [o.to_ticket() for o in self.working_orders()],
                "position": {
                    "symbol": self.position.symbol,
                    "shares": self.position.shares,
                    "cash": self.position.cash,
                    "avg_price": self.position.avg_price,
                    "cost": self.position.cost,
                },
            },
        )

    def working_orders(self) -> list[Order]:
        return [order for order in self.orders.values() if order.state in OPENISH]

    def snapshot(self) -> OmsSnapshot:
        return OmsSnapshot(mode=self.mode, orders=list(self.orders.values()), position=self.position, fills=list(self.fills))

    def submit(
        self,
        raw: dict[str, Any],
        *,
        bars: list[Bar],
        equity: float,
        quote_age_ms: float | None = None,
        spread_bps: float | None = None,
        signal_bar: str = "",
    ) -> dict[str, Any]:
        if self.mode != "READY":
            raise RuntimeError("OMS is RECOVERING — new orders blocked")
        client_order_id = str(raw.get("client_order_id") or "").strip()
        if not client_order_id:
            client_order_id = new_client_order_id()
        if client_order_id in self.seen_ids:
            existing = self.orders.get(client_order_id)
            return {
                "ok": False,
                "error": "duplicate_client_order_id",
                "client_order_id": client_order_id,
                "order": existing.to_ticket() if existing else None,
            }

        side = str(raw.get("side") or "").lower()
        kind = str(raw.get("kind") or "market").lower().replace(" ", "_").replace("-", "_")
        symbol = str(raw.get("symbol") or (bars[-1].date and self.position.symbol) or self.position.symbol)
        if raw.get("symbol"):
            symbol = str(raw["symbol"])
        last = bars[-1].close if bars else 0.0
        day = session_day(symbol)

        # Size if qty missing.
        qty = float(raw.get("qty") or 0)
        if qty <= 0 and side == "buy":
            sized = size_shares(
                equity=equity,
                price=last,
                bars=bars,
                fee_bps=self.fee_bps,
                slip_bps=self.slip_bps,
                cash=self.position.cash,
            )
            qty = float(sized["qty"] or 0)
        elif qty <= 0 and side == "sell":
            qty = float(self.position.shares)

        decision = self.risk.veto(
            side=side,
            equity=equity,
            position_value=(qty * last) if side == "buy" else (self.position.shares * last),
            quote_age_ms=quote_age_ms,
            spread_bps=spread_bps,
            slip_bps=self.slip_bps,
            bars=bars,
            open_orders=len(self.working_orders()),
            live_mode_attempt=bool(raw.get("live") or raw.get("live_trading")),
            day=day,
        )
        if not decision.ok:
            self.log.append(
                "RISK_VETO",
                {"reasons": decision.reasons, "side": side, "qty": qty},
                client_order_id=client_order_id,
            )
            return {"ok": False, "error": "risk_veto", "reasons": decision.reasons, "client_order_id": client_order_id}

        sig = str(signal_bar or raw.get("signal_bar") or "")
        if not sig and bars:
            # Prefer prior closed bar as signal bar when policy is next_open.
            sig = bars[-2].date if len(bars) >= 2 else bars[-1].date
        execute_on = str(raw.get("execute_on_or_after") or "")
        fill_policy = str(raw.get("fill_policy") or "next_open")
        if fill_policy == "next_open" and not execute_on and sig:
            execute_on = next_session_day(symbol, sig)

        order = Order(
            client_order_id=client_order_id,
            side=side,
            kind=kind,
            qty=qty,
            state="PENDING_NEW",
            tif=str(raw.get("tif") or "DAY").upper(),
            limit=float(raw.get("limit") or 0),
            stop=float(raw.get("stop") or 0),
            filled_qty=0.0,
            remaining_qty=qty,
            fill_policy=fill_policy,
            signal_bar=sig,
            execute_on_or_after=execute_on,
            day=day,
            reserved_qty=qty,
            symbol=symbol,
            source=str(raw.get("source") or ""),
        )
        self.seen_ids.add(client_order_id)
        self.orders[client_order_id] = order
        self.log.append("ORDER_NEW", order.to_ticket(), client_order_id=client_order_id)
        order.state = "OPEN"
        self.log.append("ORDER_ACK", {"state": "OPEN"}, client_order_id=client_order_id)

        # Immediate match only when an eligible bar is already present.
        filled = self._try_match(order, bars)
        return {"ok": True, "order": order.to_ticket(), "filled": filled, "client_order_id": client_order_id}

    def cancel(self, client_order_id: str) -> dict[str, Any]:
        order = self.orders.get(client_order_id)
        if not order:
            raise ValueError("That working order was not found")
        if order.state in TERMINAL:
            return {"ok": True, "order": order.to_ticket()}
        order.state = "CANCEL_PENDING"
        self.log.append("CANCEL_REQ", {"state": "CANCEL_PENDING"}, client_order_id=client_order_id)
        order.state = "CANCELED"
        order.reserved_qty = 0.0
        self.log.append("CANCEL_ACK", {"state": "CANCELED"}, client_order_id=client_order_id)
        return {"ok": True, "order": order.to_ticket()}

    def cancel_working_buys(self) -> list[str]:
        canceled: list[str] = []
        for order in list(self.working_orders()):
            if order.side == "buy":
                self.cancel(order.client_order_id)
                canceled.append(order.client_order_id)
        return canceled

    def match_working(self, bars: list[Bar]) -> list[dict[str, Any]]:
        """Run MatchingSimulator over working orders (path-dependent)."""
        fills: list[dict[str, Any]] = []
        if not bars:
            return fills
        for order in list(self.working_orders()):
            note = self._try_match(order, bars)
            if note:
                fills.append(note)
        return fills

    def _eligible_bar(self, order: Order, bars: list[Bar]) -> Bar | None:
        if not bars:
            return None
        if order.fill_policy == "next_open" and order.execute_on_or_after:
            for bar in bars:
                if bar.date >= order.execute_on_or_after:
                    # Never fill on the signal bar itself.
                    if order.signal_bar and bar.date <= order.signal_bar:
                        continue
                    return bar
            return None
        return bars[-1]

    def _try_match(self, order: Order, bars: list[Bar]) -> dict[str, Any] | None:
        if order.state not in OPENISH or order.state == "CANCEL_PENDING":
            return None
        bar = self._eligible_bar(order, bars)
        if bar is None:
            return None
        ticket = order.to_ticket()
        # Limits: path-dependent OHLC. Stops: last/close print (exchange-style),
        # so a wide bar range cannot invent a stop fill on the submission print.
        if order.kind in {"stop", "stop_limit"}:
            market = slip_price(bar.close, order.side, self.slip_bps)
            result = match_on_print(ticket, bar.close, market)
        else:
            result = match_bar_path(ticket, bar, slip_bps=self.slip_bps, fill_policy=order.fill_policy)
        if result.triggered and not order.triggered:
            order.triggered = True
            ticket["triggered"] = True
            # Persist trigger without filling.
            if not result.fills:
                self.log.append("ORDER_ACK", {"state": order.state, "triggered": True}, client_order_id=order.client_order_id)
        if not result.fills or result.filled_qty <= 0:
            return None
        fill_qty = result.filled_qty if result.filled_qty > 0 else order.remaining_qty or order.qty
        if order.qty > 0:
            fill_qty = min(fill_qty, order.remaining_qty or order.qty)
        # Long-only paper: sell cannot exceed position.
        if order.side == "sell":
            fill_qty = min(fill_qty, self.position.shares)
        if fill_qty <= 0:
            return None
        note = self._apply_fill(order, fill_qty, result.price, bar)
        if isinstance(note, dict):
            note["kind"] = order.kind
        return note

    def _apply_fill(self, order: Order, qty: float, price: float, bar: Bar) -> dict[str, Any]:
        fee_rate = self.fee_bps / 10_000.0
        if order.side == "buy":
            notional = qty * price
            fee = notional * fee_rate
            if self.position.cash < notional + fee:
                # Partial to cash.
                affordable = self.position.cash / (price * (1.0 + fee_rate))
                qty = max(0.0, affordable)
                if qty <= 0:
                    order.state = "REJECTED"
                    self.log.append("ORDER_REJECT", {"reason": "insufficient_cash"}, client_order_id=order.client_order_id)
                    return {"ok": False, "reason": "insufficient_cash"}
                notional = qty * price
                fee = notional * fee_rate
            self.position.cash -= notional + fee
            new_shares = self.position.shares + qty
            self.position.cost += notional + fee
            self.position.avg_price = self.position.cost / new_shares if new_shares else 0.0
            self.position.shares = new_shares
            self.position.symbol = order.symbol or self.position.symbol
        else:
            qty = min(qty, self.position.shares)
            notional = qty * price
            fee = notional * fee_rate
            self.position.cash += notional - fee
            self.position.shares = max(0.0, self.position.shares - qty)
            if self.position.shares <= 1e-12:
                self.position.shares = 0.0
                self.position.avg_price = 0.0
                self.position.cost = 0.0

        order.filled_qty += qty
        if order.qty > 0:
            order.remaining_qty = max(0.0, order.qty - order.filled_qty)
        else:
            order.remaining_qty = 0.0
        order.reserved_qty = order.remaining_qty
        order.avg_price = price if order.avg_price <= 0 else (order.avg_price + price) / 2.0
        if order.remaining_qty <= 1e-12:
            order.state = "FILLED"
            event_type = "FILL"
        else:
            order.state = "PARTIALLY_FILLED"
            event_type = "PARTIAL"
            # Keep remaining as updated ticket fields.
            updated = apply_partial(order.to_ticket(), 0)  # already applied above
            order.filled_qty = float(updated["filled_qty"])
            order.remaining_qty = float(updated["remaining_qty"])

        payload = {
            "qty": qty,
            "filled_qty": qty,
            "cum_filled": order.filled_qty,
            "price": price,
            "bar": bar.date,
            "side": order.side,
            "symbol": order.symbol,
            "state": order.state,
            "quote": bar.close,
            "ts": utc_iso(),
        }
        self.log.append(event_type, payload, client_order_id=order.client_order_id)
        self.fills.append({**payload, "client_order_id": order.client_order_id})
        self.log.append(
            "POSITION_SNAP",
            {
                "symbol": self.position.symbol,
                "shares": self.position.shares,
                "cash": self.position.cash,
                "avg_price": self.position.avg_price,
                "cost": self.position.cost,
            },
        )
        return payload


def marketable_next_open_ticket(
    *,
    side: str,
    qty: float,
    symbol: str,
    signal_bar: str,
    client_order_id: str | None = None,
    source: str = "",
) -> dict[str, Any]:
    return {
        "client_order_id": client_order_id or new_client_order_id(),
        "side": side,
        "kind": "market",
        "qty": qty,
        "symbol": symbol,
        "fill_policy": "next_open",
        "signal_bar": signal_bar,
        "execute_on_or_after": next_session_day(symbol, signal_bar),
        "source": source,
        "tif": "DAY",
    }
