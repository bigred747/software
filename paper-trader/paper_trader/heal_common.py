"""Shared helpers for the healer and the watchdog: paths, health signals, memory, processes."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ICONS = {"ok": "🟢", "warn": "🟡", "fail": "🔴"}
LOG_LIMIT = 1_000_000
_LOCK = threading.Lock()


def step(status: str, name: str, detail: str = "") -> dict:
    return {"status": status, "icon": ICONS[status], "name": name, "detail": redact(str(detail))}


def redact(text: str) -> str:
    """Remove the healer key and anything shaped like a credential."""
    from paper_trader.execution_guard import setting

    key = setting("HEALER_API_KEY")
    if key:
        text = text.replace(key, "[hidden]")
    text = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{8,}", r"\1[hidden]", text)
    return re.sub(
        r"(?i)((?:api[_-]?key|secret|token|password)[\"']?\s*[:=]\s*[\"']?)[^\s\"',&}]{6,}",
        r"\1[hidden]",
        text,
    )


def write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    temporary.write_bytes(data)
    os.replace(temporary, path)


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path: Path, data) -> None:
    write_atomic(path, (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def signal(root: Path, status: str, message: str) -> str:
    line = f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} {ICONS[status]} {' '.join(redact(message).split())}"
    log = Path(root) / "logs" / "health_signals.log"
    with _LOCK:
        try:
            log.parent.mkdir(parents=True, exist_ok=True)
            if log.is_file() and log.stat().st_size > LOG_LIMIT:
                os.replace(log, log.with_name("health_signals.1.log"))
            with log.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        except OSError:
            pass
    return line


def read_signals(root: Path, limit: int = 60) -> list[str]:
    log = Path(root) / "logs" / "health_signals.log"
    try:
        with log.open("rb") as handle:
            size = handle.seek(0, 2)
            handle.seek(max(0, size - 64_000))
            text = handle.read().decode("utf-8", errors="replace")
    except OSError:
        return []
    lines = text.splitlines()
    if size > 64_000:
        lines = lines[1:]
    return lines[-limit:]


def no_window() -> int:
    return int(getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)) if os.name == "nt" else 0


def child_env() -> dict:
    env = dict(os.environ)
    env.pop("HEALER_API_KEY", None)
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def run_quiet(command: list[str], cwd: Path, timeout: float) -> tuple[int, str]:
    try:
        done = subprocess.run(
            command, cwd=str(cwd), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, timeout=timeout, creationflags=no_window(), env=child_env(),
        )
    except subprocess.TimeoutExpired:
        return 124, f"Timed out after {timeout:g}s"
    except OSError as exc:
        return 127, str(exc)
    return done.returncode, done.stdout.decode("utf-8", errors="replace")


def memory_percent() -> float | None:
    """System RAM in use, 0-100. psutil when installed, else the operating system's own counters."""
    try:
        import psutil

        return float(psutil.virtual_memory().percent)
    except Exception:
        pass
    try:
        if sys.platform == "win32":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                    (name, ctypes.c_ulonglong)
                    for name in ("total", "avail", "ptotal", "pavail", "vtotal", "vavail", "ext")
                ]

            status = Status()
            status.length = ctypes.sizeof(Status)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) or not status.total:
                return None
            return round(100.0 * (status.total - status.avail) / status.total, 1)
        values = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            name, _, rest = line.partition(":")
            values[name] = int(rest.split()[0])
        return round(100.0 * (values["MemTotal"] - values["MemAvailable"]) / values["MemTotal"], 1)
    except Exception:
        return None
