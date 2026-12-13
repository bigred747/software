"""Paper Order Management System with explicit state machine and EventLog recovery.

States: PENDING_NEW → OPEN → PARTIALLY_FILLED → FILLED
                  ↘ REJECTED
        OPEN|PARTIALLY_FILLED → CANCEL_PENDING → CANCELED | FILLED (race)
        Any → UNKNOWN → RECONCILE

Idempotency: unique client_order_id. Duplicate NEW with same id is rejected.
Live broker submission is never performed here — paper MatchingSimulator only.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from paper_trader.accounting import Ledger, affordable_qty, apply_fill
from paper_trader.clock import next_session_day, session_day, utc_iso
from paper_trader.event_log import EventLog
from paper_trader.instruments import (
    InstrumentError,
    InstrumentSpec,
    fee_for,
    legacy_cash_spec,
    margin_required,
    round_price,
    slipped_price,
    spec_for,
    validate_new_order_qty,
)
from paper_trader.matching import apply_partial, match_bar_path, match_on_print
from paper_trader.model import Bar
from paper_trader.risk_gate import RiskGate
from paper_trader.sizing import size_shares

log = logging.getLogger("paper_trader.oms")

TERMINAL = frozenset({"FILLED", "REJECTED", "CANCELED"})
OPENISH = frozenset({"PENDING_NEW", "OPEN", "PARTIALLY_FILLED", "CANCEL_PENDING", "UNKNOWN"})


def _weighted_avg(prev_avg: float, prev_qty: float, price: float, qty: float) -> float:
    total = prev_qty + qty
    if total <= 0 or prev_avg <= 0 or prev_qty <= 0:
        return price
    return (prev_avg * prev_qty + price * qty) / total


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
    created_bar: str = ""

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
            "created_bar": self.created_bar,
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
            created_bar=str(raw.get("created_bar") or ""),
        )


@dataclass
class Position:
    symbol: str = ""
    shares: float = 0.0
    cash: float = 0.0
    avg_price: float = 0.0
    cost: float = 0.0
    accounting: str = "cash"

    def ledger(self) -> Ledger:
        return Ledger(self.cash, self.shares, self.avg_price, self.cost)

    def load(self, ledger: Ledger) -> None:
        self.cash, self.shares, self.avg_price, self.cost = ledger.cash, ledger.shares, ledger.avg_price, ledger.cost
        if self.shares <= 0:
            self.accounting = "cash"


def spec_for_book(symbol: str, accounting: str, price: float | None = None) -> InstrumentSpec:
    """Rules a position is accounted under. Pre-contract futures stay fractional, 1x, fully funded."""
    spec = spec_for(symbol, price=price)
    if accounting != "contract" and spec.is_contract:
        return legacy_cash_spec(spec)
    return spec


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
        max_participation: float | None = None,
    ) -> None:
        self.log = EventLog(log_path)
        self.risk = risk or RiskGate()
        self.slip_bps = float(slip_bps)
        self.fee_bps = float(fee_bps)
        self.max_participation = max_participation
        self.mode = "RECOVERING"
        self.orders: dict[str, Order] = {}
        self.seen_ids: set[str] = set()
        self.starting_cash = float(starting_cash)
        self.books: dict[str, Position] = {}
        self.active_symbol = ""
        self.fills: list[dict[str, Any]] = []
        self._recover()

    def book(self, symbol: str) -> Position:
        """The paper account for one market. Each market keeps its own cash, shares and cost."""
        if symbol not in self.books:
            self.books[symbol] = Position(symbol=symbol, cash=self.starting_cash)
        return self.books[symbol]

    @property
    def position(self) -> Position:
        return self.book(self.active_symbol)

    @position.setter
    def position(self, value: Position) -> None:
        self.books[self.active_symbol] = value

    def activate(self, symbol: str) -> Position:
        self.active_symbol = symbol
        return self.book(symbol)

    def fills_for(self, symbol: str) -> list[dict[str, Any]]:
        return [fill for fill in self.fills if str(fill.get("symbol") or "") == symbol]

    def adopt(self, symbol: str, ledger: Ledger, accounting: str = "cash") -> None:
        """Make this OMS book match an existing paper account. Logged, so replay reproduces it."""
        book = self.book(symbol)
        book.symbol = symbol
        book.load(ledger)
        book.accounting = accounting if ledger.shares > 0 else "cash"
        self.active_symbol = symbol
        self._snap(book)

    def adopt_order(self, ticket: dict[str, Any], symbol: str) -> Order | None:
        """Bring a pre-OMS working ticket under OMS control."""
        order = Order.from_dict({**ticket, "symbol": symbol, "state": "OPEN"})
        if not order.client_order_id or order.client_order_id in self.seen_ids:
            return self.orders.get(order.client_order_id)
        order.state = "OPEN"
        order.remaining_qty = order.remaining_qty or order.qty
        order.reserved_qty = order.remaining_qty
        self.seen_ids.add(order.client_order_id)
        self.orders[order.client_order_id] = order
        self.log.append("ORDER_NEW", order.to_ticket(), client_order_id=order.client_order_id)
        self.log.append("ORDER_ACK", {"state": "OPEN"}, client_order_id=order.client_order_id)
        return order

    def _snap(self, book: Position) -> None:
        self.log.append(
            "POSITION_SNAP",
            {
                "symbol": book.symbol,
                "shares": book.shares,
                "cash": book.cash,
                "avg_price": book.avg_price,
                "cost": book.cost,
                "accounting": book.accounting,
            },
        )

    def _recover(self) -> None:
        self.mode = "RECOVERING"
        self.log.append("BOOT", {"mode": "RECOVERING"})
        self.orders.clear()
        self.seen_ids.clear()
        self.fills.clear()
        ledgers: dict[str, Ledger] = {}
        accts: dict[str, str] = {}
        symbol = self.active_symbol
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
                if fill_qty > 0 and price > 0:
                    fill_symbol = str(payload.get("symbol") or order.symbol or symbol)
                    symbol = fill_symbol
                    ledger = ledgers.setdefault(fill_symbol, Ledger(self.starting_cash))
                    if order.side == "buy":
                        accts[fill_symbol] = str(payload.get("accounting") or "cash")
                    acct = accts.get(fill_symbol, "cash")
                    if order.side == "buy" or ledger.shares > 0:
                        recorded = payload.get("fee")
                        done = apply_fill(
                            ledger,
                            order.side,
                            fill_qty,
                            price,
                            spec_for_book(fill_symbol, acct, price),
                            self.fee_bps,
                            fee=float(recorded) if recorded is not None else None,
                        )
                        ledgers[fill_symbol] = done.ledger
                prior = order.filled_qty
                order.filled_qty = float(payload.get("cum_filled") or order.filled_qty + fill_qty)
                order.remaining_qty = max(0.0, order.qty - order.filled_qty) if order.qty else 0.0
                order.state = str(payload.get("state") or ("FILLED" if order.remaining_qty <= 1e-12 else "PARTIALLY_FILLED"))
                order.reserved_qty = order.remaining_qty
                order.avg_price = _weighted_avg(order.avg_price, prior, price, fill_qty)
                note = dict(payload)
                note["client_order_id"] = cid
                self.fills.append(note)
            elif event.type == "CANCEL_ACK" and cid in self.orders:
                self.orders[cid].state = "CANCELED"
                self.orders[cid].reserved_qty = 0.0
            elif event.type == "POSITION_SNAP":
                symbol = str(payload.get("symbol") or symbol)
                before = ledgers.get(symbol, Ledger(self.starting_cash))
                ledgers[symbol] = Ledger(
                    float(payload.get("cash", before.cash)),
                    float(payload.get("shares", before.shares)),
                    float(payload.get("avg_price", before.avg_price)),
                    float(payload.get("cost", before.cost)),
                )
                accts[symbol] = str(payload.get("accounting") or "cash")
            elif event.type == "RECONCILE":
                # Explicit reconcile payload may restore open orders list.
                for raw in payload.get("orders") or []:
                    if isinstance(raw, dict) and raw.get("client_order_id"):
                        order = Order.from_dict(raw)
                        self.orders[order.client_order_id] = order
                        self.seen_ids.add(order.client_order_id)
        self.books = {
            name: Position(
                symbol=name,
                shares=ledger.shares,
                cash=ledger.cash,
                avg_price=ledger.avg_price,
                cost=ledger.cost,
                accounting=accts.get(name, "cash") if ledger.shares > 0 else "cash",
            )
            for name, ledger in ledgers.items()
        }
        self.active_symbol = symbol
        self.mode = "READY"
        self.log.append("MODE", {"mode": "READY"})
        self.log.append(
            "RECONCILE",
            {
                "orders": [o.to_ticket() for o in self.working_orders()],
                "books": [
                    {
                        "symbol": book.symbol,
                        "shares": book.shares,
                        "cash": book.cash,
                        "avg_price": book.avg_price,
                        "cost": book.cost,
                        "accounting": book.accounting,
                    }
                    for book in self.books.values()
                ],
            },
        )

    def working_orders(self, symbol: str | None = None) -> list[Order]:
        return [
            order
            for order in self.orders.values()
            if order.state in OPENISH and (symbol is None or (order.symbol or "") == symbol)
        ]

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
        symbol = str(raw.get("symbol") or self.active_symbol)
        self.active_symbol = symbol
        book = self.book(symbol)
        last = bars[-1].close if bars else 0.0
        day = session_day(symbol)

        if book.shares > 0:
            spec = spec_for_book(symbol, book.accounting, last or None)
        else:
            spec = spec_for(symbol, price=last or None)

        qty = float(raw.get("qty") or 0)
        if qty <= 0 and side == "buy":
            sized = size_shares(
                equity=equity,
                price=last,
                bars=bars,
                fee_bps=self.fee_bps,
                slip_bps=self.slip_bps,
                cash=book.cash,
                spec=spec,
            )
            qty = float(sized["qty"] or 0)
        elif qty <= 0 and side == "sell":
            qty = float(book.shares)

        if side == "buy":
            try:
                qty = validate_new_order_qty(qty, spec)
            except InstrumentError as exc:
                return self._reject(client_order_id, side, qty, [str(exc)], "invalid_quantity")
            if spec.is_contract and last > 0:
                need = margin_required(last, qty, spec) + fee_for(qty, last, spec, self.fee_bps)
                if need > book.cash + 1e-9:
                    return self._reject(
                        client_order_id,
                        side,
                        qty,
                        [f"{symbol} needs ${need:,.0f} margin for {qty:g} contract(s); cash is ${book.cash:,.0f}. A micro contract may fit."],
                        "insufficient_margin",
                    )
        limit_px = float(raw.get("limit") or 0)
        stop_px = float(raw.get("stop") or 0)
        if limit_px > 0:
            limit_px = round_price(limit_px, spec)
        if stop_px > 0:
            stop_px = round_price(stop_px, spec)

        if side == "buy":
            exposure = margin_required(last, qty, spec)
        else:
            exposure = margin_required(last, book.shares, spec)
        decision = self.risk.veto(
            side=side,
            equity=equity,
            position_value=exposure,
            quote_age_ms=quote_age_ms,
            max_quote_age_ms=spec.max_quote_age_s * 1000.0,
            spread_bps=spread_bps,
            slip_bps=self.slip_bps,
            bars=bars,
            open_orders=len(self.working_orders()),
            live_mode_attempt=bool(raw.get("live") or raw.get("live_trading")),
            day=day,
            symbol=symbol,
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
            limit=limit_px,
            stop=stop_px,
            filled_qty=0.0,
            remaining_qty=qty,
            fill_policy=fill_policy,
            signal_bar=sig,
            execute_on_or_after=execute_on,
            day=day,
            reserved_qty=qty,
            symbol=symbol,
            source=str(raw.get("source") or ""),
            created_bar=bars[-1].date if bars else "",
        )
        self.seen_ids.add(client_order_id)
        self.orders[client_order_id] = order
        self.log.append("ORDER_NEW", order.to_ticket(), client_order_id=client_order_id)
        order.state = "OPEN"
        self.log.append("ORDER_ACK", {"state": "OPEN"}, client_order_id=client_order_id)

        # Immediate match only when an eligible bar is already present.
        filled = self._try_match(order, bars)
        return {"ok": True, "order": order.to_ticket(), "filled": filled, "client_order_id": client_order_id}

    def _reject(self, client_order_id: str, side: str, qty: float, reasons: list[str], error: str) -> dict[str, Any]:
        self.log.append(
            "RISK_VETO",
            {"reasons": reasons, "side": side, "qty": qty, "error": error},
            client_order_id=client_order_id,
        )
        log.info("order rejected", extra={"order_id": client_order_id, "error": error, "reasons": reasons})
        return {"ok": False, "error": error, "reasons": reasons, "client_order_id": client_order_id}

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

    def cancel_all_working(self) -> list[str]:
        canceled = [order.client_order_id for order in self.working_orders()]
        for client_order_id in canceled:
            self.cancel(client_order_id)
        return canceled

    def force_exit(self, *, price: float, bar: Bar, reason: str = "halt", symbol: str | None = None) -> dict[str, Any] | None:
        """Flatten one market's paper position at ``price`` through the event log. Paper only."""
        name = self.active_symbol if symbol is None else symbol
        book = self.book(name)
        if self.mode != "READY" or book.shares <= 0 or price <= 0:
            return None
        order = Order(
            client_order_id=new_client_order_id(),
            side="sell",
            kind="market",
            qty=book.shares,
            state="OPEN",
            remaining_qty=book.shares,
            fill_policy="path",
            day=session_day(name),
            reserved_qty=book.shares,
            symbol=name,
            source=reason,
            created_bar=bar.date,
        )
        self.seen_ids.add(order.client_order_id)
        self.orders[order.client_order_id] = order
        self.log.append("ORDER_NEW", order.to_ticket(), client_order_id=order.client_order_id)
        self.log.append("ORDER_ACK", {"state": "OPEN"}, client_order_id=order.client_order_id)
        note = self._apply_fill(order, order.qty, price, bar)
        if isinstance(note, dict):
            note["kind"] = "market"
        return note

    def cancel_working_buys(self) -> list[str]:
        canceled: list[str] = []
        for order in list(self.working_orders()):
            if order.side == "buy":
                self.cancel(order.client_order_id)
                canceled.append(order.client_order_id)
        return canceled

    def match_working(self, bars: list[Bar], symbol: str | None = None) -> list[dict[str, Any]]:
        """Run MatchingSimulator over working orders (path-dependent). ``symbol`` limits the run to
        orders on the market these bars belong to."""
        fills: list[dict[str, Any]] = []
        if not bars:
            return fills
        for order in list(self.working_orders(symbol)):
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
        spec = self._book_spec(order, bar.close)
        if order.kind in {"stop", "stop_limit"}:
            result = self._match_stop(order, ticket, bar, spec)
        else:
            result = match_bar_path(
                ticket,
                bar,
                slip_bps=self.slip_bps,
                fill_policy=order.fill_policy,
                spec=spec,
                max_participation=self.max_participation,
            )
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
            fill_qty = min(fill_qty, self.book(order.symbol or self.active_symbol).shares)
        if fill_qty <= 0:
            return None
        note = self._apply_fill(order, fill_qty, result.price, bar)
        if isinstance(note, dict):
            note["kind"] = order.kind
        return note

    def _book_spec(self, order: Order, price: float) -> InstrumentSpec:
        symbol = order.symbol or self.active_symbol
        book = self.book(symbol)
        if book.shares > 0:
            return spec_for_book(symbol, book.accounting, price)
        return spec_for(symbol, price=price)

    def _match_stop(self, order: Order, ticket: dict[str, Any], bar: Bar, spec: InstrumentSpec) -> Any:
        """Stops trigger on the print; a bar that opens through the stop fills at its open."""
        buy = order.side == "buy"
        stop = order.stop
        later_bar = bool(order.created_bar) and bar.date > order.created_bar
        if order.kind == "stop" and later_bar and stop > 0 and (bar.open >= stop if buy else bar.open <= stop):
            gap = slipped_price(bar.open, order.side, spec, self.slip_bps)
            return match_on_print(ticket, bar.open, gap)
        market = slipped_price(bar.close, order.side, spec, self.slip_bps)
        return match_on_print(ticket, bar.close, market)

    def _apply_fill(self, order: Order, qty: float, price: float, bar: Bar) -> dict[str, Any]:
        symbol = order.symbol or self.active_symbol
        self.active_symbol = symbol
        position = self.book(symbol)
        if order.side == "buy" and position.shares <= 0:
            spec = spec_for(symbol, price=price)
            accounting = spec.accounting
        else:
            accounting = position.accounting
            spec = spec_for_book(symbol, accounting, price)
        if order.side == "buy":
            if spec.is_contract:
                qty = float(int(qty + 1e-9))
            else:
                limit_qty = affordable_qty(position.cash, price, spec, self.fee_bps)
                qty = min(qty, limit_qty)
            if qty <= 0:
                order.state = "REJECTED"
                order.reserved_qty = 0.0
                self.log.append("ORDER_REJECT", {"reason": "insufficient_cash"}, client_order_id=order.client_order_id)
                return {"ok": False, "reason": "insufficient_cash"}
            if spec.is_contract and position.cash < margin_required(price, qty, spec) + fee_for(qty, price, spec, self.fee_bps):
                order.state = "REJECTED"
                order.reserved_qty = 0.0
                self.log.append("ORDER_REJECT", {"reason": "insufficient_margin"}, client_order_id=order.client_order_id)
                return {"ok": False, "reason": "insufficient_margin"}
        done = apply_fill(position.ledger(), order.side, qty, price, spec, self.fee_bps)
        qty = done.qty
        if qty <= 0:
            return {"ok": False, "reason": "nothing_to_fill"}
        position.load(done.ledger)
        if order.side == "buy":
            position.symbol = symbol
            position.accounting = accounting
        fee = done.fee
        realized = done.realized_pnl

        order.filled_qty += qty
        if order.qty > 0:
            order.remaining_qty = max(0.0, order.qty - order.filled_qty)
        else:
            order.remaining_qty = 0.0
        order.reserved_qty = order.remaining_qty
        order.avg_price = _weighted_avg(order.avg_price, order.filled_qty - qty, price, qty)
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
            "symbol": symbol,
            "state": order.state,
            "quote": bar.close,
            "ts": utc_iso(),
            "fee": fee,
            "realized_pnl": realized,
            "accounting": accounting,
            "multiplier": spec.multiplier,
            "tick_size": spec.tick_size,
        }
        self.log.append(event_type, payload, client_order_id=order.client_order_id)
        self.fills.append({**payload, "client_order_id": order.client_order_id})
        self._snap(position)
        log.info(
            "fill",
            extra={"order_id": order.client_order_id, "symbol": symbol, "side": order.side, "qty": qty, "price": price, "fee": fee},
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
