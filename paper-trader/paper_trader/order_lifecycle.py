"""Idempotent paper order ids and restart reconciliation.

A repeated client order id returns the first paper record. It does not place a second order.
Nothing here talks to a broker.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

INSTALL_ROOT = Path(__file__).resolve().parents[1]
STORE_PATH = INSTALL_ROOT / "order_ids.json"
_LOCK = threading.Lock()

STATES = ("PENDING", "SUBMITTED", "PARTIAL", "FILLED", "CANCELED", "REJECTED")


def _load(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"orders": {}}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"orders": {}}
    orders = raw.get("orders") if isinstance(raw, dict) else None
    if not isinstance(orders, dict):
        return {"orders": {}}
    return {"orders": orders}


def _save(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def remember(client_order_id: str, record: dict[str, Any], path: Path | None = None) -> dict[str, Any]:
    key = str(client_order_id or "").strip()
    if not key:
        raise ValueError("A client order id is required.")
    target = path or STORE_PATH
    with _LOCK:
        store = _load(target)
        existing = store["orders"].get(key)
        if isinstance(existing, dict):
            out = dict(existing)
            out["duplicate"] = True
            return out
        state = str(record.get("state") or "SUBMITTED")
        if state not in STATES:
            state = "SUBMITTED"
        saved = {
            "client_order_id": key,
            "order_id": str(record.get("order_id") or ""),
            "symbol": str(record.get("symbol") or ""),
            "side": str(record.get("side") or ""),
            "state": state,
            "paper_only": True,
            "live_locked": True,
            "duplicate": False,
        }
        store["orders"][key] = saved
        _save(target, store)
        return dict(saved)


def lookup(client_order_id: str, path: Path | None = None) -> dict[str, Any] | None:
    key = str(client_order_id or "").strip()
    if not key:
        return None
    found = _load(path or STORE_PATH)["orders"].get(key)
    return dict(found) if isinstance(found, dict) else None


def mark(client_order_id: str, state: str, path: Path | None = None) -> dict[str, Any] | None:
    key = str(client_order_id or "").strip()
    if not key or state not in STATES:
        return lookup(key, path)
    target = path or STORE_PATH
    with _LOCK:
        store = _load(target)
        current = store["orders"].get(key)
        if not isinstance(current, dict):
            return None
        current["state"] = state
        store["orders"][key] = current
        _save(target, store)
        return dict(current)


def reconcile(working: list[dict[str, Any]], path: Path | None = None) -> dict[str, Any]:
    """Drop repeated client ids from the working list and report what stayed open."""
    target = path or STORE_PATH
    store = _load(target)
    seen: set[str] = set()
    kept: list[dict[str, Any]] = []
    duplicates = 0
    for ticket in working:
        client_id = str(ticket.get("client_order_id") or "").strip()
        if client_id and client_id in seen:
            duplicates += 1
            continue
        if client_id:
            seen.add(client_id)
            known = store["orders"].get(client_id)
            if isinstance(known, dict) and known.get("state") in {"FILLED", "CANCELED", "REJECTED"}:
                duplicates += 1
                continue
        kept.append(ticket)
    return {
        "working": kept,
        "duplicates_removed": duplicates,
        "known_ids": len(store["orders"]),
        "paper_only": True,
        "live_locked": True,
    }
