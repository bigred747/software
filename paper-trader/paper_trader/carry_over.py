"""Carry the trader's own data from the previous bot into a fresh install.

Every download unpacks into a new folder, and the desk keeps its journal, watch list, pins and models in the
folder it runs from. Without this, each new copy opened empty and the products had to be typed in again.
On first start a fresh copy adopts the data of the most recently used earlier copy on this computer, once.
"""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

MARKER = "carried_over.json"

# Journal + order history travel together: the event log is the audit trail the journal is rebuilt from.
STATE_FILES = (
    "paper_state.json",
    "event_log.jsonl",
    "paper_book.json",
    "fills_archive.jsonl",
    "day_buys.json",
    "breaker.json",
)
LEARN_FILES = ("learn_watch.json", "scan_state.json", "desk_prefs.json")
DATA_DIRS = ("models", "quote_history")
# Never carried: execution_control.json (every start is LOCKED), learn_state.json / learn.lock (process ids),
# .env and schwab_tokens.json (credentials are handled by their own flow), desk.pid.
USER_FILES = frozenset(STATE_FILES + LEARN_FILES + ("schwab_dryrun_orders.json",))


def _non_empty_trade_lists(node: object) -> bool:
    if isinstance(node, dict):
        for key, value in node.items():
            if key in {"fills", "orders", "working", "close_orders", "legacy_orders"}:
                if value:
                    return True
            if _non_empty_trade_lists(value):
                return True
    elif isinstance(node, list):
        return any(_non_empty_trade_lists(item) for item in node)
    return False


def has_history(folder: Path) -> bool:
    """True when this desk copy holds anything the trader would hate to lose."""
    try:
        log = folder / "event_log.jsonl"
        if log.is_file() and log.stat().st_size > 0:
            return True
        if (folder / "desk_prefs.json").is_file() or (folder / "paper_book.json").is_file():
            return True
        state = folder / "paper_state.json"
        if state.is_file():
            try:
                if _non_empty_trade_lists(json.loads(state.read_text(encoding="utf-8"))):
                    return True
            except (OSError, ValueError):
                return True
    except OSError:
        return False
    return False


def _last_used(folder: Path) -> float:
    newest = 0.0
    for name in ("event_log.jsonl", "paper_state.json", "desk_prefs.json", "paper_book.json"):
        try:
            newest = max(newest, (folder / name).stat().st_mtime)
        except OSError:
            continue
    return newest


def pick_source(root: Path, candidates: list[Path]) -> Path | None:
    here = root.resolve()
    best: tuple[float, Path] | None = None
    for folder in candidates:
        try:
            resolved = folder.resolve()
        except OSError:
            continue
        if resolved == here or not has_history(resolved):
            continue
        used = _last_used(resolved)
        if best is None or used > best[0]:
            best = (used, resolved)
    return best[1] if best else None


def _copy_file(source: Path, target: Path) -> bool:
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        return True
    except OSError:
        return False


def carry_over(root: Path, candidates: list[Path]) -> dict:
    """Copy the previous desk's data into ``root`` once. Returns what happened (also saved to the marker)."""
    root = Path(root)
    marker = root / MARKER
    if marker.is_file():
        return {"carried": False, "reason": "already done"}
    if has_history(root):
        # This copy already has its own history; do not mix two journals.
        result = {"carried": False, "reason": "this desk already has its own data", "at": int(time.time())}
        _write_marker(marker, result)
        return result
    source = pick_source(root, candidates)
    if source is None:
        return {"carried": False, "reason": "no earlier desk with data"}
    copied: list[str] = []
    for name in STATE_FILES + LEARN_FILES + ("schwab_dryrun_orders.json",):
        origin = source / name
        if origin.is_file() and _copy_file(origin, root / name):
            copied.append(name)
    for name in DATA_DIRS:
        origin = source / name
        target = root / name
        if origin.is_dir() and not any(target.iterdir() if target.is_dir() else []):
            try:
                shutil.copytree(origin, target, dirs_exist_ok=True)
                copied.append(name + "/")
            except OSError:
                continue
    result = {"carried": bool(copied), "from": str(source), "files": copied, "at": int(time.time())}
    _write_marker(marker, result)
    return result


def _write_marker(marker: Path, payload: dict) -> None:
    try:
        marker.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass
