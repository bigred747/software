"""Append-only EventLog for paper OMS (JSONL + atomic fsync).

Every order intent, state transition, fill, and reconcile event is persisted.
Cold start replays the log to reconstruct working orders and positions — never
defaulting to flat when open state exists.
"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable

from paper_trader.clock import utc_iso

EVENT_TYPES = frozenset(
    {
        "BOOT",
        "MODE",
        "ORDER_NEW",
        "ORDER_ACK",
        "ORDER_REJECT",
        "PARTIAL",
        "FILL",
        "CANCEL_REQ",
        "CANCEL_ACK",
        "RECONCILE",
        "RISK_VETO",
        "POSITION_SNAP",
    }
)


@dataclass
class Event:
    seq: int
    ts: str
    type: str
    client_order_id: str = ""
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Event":
        return cls(
            seq=int(raw["seq"]),
            ts=str(raw.get("ts") or ""),
            type=str(raw.get("type") or ""),
            client_order_id=str(raw.get("client_order_id") or ""),
            payload=dict(raw.get("payload") or {}),
        )


class EventLog:
    """Thread-safe append-only JSONL log with atomic writes."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self._seq = 0
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            for event in self.read_all():
                self._seq = max(self._seq, event.seq)

    def read_all(self) -> list[Event]:
        if not self.path.exists():
            return []
        events: list[Event] = []
        with self.path.open("r", encoding="utf-8") as handle:
            for line in handle:
                text = line.strip()
                if not text:
                    continue
                try:
                    raw = json.loads(text)
                except json.JSONDecodeError:
                    continue
                if isinstance(raw, dict) and "seq" in raw and "type" in raw:
                    events.append(Event.from_dict(raw))
        return events

    def append(self, event_type: str, payload: dict[str, Any] | None = None, *, client_order_id: str = "") -> Event:
        if event_type not in EVENT_TYPES:
            raise ValueError(f"Unknown event type: {event_type}")
        with self._lock:
            self._seq += 1
            event = Event(
                seq=self._seq,
                ts=utc_iso(),
                type=event_type,
                client_order_id=str(client_order_id or ""),
                payload=dict(payload or {}),
            )
            line = json.dumps(event.to_dict(), separators=(",", ":"), sort_keys=True) + "\n"
            temporary = self.path.with_suffix(self.path.suffix + ".tmp")
            prior = self.path.read_bytes() if self.path.exists() else b""
            temporary.write_bytes(prior + line.encode("utf-8"))
            with temporary.open("ab") as handle:
                handle.flush()
                os.fsync(handle.fileno())
            temporary.replace(self.path)
            return event

    def extend(self, events: Iterable[tuple[str, dict[str, Any], str]]) -> list[Event]:
        out: list[Event] = []
        for event_type, payload, client_order_id in events:
            out.append(self.append(event_type, payload, client_order_id=client_order_id))
        return out
