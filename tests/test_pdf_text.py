"""The lite engine's warning for PDFs whose pages mostly hold no readable text.

A PDF made of pictures or of letters drawn as shapes has no text layer, so MarkItDown can only
return the little real text there is, and the result looks fine while most of it is missing.
The PDFs here are generated, so the page layout of each case is exact.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fpdf import FPDF

from docmd.engines import pdf_text
from docmd.engines.base import NO_TEXT_WARNING
from docmd.engines.markitdown_engine import MarkItDownEngine
from docmd.engines.pdf_text import (
    MAX_PAGES_CHECKED,
    SPARSE_PAGE_CHARS,
    mostly_empty_pages_warning,
    sparse_pdf_pages,
)

TEXT = "This page holds a full paragraph of ordinary readable text for the check. " * 2
FOOTER = "Research compiled September 2026. Specs and pricing from retailer listings."


def make_pdf(path: Path, pages: list[str | None]) -> Path:
    """One page per entry: text, or None for a page that only draws shapes (no text layer)."""
    pdf = FPDF()
    pdf.set_font("Helvetica", size=11)
    for content in pages:
        pdf.add_page()
        if content is None:
            pdf.set_fill_color(40, 40, 40)
            pdf.rect(20, 30, 150, 12, style="F")  # looks like a heading bar, but is no text
            pdf.rect(20, 60, 150, 90, style="D")  # and a table frame
        else:
            pdf.multi_cell(0, 6, content)
    pdf.output(str(path))
    return path


def convert(src: Path, tmp_path: Path):
    dst = tmp_path / "out.md"
    result = MarkItDownEngine().convert(src, dst)
    return result, dst.read_text(encoding="utf-8")


# --- the e-bike case: most pages have no text, the footer does ---------------------------------


def test_pdf_with_most_pages_empty_warns_and_says_how_many(tmp_path: Path) -> None:
    pdf = make_pdf(tmp_path / "shapes.pdf", [None, None, FOOTER])
    result, md = convert(pdf, tmp_path)
    assert "September 2026" in md  # the text there is still returned
    (warning,) = result.warnings
    assert "2 of 3 pages" in warning
    assert "full version" in warning and "OCR" in warning


def test_a_single_empty_page_with_a_little_text_elsewhere_is_not_blamed_on_a_lone_page(
    tmp_path: Path,
) -> None:
    pdf = make_pdf(tmp_path / "one.pdf", [TEXT, TEXT, None])
    result, _ = convert(pdf, tmp_path)
    assert result.warnings == []  # 1 of 3 pages: a picture page in a text document is normal


def test_exactly_half_empty_does_not_warn_but_more_than_half_does(tmp_path: Path) -> None:
    half = make_pdf(tmp_path / "half.pdf", [TEXT, None])
    assert mostly_empty_pages_warning(half) is None
    more = make_pdf(tmp_path / "more.pdf", [TEXT, None, None])
    assert "2 of 3 pages" in (mostly_empty_pages_warning(more) or "")


def test_normal_text_pdfs_get_no_warning(fixtures: Path, tmp_path: Path) -> None:
    for name in ("sample.pdf", "twocolumn.pdf"):
        result, md = convert(fixtures / name, tmp_path)
        assert md.strip() and result.warnings == [], name


def test_a_short_real_page_is_not_mistaken_for_an_empty_one(fixtures: Path) -> None:
    assert sparse_pdf_pages(fixtures / "sample.pdf") == (0, 1)  # about 70 characters


def test_a_pdf_with_no_text_at_all_keeps_the_existing_warning_only(tmp_path: Path) -> None:
    pdf = make_pdf(tmp_path / "blank.pdf", [None, None])
    result, md = convert(pdf, tmp_path)
    assert md.strip() == ""
    assert result.warnings == [NO_TEXT_WARNING]  # not doubled up with the new one


def test_scanned_fixture_keeps_the_existing_warning_only(fixtures: Path, tmp_path: Path) -> None:
    result, _ = convert(fixtures / "scanned.pdf", tmp_path)
    assert result.warnings == [NO_TEXT_WARNING]


# --- the rule's edges -------------------------------------------------------------------------


def test_the_page_threshold_is_in_non_blank_characters(tmp_path: Path) -> None:
    just_under = make_pdf(tmp_path / "under.pdf", ["a" * (SPARSE_PAGE_CHARS - 1)])
    enough = make_pdf(tmp_path / "enough.pdf", ["a" * SPARSE_PAGE_CHARS])
    spaced = make_pdf(tmp_path / "spaced.pdf", [" " * 200 + "\n" * 20 + "a"])
    assert sparse_pdf_pages(just_under) == (1, 1)
    assert sparse_pdf_pages(enough) == (0, 1)
    assert sparse_pdf_pages(spaced) == (1, 1)  # blanks and line breaks do not count


def test_a_single_page_pdf_is_described_without_a_page_count(tmp_path: Path) -> None:
    warning = mostly_empty_pages_warning(make_pdf(tmp_path / "p.pdf", ["short"]))
    assert warning is not None and warning.startswith("The page of this PDF")


def test_only_the_first_pages_are_examined(tmp_path: Path) -> None:
    # 20 text pages followed by 10 picture pages: the later ones are not even looked at.
    pdf = make_pdf(tmp_path / "long.pdf", [TEXT] * MAX_PAGES_CHECKED + [None] * 10)
    assert sparse_pdf_pages(pdf) == (0, MAX_PAGES_CHECKED)
    assert mostly_empty_pages_warning(pdf) is None


# --- the check can never break a conversion ---------------------------------------------------


def test_an_unreadable_pdf_gives_no_opinion(fixtures: Path, tmp_path: Path) -> None:
    assert sparse_pdf_pages(fixtures / "renamed.pdf") is None  # text, not a PDF
    assert mostly_empty_pages_warning(fixtures / "renamed.pdf") is None
    assert mostly_empty_pages_warning(tmp_path / "missing.pdf") is None


def test_a_failure_inside_the_check_does_not_fail_the_conversion(
    fixtures: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr("pdfminer.high_level.extract_pages", broken)
    result, md = convert(fixtures / "sample.pdf", tmp_path)
    assert "Quarterly Report" in md and result.warnings == []


# --- scope: only PDFs, only this engine -------------------------------------------------------


def test_short_files_in_other_formats_are_never_flagged(fixtures: Path, tmp_path: Path) -> None:
    tiny = tmp_path / "note.txt"
    tiny.write_text("ok", encoding="utf-8")
    for src in (tiny, fixtures / "sample.csv", fixtures / "sample.json"):
        result, _ = convert(src, tmp_path)
        assert result.warnings == [], src.name


def test_the_check_runs_only_for_pdfs(
    fixtures: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    called: list[Path] = []
    monkeypatch.setattr(
        "docmd.engines.markitdown_engine.mostly_empty_pages_warning",
        lambda p: called.append(p) or None,
    )
    convert(fixtures / "sample.csv", tmp_path)
    assert called == []
    convert(fixtures / "sample.pdf", tmp_path)
    assert [p.name for p in called] == ["sample.pdf"]


def test_the_module_exposes_the_documented_limits() -> None:
    assert pdf_text.SPARSE_PAGE_CHARS == 25 and pdf_text.MAX_PAGES_CHECKED == 20
