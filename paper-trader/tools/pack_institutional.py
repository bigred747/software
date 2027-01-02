"""Pack paper-trader into institutional-trading-bot.zip without secrets or caches."""

from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
OUT = REPO / "institutional-trading-bot.zip"
SKIP_DIRS = {"node_modules", ".venv", "venv", "backups", "desk_state", "logs", "__pycache__", ".git", ".pytest_cache", "runtime", "artifacts"}
SKIP_NAMES = {".env", "schwab_tokens.json", "paper_state.json", "alerts_log.jsonl", "order_ids.json", "risk_kill.json"}


def skip(path: Path) -> bool:
    rel = path.relative_to(ROOT)
    if any(part in SKIP_DIRS for part in rel.parts):
        return True
    name = path.name
    if name in SKIP_NAMES or name.startswith(".env"):
        return True
    if name.endswith((".pyc", ".zip", ".jsonl")):
        return True
    return False


def main() -> None:
    if OUT.exists():
        OUT.unlink()
    count = 0
    with zipfile.ZipFile(OUT, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(ROOT.rglob("*")):
            if not path.is_file() or skip(path):
                continue
            archive.write(path, Path("paper-trader") / path.relative_to(ROOT))
            count += 1
    print(f"{OUT}  files={count}  bytes={OUT.stat().st_size}")


if __name__ == "__main__":
    main()
