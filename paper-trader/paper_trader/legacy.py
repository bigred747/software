"""Tag and archive pre-contract futures paper entries without changing a single number in them.

Before contract accounting, futures such as ES or RTY were paper-traded as fractional,
fully funded, 1x positions. Those fills stay exactly as recorded so historical curves,
P/L and drawdown do not move. They are copied into an append-only archive and reported as
"legacy". Only new tagged fills (``contract``) use integer lots and the contract multiplier.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

from paper_trader.instruments import spec_for

log = logging.getLogger("paper_trader.legacy")

ARCHIVE_NAME = "legacy_futures_archive.json"
CONTRACT_TAG = "contract"


def is_tagged(item: tuple | list) -> bool:
    return len(item) > 4 and item[4] == CONTRACT_TAG


def legacy_entries(symbol: str, close_orders: list[tuple]) -> list[tuple]:
    """Untagged fills of a futures symbol: the pre-contract paper entries."""
    if not spec_for(symbol).is_contract:
        return []
    return [item for item in close_orders if not is_tagged(item)]


def has_legacy(symbol: str, close_orders: list[tuple]) -> bool:
    return bool(legacy_entries(symbol, close_orders))


def archive_legacy(directory: Path, journals: dict[str, Any]) -> dict[str, Any]:
    """Record each futures journal's legacy fills once. Existing archive entries are never rewritten.

    ``journals`` maps symbol to a Journal. Returns the archive document.
    """
    path = directory / ARCHIVE_NAME
    document: dict[str, Any] = {"version": 1, "symbols": {}}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("symbols"), dict):
                document = loaded
        except (OSError, json.JSONDecodeError):
            log.warning("legacy archive unreadable; leaving it untouched", extra={"path": str(path)})
            return document
    changed = False
    for symbol, journal in sorted(journals.items()):
        rows = legacy_entries(symbol, list(getattr(journal, "close_orders", []) or []))
        if not rows or symbol in document["symbols"]:
            continue
        document["symbols"][symbol] = {
            "tagged_at": int(time.time()),
            "note": "Legacy fractional paper entries. Kept as recorded; not converted to contracts.",
            "close_orders": [list(item) for item in rows],
            "fills": [dict(item) for item in getattr(journal, "fills", []) or []],
        }
        changed = True
    if changed:
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(document, indent=2, sort_keys=True), encoding="utf-8")
        tmp.replace(path)
        log.info("legacy futures entries archived", extra={"symbols": sorted(document["symbols"])})
    return document
