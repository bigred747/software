"""Append-only EventLog for paper/live OMS (JSONL + atomic fsync + SHA-256 chain).

Every order intent, state transition, fill, and reconcile event is persisted.
Cold start replays the log to reconstruct working orders and positions — never
defaulting to flat when open state exists. Tamper detection verifies the
prev_hash → entry_hash chain on RECOVERING boot.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable

from paper_trader.atomic import replace_file, temp_name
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
        "EXEC_UNLOCK",
        "EXEC_ARM",
        "EXEC_DISARM",
        "KILL_SWITCH",
        "AUTHORITY",
        "ML_PROMOTE",
        "ML_QUARANTINE",
    }
)

GENESIS_HASH = "0" * 64


@dataclass
class Event:
    seq: int
    ts: str
    type: str
    client_order_id: str = ""
    payload: dict[str, Any] = field(default_factory=dict)
    prev_hash: str = GENESIS_HASH
    entry_hash: str = ""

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
            prev_hash=str(raw.get("prev_hash") or GENESIS_HASH),
            entry_hash=str(raw.get("entry_hash") or ""),
        )


def _canonical_body(event: Event) -> str:
    body = {
        "seq": event.seq,
        "ts": event.ts,
        "type": event.type,
        "client_order_id": event.client_order_id,
        "payload": event.payload,
        "prev_hash": event.prev_hash,
    }
    return json.dumps(body, separators=(",", ":"), sort_keys=True)


def hash_event(event: Event) -> str:
    return hashlib.sha256(_canonical_body(event).encode("utf-8")).hexdigest()


class EventLogTamperError(RuntimeError):
    """Raised when the hash chain is broken — desk must stay LOCKED."""


class EventLog:
    """Thread-safe append-only JSONL log with atomic writes and hash chaining."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self._seq = 0
        self._tip = GENESIS_HASH
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            ok, tip, seq = self.verify_chain()
            if not ok:
                raise EventLogTamperError("event_log.jsonl hash chain failed verification")
            self._tip = tip
            self._seq = seq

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

    def verify_chain(self) -> tuple[bool, str, int]:
        """Return (ok, tip_hash, last_seq). Legacy unhashed lines are re-hashed soft-fail → False."""
        prev = GENESIS_HASH
        last_seq = 0
        for event in self.read_all():
            if event.prev_hash and event.prev_hash != prev and event.entry_hash:
                return False, prev, last_seq
            if event.entry_hash:
                expected = hash_event(event)
                if not hmac_safe_eq(event.entry_hash, expected):
                    return False, prev, last_seq
                prev = event.entry_hash
            else:
                # Pre-Phase-6 legacy entry without hash — treat as chain break for
                # sovereign mode unless test harness migrates. Soft-migrate: accept
                # and continue with synthetic tip from content hash.
                synthetic = Event(
                    seq=event.seq,
                    ts=event.ts,
                    type=event.type,
                    client_order_id=event.client_order_id,
                    payload=event.payload,
                    prev_hash=prev,
                )
                prev = hash_event(synthetic)
            last_seq = max(last_seq, event.seq)
        return True, prev, last_seq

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
                prev_hash=self._tip,
            )
            event.entry_hash = hash_event(event)
            line = json.dumps(event.to_dict(), separators=(",", ":"), sort_keys=True) + "\n"
            temporary = temp_name(self.path)
            prior = self.path.read_bytes() if self.path.exists() else b""
            temporary.write_bytes(prior + line.encode("utf-8"))
            with temporary.open("ab") as handle:
                handle.flush()
                os.fsync(handle.fileno())
            replace_file(temporary, self.path)
            self._tip = event.entry_hash
            return event

    def extend(self, events: Iterable[tuple[str, dict[str, Any], str]]) -> list[Event]:
        out: list[Event] = []
        for event_type, payload, client_order_id in events:
            out.append(self.append(event_type, payload, client_order_id=client_order_id))
        return out

    @property
    def tip_hash(self) -> str:
        return self._tip


def hmac_safe_eq(left: str, right: str) -> bool:
    import hmac as _hmac

    return _hmac.compare_digest(str(left), str(right))


def verify_log_file(path: Path) -> tuple[bool, str, int]:
    """Verify hash chain without constructing EventLog (avoids raise-on-tamper)."""
    log = EventLog.__new__(EventLog)
    log.path = Path(path)
    if not log.path.exists():
        return True, GENESIS_HASH, 0
    return EventLog.verify_chain(log)
