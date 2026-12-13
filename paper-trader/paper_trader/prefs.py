"""Browser settings kept on disk, so a new browser profile or a new bot copy opens with the same desk.

The browser keeps pins, the chosen market, strategy picks and the Auto switches in localStorage, which is
tied to one address and one browser. A mirror of those keys lives beside the journal in desk_prefs.json.
Nothing secret is stored: tokens, session keys and passwords are refused here and again in the browser.
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path

from paper_trader.atomic import atomic_write_text

MAX_VALUE = 20_000
MAX_TOTAL = 400_000
MAX_KEYS = 120
_WANTED = re.compile(r"^(paper|fibs|f401k|options)", re.IGNORECASE)
_SECRET = re.compile(r"token|secret|password|passphrase|session|csrf|apikey|api_key|client_?id|schwab|probe", re.IGNORECASE)
# Caches the desk rebuilds by itself: large, rewritten constantly, and worthless to carry over.
_CACHE = re.compile(r"learn|product_scan|internals|breaker|book_v1", re.IGNORECASE)


def wanted(key: object) -> bool:
    if not isinstance(key, str) or not key or len(key) > 120:
        return False
    return bool(_WANTED.match(key)) and not _SECRET.search(key) and not _CACHE.search(key)


class PrefStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()

    def load(self) -> dict[str, str]:
        try:
            document = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        rows = document.get("prefs") if isinstance(document, dict) else None
        if not isinstance(rows, dict):
            return {}
        return {key: value for key, value in rows.items() if wanted(key) and isinstance(value, str)}

    def update(self, changes: object, removed: object = None) -> dict[str, str]:
        with self._lock:
            rows = self.load()
            before = dict(rows)
            if isinstance(changes, dict):
                for key, value in changes.items():
                    if wanted(key) and isinstance(value, str) and len(value) <= MAX_VALUE:
                        rows[key] = value
            if isinstance(removed, list):
                for key in removed:
                    if isinstance(key, str):
                        rows.pop(key, None)
            while len(rows) > MAX_KEYS or sum(len(v) for v in rows.values()) > MAX_TOTAL:
                rows.pop(next(iter(rows)))
            if rows != before:
                atomic_write_text(self.path, json.dumps({"version": 1, "prefs": rows}, indent=1) + "\n")
            return rows
