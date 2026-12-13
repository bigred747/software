"""One safe way to replace a file on Windows and everywhere else."""

from __future__ import annotations

import os
import shutil
import threading
import time
from pathlib import Path


def replace_file(temporary: Path, target: Path, *, attempts: int = 4) -> None:
    """Swap ``temporary`` over ``target``.

    Windows refuses the swap (WinError 5 / 32) while a scanner, indexer or a second desk holds the old file
    open for a moment, so the swap is retried before the bytes are copied across instead.
    """
    delay = 0.05
    for attempt in range(attempts):
        try:
            temporary.replace(target)
            return
        except PermissionError:
            if attempt == attempts - 1:
                break
            time.sleep(delay)
            delay = min(delay * 2, 0.5)
    try:
        shutil.copyfile(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def temp_name(path: Path) -> Path:
    """A temp file beside ``path`` that no other writer (process or thread) shares."""
    return path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = temp_name(path)
    temporary.write_text(text, encoding="utf-8")
    replace_file(temporary, path)
