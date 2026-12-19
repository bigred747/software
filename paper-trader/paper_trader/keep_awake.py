"""Keep Windows 11 awake while the desk / Command Center is running.

Uses SetThreadExecutionState — no permanent power-plan change.
Live stays locked.
"""

from __future__ import annotations

import atexit
import sys
from typing import Any

_ES_CONTINUOUS = 0x80000000
_ES_SYSTEM_REQUIRED = 0x00000001
_ES_AWAYMODE_REQUIRED = 0x00000040
_active = False


def enable() -> dict[str, Any]:
    global _active
    if sys.platform != "win32":
        return {"ok": True, "active": False, "detail": "keep-awake skipped (not Windows)"}
    try:
        import ctypes

        flags = _ES_CONTINUOUS | _ES_SYSTEM_REQUIRED | _ES_AWAYMODE_REQUIRED
        ctypes.windll.kernel32.SetThreadExecutionState(flags)
        if not _active:
            atexit.register(disable)
        _active = True
        return {"ok": True, "active": True, "detail": "Sleep/hibernate deferred while bot runs"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "active": False, "detail": str(exc)}


def disable() -> dict[str, Any]:
    global _active
    if sys.platform != "win32":
        _active = False
        return {"ok": True, "active": False, "detail": "n/a"}
    try:
        import ctypes

        ctypes.windll.kernel32.SetThreadExecutionState(_ES_CONTINUOUS)
        _active = False
        return {"ok": True, "active": False, "detail": "Sleep policy restored"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "active": _active, "detail": str(exc)}
