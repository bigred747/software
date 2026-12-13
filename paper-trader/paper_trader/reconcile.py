"""Compare the paper book with a broker view. Read-only: it reports breaks and changes nothing.

Dry-run adapters return no broker positions, so a dry-run comparison reports ``dry_run``
instead of a false "all clear". Live trading stays locked; this exists so the check is
already in place and tested when a real broker feed is ever attached.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

QTY_TOLERANCE = 1e-6


@dataclass(frozen=True)
class Break:
    kind: str
    symbol: str
    detail: str
    local: float = 0.0
    broker: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "symbol": self.symbol, "detail": self.detail, "local": self.local, "broker": self.broker}


@dataclass
class ReconcileReport:
    status: str
    breaks: list[Break] = field(default_factory=list)
    checked_positions: int = 0
    checked_orders: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "breaks": [item.to_dict() for item in self.breaks],
            "checked_positions": self.checked_positions,
            "checked_orders": self.checked_orders,
        }


def normalize_broker_positions(rows: list[dict[str, Any]]) -> dict[str, float]:
    """Net signed quantity per symbol from Schwab-shaped position rows."""
    book: dict[str, float] = {}
    for row in rows:
        instrument = row.get("instrument") or {}
        symbol = str(instrument.get("symbol") or row.get("symbol") or "").upper()
        if not symbol:
            continue
        if "netQuantity" in row:
            qty = float(row.get("netQuantity") or 0)
        else:
            qty = float(row.get("longQuantity") or 0) - float(row.get("shortQuantity") or 0)
        book[symbol] = book.get(symbol, 0.0) + qty
    return book


def reconcile(
    *,
    local_positions: dict[str, float],
    broker_positions: list[dict[str, Any]],
    local_open_orders: list[str],
    broker_open_orders: list[str],
    dry_run: bool,
) -> ReconcileReport:
    if dry_run:
        return ReconcileReport(status="dry_run")
    broker = normalize_broker_positions(broker_positions)
    breaks: list[Break] = []
    symbols = sorted({s.upper() for s in local_positions} | set(broker))
    for symbol in symbols:
        local_qty = float(local_positions.get(symbol, local_positions.get(symbol.lower(), 0.0)))
        broker_qty = broker.get(symbol, 0.0)
        if abs(local_qty - broker_qty) > QTY_TOLERANCE:
            kind = "missing_at_broker" if broker_qty == 0 else "missing_locally" if local_qty == 0 else "quantity_mismatch"
            breaks.append(Break(kind, symbol, f"local {local_qty:g} vs broker {broker_qty:g}", local_qty, broker_qty))
    local_ids, broker_ids = set(local_open_orders), set(broker_open_orders)
    for client_id in sorted(local_ids - broker_ids):
        breaks.append(Break("order_missing_at_broker", client_id, "working locally, not open at broker"))
    for client_id in sorted(broker_ids - local_ids):
        breaks.append(Break("order_unknown_locally", client_id, "open at broker, not working locally"))
    return ReconcileReport(
        status="ok" if not breaks else "breaks",
        breaks=breaks,
        checked_positions=len(symbols),
        checked_orders=len(local_ids | broker_ids),
    )
