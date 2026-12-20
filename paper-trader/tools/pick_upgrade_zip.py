"""Pick the newest Paper Trader zip by internal VERSION seal.

Supports both nested (paper-trader/VERSION) and flat (VERSION at zip root) packs.
Never prefer a plain Paper-Trader.zip just because of its filename.
"""

from __future__ import annotations

import re
import sys
import zipfile
from pathlib import Path

# Refuse to auto-pick desks older than this (1.10.40 was Rick's last known-good open).
MIN_SEAL = (1, 10, 40)
# Prefer the known-good keep seal over mid seals that otherwise win by number.
KEEP_SEAL = (2,1,6)


def version_key(text: str) -> tuple[int, ...]:
    match = re.search(r"(\d+(?:\.\d+)+)", text or "")
    if not match:
        return (0,)
    return tuple(int(part) for part in match.group(1).split("."))


def _zip_text(packed: zipfile.ZipFile, *names: str) -> str | None:
    for name in names:
        try:
            return packed.read(name).decode("utf-8", errors="ignore")
        except KeyError:
            continue
    return None


def internal_version(path: Path) -> tuple[int, ...]:
    try:
        with zipfile.ZipFile(path) as packed:
            raw = _zip_text(packed, "VERSION", "paper-trader/VERSION")
            if raw is None:
                return (0,)
            return version_key(raw.strip())
    except (OSError, zipfile.BadZipFile, UnicodeError):
        return (0,)


def has_finance_tools_tabs(path: Path) -> bool:
    """True when the pack's Tools row includes Master 401k + Options."""
    try:
        with zipfile.ZipFile(path) as packed:
            html = _zip_text(packed, "web/index.html", "paper-trader/web/index.html") or ""
    except (OSError, zipfile.BadZipFile, UnicodeError):
        return False
    return 'data-dock="f401k">Master 401k</button>' in html and 'data-dock="optionsdesk">Options</button>' in html


def score(path: Path) -> tuple:
    ver = internal_version(path)
    name = path.name.lower()
    keep_hit = 1 if ver == KEEP_SEAL else 0
    finance = 1 if has_finance_tools_tabs(path) else 0
    slim = 0 if "-slim" in name else 1
    computer = 1 if "computer" in name or "complete_suite" in name or "2.1.6" in name or "2.1.5" in name else 0
    return (keep_hit, finance, ver, slim, computer, path.stat().st_mtime, name)


def candidates(homes: list[Path]) -> list[Path]:
    found: list[Path] = []
    for folder in homes:
        if not folder.is_dir():
            continue
        for pattern in ("Paper-Trader*.zip", "Paper_Trader*.zip"):
            for path in folder.glob(pattern):
                if path.is_file():
                    found.append(path)
    uniq: dict[str, Path] = {}
    for path in found:
        try:
            uniq[str(path.resolve())] = path
        except OSError:
            uniq[str(path)] = path
    return list(uniq.values())


def roots_for(home: Path) -> list[Path]:
    roots = [
        home / "Downloads",
        home / "Desktop",
        home / "Documents",
        home / "OneDrive" / "Downloads",
        home / "OneDrive" / "Desktop",
        home / "OneDrive" / "Documents",
    ]
    one = __import__("os").environ.get("OneDrive")
    if one:
        roots.extend(
            [
                Path(one) / "Downloads",
                Path(one) / "Desktop",
                Path(one) / "Documents",
            ]
        )
    return roots


def pick(home: Path | None = None, *, min_seal: tuple[int, ...] = MIN_SEAL) -> Path | None:
    home = Path(home or Path.home())
    rows = candidates(roots_for(home))
    if not rows:
        return None
    ranked = sorted(rows, key=score, reverse=True)
    for path in ranked:
        if internal_version(path) >= min_seal:
            return path
    # Nothing new enough — still return the highest seal so the caller can warn.
    return ranked[0]


def main() -> int:
    best = pick()
    if best is None:
        print("NONE")
        return 1
    ver = internal_version(best)
    if ver < MIN_SEAL:
        print(str(best))
        print(f"OLD_SEAL:{'.'.join(str(part) for part in ver)}", file=sys.stderr)
        return 2
    if ver < KEEP_SEAL or not has_finance_tools_tabs(best):
        # Print path but exit 3 so bats refuse old 2.1.4 packs without finance tabs.
        print(str(best))
        print(
            f"NEED_SEAL:{'.'.join(str(part) for part in KEEP_SEAL)} finance tabs required",
            file=sys.stderr,
        )
        return 3
    print(str(best))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
