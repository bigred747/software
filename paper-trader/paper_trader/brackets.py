"""Paper brackets: hard stop, two targets, and an ATR trail.

A bracket is stored after a paper buy. A later quote that crosses the hard
stop or the second target marks the bracket hit. This module does not send
a broker order.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

INSTALL_ROOT = Path(__file__).resolve().parents[1]
STORE_PATH = INSTALL_ROOT / "brackets.json"


def plan(entry: float, atr: float, stop_mult: float = 1.5) -> dict[str, float]:
    entry_n = float(entry)
    atr_n = float(atr) if atr and atr > 0 else entry_n * 0.01
    distance = atr_n * float(stop_mult)
    return {
        "entry": entry_n,
        "stop": round(entry_n - distance, 4),
        "tp1": round(entry_n + distance, 4),
        "tp2": round(entry_n + 2.0 * distance, 4),
        "trail": round(distance, 4),
        "high_water": entry_n,
    }


def load(path: Path | None = None) -> dict[str, Any]:
    target = path or STORE_PATH
    if not target.is_file():
        return {}
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return raw if isinstance(raw, dict) else {}


def save(symbol: str, bracket: dict[str, Any], path: Path | None = None) -> dict[str, Any]:
    target = path or STORE_PATH
    store = load(target)
    store[str(symbol).upper()] = dict(bracket)
    target.write_text(json.dumps(store, indent=2) + "\n", encoding="utf-8")
    return dict(bracket)


def clear(symbol: str, path: Path | None = None) -> None:
    target = path or STORE_PATH
    store = load(target)
    store.pop(str(symbol).upper(), None)
    target.write_text(json.dumps(store, indent=2) + "\n", encoding="utf-8")


def mark(symbol: str, last: float, path: Path | None = None) -> dict[str, Any] | None:
    """Raise the trail with a new high. Return the bracket and whether it is hit."""
    store = load(path)
    row = store.get(str(symbol).upper())
    if not isinstance(row, dict):
        return None
    price = float(last)
    high = max(float(row.get("high_water") or row.get("entry") or price), price)
    trail = float(row.get("trail") or 0)
    stop = float(row.get("stop") or 0)
    if trail > 0:
        stop = max(stop, high - trail)
    row["high_water"] = high
    row["stop"] = round(stop, 4)
    hit = ""
    if price <= stop:
        hit = "stop"
    elif price >= float(row.get("tp2") or 0) > 0:
        hit = "tp2"
    elif price >= float(row.get("tp1") or 0) > 0:
        row["tp1_hit"] = True
    row["hit"] = hit
    save(symbol, row, path)
    return dict(row)
