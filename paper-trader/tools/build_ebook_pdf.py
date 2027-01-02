"""Build the operator ebook PDF in docs/.

The desk serves docs/Institutional_Trading_Bot_Manual.pdf at /api/ebook.pdf.
`python tools/build_ebook_pdf.py --render` rebuilds Trading_Bot_Master_Manual.pdf
from docs/OPERATOR_EBOOK.md (needs the `markdown` package and Chrome or Edge).
Without --render it only copies the master PDF over the served name.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs" / "OPERATOR_EBOOK.md"
SOURCE_PDF = ROOT / "docs" / "Trading_Bot_Master_Manual.pdf"
OUT = ROOT / "docs" / "Institutional_Trading_Bot_Manual.pdf"

CSS = """
@page { size: Letter; margin: 0.7in; }
body { font: 10.5pt/1.45 'Segoe UI', Arial, sans-serif; color: #1b2430; }
h1 { font-size: 20pt; color: #0d3b66; border-bottom: 2px solid #0d3b66; padding-bottom: 4px; break-before: page; }
h1:first-child, h1 + h1 { break-before: avoid; }
h2 { font-size: 13pt; color: #0d3b66; margin-top: 18px; break-after: avoid; }
h3 { font-size: 11.5pt; break-after: avoid; }
table { border-collapse: collapse; width: 100%; font-size: 9pt; margin: 10px 0; }
th, td { border: 1px solid #c5ccd6; padding: 4px 6px; text-align: left; vertical-align: top; }
th { background: #e8eef5; }
tr { break-inside: avoid; }
code { font-family: Consolas, monospace; font-size: 9pt; }
pre { background: #f3f5f8; padding: 8px; white-space: pre-wrap; }
"""


def _browser() -> str:
    for name in ("google-chrome", "chromium", "chrome", "msedge"):
        found = shutil.which(name)
        if found:
            return found
    for base in (os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", "")):
        for rel in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
            path = Path(base) / rel
            if base and path.is_file():
                return str(path)
    raise SystemExit("Chrome or Edge is needed to render the manual.")


def render() -> None:
    import markdown

    text = SOURCE.read_text(encoding="utf-8")
    title = text.splitlines()[0].lstrip("# ").strip()
    body = markdown.markdown(text, extensions=["tables", "fenced_code"])
    html = f"<!doctype html><html><head><meta charset='utf-8'><title>{title}</title><style>{CSS}</style></head><body>{body}</body></html>"
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        sync_playwright = None
    if sync_playwright:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=_browser())
            page = browser.new_page()
            page.set_content(html)
            page.pdf(path=str(SOURCE_PDF), prefer_css_page_size=True, print_background=True)
            browser.close()
        return
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "manual.html"
        page.write_text(html, encoding="utf-8")
        subprocess.run(
            [_browser(), "--headless", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer",
             f"--user-data-dir={tmp}/profile", f"--print-to-pdf={SOURCE_PDF}", page.as_uri()],
            check=True, capture_output=True, timeout=180,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--render", action="store_true")
    if parser.parse_args().render:
        render()
    if not SOURCE_PDF.is_file():
        raise SystemExit("docs/Trading_Bot_Master_Manual.pdf is missing")
    shutil.copyfile(SOURCE_PDF, OUT)
    print(OUT, OUT.stat().st_size)


if __name__ == "__main__":
    main()
