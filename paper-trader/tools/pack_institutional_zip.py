"""Pack schwab-institutional-trading-bot.zip without secrets, env files, or caches."""

from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAPER = ROOT / "paper-trader"
OUT = ROOT / "schwab-institutional-trading-bot.zip"
SKIP_DIRS = {"node_modules", ".venv", "venv", "backups", "desk_state", "__pycache__", ".git", "logs", "secrets", ".pytest_cache", "runtime"}
SKIP_NAMES = {".env", "schwab_tokens.json", "schwab_token.json"}


def skip(path: Path) -> bool:
    rel = path.relative_to(PAPER)
    if any(part in SKIP_DIRS for part in rel.parts):
        return True
    name = path.name
    if name in SKIP_NAMES or name == ".env" or (name.startswith(".env.") and name != ".env.example"):
        return True
    if name.endswith((".pyc", ".zip")):
        return True
    return False


def main() -> None:
    if OUT.exists():
        OUT.unlink()
    count = 0
    with zipfile.ZipFile(OUT, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for path in sorted(PAPER.rglob("*")):
            if not path.is_file() or skip(path):
                continue
            zout.write(path, "paper-trader/" + path.relative_to(PAPER).as_posix())
            count += 1
    donor = ROOT / "Paper-Trader.zip"
    if donor.is_file():
        with zipfile.ZipFile(donor, "r") as zin, zipfile.ZipFile(OUT, "a") as zout:
            have = set(zout.namelist())
            for info in zin.infolist():
                name = info.filename.replace("\\", "/")
                if name.startswith("paper-trader/runtime/") and not name.endswith("/") and name not in have:
                    zout.writestr(info, zin.read(info.filename))
                    count += 1
    print(OUT)
    print(OUT.stat().st_size)
    print(count)


if __name__ == "__main__":
    main()
