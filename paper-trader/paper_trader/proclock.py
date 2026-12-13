"""Single-owner lock files that name their owner.

The first line of a lock is the owning process id and the second is a UTC timestamp. Stop and
Erase read the id to end the right process. A lock whose process is gone, or that is older than
``max_age_s``, is taken over.
"""

from __future__ import annotations

import contextlib
import logging
import os
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("paper_trader.proclock")

DEFAULT_MAX_AGE_S = 3600.0


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def pid_alive(pid: int) -> bool:
    """True when a process with this id is running. Never signals the process."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        ctypes.windll.kernel32.CloseHandle(handle)
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def lock_holder(lock: Path) -> int:
    """PID written on the lock's first line, or 0 for a missing, empty, or timestamp-only lock."""
    try:
        first = Path(lock).read_text(encoding="utf-8", errors="ignore").strip().splitlines()[0]
        return max(0, int(first))
    except (OSError, IndexError, ValueError):
        return 0


def acquire(lock: Path, *, max_age_s: float = DEFAULT_MAX_AGE_S) -> tuple[bool, int, float]:
    """Create ``lock`` for this process. Returns ``(acquired, holder_pid, age_seconds)``.

    Creation is atomic, so two starters cannot both win. A lock that is live (even if held by another thread of this process) is respected; a stale
    one is removed and the creation retried once.
    """
    lock = Path(lock)
    lock.parent.mkdir(parents=True, exist_ok=True)
    for _attempt in range(2):
        try:
            descriptor = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            try:
                age = time.time() - lock.stat().st_mtime
            except OSError:
                continue
            holder = lock_holder(lock)
            held = age < max_age_s and (pid_alive(holder) if holder else True)
            if held:
                return False, holder, age
            log.warning("taking over a stale lock", extra={"lock": lock.name, "holder": holder, "age_s": round(age)})
            with contextlib.suppress(OSError):
                lock.unlink()
            continue
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(f"{os.getpid()}\n{_stamp()}\n")
        return True, os.getpid(), 0.0
    return False, lock_holder(lock), 0.0


def release(lock: Path) -> bool:
    """Remove ``lock`` only if this process owns it. Returns True when it was removed."""
    lock = Path(lock)
    if lock_holder(lock) != os.getpid():
        return False
    try:
        lock.unlink()
    except OSError:
        return False
    return True


def stop_holder(lock: Path, killer: Callable[[int], object]) -> int:
    """End the process named in ``lock`` and remove the lock. Returns the pid, or 0 if none was named."""
    lock = Path(lock)
    pid = lock_holder(lock)
    if pid <= 0:
        return 0
    if pid != os.getpid() and pid_alive(pid):
        killer(pid)
        log.info("stopped lock holder", extra={"lock": lock.name, "pid": pid})
    with contextlib.suppress(OSError):
        lock.unlink(missing_ok=True)
    return pid
