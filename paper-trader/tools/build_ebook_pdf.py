"""Keep the installed operator ebook PDF in docs/.

The desk serves docs/Institutional_Trading_Bot_Manual.pdf at /api/ebook.pdf.
That file is the Paper Trader user and operations manual. Rebuild it from
docs/OPERATOR_EBOOK.md only when the manual source changes, then copy the
PDF over the served name.
"""

from __future__ import annotations

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_PDF = ROOT / "docs" / "Trading_Bot_Master_Manual.pdf"
OUT = ROOT / "docs" / "Institutional_Trading_Bot_Manual.pdf"


def main() -> None:
    if not SOURCE_PDF.is_file():
        raise SystemExit("docs/Trading_Bot_Master_Manual.pdf is missing")
    shutil.copyfile(SOURCE_PDF, OUT)
    print(OUT, OUT.stat().st_size)


if __name__ == "__main__":
    main()
