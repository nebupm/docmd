"""Regenerate the small committed sample documents in tests/fixtures/.

Run with: uv run python tests/make_fixtures.py
Tests use the committed files and never call this.
"""

from __future__ import annotations

import io
import shutil
import struct
import subprocess
import zlib
from pathlib import Path

from docx import Document
from fpdf import FPDF
from openpyxl import Workbook
from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.util import Inches

OUT = Path(__file__).parent / "fixtures"

HTML = """<!doctype html>
<html><head><meta charset="utf-8"><title>Sample page</title></head>
<body>
<h1>Quarterly Report</h1>
<p>Revenue grew steadily across all regions.</p>
<ul><li>Alpha item</li><li>Beta item</li></ul>
<table><tr><th>Product</th><th>Units</th></tr>
<tr><td>Widget</td><td>42</td></tr></table>
</body></html>
"""

UNICODE_NAME = "文書-тест.txt"
UNICODE_TEXT = "Grüße aus Zürich. 日本語のテキスト. Привет, мир. ✓ café naïve\n"


def png_bytes() -> bytes:
    """A valid 4x4 red PNG, built without Pillow."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    row = b"\x00" + b"\xff\x00\x00" * 4
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(row * 4))
        + chunk(b"IEND", b"")
    )


def make_docx() -> None:
    doc = Document()
    doc.add_heading("Quarterly Report", level=1)
    doc.add_paragraph("Revenue grew steadily across all regions.")
    doc.add_heading("Highlights", level=2)
    doc.add_paragraph("Alpha item", style="List Bullet")
    doc.add_paragraph("Beta item", style="List Bullet")
    table = doc.add_table(rows=2, cols=2)
    table.style = "Table Grid"
    for cell, text in zip(table.rows[0].cells, ("Product", "Units"), strict=True):
        cell.text = text
    for cell, text in zip(table.rows[1].cells, ("Widget", "42"), strict=True):
        cell.text = text
    doc.add_picture(io.BytesIO(png_bytes()))
    doc.save(OUT / "sample.docx")

    Document().save(OUT / "empty.docx")  # a real .docx with no content


def make_pptx() -> None:
    prs = Presentation()
    titles = ["Roadmap Overview", "Key Results", "Next Steps"]
    for i, title in enumerate(titles):
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = title
        slide.placeholders[1].text = f"Point {i + 1} for {title}"
    # Put a picture on the last slide to exercise image normalisation.
    prs.slides[2].shapes.add_picture(io.BytesIO(png_bytes()), Inches(1), Inches(4), Inches(1))
    prs.save(OUT / "sample.pptx")


def make_xlsx() -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Sales"
    ws.append(["Region", "Revenue"])
    ws.append(["North", 1200])
    ws.append(["South", 980])
    ws2 = wb.create_sheet("Costs")
    ws2.append(["Item", "Amount"])
    ws2.append(["Rent", 450])
    wb.save(OUT / "sample.xlsx")


def make_pdf() -> None:
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 20)
    pdf.cell(0, 12, "Quarterly Report", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", size=12)
    pdf.multi_cell(0, 8, "Revenue grew steadily across all regions.", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    with pdf.table() as table:
        for data_row in (("Product", "Units"), ("Widget", "42")):
            row = table.row()
            for item in data_row:
                row.cell(item)
    pdf.output(str(OUT / "sample.pdf"))


def make_plain() -> None:
    (OUT / "sample.csv").write_text("Name,Score\nAda,95\nGrace,98\n", encoding="utf-8")
    (OUT / "sample.html").write_text(HTML, encoding="utf-8")
    (OUT / "sample.json").write_text('{"project": "docmd", "tags": ["a", "b"]}\n', encoding="utf-8")
    (OUT / "sample.xml").write_text(
        '<?xml version="1.0"?>\n<root><item id="1">Alpha</item></root>\n', encoding="utf-8"
    )
    (OUT / "sample.txt").write_text("Plain text sample.\nSecond line.\n", encoding="utf-8")
    (OUT / UNICODE_NAME).write_text(UNICODE_TEXT, encoding="utf-8")


def make_pandoc_formats() -> None:
    pandoc = shutil.which("pandoc")
    if pandoc is None:
        print("pandoc not found: skipping sample.odt and sample.rtf")
        return
    for ext in ("odt", "rtf"):
        subprocess.run(
            [pandoc, "-s", str(OUT / "sample.html"), "-o", str(OUT / f"sample.{ext}")], check=True
        )


def make_bad_files() -> None:
    # Looks like a zip (PK header) but is not one.
    (OUT / "corrupt.docx").write_bytes(b"PK\x03\x04" + b"\x00garbage" * 20)
    # Text renamed to .pdf: fails the magic-byte check.
    (OUT / "renamed.pdf").write_text("This is really just text.\n", encoding="utf-8")
    (OUT / "empty.txt").write_bytes(b"")
    (OUT / "legacy.doc").write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64)


def render_scan() -> Image.Image:
    """A page-sized raster image of printed text, as a scanner would produce."""
    page = Image.new("L", (1240, 1754), 255)  # A4 at 150 dpi
    draw = ImageDraw.Draw(page)
    big, body = ImageFont.load_default(size=84), ImageFont.load_default(size=52)
    draw.text((120, 160), "INVOICE 2026", fill=0, font=big)
    draw.text((120, 360), "Total due: 450 pounds", fill=0, font=body)
    draw.text((120, 470), "Payment within thirty days", fill=0, font=body)
    return page


def make_scanned() -> None:
    """An image-only PDF and the same page as a PNG: there is no text layer to extract."""
    page = render_scan()
    page.save(OUT / "scanned.png")
    pdf = FPDF()
    pdf.add_page()
    pdf.image(page.convert("RGB"), x=0, y=0, w=210)
    pdf.output(str(OUT / "scanned.pdf"))


def make_twocolumn() -> None:
    """A PDF whose reading order is the whole left column, then the whole right column."""
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    left = " ".join(f"Left column sentence number {i} keeps going." for i in range(1, 9))
    right = " ".join(f"Right column sentence number {i} keeps going." for i in range(1, 9))
    with pdf.text_columns(ncols=2, gutter=10) as columns:
        columns.write(text=left)
        columns.new_column()
        columns.write(text=right)
    pdf.output(str(OUT / "twocolumn.pdf"))


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    make_docx()
    make_pptx()
    make_xlsx()
    make_pdf()
    make_plain()
    make_pandoc_formats()
    make_bad_files()
    make_scanned()
    make_twocolumn()
    for path in sorted(OUT.iterdir()):
        print(f"{path.name:28} {path.stat().st_size:>7} bytes")


if __name__ == "__main__":
    main()
