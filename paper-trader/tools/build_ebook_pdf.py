"""Compile docs/OPERATOR_EBOOK.md to docs/Institutional_Trading_Bot_Manual.pdf."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs" / "OPERATOR_EBOOK.md"
OUT = ROOT / "docs" / "Institutional_Trading_Bot_Manual.pdf"


def main() -> None:
    try:
        from fpdf import FPDF
    except ImportError as exc:
        raise SystemExit("fpdf2 is required to build the operator ebook PDF") from exc

    text = SOURCE.read_text(encoding="utf-8")
    pdf = FPDF(format="Letter")
    pdf.set_auto_page_break(auto=True, margin=16)
    font = Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf")
    bold = Path("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf")
    if font.is_file() and bold.is_file():
        pdf.add_font("Lib", "", str(font))
        pdf.add_font("Lib", "B", str(bold))
        face = "Lib"
    else:
        face = "Helvetica"
    pdf.add_page()
    for raw in text.splitlines():
        line = raw.replace("`", "").replace("\\", "/")
        pdf.set_x(pdf.l_margin)
        if line.startswith("# "):
            pdf.set_font(face, "B", 16)
            pdf.multi_cell(0, 8, line[2:])
            pdf.ln(2)
        elif line.startswith("## "):
            pdf.ln(2)
            pdf.set_x(pdf.l_margin)
            pdf.set_font(face, "B", 13)
            pdf.multi_cell(0, 7, line[3:])
            pdf.ln(1)
        elif not line.strip():
            pdf.ln(2)
        else:
            pdf.set_font(face, "", 10.5)
            pdf.multi_cell(0, 5.4, line)
    pdf.output(str(OUT))
    print(OUT)


if __name__ == "__main__":
    main()
