"""Extension routes for the 2.2 desk.

Each module paper_trader/ext_*.py exposes handle(desk, method, path, query, body).
Return a dict to answer, or None when the path is not this module's.
Optional start(desk) runs once when the real desk server starts.
"""

from __future__ import annotations

import importlib
import sys
import threading
from pathlib import Path

_MODULES: list | None = None
_LOCK = threading.Lock()
ERRORS: dict[str, str] = {}


def modules() -> list:
    global _MODULES
    with _LOCK:
        if _MODULES is None:
            found = []
            for file in sorted(Path(__file__).resolve().parent.glob("ext_*.py")):
                try:
                    found.append(importlib.import_module(f"paper_trader.{file.stem}"))
                except Exception as exc:  # one broken add-on must not stop the desk
                    ERRORS[file.stem] = str(exc)
                    print(f"Desk add-on {file.stem} did not load: {exc}", file=sys.stderr, flush=True)
            _MODULES = found
        return _MODULES


def dispatch(desk, method: str, path: str, query: dict, body: dict):
    for module in modules():
        result = module.handle(desk, method, path, query, body)
        if result is not None:
            return result
    return None


def start(desk) -> None:
    for module in modules():
        hook = getattr(module, "start", None)
        if callable(hook):
            try:
                hook(desk)
            except Exception as exc:
                ERRORS[module.__name__] = str(exc)
